# -*- coding: utf-8 -*-
"""Markdown转HTML插件。离线可用。"""
TOOLS = [
    {
        "name": "md_to_html",
        "description": "把 Markdown 转成 HTML",
        "parameters": {
            "type": "object",
            "properties": {
                "markdown": {
                    "type": "string",
                    "description": "Markdown 文本"
                }
            },
            "required": [
                "markdown"
            ]
        }
    }
]
import html
import re


def _inline(text):
    codes = []

    def stash(m):
        codes.append("<code>%s</code>" % m.group(1))
        return "\x00%d\x00" % (len(codes) - 1)

    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", stash, text)
    text = re.sub(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)",
                  r'<img src="\2" alt="\1">', text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|mailto:[^)\s]+)\)",
                  r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def convert(md):
    out, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(buf)))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            out.append("<h%d>%s</h%d>" % (level, _inline(m.group(2).strip()), level))
            i += 1
            continue
        if re.match(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", line):
            out.append("<hr>")
            i += 1
            continue
        if re.match(r"^\s*[-*+]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append("<li>%s</li>" % _inline(
                    re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip()))
                i += 1
            out.append("<ul>\n%s\n</ul>" % "\n".join(items))
            continue
        if re.match(r"^\s*\d+[.、)]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.、)]\s+", lines[i]):
                items.append("<li>%s</li>" % _inline(
                    re.sub(r"^\s*\d+[.、)]\s+", "", lines[i]).strip()))
                i += 1
            out.append("<ol>\n%s\n</ol>" % "\n".join(items))
            continue
        if line.strip().startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<blockquote>%s</blockquote>" % _inline(" ".join(buf).strip()))
            continue
        if not line.strip():
            i += 1
            continue
        buf = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(#{1,6}\s|```|\s*[-*+]\s|\s*\d+[.、)]\s|>)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>%s</p>" % _inline(" ".join(buf)))
    return "\n".join(out)


def call_tool(name, args, ctx):
    args = args or {}
    if name != "md_to_html":
        return "未知工具：%s" % name
    md = str(args.get("markdown", ""))
    if not md.strip():
        return "请给我要转换的 Markdown 文本。"
    return convert(md)
