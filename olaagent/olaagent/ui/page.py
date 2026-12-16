# -*- coding: utf-8 -*-
"""网页界面资源加载：浅蓝 · 苹果简约 · 雾化玻璃的聊天页（index.html）。"""
from pathlib import Path

_HTML_FILE = Path(__file__).resolve().parent / "index.html"
HTML_PAGE = _HTML_FILE.read_text(encoding="utf-8")


