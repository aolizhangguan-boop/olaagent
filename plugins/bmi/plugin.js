"use strict";
// BMI计算插件。离线可用。
const TOOLS = [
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
];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "bmi_calc") return "未知工具：" + name;
  let height = parseFloat(args.height_cm);
  const weight = parseFloat(args.weight_kg);
  if (isNaN(height) || isNaN(weight))
    return "请给我身高（厘米）和体重（公斤），如身高 170、体重 65。";
  if (height <= 3) height *= 100;
  if (height < 50 || height > 260 || weight < 10 || weight > 500)
    return "身高或体重看起来不对：身高请用厘米（如 170），体重请用公斤（如 65）。";
  const hM = height / 100;
  const bmi = weight / (hM * hM);
  let level, advice;
  if (bmi < 18.5) { level = "偏瘦"; advice = "可以适当增重，注意营养均衡。"; }
  else if (bmi < 24) { level = "正常"; advice = "保持得不错，继续保持规律运动和饮食。"; }
  else if (bmi < 28) { level = "超重"; advice = "建议控制饮食、增加运动，慢慢减下来。"; }
  else { level = "肥胖"; advice = "建议认真减重，必要时咨询医生。"; }
  const low = 18.5 * hM * hM, high = 24 * hM * hM;
  return "身高 " + height.toFixed(0) + " cm，体重 " + weight.toFixed(1) + " kg\n" +
    "BMI = " + bmi.toFixed(1) + "（" + level + "，中国标准）\n" +
    "健康体重范围：" + low.toFixed(1) + " ~ " + high.toFixed(1) + " kg\n" + advice;
}
module.exports = { tools: TOOLS, callTool };
