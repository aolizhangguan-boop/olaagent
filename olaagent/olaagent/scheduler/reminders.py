# -*- coding: utf-8 -*-
"""后台调度：提醒、cron 表达式、watcher、心跳统一在这里跑。"""
import time
import uuid

from ..core.config import (LOCK, NOTIFICATIONS_FILE, REMINDERS_FILE,
                           load_json, save_json)

_last_heartbeat = 0
_last_automation = 0


def _automation_tick():
    global _last_automation
    now = time.time()
    if now - _last_automation < 5:
        return
    _last_automation = now
    try:
        from ..core.automation import automation_tick
        automation_tick(now)
    except Exception:
        pass


def _heartbeat_tick():
    """主动心跳：每 30 分钟检查一次（system heartbeat 可开关）。"""
    global _last_heartbeat
    try:
        from ..core.config import DATA_DIR
        data = load_json(DATA_DIR / "system.json", {})
        if not data.get("heartbeat_enabled", True):
            return
        now = time.time()
        if now - _last_heartbeat < 1800:
            return
        _last_heartbeat = now
        from ..cli.extra import run_heartbeat
        run_heartbeat()
    except Exception:
        pass


def reminder_worker():
    while True:
        try:
            _automation_tick()
            _heartbeat_tick()
            now = time.time()
            with LOCK:
                reminders = load_json(REMINDERS_FILE, [])
                changed = False
                for r in reminders:
                    if not r.get("fired") and r.get("due_at", 0) <= now:
                        r["fired"] = True
                        changed = True
                        notifications = load_json(NOTIFICATIONS_FILE, [])
                        notifications.append({
                            "id": uuid.uuid4().hex[:8],
                            "text": r["text"],
                            "ts": now,
                            "read": False,
                        })
                        save_json(NOTIFICATIONS_FILE, notifications)
                if changed:
                    save_json(REMINDERS_FILE, reminders)
        except Exception:
            pass
        time.sleep(2)
