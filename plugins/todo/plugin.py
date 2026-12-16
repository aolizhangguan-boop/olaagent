# -*- coding: utf-8 -*-
"""待办清单插件：数据存在 ctx["plugin_data_dir"]/todos.json。"""
import json
import os
import time
import uuid

TOOLS = [
    {"name": "todo_add", "description": "添加一条待办",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "todo_list", "description": "查看待办清单",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "todo_done", "description": "把一条待办标记完成（id 从 todo_list 看）",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "todo_remove", "description": "删除一条待办",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
]


def _file(ctx):
    return os.path.join(ctx["plugin_data_dir"], "todos.json")


def _load(ctx):
    try:
        with open(_file(ctx), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(ctx, items):
    os.makedirs(ctx["plugin_data_dir"], exist_ok=True)
    with open(_file(ctx), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def _find(items, key):
    for it in items:
        if it["id"] == key or it["text"] == key:
            return it
    for it in items:
        if key and key in it["text"]:
            return it
    return None


def call_tool(name, args, ctx):
    items = _load(ctx)
    if name == "todo_add":
        text = str(args.get("text", "")).strip()
        if not text:
            return "待办内容是空的。"
        item = {"id": uuid.uuid4().hex[:6], "text": text, "done": False,
                "created_at": time.time()}
        items.append(item)
        _save(ctx, items)
        return "已记下待办 [%s] %s（共 %d 条未完成）" % (
            item["id"], text, sum(1 for i in items if not i["done"]))
    if name == "todo_list":
        if not items:
            return "待办清单是空的。"
        lines = ["待办清单："]
        for it in items:
            lines.append("%s [%s] %s" % ("✓" if it["done"] else "○", it["id"], it["text"]))
        return "\n".join(lines)
    if name in ("todo_done", "todo_remove"):
        key = str(args.get("id", "")).strip()
        item = _find(items, key)
        if not item:
            return "没找到这条待办：%s（先 todo_list 看看 id）" % key
        if name == "todo_done":
            item["done"] = True
            _save(ctx, items)
            return "已完成：%s" % item["text"]
        items = [i for i in items if i["id"] != item["id"]]
        _save(ctx, items)
        return "已删除待办：%s" % item["text"]
    return "未知工具：%s" % name
