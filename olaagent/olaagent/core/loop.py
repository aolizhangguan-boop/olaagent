# -*- coding: utf-8 -*-
"""智能体循环：大脑思考 → 调用工具 → 结果回喂 → 再思考，直到完成。
运行电脑命令前在这里暂停，等你在窗口弹窗或终端 y/n 确认。
"""
import json
import uuid

from ..memory.store import build_system_prompt
from ..tools.registry import execute_tool
from .brain import LLMError, call_llm
from .config import LOCK, MAX_STEPS, command_decision, load_config, provider_by_id
from .sessions import save_session_message, session_history

PENDING = {}  # approval_id -> 正在等命令确认的循环状态


def finalize(state, reply):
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
    return {
        "status": "done",
        "session_id": state["session_id"],
        "reply": reply,
        "tool_events": state["tool_events"],
    }


def run_loop(state):
    """推进 agent 循环；遇到 run_command 时暂停，返回 pending_approval。"""
    cfg = load_config()
    while True:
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
                    args = {}
                if name == "run_command" and command_decision(args.get("command", "")) == "deny":
                    result = "命令被执行策略拒绝（exec-policy）。请不要重试，换个办法或向你说明。"
                    state["tool_events"].append({"tool": name, "summary": "策略拒绝执行"})
                    state["messages"].append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_%d" % idx),
                        "content": result,
                    })
                    idx += 1
                    continue
                if name in ("browser_click", "browser_fill") and \
                        command_decision(name) == "confirm":
                    approval_id = uuid.uuid4().hex
                    state["pending_index"] = idx
                    with LOCK:
                        PENDING[approval_id] = state
                    return {
                        "status": "pending_approval",
                        "session_id": state["session_id"],
                        "approval_id": approval_id,
                        "command": "浏览器操作 %s %s" % (
                            name, args.get("selector", "")),
                        "tool_events": state["tool_events"],
                    }
                if name == "run_command" and command_decision(args.get("command", "")) == "confirm":
                    approval_id = uuid.uuid4().hex
                    state["pending_index"] = idx
                    with LOCK:
                        PENDING[approval_id] = state
                    return {
                        "status": "pending_approval",
                        "session_id": state["session_id"],
                        "approval_id": approval_id,
                        "command": str(args.get("command", "")),
                        "tool_events": state["tool_events"],
                    }
                result = execute_tool(name, args, cfg)
                state["tool_events"].append({"tool": name, "summary": result[:200]})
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
        try:
            message = call_llm(cfg, state["messages"])
        except LLMError as e:
            return finalize(state, str(e))
        tool_calls = message.get("tool_calls") or []
        content = message.get("content") or ""
        if not tool_calls:
            return finalize(state, content or "（大脑没有返回内容，再试一次吧）")
        assistant_msg = {"role": "assistant", "content": content, "tool_calls": tool_calls}
        state["messages"].append(assistant_msg)
        state["pending_calls"] = tool_calls
        state["pending_index"] = 0


VISION_HINTS = ("vision", "vl", "gpt-4o", "gpt-4.1", "glm-4v",
                "qwen2-vl", "qwen-vl", "llava", "minicpm-v")


def model_supports_vision(model):
    m = str(model or "").lower()
    return any(h in m for h in VISION_HINTS)


def start_chat(session_id, user_text, image=None):
    cfg = load_config()
    if not session_id:
        session_id = uuid.uuid4().hex[:12]
    history = session_history(session_id)
    save_session_message(session_id, "user", user_text)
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
        save_session_message(session_id, "assistant", reply)
        return {"status": "need_setup", "session_id": session_id, "reply": reply, "tool_events": []}
    if image and not model_supports_vision(cfg.get("model")):
        reply = ("你发了图片，但当前模型 %s 不支持看图。"
                 "换一个多模态模型（比如 qwen-vl、glm-4v、gpt-4o）"
                 "再发，或者把图片里的文字打出来发我。" % cfg.get("model"))
        save_session_message(session_id, "assistant", reply)
        return {"status": "done", "session_id": session_id,
                "reply": reply, "tool_events": []}
    system_prompt = build_system_prompt(cfg)
    try:
        from .learning import relevant_experience_text
        exp = relevant_experience_text(user_text or "")
        if exp:
            system_prompt += "\n\n" + exp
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
    state = {
        "task_text": user_text or "",
        "session_id": session_id,
        "messages": messages,
        "tool_events": [],
        "step": 0,
        "pending_calls": None,
        "pending_index": 0,
    }
    return run_loop(state)


def resolve_approval(approval_id, approved):
    with LOCK:
        state = PENDING.pop(approval_id, None)
    if state is None:
        return {"status": "error", "reply": "这个确认已经过期了，请重新发一遍你的要求。", "tool_events": []}
    cfg = load_config()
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
    if approved:
        result = execute_tool(tool_name, args, cfg)
        state["tool_events"].append({"tool": tool_name, "summary": result[:200]})
    else:
        result = "你拒绝了这个操作，没有执行。请不要重试同一操作，换个办法或向你说明。"
        state["tool_events"].append({"tool": tool_name, "summary": "你已拒绝执行"})
    state["messages"].append({
        "role": "tool",
        "tool_call_id": tc.get("id", "call_%d" % idx),
        "content": result,
    })
    state["pending_index"] = idx + 1
    return run_loop(state)
