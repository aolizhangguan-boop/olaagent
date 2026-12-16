# -*- coding: utf-8 -*-
"""智能体循环：大脑思考 → 调用工具 → 结果回喂 → 再思考，直到完成。
运行电脑命令前在这里暂停，等你在窗口弹窗或终端 y/n 确认。
"""
import json
import time
import uuid

from ..memory.store import build_system_prompt
from ..tools.registry import execute_tool, validate_tool_args
from .brain import LLMCancelled, LLMError, call_llm, call_llm_stream
from .config import LOCK, MAX_STEPS, load_config, provider_by_id, tool_decision
from .sessions import save_session_message, session_history

PENDING = {}  # approval_id -> 正在等命令确认的循环状态
PENDING_META = {}  # approval_id -> 提问卡片信息
RUNNING = {}  # session_id -> {"cancelled": bool} 正在运行的对话（停止按钮）


def cancel_chat(session_id):
    """停止按钮后端：标记取消，模型流/工具循环在最近检查点立即停下。
    同时清掉该会话待批准的动作。返回是否真有运行中的对话被取消。"""
    session_id = str(session_id or "")
    hit = False
    with LOCK:
        run = RUNNING.get(session_id)
        if run is not None:
            run["cancelled"] = True
            hit = True
        for approval_id in [k for k, v in PENDING.items()
                            if v.get("session_id") == session_id]:
            PENDING.pop(approval_id, None)
            PENDING_META.pop(approval_id, None)
            hit = True
    return hit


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
        tools = [e.get("tool") for e in state.get("tool_events") or []
                 if e.get("tool")]
        if task and (tools or len(task) >= 8):
            record_experience(task, reply, tools,
                              success=not str(reply).startswith("我已经连续做了"))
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
        state["on_event"]({
            "type": "progress", "phase": phase, "label": label,
            "tool": tool or "", "step": state.get("step", 0),
            "max_steps": MAX_STEPS,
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


def run_loop(state):
    """推进 agent 循环；遇到 run_command 时暂停，返回 pending_approval。"""
    cfg = state.get("cfg") or effective_config(state.get("agent_id", "main"))
    state["cfg"] = cfg
    cfg["_should_cancel"] = lambda: _cancelled(state)
    while True:
        if _cancelled(state):
            return _finalize_cancelled(state)
        if state.get("pending_calls") is not None:
            calls = state["pending_calls"]
            idx = state["pending_index"]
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
                if plan_item:
                    plan_item["status"] = "active"
                emit_progress(state, "tool", "调用工具 %s" % name, name)
                result = execute_tool(name, args, cfg)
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

        if state["step"] >= MAX_STEPS:
            return finalize(state, "我已经连续做了 %d 步，先停在这里。你看看结果，需要我继续就再说一声。" % MAX_STEPS)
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
            return finalize(state, str(e))
        tool_calls = message.get("tool_calls") or []
        content = message.get("content") or ""
        if not tool_calls:
            return finalize(state, content or "（大脑没有返回内容，再试一次吧）")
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
    system_prompt = build_system_prompt(cfg)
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
    messages.extend(history)
    if image:
        messages.append({"role": "user", "content": [
            {"type": "text", "text": user_text or "看看这张图片"},
            {"type": "image_url", "image_url": {"url": image}},
        ]})
    else:
        messages.append({"role": "user", "content": user_text})
    run = {"cancelled": False, "started_at": time.time()}
    with LOCK:
        RUNNING[session_id] = run
    state = {
        "_run": run,
        "task_text": user_text or "",
        "session_id": session_id,
        "messages": messages,
        "tool_events": [],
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
