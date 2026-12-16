"use strict";
// 个税计算插件。离线可用。
const TOOLS = [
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
];
const BRACKETS = [[36000, 0.03, 0], [144000, 0.10, 2520], [300000, 0.20, 16920],
  [420000, 0.25, 31920], [660000, 0.30, 52920], [960000, 0.35, 85920],
  [Infinity, 0.45, 181920]];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "income_tax_calc") return "未知工具：" + name;
  const salary = parseFloat(args.monthly_salary);
  const deductions = parseFloat(args.monthly_deductions) || 0;
  if (isNaN(salary)) return "请给我税前月薪，如月薪 15000。";
  if (salary < 0 || deductions < 0) return "月薪和扣除额不能为负。";
  const taxableYear = Math.max(0, (salary - 5000 - deductions) * 12);
  const found = BRACKETS.find(b => taxableYear <= b[0]);
  const rate = found[1], quick = found[2];
  const taxYear = Math.max(0, taxableYear * rate - quick);
  const lines = [
    "税前月薪 " + salary.toFixed(2) + " 元，每月扣除（专项附加+社保公积金个人部分）" +
      deductions.toFixed(2) + " 元",
    "全年应纳税所得额：" + taxableYear.toFixed(2) + " 元",
  ];
  if (taxableYear === 0) {
    lines.push("不用交个税 🎉");
  } else {
    lines.push("适用税率：" + Math.round(rate * 100) + "%（速算扣除数 " + quick + " 元）");
    lines.push("全年个税约：" + taxYear.toFixed(2) + " 元，月均约 " +
      (taxYear / 12).toFixed(2) + " 元");
    lines.push("税后月薪约：" + (salary - taxYear / 12).toFixed(2) +
      " 元（未再扣社保公积金个人缴纳部分）");
  }
  lines.push("注：按全年综合所得估算，实际以汇算清缴为准；年终奖单独计税未包含。");
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
