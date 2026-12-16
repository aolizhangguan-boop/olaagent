# -*- coding: utf-8 -*-
"""智能体循环：大脑思考 → 调用工具 → 结果回喂 → 再思考，直到完成。
运行电脑命令前在这里暂停，等你在窗口弹窗或终端 y/n 确认。
"""
import json
import re
import time
import uuid

from ..memory.store import build_system_prompt
from ..tools.registry import execute_tool, validate_tool_args
from .brain import LLMCancelled, LLMError, call_llm, call_llm_stream
from .config import (EXPLORE_LIMIT, LOCK, MAX_STEPS, TASK_BUDGET_SECONDS,
                     load_config, provider_by_id, tool_decision)
from .fastpath import (PARALLEL_SAFE, classify, estimate_tokens,
                       fast_model_route, trim_history, trim_tool_result)
from .sessions import save_session_message, session_history

PENDING = {}  # approval_id -> 正在等命令确认的循环状态
PENDING_META = {}  # approval_id -> 提问卡片信息
RUNNING = {}  # session_id -> {"cancelled": bool} 正在运行的对话（停止按钮）


def cancel_chat(session_id):
    """停止按钮后端：标记取消 + 立刻杀掉正在执行的命令进程树。
    session_id 对不上时兜底取消全部运行中对话（单人使用，点停止就是要停；
    旧版新会话前端还不知道服务端 session_id，取消请求打空导致停不下来）。"""
    session_id = str(session_id or "")
    procs = []
    hit = False
    with LOCK:
        runs = []
        run = RUNNING.get(session_id)
        if run is not None:
            runs = [run]
        elif RUNNING:
            runs = list(RUNNING.values())
        for r in runs:
            r["cancelled"] = True
            procs.extend(list(r.get("procs") or []))
            hit = True
        for approval_id in [k for k, v in PENDING.items()
                            if not runs or v.get("session_id") == session_id
                            or RUNNING.get(v.get("session_id")) in runs]:
            PENDING.pop(approval_id, None)
            PENDING_META.pop(approval_id, None)
            hit = True
    if procs:
        try:
            from ..tools.command import kill_process_tree
            for proc in procs:
                kill_process_tree(proc)
        except Exception:
            pass
    return hit


def cancel_all_chats():
    """关闭/重启 Agent 前：停掉全部运行中对话与命令进程。"""
    return cancel_chat("")


def chat_running(session_id):
    with LOCK:
        return str(session_id or "") in RUNNING


def effective_config(agent_id="main", model_override=None,
                     provider_override=None, thinking_override=None):
    """模型路由：全局配置 <- 按 agent 配置 <- 本次/子代理覆盖。"""
    cfg = load_config()
    try:
        from .tasks import agent_config
        agent = agent_config(agent_id)
        for key in ("provider", "model", "thinking"):
            if agent.get(key):
                cfg[key] = agent[key]
        if agent.get("provider") and agent["provider"] != cfg.get("provider"):
            prov = provider_by_id(agent["provider"])
            if prov.get("base_url"):
                cfg["base_url"] = prov["base_url"]
    except Exception:
        pass
    if provider_override:
        cfg["provider"] = provider_override
        prov = provider_by_id(provider_override)
        if prov.get("base_url"):
            cfg["base_url"] = prov["base_url"]
    if model_override:
        cfg["model"] = model_override
    if thinking_override:
        cfg["thinking"] = thinking_override
    cfg["_agent_id"] = str(agent_id or "main")
    return cfg


def pending_questions():
    """提问卡片：正在等主人批准的动作清单。"""
    with LOCK:
        return [dict(v) for v in PENDING_META.values()]


def describe_action(name, args):
    """把待确认的动作说成人话，弹窗里给主人看。"""
    if name == "run_command":
        return str(args.get("command", ""))
    if name.startswith("browser_"):
        return "浏览器操作 %s %s" % (name, args.get("selector") or args.get("text") or "")
    labels = {
        "delete_file": "永久删除 %s" % args.get("path", ""),
        "kill_process": "结束进程 pid %s" % args.get("pid", ""),
        "mouse_click": "鼠标点击 (%s, %s)" % (args.get("x", "当前"), args.get("y", "")),
        "mouse_drag": "鼠标拖拽",
        "keyboard_type": "键盘输入：%s" % str(args.get("text", ""))[:60],
        "keyboard_hotkey": "快捷键 %s" % "+".join(args.get("keys") or []),
        "open_app": "打开程序 %s" % args.get("app", ""),
        "focus_window": "切换到窗口 %s" % args.get("title", ""),
        "clipboard_set": "写入剪贴板",
        "set_volume": "音量调到 %s" % args.get("level", ""),
        "set_brightness": "亮度调到 %s" % args.get("level", ""),
        "self_update": "把自己更新到最新版（保留配置和记忆）",
        "send_feishu": "发消息到飞书群：%s" % str(args.get("text", ""))[:60],
        "send_channel": "发消息到 %s：%s" % (args.get("channel", ""),
                                             str(args.get("text", ""))[:60]),
        "spawn_subagent": "派子代理后台处理：%s" % str(args.get("task", ""))[:80],
    }
    return labels.get(name, name)


def finalize(state, reply):
    with LOCK:
        if RUNNING.get(state["session_id"]) is state.get("_run"):
            RUNNING.pop(state["session_id"], None)
    save_session_message(state["session_id"], "assistant", reply)
    # 自主学习：任务结束自动复盘（有工具动作或像样任务才记）
    try:
        from .learning import record_experience
        task = state.get("task_text") or ""
        tools = list(dict.fromkeys(
            e.get("tool") for e in state.get("tool_events") or []
            if e.get("tool")))
        if task and (tools or len(task) >= 8):
            record_experience(task, reply, tools,
                              success=not str(reply).startswith(
                                  ("我已经连续做了", "先暂停汇报")))
    except Exception:
        pass
    cancelled = str(reply).startswith("已停止")
    for item in state.get("plan") or []:
        if item["status"] == "active":
            item["status"] = "failed" if cancelled else "done"
        elif item["status"] == "pending" and not cancelled:
            item["status"] = "done"
    emit_progress(state, "cancelled" if cancelled else "done",
                  "已停止" if cancelled else "完成")
    result = {
        "status": "done",
        "session_id": state["session_id"],
        "reply": reply,
        "tool_events": state["tool_events"],
    }
    if state.get("on_event"):
        try:
            state["on_event"](dict({"type": "done"}, **result))
        except Exception:
            pass
    return result


def emit_progress(state, phase, label, tool=None):
    """进度事件（真接事件流，前端进度条/计划清单用）：
    阶段 + 第几步 + 已用时间 + 计划逐项状态。"""
    if not state.get("on_event"):
        return
    run = state.get("_run") or {}
    started = run.get("started_at") or time.time()
    plan = state.get("plan") or []
    done_count = sum(1 for i in plan if i["status"] in ("done", "failed"))
    try:
        max_steps, budget = _budget_limits(state)
        state["on_event"]({
            "type": "progress", "phase": phase, "label": label,
            "session_id": state.get("session_id", ""),
            "tool": tool or "", "step": state.get("step", 0),
            "max_steps": max_steps, "budget_ms": int(budget * 1000),
            "tools_done": len(state.get("tool_events") or []),
            "elapsed_ms": int((time.time() - started) * 1000),
            "plan": [dict(i) for i in plan],
            "plan_done": done_count, "plan_total": len(plan),
        })
    except Exception:
        pass


def _plan_add_tools(state, tool_calls):
    """工具调用即计划清单：逐项打勾。标签用人话描述。"""
    plan = state.setdefault("plan", [])
    items = []
    for tc in tool_calls:
        func = tc.get("function", {})
        name = func.get("name", "")
        try:
            args = json.loads(func.get("arguments") or "{}")
        except Exception:
            args = {}
        label = describe_action(name, args if isinstance(args, dict) else {})
        if label == name:
            target = ""
            if isinstance(args, dict):
                for key in ("path", "app", "title", "channel", "query",
                            "url", "name"):
                    if args.get(key):
                        target = str(args[key])[:40]
                        break
            label = name + (("：" + target) if target else "")
        item = {"text": label, "tool": name, "status": "pending"}
        plan.append(item)
        items.append(item)
    return items


def _cancelled(state):
    run = state.get("_run") or {}
    return bool(run.get("cancelled"))


def _finalize_cancelled(state):
    return finalize(state, "已停止。需要我继续就再说一声。")



# ---------- 工具循环治理：防绕远路 / 防无限探索 ----------
_EXPLORE_CMD = re.compile(
    r"(^|[;&|]\s*)(dir|ls|find|findstr|grep|cat|type|more|tree|"
    r"get-childitem|get-content|select-string|get-item|test-path)\b", re.I)
_CONFIG_HINT = re.compile(r"config\.json|olaagent|appdata|\.olaagent", re.I)
_CHANNEL_TASK = re.compile(
    r"飞书|feishu|lark|telegram|discord|钉钉|dingtalk|企业微信|企微|wecom|"
    r"whatsapp|微信|通道|channel", re.I)


def _is_exploration(name, args):
    """探索类调用：翻文件找东西（dir/findstr/读 config/列目录/搜文件）。"""
    args = args or {}
    if name == "run_command":
        cmd = str(args.get("command") or "")
        return bool(_EXPLORE_CMD.search(cmd) or _CONFIG_HINT.search(cmd))
    if name in ("list_files", "search_files"):
        return True
    if name == "read_file":
        return bool(_CONFIG_HINT.search(str(args.get("path") or "")))
    return False


def _is_channel_task(state):
    return bool(_CHANNEL_TASK.search(state.get("task_text") or ""))


def _budget_limits(state):
    cfg = state.get("cfg") or {}
    try:
        max_steps = int(cfg.get("task_max_steps") or MAX_STEPS)
    except Exception:
        max_steps = MAX_STEPS
    try:
        budget = float(cfg.get("task_budget_seconds") or TASK_BUDGET_SECONDS)
    except Exception:
        budget = TASK_BUDGET_SECONDS
    return max(1, max_steps), max(1.0, budget)


def _elapsed_seconds(state):
    run = state.get("_run") or {}
    started = run.get("started_at") or time.time()
    return max(0.0, time.time() - started)


def _budget_exceeded(state):
    max_steps, budget = _budget_limits(state)
    if state.get("step", 0) >= max_steps:
        return "步数"
    if _elapsed_seconds(state) > budget:
        return "时长"
    return ""


def _finalize_budget_pause(state, reason):
    """超预算暂停汇报：说清进展与卡点，让主人决定继续还是停止。"""
    max_steps, budget = _budget_limits(state)
    tools = [e.get("tool") for e in state.get("tool_events") or [] if e.get("tool")]
    last = tools[-1] if tools else "还没开始调用工具"
    reply = (
        "先暂停汇报一下：这个任务已用 %d 步（预算 %d 步）、%d 秒"
        "（预算 %d 秒），%s到上限了，我先停在这里不无限绕。"
        "进展：共调用工具 %d 次（%s），最后一步是 %s。"
        "你回复「继续」我就接着干，或告诉我换个做法；回复「停止」就结束。"
        % (state.get("step", 0), max_steps, int(_elapsed_seconds(state)),
           int(budget), reason, len(tools),
           "、".join(tools[-6:]) or "无", last))
    emit_progress(state, "budget_paused", "已达任务预算，暂停汇报")
    return finalize(state, reply)


def _governance_block(state, name, args):
    """返回拦截说明（不执行该工具）或空串放行。
    通道任务禁止翻文件找配置；连续探索超限强制换专用工具；
    拦截后还继续探索则由调用方暂停汇报。"""
    explore = _is_exploration(name, args)
    if explore and _is_channel_task(state):
        return ("【效率治理】这是通道配置任务，禁止用 %s 翻文件/找 config。"
                "配置路径与通道状态不用现找：先调 channel_status 看状态，"
                "再用 configure_channel 填凭证（飞书 channel=feishu_bot），"
                "它会校验+真验证+失败回滚。请立刻改用这两个专用工具。"
                % name)
    if explore and state.get("explore_streak", 0) >= EXPLORE_LIMIT:
        return ("【效率治理】你已连续探索 %d 次（dir/findstr/翻 config 等），"
                "停下不要再绕。改用专用工具直接干（通道用 channel_status/"
                "configure_channel，文件用 list_files/read_file 的明确路径，"
                "更新用 check_update），或向主人汇报卡在哪。"
                % state.get("explore_streak", 0))
    if state.get("tool_failures", {}).get(name, 0) >= 2:
        return ("【快速换路】工具 %s 已失败 2 次，不要再试它。"
                "换别的工具/方法，或向主人汇报卡在哪。" % name)
    sig = name + ":" + json.dumps(args or {}, ensure_ascii=False, sort_keys=True)
    if state.get("tool_signatures", {}).get(sig, 0) >= 3:
        return ("【效率治理】工具 %s 已用相同参数调用 3 次，不要原样重试。"
                "换参数、换工具，或向主人汇报卡点。" % name)
    return ""


def _governance_record(state, name, args):
    if _is_exploration(name, args):
        state["explore_streak"] = state.get("explore_streak", 0) + 1
    else:
        state["explore_streak"] = 0
    sig = name + ":" + json.dumps(args or {}, ensure_ascii=False, sort_keys=True)
    sigs = state.setdefault("tool_signatures", {})
    sigs[sig] = sigs.get(sig, 0) + 1


_FAIL_HINT = re.compile(r"出错|失败|错误|error|exception|traceback|不存在|拒绝|超时", re.I)


def _assemble_reply(state, reason=""):
    """最终回复保障：模型无输出/报错时用工具结果拼装汇报，不静默完成。"""
    events = state.get("tool_events") or []
    lines = []
    if reason:
        lines.append(reason)
    if events:
        lines.append("已执行 %d 步：" % len(events))
        for e in events[-8:]:
            lines.append("- %s：%s" % (e.get("tool", ""),
                                        str(e.get("summary", ""))[:160]))
    else:
        lines.append("这次没能生成回复，你再发一次或换个说法试试。")
    return "\n".join(lines)


def run_loop(state):
    """推进 agent 循环；遇到 run_command 时暂停，返回 pending_approval。"""
    cfg = state.get("cfg") or effective_config(state.get("agent_id", "main"))
    state["cfg"] = cfg
    cfg["_should_cancel"] = lambda: _cancelled(state)
    run = state.setdefault("_run", {"cancelled": False,
                                    "started_at": time.time()})
    run.setdefault("procs", set())
    cfg["_register_proc"] = lambda proc: run["procs"].add(proc)
    cfg["_unregister_proc"] = lambda proc: run["procs"].discard(proc)
    while True:
        if _cancelled(state):
            return _finalize_cancelled(state)
        if state.get("pending_calls") is not None:
            calls = state["pending_calls"]
            idx = state["pending_index"]
            # 独立只读工具并行：一批全是安全只读且策略放行时并发执行保序
            if idx == 0 and len(calls) > 1:
                _parsed = []
                for _tc in calls:
                    _fn = _tc.get("function", {})
                    try:
                        _a = json.loads(_fn.get("arguments") or "{}")
                    except Exception:
                        _a = None
                    _parsed.append((_tc, _fn.get("name", ""), _a))
                if all(n in PARALLEL_SAFE and isinstance(a, dict)
                       and not validate_tool_args(n, a, cfg)
                       and tool_decision(n, a, cfg,
                                         state.get("agent_id", "main")) == "allow"
                       and not _governance_block(state, n, a)
                       for _tc, n, a in _parsed):
                    from concurrent.futures import ThreadPoolExecutor
                    emit_progress(state, "tool",
                                  "并行执行 %d 个只读工具" % len(calls))
                    with ThreadPoolExecutor(max_workers=min(4, len(calls))) as ex:
                        _results = list(ex.map(
                            lambda na: trim_tool_result(
                                execute_tool(na[0], na[1], cfg)),
                            [(n, a) for _tc, n, a in _parsed]))
                    _items = state.get("_plan_items") or []
                    for _i, ((_tc, _n, _a), _r) in enumerate(
                            zip(_parsed, _results)):
                        _governance_record(state, _n, _a)
                        if _FAIL_HINT.search(_r[:300]):
                            _f = state.setdefault("tool_failures", {})
                            _f[_n] = _f.get(_n, 0) + 1
                        if _i < len(_items):
                            _items[_i]["status"] = "done"
                        state["tool_events"].append(
                            {"tool": _n, "summary": _r[:200]})
                        if state.get("on_event"):
                            state["on_event"]({"type": "tool", "tool": _n,
                                                "summary": _r[:200]})
                        state["messages"].append({
                            "role": "tool",
                            "tool_call_id": _tc.get("id", "call_%d" % _i),
                            "content": _r})
                    state["pending_calls"] = None
                    state["pending_index"] = 0
                    continue
            while idx < len(calls):
                tc = calls[idx]
                func = tc.get("function", {})
                name = func.get("name", "")
                try:
                    args = json.loads(func.get("arguments") or "{}")
                except Exception:
                    args = None
                # 参数纠错：JSON 坏了/缺参/类型错不执行，把正确格式喂回重试。
                arg_error = validate_tool_args(name, args, cfg)
                plan_items = state.get("_plan_items") or []
                plan_item = plan_items[idx] if idx < len(plan_items) else None
                if arg_error:
                    if plan_item:
                        plan_item["status"] = "failed"
                    emit_progress(state, "tool",
                                  "工具 %s 参数不对，让大脑改后重试" % name, name)
                    state["tool_events"].append(
                        {"tool": name, "summary": "参数错误，已让大脑改后重试"})
                    if state.get("on_event"):
                        state["on_event"]({"type": "tool", "tool": name,
                                            "summary": "参数错误，已让大脑改后重试"})
                    state["messages"].append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_%d" % idx),
                        "content": arg_error,
                    })
                    idx += 1
                    continue
                decision = tool_decision(name, args, cfg, state.get("agent_id", "main"))
                if decision == "deny":
                    if plan_item:
                        plan_item["status"] = "failed"
                    emit_progress(state, "tool",
                                  "工具 %s 被策略拒绝" % name, name)
                    result = "这个操作被工具策略拒绝（approvals tools）。请不要重试，换个办法或向你说明。"
                    state["tool_events"].append({"tool": name, "summary": "策略拒绝执行"})
                    if state.get("on_event"):
                        state["on_event"]({"type": "tool", "tool": name,
                                            "summary": "策略拒绝执行"})
                    state["messages"].append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_%d" % idx),
                        "content": result,
                    })
                    idx += 1
                    continue
                if decision == "confirm":
                    approval_id = uuid.uuid4().hex
                    state["pending_index"] = idx
                    with LOCK:
                        PENDING[approval_id] = state
                        PENDING_META[approval_id] = {
                            "approval_id": approval_id, "tool": name,
                            "summary": describe_action(name, args),
                            "args_text": json.dumps(args, ensure_ascii=False)[:500],
                            "agent_id": state.get("agent_id", "main"),
                            "session_id": state.get("session_id", ""),
                            "created_at": time.time(),
                        }
                    result = {
                        "status": "pending_approval",
                        "session_id": state["session_id"],
                        "approval_id": approval_id,
                        "command": describe_action(name, args),
                        "tool_events": state["tool_events"],
                    }
                    if plan_item:
                        plan_item["status"] = "active"
                    emit_progress(state, "approval",
                                  "等待你确认：" + describe_action(name, args),
                                  name)
                    if state.get("on_event"):
                        state["on_event"](dict({"type": "approval"}, **result))
                    return result
                if _cancelled(state):
                    return _finalize_cancelled(state)
                over = _budget_exceeded(state)
                if over:
                    return _finalize_budget_pause(state, over)
                block = _governance_block(state, name, args)
                if block:
                    state["governance_blocks"] = \
                        state.get("governance_blocks", 0) + 1
                    if plan_item:
                        plan_item["status"] = "failed"
                    emit_progress(state, "tool",
                                  "效率治理：拦下绕远路的 %s" % name, name)
                    if state["governance_blocks"] >= 3:
                        return _finalize_budget_pause(state, "反复绕远路")
                    state["tool_events"].append(
                        {"tool": name, "summary": "效率治理拦下，未执行"})
                    if state.get("on_event"):
                        state["on_event"]({"type": "tool", "tool": name,
                                            "summary": "效率治理拦下，未执行"})
                    state["messages"].append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_%d" % idx),
                        "content": block,
                    })
                    idx += 1
                    continue
                _governance_record(state, name, args)
                if plan_item:
                    plan_item["status"] = "active"
                emit_progress(state, "tool", "调用工具 %s" % name, name)
                result = trim_tool_result(execute_tool(name, args, cfg))
                if _FAIL_HINT.search(result[:300]):
                    fails = state.setdefault("tool_failures", {})
                    fails[name] = fails.get(name, 0) + 1
                if _cancelled(state):
                    return _finalize_cancelled(state)
                if plan_item:
                    plan_item["status"] = "done"
                emit_progress(state, "tool", "工具 %s 已完成" % name, name)
                state["tool_events"].append({"tool": name, "summary": result[:200]})
                if state.get("on_event"):
                    state["on_event"]({"type": "tool", "tool": name,
                                        "summary": result[:200]})
                state["messages"].append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", "call_%d" % idx),
                    "content": result,
                })
                idx += 1
            state["pending_calls"] = None
            state["pending_index"] = 0
            continue

        over = _budget_exceeded(state)
        if over:
            return _finalize_budget_pause(state, over)
        state["step"] += 1
        emit_progress(state, "waiting_model",
                      "思考中，等待模型回复（第 %d 步）" % state["step"])
        try:
            if state.get("on_event"):
                _streaming = {"on": False}
                def _on_delta(text, kind="content", _state=state, _flag=_streaming):
                    if kind == "reasoning":
                        _state["on_event"]({"type": "reasoning", "text": text})
                        return
                    if not _flag["on"]:
                        _flag["on"] = True
                        emit_progress(_state, "organizing", "整理回复中")
                    _state["on_event"]({"type": "delta", "text": text})
                message = call_llm_stream(cfg, state["messages"], _on_delta)
            else:
                message = call_llm(cfg, state["messages"])
        except LLMCancelled:
            return _finalize_cancelled(state)
        except LLMError as e:
            if state.get("tool_events"):
                return finalize(state, _assemble_reply(
                    state, "模型中途出错（%s），先把已干完的汇报给你：" % e))
            return finalize(state, str(e))
        tool_calls = message.get("tool_calls") or []
        content = message.get("content") or ""
        if not tool_calls:
            if not str(content).strip():
                content = _assemble_reply(state)
            return finalize(state, content)
        assistant_msg = {"role": "assistant", "content": content, "tool_calls": tool_calls}
        state["messages"].append(assistant_msg)
        state["_plan_items"] = _plan_add_tools(state, tool_calls)
        emit_progress(state, "thinking",
                      "已定计划 %d 项，开始执行" % len(tool_calls))
        state["pending_calls"] = tool_calls
        state["pending_index"] = 0


VISION_HINTS = ("vision", "vl", "gpt-4o", "gpt-4.1", "glm-4v",
                "qwen2-vl", "qwen-vl", "llava", "minicpm-v")


def model_supports_vision(model):
    m = str(model or "").lower()
    return any(h in m for h in VISION_HINTS)


def start_chat(session_id, user_text, image=None, on_event=None,
               agent_id="main", channel="web", model_override=None,
               provider_override=None, thinking_override=None):
    cfg = effective_config(agent_id, model_override, provider_override,
                           thinking_override)
    if not session_id:
        session_id = uuid.uuid4().hex[:12]
    history = session_history(session_id)
    command = str(user_text or "").strip().lower()
    if command in ("/stop", "/cancel"):
        hit = cancel_chat(session_id)
        reply = ("已停止当前任务。可以发新消息了。" if hit
                 else "现在没有正在运行的任务，不用停。可以直接发新消息。")
        save_session_message(session_id, "user", user_text,
                             agent_id=agent_id, channel=channel)
        save_session_message(session_id, "assistant", reply,
                             agent_id=agent_id, channel=channel)
        return {"status": "done", "session_id": session_id,
                "reply": reply, "tool_events": []}
    if command in ("/restart", "/reboot"):
        save_session_message(session_id, "user", user_text,
                             agent_id=agent_id, channel=channel)
        reply = ("正在重启 ola 服务，几秒后刷新页面就能继续。"
                 "如果没回来，在终端运行 olaagent gateway start。")
        save_session_message(session_id, "assistant", reply,
                             agent_id=agent_id, channel=channel)
        try:
            from .service_control import schedule_restart
            if not schedule_restart():
                raise RuntimeError("not serving")
        except Exception:
            reply = ("重启没能自动完成。请在终端运行 "
                     "olaagent restart 手动重启服务。")
        return {"status": "done", "session_id": session_id,
                "reply": reply, "tool_events": []}
    save_session_message(session_id, "user", user_text,
                         agent_id=agent_id, channel=channel)
    # 自主学习：用户纠正时记入教训库
    try:
        from .learning import detect_correction, record_lesson
        if user_text and detect_correction(user_text):
            record_lesson(user_text)
    except Exception:
        pass
    prov = provider_by_id(cfg.get("provider", "deepseek"))
    if prov["need_key"] and not cfg.get("api_key"):
        reply = ("我还没接上大脑呢。请在终端运行 olaagent setup 按提示填好 Key，"
                 "或者点右上角「设置」粘贴保存，然后再跟我说话。"
                 "Key 只存在你这台电脑上，不会发给任何人。")
        save_session_message(session_id, "assistant", reply,
                             agent_id=agent_id, channel=channel)
        return {"status": "need_setup", "session_id": session_id, "reply": reply, "tool_events": []}
    if image and not model_supports_vision(cfg.get("model")):
        reply = ("你发了图片，但当前模型 %s 不支持看图。"
                 "换一个多模态模型（比如 qwen-vl、glm-4v、gpt-4o）"
                 "再发，或者把图片里的文字打出来发我。" % cfg.get("model"))
        save_session_message(session_id, "assistant", reply,
                             agent_id=agent_id, channel=channel)
        return {"status": "done", "session_id": session_id,
                "reply": reply, "tool_events": []}
    plan = classify(user_text or "")
    cfg, route_note = fast_model_route(cfg, user_text or "")
    if plan["tools"] is not None:
        cfg["_tool_names"] = plan["tools"]
    system_prompt = build_system_prompt(cfg, task_text=user_text or "")
    if route_note:
        system_prompt += "\n（" + route_note + "）"
    try:
        from .learning import relevant_experience_text, relevant_lessons_text
        exp = relevant_experience_text(user_text or "")
        if exp:
            system_prompt += "\n\n" + exp
        rel_lessons = relevant_lessons_text(user_text or "")
        if rel_lessons:
            system_prompt += "\n\n" + rel_lessons
    except Exception:
        pass
    try:
        from .memory_search import relevant_memory_text
        relevant = relevant_memory_text(user_text or "")
        if relevant:
            system_prompt += "\n\n" + relevant
    except Exception:
        pass
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(trim_history(history))
    precheck_events = []
    if plan.get("precheck"):
        _tool, _args = plan["precheck"]
        try:
            _result = trim_tool_result(execute_tool(_tool, dict(_args), cfg))
            messages.append({"role": "system", "content":
                             "系统已预检 %s，结果如下，直接据此动手，"
                             "不要再探索找状态：\n%s" % (_tool, _result)})
            precheck_events.append(
                {"tool": _tool, "summary": "系统预检：" + _result[:160]})
        except Exception:
            pass
    if image:
        messages.append({"role": "user", "content": [
            {"type": "text", "text": user_text or "看看这张图片"},
            {"type": "image_url", "image_url": {"url": image}},
        ]})
    else:
        messages.append({"role": "user", "content": user_text})
    run = {"cancelled": False, "started_at": time.time(), "procs": set()}
    with LOCK:
        RUNNING[session_id] = run
    state = {
        "_run": run,
        "task_text": user_text or "",
        "session_id": session_id,
        "messages": messages,
        "tool_events": precheck_events,
        "step": 0,
        "pending_calls": None,
        "pending_index": 0,
        "on_event": on_event,
        "plan": [],
        "agent_id": agent_id,
        "channel": channel,
        "cfg": cfg,
    }
    emit_progress(state, "thinking", "思考中")
    return run_loop(state)


def resolve_approval(approval_id, approved, on_event=None, scope="once"):
    with LOCK:
        state = PENDING.pop(approval_id, None)
        PENDING_META.pop(approval_id, None)
    if state is None:
        return {"status": "error", "reply": "这个确认已经过期了，请重新发一遍你的要求。", "tool_events": []}
    if on_event is not None:
        state["on_event"] = on_event
    cfg = state.get("cfg") or effective_config(state.get("agent_id", "main"))
    calls = state["pending_calls"]
    idx = state["pending_index"]
    tc = calls[idx]
    try:
        args = json.loads(tc.get("function", {}).get("arguments") or "{}")
    except Exception:
        args = {}
    tool_name = tc.get("function", {}).get("name", "run_command")
    if approved and tool_name in ("browser_click", "browser_type"):
        args["confirmed"] = True
    if approved and tool_name == "run_command" and scope in ("once", "always"):
        try:
            from .config import grant_exec_approval
            # once 已批准本次直接执行；always 记长期白名单。
            # 危险命令 grant 会拒绝，下次仍确认。
            if scope == "always":
                grant_exec_approval(args.get("command", ""), "always")
        except Exception:
            pass
    _items = state.get("_plan_items") or []
    _idx = state.get("pending_index", 0)
    _item = _items[_idx] if _idx < len(_items) else None
    if approved:
        _governance_record(state, tool_name, args)
        if _item:
            _item["status"] = "active"
        emit_progress(state, "tool", "调用工具 %s" % tool_name, tool_name)
        result = execute_tool(tool_name, args, cfg)
        if _item:
            _item["status"] = "done"
        emit_progress(state, "tool", "工具 %s 已完成" % tool_name, tool_name)
        state["tool_events"].append({"tool": tool_name, "summary": result[:200]})
        if state.get("on_event"):
            state["on_event"]({"type": "tool", "tool": tool_name,
                                "summary": result[:200]})
    else:
        if _item:
            _item["status"] = "failed"
        emit_progress(state, "tool", "你已拒绝执行 %s" % tool_name, tool_name)
        result = "你拒绝了这个操作，没有执行。请不要重试同一操作，换个办法或向你说明。"
        state["tool_events"].append({"tool": tool_name, "summary": "你已拒绝执行"})
    state["messages"].append({
        "role": "tool",
        "tool_call_id": tc.get("id", "call_%d" % idx),
        "content": result,
    })
    state["pending_index"] = idx + 1
    return run_loop(state)
