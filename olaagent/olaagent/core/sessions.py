# -*- coding: utf-8 -*-
"""会话记录：对话历史存 data/sessions.json，重启不丢。

支持多会话新建/搜索/重命名/删除，并记录来源通道与智能体，
供客户端左侧列表、通道路由和子代理进度汇报共用。
"""
import time
import uuid

from .config import LOCK, SESSIONS_FILE, load_json, save_json


def load_sessions():
    data = load_json(SESSIONS_FILE, {})
    return data if isinstance(data, dict) else {}


def _save_sessions(sessions):
    save_json(SESSIONS_FILE, sessions)


def create_session(title="新对话", session_id=None, agent_id="main",
                   channel="web", group=""):
    with LOCK:
        sessions = load_sessions()
        sid = str(session_id or uuid.uuid4().hex[:12])
        if sid not in sessions:
            now = time.time()
            sessions[sid] = {
                "id": sid,
                "title": str(title or "新对话")[:80],
                "created_at": now,
                "updated_at": now,
                "agent_id": str(agent_id or "main"),
                "channel": str(channel or "web"),
                "group": str(group or ""),
                "archived": False,
                "pinned": False,
                "messages": [],
            }
            _save_sessions(sessions)
        return sessions[sid]


def save_session_message(session_id, role, content, agent_id=None,
                         channel=None):
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(session_id)
        now = time.time()
        if sess is None:
            sess = {"id": session_id, "title": "新对话",
                    "created_at": now, "updated_at": now,
                    "agent_id": str(agent_id or "main"),
                    "channel": str(channel or "web"), "messages": []}
            sessions[session_id] = sess
        sess.setdefault("messages", []).append(
            {"role": role, "content": content, "ts": now})
        sess["updated_at"] = now
        if agent_id:
            sess["agent_id"] = str(agent_id)
        if channel:
            sess["channel"] = str(channel)
        if role == "user" and sess.get("title") in ("", "新对话") \
                and not sess.get("renamed"):
            sess["title"] = str(content or "新对话")[:24] or "新对话"
        _save_sessions(sessions)
        return sess


def session_history(session_id, limit=30):
    sess = load_sessions().get(session_id)
    if not sess:
        return []
    return [{"role": m["role"], "content": m["content"]}
            for m in sess.get("messages", [])[-limit:]]


def rename_session(session_id, title):
    title = str(title or "").strip()[:80]
    if not title:
        return None
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(str(session_id))
        if not sess:
            return None
        sess["title"] = title
        sess["renamed"] = True
        sess["updated_at"] = time.time()
        _save_sessions(sessions)
        return sess


def delete_session(session_id):
    with LOCK:
        sessions = load_sessions()
        removed = sessions.pop(str(session_id), None)
        if removed is not None:
            _save_sessions(sessions)
        return removed


def set_session_group(session_id, group):
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(str(session_id))
        if not sess:
            return None
        sess["group"] = str(group or "")[:60]
        sess["updated_at"] = time.time()
        _save_sessions(sessions)
        return sess


def archive_session(session_id, archived=True):
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(str(session_id))
        if not sess:
            return None
        sess["archived"] = bool(archived)
        sess["updated_at"] = time.time()
        _save_sessions(sessions)
        return sess


def pin_session(session_id, pinned=True):
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(str(session_id))
        if not sess:
            return None
        sess["pinned"] = bool(pinned)
        sess["updated_at"] = time.time()
        _save_sessions(sessions)
        return sess


def session_groups():
    groups = {}
    for sess in load_sessions().values():
        name = str(sess.get("group") or "")
        item = groups.setdefault(name, {"name": name, "count": 0,
                                        "archived_count": 0})
        item["count"] += 1
        if sess.get("archived"):
            item["archived_count"] += 1
    return sorted(groups.values(), key=lambda x: (x["name"] == "", x["name"]))


def search_sessions(query, limit=50):
    """跨会话全文搜索：标题+全部消息，返回命中片段。"""
    query = str(query or "").strip().lower()
    if not query:
        return []
    hits = []
    for sess in load_sessions().values():
        snippets = []
        if query in str(sess.get("title") or "").lower():
            snippets.append(str(sess.get("title")))
        for msg in sess.get("messages") or []:
            text = str(msg.get("content") or "")
            idx = text.lower().find(query)
            if idx >= 0:
                snippets.append(text[max(0, idx - 40):idx + len(query) + 80])
        if snippets:
            hits.append({
                "id": sess.get("id"), "title": sess.get("title", "新对话"),
                "group": sess.get("group", ""),
                "archived": bool(sess.get("archived")),
                "agent_id": sess.get("agent_id", "main"),
                "channel": sess.get("channel", "web"),
                "updated_at": sess.get("updated_at", 0),
                "matches": len(snippets), "snippets": snippets[:5],
            })
    hits.sort(key=lambda x: (-x["matches"], -(x["updated_at"] or 0)))
    return hits[:int(limit or 50)]


def list_sessions(query="", agent_id=None, channel=None, group=None,
                  archived=None):
    query = str(query or "").strip().lower()
    items = []
    for sess in load_sessions().values():
        if agent_id and sess.get("agent_id", "main") != agent_id:
            continue
        if channel and sess.get("channel", "web") != channel:
            continue
        if group is not None and str(sess.get("group") or "") != str(group):
            continue
        if archived is not None and bool(sess.get("archived")) != bool(archived):
            continue
        messages = sess.get("messages") or []
        preview = ""
        for msg in reversed(messages):
            if str(msg.get("content") or "").strip():
                preview = str(msg["content"]).strip()[:120]
                break
        haystack = " ".join([
            str(sess.get("title") or ""), preview,
            " ".join(str(m.get("content") or "") for m in messages[-20:]),
        ]).lower()
        if query and query not in haystack:
            continue
        items.append({
            "id": sess.get("id"),
            "title": sess.get("title", "新对话"),
            "created_at": sess.get("created_at", 0),
            "updated_at": sess.get("updated_at", sess.get("created_at", 0)),
            "count": len(messages),
            "preview": preview,
            "agent_id": sess.get("agent_id", "main"),
            "channel": sess.get("channel", "web"),
            "group": sess.get("group", ""),
            "archived": bool(sess.get("archived")),
            "pinned": bool(sess.get("pinned")),
        })
    items.sort(key=lambda x: (bool(x.get("pinned")),
                              x.get("updated_at") or 0), reverse=True)
    return items
