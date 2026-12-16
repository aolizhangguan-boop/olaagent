# -*- coding: utf-8 -*-
"""定时提醒后台：每 2 秒检查一次，到点的提醒生成通知给界面显示。"""
import time
import uuid

from ..core.config import (DATA_DIR, LOCK, NOTIFICATIONS_FILE, REMINDERS_FILE,
                           load_json, save_json)


def _cron_tick():
    """到点的定时任务自动运行（每分钟任务/每天定点）。"""
    try:
        from datetime import datetime
        data = load_json(DATA_DIR / "cron.json", {"jobs": [], "runs": []})
        now = time.time()
        changed = False
        for job in data.get("jobs", []):
            if not job.get("enabled"):
                continue
            due = False
            if job.get("every_minutes"):
                last = job.get("last_run") or job.get("created_at") or now
                due = now - last >= float(job["every_minutes"]) * 60
            elif job.get("at"):
                hhmm = datetime.now().strftime("%H:%M")
                last_day = job.get("last_run_day")
                today = datetime.now().strftime("%Y-%m-%d")
                due = hhmm == job["at"] and last_day != today
                if due:
                    job["last_run_day"] = today
            if due:
                job["last_run"] = now
                changed = True
                from ..cli.extra import run_cron_job
                run_cron_job(job)
                data = load_json(DATA_DIR / "cron.json", data)
        if changed:
            save_json(DATA_DIR / "cron.json", data)
    except Exception:
        pass


_last_heartbeat = 0


def _heartbeat_tick():
    """主动心跳：每 30 分钟检查一次（system heartbeat 可开关）。"""
    global _last_heartbeat
    try:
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
            _cron_tick()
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
