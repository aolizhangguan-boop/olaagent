# -*- coding: utf-8 -*-
"""记忆工具：让智能体把重要信息记进长期记忆。"""
from ..memory.store import append_memory


def tool_remember(args):
    content = str(args.get("content", "")).strip()
    if not content:
        return "没有要记的内容。"
    append_memory(content)
    return "已记进长期记忆：%s" % content


