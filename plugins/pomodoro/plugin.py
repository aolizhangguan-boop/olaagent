# -*- coding: utf-8 -*-
"""番茄钟插件：状态存 plugin_data_dir，到点提醒写进 data/reminders.json。"""
import json
import os
import time
import uuid
from datetime import datetime

TOOLS = [
    {"name": "pomodoro_start", "description": "开始专注倒计时（默认25分钟），到点提醒",
     "parameters": {"type": "object",
                    "properties": {"minutes": {"type": "number"},
                                   "label": {"type": "string"}},
                    "required": []}},
    {"name": "pomodoro_status", "description": "查看倒计时还剩多久",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "pomodoro_cancel", "description": "取消当前倒计时",
     "parameters": {"type": "object", "properties": {}, "required": []}},
]


def _state_file(ctx):
    return os.path.join(ctx["plugin_data_dir"], "pomodoro.json")


def _load_state(ctx):
    try:
        with open(_state_file(ctx), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _save_state(ctx, state):
    os.makedirs(ctx["plugin_data_dir"], exist_ok=True)
    if state is None:
        try:
            os.remove(_state_file(ctx))
        except Exception:
            pass
        return
    with open(_state_file(ctx), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _reminders_file(ctx):
    return os.path.join(ctx["data_dir"], "reminders.json")


def call_tool(name, args, ctx):
    if name == "pomodoro_start":
        minutes = float(args.get("minutes") or 25)
        label = str(args.get("label") or "专注").strip()
        due = time.time() + minutes * 60
        rid = uuid.uuid4().hex[:8]
        try:
            with open(_reminders_file(ctx), encoding="utf-8") as f:
                reminders = json.load(f)
        except Exception:
            reminders = []
        reminders.append({"id": rid, "text": "番茄钟到点：%s，休息一下吧" % label,
                          "due_at": due, "fired": False,
                          "created_at": time.time()})
        os.makedirs(ctx["data_dir"], exist_ok=True)
        with open(_reminders_file(ctx), "w", encoding="utf-8") as f:
            json.dump(reminders, f, ensure_ascii=False, indent=2)
        _save_state(ctx, {"label": label, "minutes": minutes, "due_at": due,
                          "reminder_id": rid, "started_at": time.time()})
        when = datetime.fromtimestamp(due).strftime("%H:%M")
        return "番茄钟开始：%s，%g 分钟，%s 到点提醒你。" % (label, minutes, when)
    if name == "pomodoro_status":
        state = _load_state(ctx)
        if not state:
            return "现在没有进行中的番茄钟。"
        left = state["due_at"] - time.time()
        if left <= 0:
            _save_state(ctx, None)
            return "番茄钟「%s」已经到点了，休息一下吧。" % state["label"]
        return "番茄钟「%s」还剩 %d 分 %d 秒。" % (
            state["label"], int(left // 60), int(left % 60))
    if name == "pomodoro_cancel":
        state = _load_state(ctx)
        if not state:
            return "现在没有进行中的番茄钟。"
        try:
            with open(_reminders_file(ctx), encoding="utf-8") as f:
                reminders = json.load(f)
            reminders = [r for r in reminders if r.get("id") != state["reminder_id"]]
            with open(_reminders_file(ctx), "w", encoding="utf-8") as f:
                json.dump(reminders, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        _save_state(ctx, None)
        return "番茄钟已取消：%s" % state["label"]
    return "未知工具：%s" % name
