# -*- coding: utf-8 -*-
"""日历提醒插件。离线可用。"""
TOOLS = [
    {
        "name": "calendar_add",
        "description": "添加一条日历提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "事项内容，如 交房租"
                },
                "date": {
                    "type": "string",
                    "description": "日期，格式 YYYY-MM-DD，如 2026-12-25"
                },
                "time": {
                    "type": "string",
                    "description": "可选时间，格式 HH:MM，如 09:30"
                }
            },
            "required": [
                "title",
                "date"
            ]
        }
    },
    {
        "name": "calendar_list",
        "description": "查看全部日历提醒（按日期排序）",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "calendar_upcoming",
        "description": "查看未来若干天内的提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "未来天数，默认 7"
                }
            },
            "required": []
        }
    },
    {
        "name": "calendar_delete",
        "description": "删除一条提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "提醒 id（从 calendar_list 看）或标题关键词"
                }
            },
            "required": [
                "id"
            ]
        }
    }
]
import json
import os
import uuid
from datetime import date, datetime, timedelta


def _dir(ctx):
    return (ctx or {}).get("plugin_data_dir") or os.path.join(
        os.path.expanduser("~"), ".olaagent", "plugin-data", "calendar")


def _load(ctx):
    try:
        with open(os.path.join(_dir(ctx), "calendar.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(ctx, items):
    os.makedirs(_dir(ctx), exist_ok=True)
    with open(os.path.join(_dir(ctx), "calendar.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def _parse_day(s):
    return datetime.strptime(str(s).strip(), "%Y-%m-%d").date()


_WEEK = ["一", "二", "三", "四", "五", "六", "日"]


def _line(it):
    d = _parse_day(it["date"])
    delta = (d - date.today()).days
    when = "今天" if delta == 0 else ("明天" if delta == 1 else
           ("还有 %d 天" % delta if delta > 0 else "已过 %d 天" % -delta))
    return "[%s] %s 周%s%s %s（%s）" % (
        it["id"], it["date"], _WEEK[d.weekday()],
        (" " + it["time"]) if it.get("time") else "", it["title"], when)


def call_tool(name, args, ctx):
    args = args or {}
    items = _load(ctx)
    if name == "calendar_add":
        title = str(args.get("title", "")).strip()
        if not title:
            return "提醒内容是空的。"
        try:
            day = _parse_day(args.get("date", ""))
        except Exception:
            return "日期格式不对，请用 YYYY-MM-DD，如 2026-12-25。"
        tm = str(args.get("time", "")).strip()
        if tm:
            try:
                datetime.strptime(tm, "%H:%M")
            except Exception:
                return "时间格式不对，请用 HH:MM，如 09:30。"
        item = {"id": uuid.uuid4().hex[:6], "title": title,
                "date": day.isoformat(), "time": tm}
        items.append(item)
        items.sort(key=lambda x: (x["date"], x.get("time", "")))
        _save(ctx, items)
        return "已记下提醒：" + _line(item)
    if name == "calendar_list":
        if not items:
            return "日历里还没有提醒。"
        return "全部提醒：\n" + "\n".join(_line(i) for i in items)
    if name == "calendar_upcoming":
        try:
            days = max(0, int(args.get("days") or 7))
        except Exception:
            days = 7
        today = date.today()
        soon = [i for i in items
                if today <= _parse_day(i["date"]) <= today + timedelta(days=days)]
        if not soon:
            return "未来 %d 天内没有提醒。" % days
        return "未来 %d 天内的提醒：\n%s" % (days, "\n".join(_line(i) for i in soon))
    if name == "calendar_delete":
        key = str(args.get("id", "")).strip()
        hit = next((i for i in items if i["id"] == key or i["title"] == key), None) \
            or next((i for i in items if key and key in i["title"]), None)
        if not hit:
            return "没找到这条提醒：%s（先 calendar_list 看看 id）" % key
        _save(ctx, [i for i in items if i["id"] != hit["id"]])
        return "已删除提醒：%s（%s）" % (hit["title"], hit["date"])
    return "未知工具：%s" % name
