# -*- coding: utf-8 -*-
"""Base64编解码插件。离线可用。"""
TOOLS = [
    {
        "name": "base64_encode",
        "description": "把文本编码为 Base64",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "要编码的文本"
                },
                "url_safe": {
                    "type": "boolean",
                    "description": "是否用 URL 安全字符（- 和 _），默认 false"
                }
            },
            "required": [
                "text"
            ]
        }
    },
    {
        "name": "base64_decode",
        "description": "把 Base64 解码回文本",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "要解码的 Base64 字符串"
                }
            },
            "required": [
                "text"
            ]
        }
    }
]
import base64 as _b64
import binascii


def call_tool(name, args, ctx):
    args = args or {}
    text = str(args.get("text", ""))
    if name == "base64_encode":
        if not text:
            return "请给我要编码的文本。"
        raw = text.encode("utf-8")
        if args.get("url_safe"):
            return _b64.urlsafe_b64encode(raw).decode("ascii")
        return _b64.b64encode(raw).decode("ascii")
    if name == "base64_decode":
        cleaned = "".join(text.split())
        if not cleaned:
            return "请给我要解码的 Base64 字符串。"
        cleaned += "=" * (-len(cleaned) % 4)
        try:
            raw = _b64.urlsafe_b64decode(cleaned.encode("ascii"))
            return raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return "解码失败：这不是合法的 Base64（或解出来不是 UTF-8 文本）。"
    return "未知工具：%s" % name
