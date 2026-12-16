# -*- coding: utf-8 -*-
"""随机抽奖插件。离线可用。"""
TOOLS = [
    {
        "name": "lottery_draw",
        "description": "从名单中随机抽取",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "string",
                    "description": "候选名单，用逗号/顿号/换行分隔，如 张三,李四,王五"
                },
                "count": {
                    "type": "integer",
                    "description": "抽取个数，默认 1"
                }
            },
            "required": [
                "items"
            ]
        }
    },
    {
        "name": "lottery_numbers",
        "description": "在数字范围内随机抽号",
        "parameters": {
            "type": "object",
            "properties": {
                "min": {
                    "type": "integer",
                    "description": "最小值，默认 1"
                },
                "max": {
                    "type": "integer",
                    "description": "最大值，默认 100"
                },
                "count": {
                    "type": "integer",
                    "description": "抽取个数，默认 1"
                },
                "unique": {
                    "type": "boolean",
                    "description": "是否不重复，默认 true"
                }
            },
            "required": []
        }
    }
]
import random
import re


def _int(v, default):
    try:
        return int(v)
    except Exception:
        return default


def call_tool(name, args, ctx):
    args = args or {}
    if name == "lottery_draw":
        raw = args.get("items", "")
        if isinstance(raw, list):
            items = [str(x).strip() for x in raw if str(x).strip()]
        else:
            items = [x.strip() for x in re.split(r"[,，、;；\n]+", str(raw)) if x.strip()]
        if not items:
            return "请给我候选名单，如：张三,李四,王五。"
        count = max(1, _int(args.get("count"), 1))
        if count <= len(items):
            picked = random.sample(items, count)
            note = "（共 %d 个候选，不重复抽取）" % len(items)
        else:
            picked = [random.choice(items) for _ in range(count)]
            note = "（候选只有 %d 个，抽取数超过候选数，允许重复）" % len(items)
        return "🎉 抽奖结果：%s %s" % ("、".join(picked), note)
    if name == "lottery_numbers":
        lo = _int(args.get("min"), 1)
        hi = _int(args.get("max"), 100)
        if hi < lo:
            lo, hi = hi, lo
        count = max(1, _int(args.get("count"), 1))
        unique = args.get("unique", True)
        if unique and count <= hi - lo + 1:
            picked = sorted(random.sample(range(lo, hi + 1), count))
        else:
            picked = [random.randint(lo, hi) for _ in range(count)]
        return "🎲 在 %d~%d 之间抽到：%s" % (lo, hi, "、".join(map(str, picked)))
    return "未知工具：%s" % name
