"use strict";
// 节假日查询插件。离线可用。
const TOOLS = [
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
];
const DATA = {
  2025: [["01-01", "元旦"], ["01-29", "春节（农历正月初一）"],
    ["04-04", "清明节"], ["05-01", "劳动节"],
    ["05-31", "端午节（农历五月初五）"], ["10-01", "国庆节"],
    ["10-06", "中秋节（农历八月十五）"]],
  2026: [["01-01", "元旦"], ["02-17", "春节（农历正月初一）"],
    ["04-05", "清明节"], ["05-01", "劳动节"],
    ["06-19", "端午节（农历五月初五）"],
    ["09-25", "中秋节（农历八月十五）"], ["10-01", "国庆节"]],
};
const FIXED = [["01-01", "元旦"], ["05-01", "劳动节"], ["10-01", "国庆节"]];
const WEEK = ["日", "一", "二", "三", "四", "五", "六"];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "holidays_query") return "未知工具：" + name;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  let year = parseInt(args.year, 10);
  if (isNaN(year)) year = today.getFullYear();
  let month = parseInt(args.month, 10);
  if (isNaN(month)) month = null;
  let items = DATA[year];
  let note = "";
  if (!items) {
    items = FIXED;
    note = "\n注：" + year + " 年只内置了日期固定的节日（元旦/劳动节/国庆节），" +
      "春节/清明/端午/中秋按农历/节气推算，未内置。";
  }
  const lines = [year + " 年中国法定节假日" + (month ? "（" + month + " 月）" : "") + "："];
  let shown = 0;
  for (const [md, label] of items) {
    const m = +md.slice(0, 2), d = +md.slice(3);
    if (month && m !== month) continue;
    const day = new Date(year, m - 1, d);
    const delta = Math.round((day - today) / 86400000);
    const tail = delta === 0 ? "（今天）" :
      delta > 0 ? "（还有 " + delta + " 天）" : "（已过）";
    lines.push(year + "-" + md + " 周" + WEEK[day.getDay()] + " " + label + " " + tail);
    shown++;
  }
  if (!shown) lines.push("这个月没有法定节假日。");
  lines.push("法定节假日共 11 天（春节/国庆各 3 天，其余各 1 天）；" +
    "具体放假和调休安排以国务院当年通知为准。" + note);
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
