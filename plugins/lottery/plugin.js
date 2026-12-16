"use strict";
// 随机抽奖插件。离线可用。
const TOOLS = [
    {
        "name": "lottery_draw",
        "description": "从名单中随机抽取",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "string",
                    "description": "候选名单，用逗号/顿号/换行分隔，如 张三,李四,王五"
                },
                "count": {
                    "type": "integer",
                    "description": "抽取个数，默认 1"
                }
            },
            "required": [
                "items"
            ]
        }
    },
    {
        "name": "lottery_numbers",
        "description": "在数字范围内随机抽号",
        "parameters": {
            "type": "object",
            "properties": {
                "min": {
                    "type": "integer",
                    "description": "最小值，默认 1"
                },
                "max": {
                    "type": "integer",
                    "description": "最大值，默认 100"
                },
                "count": {
                    "type": "integer",
                    "description": "抽取个数，默认 1"
                },
                "unique": {
                    "type": "boolean",
                    "description": "是否不重复，默认 true"
                }
            },
            "required": []
        }
    }
];
function intOr(v, dflt) {
  const n = parseInt(v, 10);
  return isNaN(n) ? dflt : n;
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name === "lottery_draw") {
    let items;
    if (Array.isArray(args.items))
      items = args.items.map(x => String(x).trim()).filter(Boolean);
    else
      items = String(args.items || "").split(/[,，、;；\n]+/)
        .map(x => x.trim()).filter(Boolean);
    if (!items.length) return "请给我候选名单，如：张三,李四,王五。";
    const count = Math.max(1, intOr(args.count, 1));
    let picked, note;
    if (count <= items.length) {
      const pool = items.slice();
      picked = [];
      for (let i = 0; i < count; i++)
        picked.push(pool.splice(Math.floor(Math.random() * pool.length), 1)[0]);
      note = "（共 " + items.length + " 个候选，不重复抽取）";
    } else {
      picked = Array.from({ length: count },
        () => items[Math.floor(Math.random() * items.length)]);
      note = "（候选只有 " + items.length + " 个，抽取数超过候选数，允许重复）";
    }
    return "🎉 抽奖结果：" + picked.join("、") + " " + note;
  }
  if (name === "lottery_numbers") {
    let lo = intOr(args.min, 1), hi = intOr(args.max, 100);
    if (hi < lo) { const t = lo; lo = hi; hi = t; }
    const count = Math.max(1, intOr(args.count, 1));
    const unique = args.unique !== false;
    let picked;
    if (unique && count <= hi - lo + 1) {
      const pool = [];
      for (let i = lo; i <= hi; i++) pool.push(i);
      picked = [];
      for (let i = 0; i < count; i++)
        picked.push(pool.splice(Math.floor(Math.random() * pool.length), 1)[0]);
      picked.sort((a, b) => a - b);
    } else {
      picked = Array.from({ length: count },
        () => lo + Math.floor(Math.random() * (hi - lo + 1)));
    }
    return "🎲 在 " + lo + "~" + hi + " 之间抽到：" + picked.join("、");
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
