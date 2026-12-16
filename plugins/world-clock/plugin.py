# -*- coding: utf-8 -*-
"""世界时钟插件。离线可用。"""
TOOLS = [
    {
        "name": "world_clock",
        "description": "查询城市当前时间，不填则列出全部城市",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "可选，城市名，如 纽约、伦敦、东京"
                }
            },
            "required": []
        }
    }
]
import json
from datetime import datetime

try:
    from zoneinfo import ZoneInfo
except Exception:  # 极旧 Python 兜底
    ZoneInfo = None

CITIES = json.loads("""{"北京": "Asia/Shanghai", "上海": "Asia/Shanghai", "东京": "Asia/Tokyo", "首尔": "Asia/Seoul", "新加坡": "Asia/Singapore", "曼谷": "Asia/Bangkok", "孟买": "Asia/Kolkata", "迪拜": "Asia/Dubai", "莫斯科": "Europe/Moscow", "柏林": "Europe/Berlin", "巴黎": "Europe/Paris", "伦敦": "Europe/London", "纽约": "America/New_York", "芝加哥": "America/Chicago", "洛杉矶": "America/Los_Angeles", "悉尼": "Australia/Sydney", "奥克兰": "Pacific/Auckland"}""")
_WEEK = ["一", "二", "三", "四", "五", "六", "日"]


def _now(tz_name):
    if ZoneInfo is None:
        return None
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        return None


def _line(city):
    now = _now(CITIES[city])
    if now is None:
        return "%s：时区数据不可用" % city
    offset = now.utcoffset().total_seconds() / 3600
    return "%s：%s 周%s（UTC%+g）" % (
        city, now.strftime("%Y-%m-%d %H:%M"), _WEEK[now.weekday()], offset)


def call_tool(name, args, ctx):
    args = args or {}
    if name != "world_clock":
        return "未知工具：%s" % name
    city = str(args.get("city", "")).strip()
    if city:
        if city not in CITIES:
            return "暂时不支持「%s」，支持的城市：%s" % (city, "、".join(CITIES))
        return _line(city)
    return "世界时钟：\n" + "\n".join(_line(c) for c in CITIES)
