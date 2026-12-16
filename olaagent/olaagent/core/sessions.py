# -*- coding: utf-8 -*-
"""会话记录：对话历史存 data/sessions.json，重启不丢。"""
import time

from .config import LOCK, SESSIONS_FILE, load_json, save_json


def load_sessions():
    data = load_json(SESSIONS_FILE, {})
    return data if isinstance(data, dict) else {}


def save_session_message(session_id, role, content):
    with LOCK:
        sessions = load_sessions()
        sess = sessions.get(session_id)
        if sess is None:
            sess = {"id": session_id, "title": "新对话", "created_at": time.time(), "messages": []}
            sessions[session_id] = sess
        sess["messages"].append({"role": role, "content": content, "ts": time.time()})
        if role == "user" and sess.get("title") in ("", "新对话"):
            sess["title"] = content[:24]
        save_json(SESSIONS_FILE, sessions)
        return sess


def session_history(session_id, limit=30):
    sess = load_sessions().get(session_id)
    if not sess:
        return []
    msgs = [{"role": m["role"], "content": m["content"]} for m in sess["messages"][-limit:]]
    return msgs
