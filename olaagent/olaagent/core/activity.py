# -*- coding: utf-8 -*-
"""电脑操控留痕：文件/命令/桌面动作都记一笔，仪表盘「电脑」页可查。

记录存 data/computer_log.json（最近 200 条），不记录文件内容和剪贴板内容，
只记动作和路径/摘要，避免把隐私抄进日志。
"""
import time

from .config import DATA_DIR, LOCK, load_json, save_json

LOG_FILE = DATA_DIR / "computer_log.json"


def log_computer_action(tool, summary, ok=True):
    entry = {"ts": time.time(), "tool": str(tool),
             "summary": str(summary)[:300], "ok": bool(ok)}
    try:
        with LOCK:
            data = load_json(LOG_FILE, {"actions": []})
            actions = data.get("actions") if isinstance(data, dict) else []
            actions = (actions or []) + [entry]
            save_json(LOG_FILE, {"actions": actions[-200:]})
    except Exception:
        pass
    return entry


def recent_computer_actions(limit=50):
    data = load_json(LOG_FILE, {"actions": []})
    actions = data.get("actions") if isinstance(data, dict) else []
    return list(reversed((actions or [])[-int(limit):]))
