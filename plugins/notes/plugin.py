# -*- coding: utf-8 -*-
"""笔记插件：数据存在 ctx["plugin_data_dir"]/notes.json。"""
import json
import os
import time
import uuid
from datetime import datetime

TOOLS = [
    {"name": "note_add", "description": "保存一条笔记",
     "parameters": {"type": "object",
                    "properties": {"title": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["content"]}},
    {"name": "note_list", "description": "列出所有笔记标题",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "note_search", "description": "按关键词搜索笔记",
     "parameters": {"type": "object", "properties": {"keyword": {"type": "string"}},
                    "required": ["keyword"]}},
    {"name": "note_delete", "description": "删除一条笔记",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}},
                    "required": ["id"]}},
]


def _file(ctx):
    return os.path.join(ctx["plugin_data_dir"], "notes.json")


def _load(ctx):
    try:
        with open(_file(ctx), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save(ctx, notes):
    os.makedirs(ctx["plugin_data_dir"], exist_ok=True)
    with open(_file(ctx), "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, indent=2)


def call_tool(name, args, ctx):
    notes = _load(ctx)
    if name == "note_add":
        content = str(args.get("content", "")).strip()
        if not content:
            return "笔记内容是空的。"
        title = str(args.get("title", "")).strip() or content[:20]
        note = {"id": uuid.uuid4().hex[:6], "title": title, "content": content,
                "created_at": time.time()}
        notes.append(note)
        _save(ctx, notes)
        return "笔记已保存 [%s] %s" % (note["id"], title)
    if name == "note_list":
        if not notes:
            return "还没有笔记。"
        lines = ["共 %d 条笔记：" % len(notes)]
        for n in notes:
            when = datetime.fromtimestamp(n["created_at"]).strftime("%m-%d %H:%M")
            lines.append("[%s] %s（%s）" % (n["id"], n["title"], when))
        return "\n".join(lines)
    if name == "note_search":
        kw = str(args.get("keyword", "")).strip()
        hits = [n for n in notes if kw in n["title"] or kw in n["content"]]
        if not hits:
            return "没找到包含「%s」的笔记。" % kw
        return "\n\n".join("[%s] %s\n%s" % (n["id"], n["title"], n["content"])
                             for n in hits)
    if name == "note_delete":
        key = str(args.get("id", "")).strip()
        hit = next((n for n in notes if n["id"] == key or n["title"] == key), None)
        if not hit:
            return "没找到这条笔记：%s" % key
        notes = [n for n in notes if n["id"] != hit["id"]]
        _save(ctx, notes)
        return "已删除笔记：%s" % hit["title"]
    return "未知工具：%s" % name
