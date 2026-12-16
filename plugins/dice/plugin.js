"use strict";
// 骰子插件。离线可用。
const TOOLS = [
    {
        "name": "dice_roll",
        "description": "掷骰子并给出每颗点数与总和",
        "parameters": {
            "type": "object",
            "properties": {
                "notation": {
                    "type": "string",
                    "description": "骰子写法，如 1d6、2d6+3、3d20-1（优先于 count/sides）"
                },
                "count": {
                    "type": "integer",
                    "description": "骰子个数，默认 1"
                },
                "sides": {
                    "type": "integer",
                    "description": "每颗面数，默认 6"
                }
            },
            "required": []
        }
    }
];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "dice_roll") return "未知工具：" + name;
  const notation = String(args.notation || "").trim().toLowerCase().replace(/\s/g, "");
  let count, sides, bonus = 0;
  if (notation) {
    const m = /^(\d*)d(\d+)([+-]\d+)?$/.exec(notation);
    if (!m) return "骰子写法看不懂：" + notation + "（例子：1d6、2d6+3、3d20-1）";
    count = parseInt(m[1] || "1", 10);
    sides = parseInt(m[2], 10);
    bonus = parseInt(m[3] || "0", 10);
  } else {
    count = parseInt(args.count, 10) || 1;
    sides = parseInt(args.sides, 10) || 6;
  }
  if (count < 1 || count > 100) return "骰子个数要在 1~100 之间。";
  if (sides < 2 || sides > 1000) return "骰子面数要在 2~1000 之间。";
  const rolls = Array.from({ length: count },
    () => 1 + Math.floor(Math.random() * sides));
  const total = rolls.reduce((a, b) => a + b, 0) + bonus;
  const label = count + "d" + sides + (bonus ? (bonus > 0 ? "+" + bonus : bonus) : "");
  return "🎲 " + label + " 掷出：" + rolls.join(" + ") +
    (bonus ? " " + (bonus > 0 ? "+" + bonus : bonus) : "") + "，总和 " + total;
}
module.exports = { tools: TOOLS, callTool };
