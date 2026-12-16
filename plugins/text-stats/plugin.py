# -*- coding: utf-8 -*-
"""文本统计插件：中英文字数/词数/句数/段落/阅读时长/高频词，纯本地。"""
import re
from collections import Counter

TOOLS = [{
    "name": "text_stats",
    "description": "统计一段文本的字数/词数/句数/段落/阅读时长/高频词，中英文都支持",
    "parameters": {"type": "object",
                   "properties": {"text": {"type": "string"}},
                   "required": ["text"]},
}]

STOP = set("的了是我在和与就都而及或一个没有我们你们他们她它这那有不人也到说要去你会着看好自己之")
WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
CJK_RE = re.compile(r"[㐀-鿿豈-﫿]")
SENT_RE = re.compile(r"[。！？!?…]+|\.(?=\s|$)")


def text_stats(args, ctx):
    text = str(args.get("text") or "")
    if not text.strip():
        return "请给我要统计的文本。"
    total = len(text)
    no_space = len(re.sub(r"\s", "", text))
    cjk = CJK_RE.findall(text)
    words = WORD_RE.findall(text)
    numbers = NUM_RE.findall(text)
    sentences = len([s for s in SENT_RE.split(text) if s.strip()])
    paragraphs = len([p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()])
    lines = len(text.splitlines())
    # 阅读时长估算：中文约 400 字/分钟，英文约 200 词/分钟
    minutes = len(cjk) / 400 + len(words) / 200
    if minutes < 1:
        read_time = "不到 1 分钟"
    elif minutes < 60:
        read_time = "约 %.1f 分钟" % minutes
    else:
        read_time = "约 %.1f 小时" % (minutes / 60)
    lines_out = [
        "文本统计：",
        "- 总字符数：%d（不含空白 %d）" % (total, no_space),
        "- 中文字数：%d" % len(cjk),
        "- 英文词数：%d" % len(words),
        "- 数字个数：%d" % len(numbers),
        "- 句数：%d，段落数：%d，行数：%d" % (sentences, paragraphs, lines),
        "- 预估阅读时长：%s（中文 400 字/分钟、英文 200 词/分钟估算）" % read_time,
    ]
    top_en = Counter(w.lower() for w in words).most_common(5)
    if top_en and top_en[0][1] > 1:
        lines_out.append("- 英文高频词：" + "、".join(
            "%s×%d" % kv for kv in top_en if kv[1] > 1))
    top_zh = Counter(c for c in cjk if c not in STOP).most_common(5)
    if top_zh and top_zh[0][1] > 1:
        lines_out.append("- 中文高频字：" + "、".join(
            "%s×%d" % kv for kv in top_zh if kv[1] > 1))
    return "\n".join(lines_out)


def call_tool(name, args, ctx):
    if name == "text_stats":
        return text_stats(args, ctx)
    return "未知工具：%s" % name
