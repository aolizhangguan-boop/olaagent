# -*- coding: utf-8 -*-
"""油耗计算插件。离线可用。"""
TOOLS = [
    {
        "name": "fuel_cost_calc",
        "description": "计算行程油费",
        "parameters": {
            "type": "object",
            "properties": {
                "distance_km": {
                    "type": "number",
                    "description": "行驶里程（公里），如 300"
                },
                "consumption": {
                    "type": "number",
                    "description": "百公里油耗（升/100km），如 7.5"
                },
                "fuel_price": {
                    "type": "number",
                    "description": "油价（元/升），如 7.8"
                },
                "people": {
                    "type": "integer",
                    "description": "可选，分摊人数，默认 1"
                }
            },
            "required": [
                "distance_km",
                "consumption",
                "fuel_price"
            ]
        }
    }
]
def call_tool(name, args, ctx):
    args = args or {}
    if name != "fuel_cost_calc":
        return "未知工具：%s" % name
    try:
        distance = float(args.get("distance_km"))
        consumption = float(args.get("consumption"))
        price = float(args.get("fuel_price"))
        people = int(args.get("people") or 1)
    except (TypeError, ValueError):
        return "请给我里程（公里）、百公里油耗（升）和油价（元/升）。"
    if distance <= 0 or consumption <= 0 or price <= 0 or people < 1:
        return "里程、油耗、油价都要大于 0，分摊人数至少 1。"
    liters = distance * consumption / 100
    cost = liters * price
    lines = ["里程 %.0f 公里，百公里油耗 %.1f 升，油价 %.2f 元/升"
             % (distance, consumption, price),
             "预计耗油：%.2f 升" % liters,
             "油费约：%.2f 元（每公里 %.2f 元）" % (cost, cost / distance)]
    if people > 1:
        lines.append("%d 人分摊，每人 %.2f 元" % (people, cost / people))
    return "\n".join(lines)
