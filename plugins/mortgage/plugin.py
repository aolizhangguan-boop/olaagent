# -*- coding: utf-8 -*-
"""房贷计算插件。离线可用。"""
TOOLS = [
    {
        "name": "mortgage_calc",
        "description": "计算房贷月供与总利息",
        "parameters": {
            "type": "object",
            "properties": {
                "principal_yuan": {
                    "type": "number",
                    "description": "贷款金额（元），如 100 万写 1000000"
                },
                "principal_wan": {
                    "type": "number",
                    "description": "可选，贷款金额（万元），如 100；填了优先用这个"
                },
                "annual_rate": {
                    "type": "number",
                    "description": "年利率百分数，如 4.1 表示 4.1%"
                },
                "years": {
                    "type": "integer",
                    "description": "贷款年限，如 30"
                },
                "method": {
                    "type": "string",
                    "description": "还款方式：等额本息（默认）或 等额本金"
                }
            },
            "required": [
                "annual_rate",
                "years"
            ]
        }
    }
]
def _money(v):
    return "%.2f 元" % v


def call_tool(name, args, ctx):
    args = args or {}
    if name != "mortgage_calc":
        return "未知工具：%s" % name
    try:
        if args.get("principal_wan") not in (None, ""):
            principal = float(args["principal_wan"]) * 10000
        else:
            principal = float(args.get("principal_yuan"))
        rate = float(args.get("annual_rate")) / 100
        years = int(args.get("years"))
    except (TypeError, ValueError):
        return "请给我贷款金额、年利率和年限，如贷 100 万、年利率 4.1%、30 年。"
    if principal <= 0 or rate < 0 or not (1 <= years <= 50):
        return "贷款金额要大于 0，年限在 1~50 年之间，利率不能为负。"
    method = str(args.get("method", "等额本息")).strip() or "等额本息"
    months = years * 12
    monthly_rate = rate / 12
    lines = ["贷款 %.2f 万元，年利率 %.2f%%，%d 年（%d 期），%s"
             % (principal / 10000, rate * 100, years, months, method)]
    if method == "等额本金":
        principal_each = principal / months
        first = principal_each + principal * monthly_rate
        last = principal_each + principal_each * monthly_rate
        total_interest = sum(
            (principal - principal_each * i) * monthly_rate for i in range(months))
        lines.append("首月月供：%s，之后每月递减约 %s，末月月供：%s"
                     % (_money(first), _money(principal_each * monthly_rate),
                        _money(last)))
    else:
        if monthly_rate == 0:
            monthly = principal / months
        else:
            factor = (1 + monthly_rate) ** months
            monthly = principal * monthly_rate * factor / (factor - 1)
        total_interest = monthly * months - principal
        lines.append("每月月供：%s（每月一样）" % _money(monthly))
    lines.append("总利息：%s" % _money(total_interest))
    lines.append("总还款：%s" % _money(principal + total_interest))
    return "\n".join(lines)
