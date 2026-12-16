# -*- coding: utf-8 -*-
"""网页标题抓取插件。需要联网。"""
TOOLS = [
    {
        "name": "web_title",
        "description": "抓取网页标题与简介",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "网页地址，如 https://example.com"
                }
            },
            "required": [
                "url"
            ]
        }
    }
]
import html
import re
import urllib.request


def _meta(text, key):
    for pat in (r'<meta[^>]+(?:name|property)=["\']%s["\'][^>]+content=["\']([^"\']*)["\']' % key,
                r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:name|property)=["\']%s["\']' % key):
        m = re.search(pat, text, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def call_tool(name, args, ctx):
    args = args or {}
    if name != "web_title":
        return "未知工具：%s" % name
    url = str(args.get("url", "")).strip()
    if not url:
        return "请给我网页地址，如 https://example.com。"
    if not re.match(r"https?://", url):
        url = "https://" + url
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; OlaAgent/1.0)"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            status, final_url = resp.status, resp.geturl()
            raw = resp.read(512 * 1024)
    except Exception as e:
        return "抓取失败（需要联网，可能是地址不对或网站拒绝访问）：%s" % e
    text = None
    for enc in ("utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = raw.decode("utf-8", "replace")
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
    desc = _meta(text, "description") or _meta(text, "og:description")
    lines = ["网址：%s（状态码 %s）" % (final_url, status),
             "标题：%s" % (title or "（页面没有标题）")]
    if desc:
        lines.append("简介：%s" % desc)
    return "\n".join(lines)
