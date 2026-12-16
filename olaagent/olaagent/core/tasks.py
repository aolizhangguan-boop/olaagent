# -*- coding: utf-8 -*-
"""多会话之上的任务层：子代理并行、目标跟踪、多智能体路由。

子代理是真后台线程：各自独立 session，进度/工具事件实时写回
data/subagents.json，仪表盘和 CLI 都能看；可取消（流式事件点检查）。
目标存 data/goals.json。路由按 agents.json 的 bindings：
绑定可写通道名（feishu_bot）或通道+会话（telegram:12345），
消息以 @智能体名 开头也可临时路由。
"""
import threading
import time
import uuid

from .config import DATA_DIR, LOCK, load_json, save_json

SUBAGENTS_FILE = DATA_DIR / "subagents.json"
GOALS_FILE = DATA_DIR / "goals.json"
AGENTS_FILE = DATA_DIR / "agents.json"
_MAX_PARALLEL = 3
_SEMAPHORE = threading.BoundedSemaphore(_MAX_PARALLEL)
_THREADS = {}


class SubagentCancelled(Exception):
    pass


def _load_tasks():
    data = load_json(SUBAGENTS_FILE, {"tasks": []})
    return data if isinstance(data, dict) else {"tasks": []}


def _save_tasks(data):
    data["tasks"] = (data.get("tasks") or [])[-200:]
    save_json(SUBAGENTS_FILE, data)


def _update_task(task_id, **patch):
    with LOCK:
        data = _load_tasks()
        for task in data.get("tasks", []):
            if task.get("id") == task_id:
                task.update(patch)
                task["updated_at"] = time.time()
                _save_tasks(data)
                return dict(task)
    return None


def list_subagents(limit=50, visibility=None, status=None):
    tasks = _load_tasks().get("tasks") or []
    if visibility:
        tasks = [t for t in tasks
                 if t.get("visibility", "visible") == visibility]
    if status:
        tasks = [t for t in tasks if t.get("status") == status]
    return list(reversed(tasks[-int(limit or 50):]))


def collect_subagents(task_ids=None, wait=False, timeout=60):
    """汇总子代理结果：给 ids 只汇总这些，不给汇总最近任务。"""
    if task_ids:
        tasks = [get_subagent(str(i)) for i in task_ids]
        tasks = [t for t in tasks if t]
    else:
        tasks = list_subagents(50)
    if wait:
        deadline = time.time() + max(0, float(timeout or 0))
        while time.time() < deadline and any(
                t.get("status") in ("queued", "running", "cancelling")
                for t in tasks):
            time.sleep(0.1)
            tasks = [get_subagent(t["id"]) or t for t in tasks]
    done = [t for t in tasks if t.get("status") == "done"]
    failed = [t for t in tasks if t.get("status") in ("failed", "cancelled")]
    running = [t for t in tasks
               if t.get("status") in ("queued", "running", "cancelling")]
    lines = []
    for t in done:
        lines.append("✓ %s：%s" % (t.get("title"),
                                   str(t.get("result") or "")[:500]))
    for t in failed:
        lines.append("✗ %s：%s" % (t.get("title"),
                                   t.get("error") or t.get("status")))
    for t in running:
        lines.append("… %s：%s %s%%" % (t.get("title"), t.get("status"),
                                        t.get("progress", 0)))
    return {"total": len(tasks), "done": len(done), "failed": len(failed),
            "running": len(running), "tasks": tasks,
            "summary": "\n".join(lines) or "没有子代理任务。"}


def board_summary():
    board = {"queued": [], "running": [], "done": [], "failed": [],
             "cancelled": []}
    for task in list_subagents(100):
        status = task.get("status", "queued")
        key = "running" if status == "cancelling" else status
        if key in board:
            board[key].append(task)
    return board


def get_subagent(task_id):
    for task in _load_tasks().get("tasks") or []:
        if task.get("id") == task_id:
            return dict(task)
    return None


def spawn_subagent(task, title="", agent_id="main", parent_session="",
                   goal_id="", runner=None, visibility="visible",
                   model="", provider="", thinking=""):
    task = str(task or "").strip()
    if not task:
        raise ValueError("子代理任务不能为空")
    task_id = uuid.uuid4().hex[:10]
    now = time.time()
    record = {
        "id": task_id,
        "title": str(title or task[:40]),
        "task": task,
        "status": "queued",
        "progress": 0,
        "result": "",
        "error": "",
        "agent_id": str(agent_id or "main"),
        "parent_session": str(parent_session or ""),
        "session_id": "subagent-" + task_id,
        "goal_id": str(goal_id or ""),
        "tool_events": [],
        "created_at": now,
        "updated_at": now,
        "cancel_requested": False,
        "visibility": visibility if visibility in ("visible", "hidden")
        else "visible",
        "model": str(model or ""),
        "provider": str(provider or ""),
        "thinking": str(thinking or ""),
    }
    with LOCK:
        data = _load_tasks()
        data.setdefault("tasks", []).append(record)
        _save_tasks(data)

    def _run():
        acquired = False
        try:
            _SEMAPHORE.acquire()
            acquired = True
            current = get_subagent(task_id) or {}
            if current.get("cancel_requested"):
                _update_task(task_id, status="cancelled", progress=100)
                return
            _update_task(task_id, status="running", progress=5,
                         started_at=time.time())
            tool_events = []
            streamed = []

            def on_event(event):
                current = get_subagent(task_id) or {}
                if current.get("cancel_requested"):
                    raise SubagentCancelled()
                if event.get("type") == "delta":
                    streamed.append(event.get("text") or "")
                    _update_task(
                        task_id, progress=min(90, 10 + len(streamed)),
                        result="".join(streamed)[-2000:])
                elif event.get("type") == "tool":
                    tool_events.append({
                        "tool": event.get("tool", ""),
                        "summary": event.get("summary", "")[:200],
                    })
                    _update_task(
                        task_id,
                        progress=min(90, 20 + len(tool_events) * 10),
                        tool_events=tool_events[-30:])

            if runner is not None:
                result = runner(task, on_event)
            else:
                from .loop import resolve_approval, start_chat
                result = start_chat(record["session_id"], task,
                                    on_event=on_event,
                                    agent_id=record["agent_id"],
                                    channel="subagent",
                                    model_override=record.get("model") or None,
                                    provider_override=record.get("provider") or None,
                                    thinking_override=record.get("thinking") or None)
                while result.get("status") == "pending_approval":
                    # 后台子代理不能弹窗：需确认的动作拒绝后让它换办法。
                    result = resolve_approval(result["approval_id"], False,
                                              on_event=on_event)
            current = get_subagent(task_id) or {}
            if current.get("cancel_requested"):
                _update_task(task_id, status="cancelled", progress=100)
                return
            reply = ""
            if isinstance(result, dict):
                reply = str(result.get("reply") or "")
                events = result.get("tool_events") or tool_events
            else:
                reply = str(result or "")
                events = tool_events
            _update_task(task_id, status="done", progress=100,
                         result=reply, tool_events=events[-30:],
                         finished_at=time.time())
            if goal_id:
                update_goal(goal_id, progress=100, status="done",
                            notes=reply[:500])
        except SubagentCancelled:
            _update_task(task_id, status="cancelled", progress=100,
                         finished_at=time.time())
        except Exception as e:
            _update_task(task_id, status="failed", progress=100,
                         error=str(e), finished_at=time.time())
            try:
                from .automation import alert_failure
                alert_failure("子代理失败：%s" % record["title"], str(e))
            except Exception:
                pass
        finally:
            if acquired:
                _SEMAPHORE.release()
            _THREADS.pop(task_id, None)

    thread = threading.Thread(target=_run, daemon=True,
                              name="ola-subagent-" + task_id)
    _THREADS[task_id] = thread
    thread.start()
    return dict(record)


def cancel_subagent(task_id):
    task = get_subagent(task_id)
    if not task:
        return None
    if task.get("status") in ("done", "failed", "cancelled"):
        return task
    try:
        from .loop import cancel_chat
        cancel_chat(task.get("session_id") or ("subagent-" + str(task_id)))
    except Exception:
        pass
    return _update_task(task_id, cancel_requested=True,
                        status="cancelling")


def wait_subagent(task_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        task = get_subagent(task_id)
        if not task or task.get("status") in ("done", "failed", "cancelled"):
            return task
        time.sleep(0.05)
    return get_subagent(task_id)


# ---------- 目标 goal ----------
def _load_goals():
    data = load_json(GOALS_FILE, {"goals": []})
    return data if isinstance(data, dict) else {"goals": []}


def list_goals():
    return list(reversed(_load_goals().get("goals") or []))


def create_goal(title, notes="", due_at=None):
    title = str(title or "").strip()
    if not title:
        raise ValueError("目标标题不能为空")
    now = time.time()
    goal = {"id": uuid.uuid4().hex[:10], "title": title,
            "status": "active", "progress": 0,
            "notes": str(notes or ""), "due_at": due_at,
            "created_at": now, "updated_at": now}
    with LOCK:
        data = _load_goals()
        data.setdefault("goals", []).append(goal)
        save_json(GOALS_FILE, data)
    return dict(goal)


def update_goal(goal_id, status=None, progress=None, notes=None,
                title=None):
    with LOCK:
        data = _load_goals()
        for goal in data.get("goals", []):
            if goal.get("id") != goal_id:
                continue
            if status in ("active", "paused", "done", "cancelled"):
                goal["status"] = status
            if progress is not None:
                goal["progress"] = max(0, min(100, int(progress)))
                if goal["progress"] >= 100 and goal.get("status") == "active":
                    goal["status"] = "done"
            if notes is not None:
                goal["notes"] = str(notes)
            if title:
                goal["title"] = str(title)[:120]
            goal["updated_at"] = time.time()
            save_json(GOALS_FILE, data)
            return dict(goal)
    return None


def delete_goal(goal_id):
    with LOCK:
        data = _load_goals()
        before = len(data.get("goals") or [])
        data["goals"] = [g for g in data.get("goals", [])
                         if g.get("id") != goal_id]
        save_json(GOALS_FILE, data)
        return len(data["goals"]) != before


# ---------- 多智能体路由 ----------
def list_agents():
    data = load_json(AGENTS_FILE, {"agents": []})
    agents = data.get("agents") if isinstance(data, dict) else []
    if not agents:
        from .config import load_config
        agents = [{"id": "main", "name": load_config().get("name", "ola"),
                   "identity": "identity.md", "bindings": []}]
    return agents


def agent_config(agent_id):
    for agent in list_agents():
        if agent.get("id") == agent_id:
            return dict(agent)
    return {"id": str(agent_id or "main")}


def save_agent_config(agent_id, **patch):
    with LOCK:
        data = load_json(AGENTS_FILE, {"agents": []})
        if not isinstance(data, dict):
            data = {"agents": []}
        agents = data.get("agents") or []
        target = next((a for a in agents if a.get("id") == agent_id), None)
        if target is None:
            target = {"id": str(agent_id), "name": str(agent_id),
                      "bindings": []}
            agents.append(target)
        for key in ("name", "provider", "model", "thinking", "bindings",
                    "identity"):
            if patch.get(key) is not None:
                target[key] = patch[key]
        data["agents"] = agents
        save_json(AGENTS_FILE, data)
        return dict(target)


def route_agent(channel="", external_id="", text=""):
    """返回 (agent_id, 去掉 @路由前缀后的文本)。"""
    text = str(text or "")
    agents = list_agents()
    stripped = text.lstrip()
    if stripped.startswith("@"):
        head, _, rest = stripped[1:].partition(" ")
        for agent in agents:
            if head in (agent.get("id"), agent.get("name")):
                return agent.get("id", "main"), rest.strip() or text
    exact = "%s:%s" % (channel, external_id) if external_id else ""
    for agent in agents:
        bindings = [str(x) for x in agent.get("bindings") or []]
        if exact and exact in bindings:
            return agent.get("id", "main"), text
    for agent in agents:
        bindings = [str(x) for x in agent.get("bindings") or []]
        if channel and channel in bindings:
            return agent.get("id", "main"), text
    return "main", text


def tasks_summary():
    from .automation import automation_summary
    return {
        "ok": True,
        "subagents": list_subagents(50),
        "goals": list_goals(),
        "agents": list_agents(),
        "automations": automation_summary(),
        "board": board_summary(),
    }
