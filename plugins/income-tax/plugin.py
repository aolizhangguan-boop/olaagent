# -*- coding: utf-8 -*-
"""个税计算插件。离线可用。"""
TOOLS = [
    {
        "name": "income_tax_calc",
        "description": "估算工资个税（按全年综合所得）",
        "parameters": {
            "type": "object",
            "properties": {
                "monthly_salary": {
                    "type": "number",
                    "description": "税前月薪（元），如 15000"
                },
                "monthly_deductions": {
                    "type": "number",
                    "description": "可选，每月专项附加扣除+社保公积金个人缴纳合计（元），默认 0"
                }
            },
            "required": [
                "monthly_salary"
            ]
        }
    }
]
# 全年应纳税所得额 -> (税率, 速算扣除数)，综合所得七级累进
_BRACKETS = [(36000, 0.03, 0), (144000, 0.10, 2520), (300000, 0.20, 16920),
             (420000, 0.25, 31920), (660000, 0.30, 52920),
             (960000, 0.35, 85920), (float("inf"), 0.45, 181920)]


def call_tool(name, args, ctx):
    args = args or {}
    if name != "income_tax_calc":
        return "未知工具：%s" % name
    try:
        salary = float(args.get("monthly_salary"))
        deductions = float(args.get("monthly_deductions") or 0)
    except (TypeError, ValueError):
        return "请给我税前月薪，如月薪 15000。"
    if salary < 0 or deductions < 0:
        return "月薪和扣除额不能为负。"
    # 基本减除费用 5000 元/月（6 万元/年）
    taxable_year = max(0.0, (salary - 5000 - deductions) * 12)
    rate, quick = next((r, q) for limit, r, q in _BRACKETS if taxable_year <= limit)
    tax_year = max(0.0, taxable_year * rate - quick)
    lines = ["税前月薪 %.2f 元，每月扣除（专项附加+社保公积金个人部分）%.2f 元"
             % (salary, deductions),
             "全年应纳税所得额：%.2f 元" % taxable_year]
    if taxable_year == 0:
        lines.append("不用交个税 🎉")
    else:
        lines.append("适用税率：%d%%（速算扣除数 %.0f 元）" % (rate * 100, quick))
        lines.append("全年个税约：%.2f 元，月均约 %.2f 元"
                     % (tax_year, tax_year / 12))
        lines.append("税后月薪约：%.2f 元（未再扣社保公积金个人缴纳部分）"
                     % (salary - tax_year / 12))
    lines.append("注：按全年综合所得估算，实际以汇算清缴为准；年终奖单独计税未包含。")
    return "\n".join(lines)
