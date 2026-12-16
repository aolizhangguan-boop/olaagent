# -*- coding: utf-8 -*-
"""BMI计算插件。离线可用。"""
TOOLS = [
    {
        "name": "bmi_calc",
        "description": "计算 BMI 与健康体重范围",
        "parameters": {
            "type": "object",
            "properties": {
                "height_cm": {
                    "type": "number",
                    "description": "身高（厘米），如 170；填 1.7 会自动按米理解"
                },
                "weight_kg": {
                    "type": "number",
                    "description": "体重（公斤），如 65"
                }
            },
            "required": [
                "height_cm",
                "weight_kg"
            ]
        }
    }
]
def call_tool(name, args, ctx):
    args = args or {}
    if name != "bmi_calc":
        return "未知工具：%s" % name
    try:
        height = float(args.get("height_cm"))
        weight = float(args.get("weight_kg"))
    except (TypeError, ValueError):
        return "请给我身高（厘米）和体重（公斤），如身高 170、体重 65。"
    if height <= 3:  # 按米填的
        height *= 100
    if not (50 <= height <= 260) or not (10 <= weight <= 500):
        return "身高或体重看起来不对：身高请用厘米（如 170），体重请用公斤（如 65）。"
    h_m = height / 100
    bmi = weight / (h_m * h_m)
    if bmi < 18.5:
        level, advice = "偏瘦", "可以适当增重，注意营养均衡。"
    elif bmi < 24:
        level, advice = "正常", "保持得不错，继续保持规律运动和饮食。"
    elif bmi < 28:
        level, advice = "超重", "建议控制饮食、增加运动，慢慢减下来。"
    else:
        level, advice = "肥胖", "建议认真减重，必要时咨询医生。"
    low, high = 18.5 * h_m * h_m, 24 * h_m * h_m
    return ("身高 %.0f cm，体重 %.1f kg\nBMI = %.1f（%s，中国标准）\n"
            "健康体重范围：%.1f ~ %.1f kg\n%s"
            % (height, weight, bmi, level, low, high, advice))
