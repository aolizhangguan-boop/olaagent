# -*- coding: utf-8 -*-
"""骰子插件。离线可用。"""
TOOLS = [
    {
        "name": "dice_roll",
        "description": "掷骰子并给出每颗点数与总和",
        "parameters": {
            "type": "object",
            "properties": {
                "notation": {
                    "type": "string",
                    "description": "骰子写法，如 1d6、2d6+3、3d20-1（优先于 count/sides）"
                },
                "count": {
                    "type": "integer",
                    "description": "骰子个数，默认 1"
                },
                "sides": {
                    "type": "integer",
                    "description": "每颗面数，默认 6"
                }
            },
            "required": []
        }
    }
]
import random
import re


def call_tool(name, args, ctx):
    args = args or {}
    if name != "dice_roll":
        return "未知工具：%s" % name
    notation = str(args.get("notation", "")).strip().lower().replace(" ", "")
    bonus = 0
    if notation:
        m = re.fullmatch(r"(\d*)d(\d+)([+-]\d+)?", notation)
        if not m:
            return "骰子写法看不懂：%s（例子：1d6、2d6+3、3d20-1）" % notation
        count = int(m.group(1) or 1)
        sides = int(m.group(2))
        bonus = int(m.group(3) or 0)
    else:
        try:
            count = int(args.get("count") or 1)
            sides = int(args.get("sides") or 6)
        except Exception:
            return "骰子个数和面数要是整数。"
    if not (1 <= count <= 100):
        return "骰子个数要在 1~100 之间。"
    if not (2 <= sides <= 1000):
        return "骰子面数要在 2~1000 之间。"
    rolls = [random.randint(1, sides) for _ in range(count)]
    total = sum(rolls) + bonus
    label = "%dd%d%s" % (count, sides,
                          ("%+d" % bonus) if bonus else "")
    return "🎲 %s 掷出：%s，总和 %d" % (
        label, " + ".join(map(str, rolls)) +
        ((" %+d" % bonus) if bonus else ""), total)
