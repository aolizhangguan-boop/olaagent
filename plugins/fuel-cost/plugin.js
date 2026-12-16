"use strict";
// 油耗计算插件。离线可用。
const TOOLS = [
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
];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "fuel_cost_calc") return "未知工具：" + name;
  const distance = parseFloat(args.distance_km);
  const consumption = parseFloat(args.consumption);
  const price = parseFloat(args.fuel_price);
  const people = parseInt(args.people, 10) || 1;
  if (isNaN(distance) || isNaN(consumption) || isNaN(price))
    return "请给我里程（公里）、百公里油耗（升）和油价（元/升）。";
  if (distance <= 0 || consumption <= 0 || price <= 0 || people < 1)
    return "里程、油耗、油价都要大于 0，分摊人数至少 1。";
  const liters = distance * consumption / 100;
  const cost = liters * price;
  const lines = [
    "里程 " + distance.toFixed(0) + " 公里，百公里油耗 " + consumption.toFixed(1) +
      " 升，油价 " + price.toFixed(2) + " 元/升",
    "预计耗油：" + liters.toFixed(2) + " 升",
    "油费约：" + cost.toFixed(2) + " 元（每公里 " + (cost / distance).toFixed(2) + " 元）",
  ];
  if (people > 1)
    lines.push(people + " 人分摊，每人 " + (cost / people).toFixed(2) + " 元");
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
