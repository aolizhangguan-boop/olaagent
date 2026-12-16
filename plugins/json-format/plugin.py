# -*- coding: utf-8 -*-
"""JSON格式化插件。离线可用。"""
TOOLS = [
    {
        "name": "json_format",
        "description": "格式化/压缩/校验 JSON",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "JSON 文本"
                },
                "mode": {
                    "type": "string",
                    "description": "模式：format 美化（默认）/ minify 压缩 / validate 只校验"
                },
                "indent": {
                    "type": "integer",
                    "description": "美化缩进空格数，默认 2"
                }
            },
            "required": [
                "text"
            ]
        }
    }
]
import json


def call_tool(name, args, ctx):
    args = args or {}
    if name != "json_format":
        return "未知工具：%s" % name
    text = str(args.get("text", "")).strip()
    if not text:
        return "请给我要处理的 JSON 文本。"
    mode = str(args.get("mode", "format")).strip().lower() or "format"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return "❌ JSON 不合法：第 %d 行第 %d 列，%s" % (e.lineno, e.colno, e.msg)
    if mode == "validate":
        kind = ("对象" if isinstance(data, dict) else
                "数组" if isinstance(data, list) else type(data).__name__)
        return "✅ JSON 合法，顶层是%s。" % kind
    if mode == "minify":
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    try:
        indent = max(0, min(8, int(args.get("indent") or 2)))
    except Exception:
        indent = 2
    return json.dumps(data, ensure_ascii=False, indent=indent)
