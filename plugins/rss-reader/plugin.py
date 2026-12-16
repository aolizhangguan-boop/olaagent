# -*- coding: utf-8 -*-
"""RSS阅读插件。需要联网。"""
TOOLS = [
    {
        "name": "rss_read",
        "description": "读取 RSS/Atom 订阅源的最新条目",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "订阅源地址，如 https://example.com/feed.xml"
                },
                "count": {
                    "type": "integer",
                    "description": "返回条数，默认 5，最多 20"
                }
            },
            "required": [
                "url"
            ]
        }
    }
]
import re
import urllib.request
import xml.etree.ElementTree as ET


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(elem, names):
    for child in elem:
        if _local(child.tag) in names:
            if _local(child.tag) == "link" and child.get("href"):
                return child.get("href").strip()
            return (child.text or "").strip()
    return ""


def call_tool(name, args, ctx):
    args = args or {}
    if name != "rss_read":
        return "未知工具：%s" % name
    url = str(args.get("url", "")).strip()
    if not url:
        return "请给我 RSS 订阅源地址。"
    if not re.match(r"https?://", url):
        url = "https://" + url
    try:
        count = max(1, min(20, int(args.get("count") or 5)))
    except Exception:
        count = 5
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(2 * 1024 * 1024)
    except Exception as e:
        return "RSS 读取失败（需要联网，可能是地址不对）：%s" % e
    try:
        root = ET.fromstring(raw)
    except Exception:
        return "这个地址返回的不是有效的 RSS/Atom 订阅源。"
    feed_title = ""
    items = []
    for elem in root.iter():
        if _local(elem.tag) in ("item", "entry"):
            items.append(elem)
    for elem in root.iter():
        if _local(elem.tag) == "channel":
            feed_title = _child_text(elem, ("title",))
            break
    if not feed_title:
        feed_title = _child_text(root, ("title",))
    if not items:
        return "订阅源里没有文章条目。"
    lines = ["📰 %s（最新 %d 条）" % (feed_title or url, min(count, len(items)))]
    for i, item in enumerate(items[:count], 1):
        title = _child_text(item, ("title",)) or "（无标题）"
        link = _child_text(item, ("link",))
        when = _child_text(item, ("pubdate", "published", "updated", "date"))
        lines.append("%d. %s%s%s" % (i, title,
                                     ("\n   " + link) if link else "",
                                     ("\n   " + when) if when else ""))
    return "\n".join(lines)
