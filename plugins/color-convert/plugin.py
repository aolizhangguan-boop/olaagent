# -*- coding: utf-8 -*-
"""颜色转换插件。离线可用。"""
TOOLS = [
    {
        "name": "color_convert",
        "description": "转换颜色格式",
        "parameters": {
            "type": "object",
            "properties": {
                "color": {
                    "type": "string",
                    "description": "颜色，如 #87CEEB、rgb(135,206,235)、hsl(197,71%,73%)"
                }
            },
            "required": [
                "color"
            ]
        }
    }
]
import colorsys
import re


def _parse(text):
    s = text.strip().lower()
    m = re.fullmatch(r"#?([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})", s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+[\d.]+%?)?\s*\)", s)
    if m:
        return tuple(max(0, min(255, int(m.group(i)))) for i in (1, 2, 3))
    m = re.fullmatch(r"hsla?\(\s*([\d.]+)(?:deg)?[,\s]+([\d.]+)%[,\s]+([\d.]+)%"
                     r"(?:[,\s/]+[\d.]+%?)?\s*\)", s)
    if m:
        h, sat, light = float(m.group(1)) % 360 / 360, \
            float(m.group(2)) / 100, float(m.group(3)) / 100
        r, g, b = colorsys.hls_to_rgb(h, light, sat)
        return tuple(round(x * 255) for x in (r, g, b))
    return None


def call_tool(name, args, ctx):
    args = args or {}
    if name != "color_convert":
        return "未知工具：%s" % name
    raw = str(args.get("color", "")).strip()
    rgb = _parse(raw) if raw else None
    if rgb is None:
        return "看不懂这个颜色：%s（例子：#87CEEB、rgb(135,206,235)、hsl(197,71%%,73%%)）" % raw
    r, g, b = rgb
    h, light, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    hv, sv, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "\n".join([
        "HEX：#%02X%02X%02X" % rgb,
        "RGB：rgb(%d, %d, %d)" % rgb,
        "HSL：hsl(%d, %d%%, %d%%)" % (round(h * 360), round(sat * 100), round(light * 100)),
        "HSV：hsv(%d, %d%%, %d%%)" % (round(hv * 360), round(sv * 100), round(vv * 100)),
        "明暗：%s，建议配%s字" % ("偏浅" if luminance > 160 else
                              "中等" if luminance > 90 else "偏深",
                              "深色" if luminance > 140 else "白色"),
    ])
