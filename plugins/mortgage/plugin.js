"use strict";
// 房贷计算插件。离线可用。
const TOOLS = [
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
];
function money(v) { return v.toFixed(2) + " 元"; }
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "mortgage_calc") return "未知工具：" + name;
  let principal;
  if (args.principal_wan !== undefined && args.principal_wan !== null &&
      args.principal_wan !== "")
    principal = parseFloat(args.principal_wan) * 10000;
  else
    principal = parseFloat(args.principal_yuan);
  const rate = parseFloat(args.annual_rate) / 100;
  const years = parseInt(args.years, 10);
  if (isNaN(principal) || isNaN(rate) || isNaN(years))
    return "请给我贷款金额、年利率和年限，如贷 100 万、年利率 4.1%、30 年。";
  if (principal <= 0 || rate < 0 || years < 1 || years > 50)
    return "贷款金额要大于 0，年限在 1~50 年之间，利率不能为负。";
  const method = String(args.method || "等额本息").trim() || "等额本息";
  const months = years * 12;
  const monthlyRate = rate / 12;
  const lines = ["贷款 " + (principal / 10000).toFixed(2) + " 万元，年利率 " +
    (rate * 100).toFixed(2) + "%， " + years + " 年（" + months + " 期），" + method];
  let totalInterest;
  if (method === "等额本金") {
    const principalEach = principal / months;
    const first = principalEach + principal * monthlyRate;
    const last = principalEach + principalEach * monthlyRate;
    totalInterest = 0;
    for (let i = 0; i < months; i++)
      totalInterest += (principal - principalEach * i) * monthlyRate;
    lines.push("首月月供：" + money(first) + "，之后每月递减约 " +
      money(principalEach * monthlyRate) + "，末月月供：" + money(last));
  } else {
    let monthly;
    if (monthlyRate === 0) monthly = principal / months;
    else {
      const factor = Math.pow(1 + monthlyRate, months);
      monthly = principal * monthlyRate * factor / (factor - 1);
    }
    totalInterest = monthly * months - principal;
    lines.push("每月月供：" + money(monthly) + "（每月一样）");
  }
  lines.push("总利息：" + money(totalInterest));
  lines.push("总还款：" + money(principal + totalInterest));
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
