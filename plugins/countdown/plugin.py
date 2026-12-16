# -*- coding: utf-8 -*-
"""倒数日插件。离线可用。"""
TOOLS = [
    {
        "name": "countdown_add",
        "description": "添加一个倒数日",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "日子名称，如 妈妈生日"
                },
                "date": {
                    "type": "string",
                    "description": "日期，格式 YYYY-MM-DD"
                }
            },
            "required": [
                "name",
                "date"
            ]
        }
    },
    {
        "name": "countdown_list",
        "description": "查看全部倒数日及剩余天数",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "countdown_delete",
        "description": "删除一个倒数日",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "id（从 countdown_list 看）或名称关键词"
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
from datetime import date, datetime


def _dir(ctx):
    return (ctx or {}).get("plugin_data_dir") or os.path.join(
        os.path.expanduser("~"), ".olaagent", "plugin-data", "countdown")


def _load(ctx):
    try:
        with open(os.path.join(_dir(ctx), "countdown.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(ctx, items):
    os.makedirs(_dir(ctx), exist_ok=True)
    with open(os.path.join(_dir(ctx), "countdown.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def _line(it):
    d = datetime.strptime(it["date"], "%Y-%m-%d").date()
    delta = (d - date.today()).days
    if delta > 0:
        tail = "还有 %d 天" % delta
    elif delta == 0:
        tail = "就是今天！"
    else:
        tail = "已过 %d 天" % -delta
    return "[%s] %s：%s，%s" % (it["id"], it["name"], it["date"], tail)


def call_tool(name, args, ctx):
    args = args or {}
    items = _load(ctx)
    if name == "countdown_add":
        title = str(args.get("name", "")).strip()
        if not title:
            return "倒数日名称是空的。"
        try:
            day = datetime.strptime(str(args.get("date", "")).strip(), "%Y-%m-%d").date()
        except Exception:
            return "日期格式不对，请用 YYYY-MM-DD，如 2027-01-01。"
        item = {"id": uuid.uuid4().hex[:6], "name": title, "date": day.isoformat()}
        items.append(item)
        items.sort(key=lambda x: x["date"])
        _save(ctx, items)
        return "已记下：" + _line(item)
    if name == "countdown_list":
        if not items:
            return "还没有倒数日，先添加一个吧。"
        return "倒数日：\n" + "\n".join(_line(i) for i in items)
    if name == "countdown_delete":
        key = str(args.get("id", "")).strip()
        hit = next((i for i in items if i["id"] == key or i["name"] == key), None) \
            or next((i for i in items if key and key in i["name"]), None)
        if not hit:
            return "没找到这个倒数日：%s" % key
        _save(ctx, [i for i in items if i["id"] != hit["id"]])
        return "已删除倒数日：%s" % hit["name"]
    return "未知工具：%s" % name
