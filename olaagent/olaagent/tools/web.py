# -*- coding: utf-8 -*-
"""网页工具：抓取一个网址并转成可读文本。"""
import re
import urllib.request
from html.parser import HTMLParser


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def tool_fetch_url(args):
    url = str(args.get("url", "")).strip()
    if not re.match(r"^https?://", url):
        return "只支持 http/https 网址。"
    req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(500000)
            charset = resp.headers.get_content_charset() or "utf-8"
    except Exception as e:
        return "抓取网页失败：%s" % e
    text = raw.decode(charset, errors="replace")
    if "<html" in text[:2000].lower() or "<body" in text[:5000].lower():
        parser = _TextExtractor()
        try:
            parser.feed(text)
            text = "\n".join(parser.parts)
        except Exception:
            pass
    return text[:8000] if text else "（网页没有可读文本）"
