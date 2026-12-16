# -*- coding: utf-8 -*-
"""提醒工具：创建和查看提醒（到点通知由 scheduler 负责）。"""
import re
import time
import uuid
from datetime import datetime, timedelta

from ..core.config import LOCK, REMINDERS_FILE, load_json, save_json


def parse_due(args):
    if args.get("delay_minutes") is not None:
        return time.time() + float(args["delay_minutes"]) * 60
    at = str(args.get("at", "")).strip()
    if at:
        m = re.match(r"^(\d{1,2}):(\d{2})$", at)
        if m:
            now = datetime.now()
            due = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
            if due <= now:
                due += timedelta(days=1)
            return due.timestamp()
        try:
            return datetime.fromisoformat(at).timestamp()
        except Exception:
            return None
    return None


def tool_create_reminder(args):
    text = str(args.get("text", "")).strip()
    if not text:
        return "提醒内容是空的。"
    due = parse_due(args)
    if due is None:
        return "没看懂提醒时间。请用 delay_minutes（几分钟后）或 at（HH:MM 或日期时间）。"
    reminder = {
        "id": uuid.uuid4().hex[:8],
        "text": text,
        "due_at": due,
        "fired": False,
        "created_at": time.time(),
    }
    with LOCK:
        reminders = load_json(REMINDERS_FILE, [])
        reminders.append(reminder)
        save_json(REMINDERS_FILE, reminders)
    when = datetime.fromtimestamp(due).strftime("%Y-%m-%d %H:%M:%S")
    return "提醒已创建：%s，在 %s 提醒你。" % (text, when)


def tool_list_reminders(args):
    reminders = load_json(REMINDERS_FILE, [])
    pending = [r for r in reminders if not r.get("fired")]
    if not pending:
        return "目前没有待提醒的事项。"
    lines = []
    for r in sorted(pending, key=lambda x: x["due_at"]):
        when = datetime.fromtimestamp(r["due_at"]).strftime("%Y-%m-%d %H:%M")
        lines.append("- %s：%s" % (when, r["text"]))
    return "\n".join(lines)
