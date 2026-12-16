# -*- coding: utf-8 -*-
"""节假日查询插件。离线可用。"""
TOOLS = [
    {
        "name": "holidays_query",
        "description": "查询某年的中国法定节假日",
        "parameters": {
            "type": "object",
            "properties": {
                "year": {
                    "type": "integer",
                    "description": "可选，年份，默认今年"
                },
                "month": {
                    "type": "integer",
                    "description": "可选，只看某个月（1-12）"
                }
            },
            "required": []
        }
    }
]
from datetime import date

# 法定节假日的节日日期（放假/调休安排以国务院当年通知为准）
_DATA = {
    2025: [("01-01", "元旦"), ("01-29", "春节（农历正月初一）"),
           ("04-04", "清明节"), ("05-01", "劳动节"),
           ("05-31", "端午节（农历五月初五）"), ("10-01", "国庆节"),
           ("10-06", "中秋节（农历八月十五）")],
    2026: [("01-01", "元旦"), ("02-17", "春节（农历正月初一）"),
           ("04-05", "清明节"), ("05-01", "劳动节"),
           ("06-19", "端午节（农历五月初五）"),
           ("09-25", "中秋节（农历八月十五）"), ("10-01", "国庆节")],
}
_FIXED = [("01-01", "元旦"), ("05-01", "劳动节"), ("10-01", "国庆节")]
_WEEK = ["一", "二", "三", "四", "五", "六", "日"]


def call_tool(name, args, ctx):
    args = args or {}
    if name != "holidays_query":
        return "未知工具：%s" % name
    today = date.today()
    try:
        year = int(args.get("year") or today.year)
    except Exception:
        year = today.year
    try:
        month = int(args.get("month")) if args.get("month") else None
    except Exception:
        month = None
    items = _DATA.get(year)
    note = ""
    if items is None:
        items = _FIXED
        note = ("\n注：%d 年只内置了日期固定的节日（元旦/劳动节/国庆节），"
                "春节/清明/端午/中秋按农历/节气推算，未内置。" % year)
    lines = ["%d 年中国法定节假日%s：" % (year, ("（%d 月）" % month) if month else "")]
    shown = 0
    for md, label in items:
        m, d = int(md[:2]), int(md[3:])
        if month and m != month:
            continue
        day = date(year, m, d)
        delta = (day - today).days
        tail = "（今天）" if delta == 0 else \
            ("（还有 %d 天）" % delta if delta > 0 else "（已过）")
        lines.append("%s 周%s %s %s" % (day.isoformat(), _WEEK[day.weekday()],
                                      label, tail))
        shown += 1
    if not shown:
        lines.append("这个月没有法定节假日。")
    lines.append("法定节假日共 11 天（春节/国庆各 3 天，其余各 1 天）；"
                 "具体放假和调休安排以国务院当年通知为准。" + note)
    return "\n".join(lines)
