"use strict";
// 世界时钟插件。离线可用。
const TOOLS = [
    {
        "name": "world_clock",
        "description": "查询城市当前时间，不填则列出全部城市",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "可选，城市名，如 纽约、伦敦、东京"
                }
            },
            "required": []
        }
    }
];
const CITIES = {"北京": "Asia/Shanghai", "上海": "Asia/Shanghai", "东京": "Asia/Tokyo", "首尔": "Asia/Seoul", "新加坡": "Asia/Singapore", "曼谷": "Asia/Bangkok", "孟买": "Asia/Kolkata", "迪拜": "Asia/Dubai", "莫斯科": "Europe/Moscow", "柏林": "Europe/Berlin", "巴黎": "Europe/Paris", "伦敦": "Europe/London", "纽约": "America/New_York", "芝加哥": "America/Chicago", "洛杉矶": "America/Los_Angeles", "悉尼": "Australia/Sydney", "奥克兰": "Pacific/Auckland"};
function line(city) {
  try {
    const text = new Intl.DateTimeFormat("zh-CN", {
      timeZone: CITIES[city], year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false, weekday: "short",
    }).format(new Date());
    return city + "：" + text;
  } catch (_) {
    return city + "：时区数据不可用";
  }
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "world_clock") return "未知工具：" + name;
  const city = String(args.city || "").trim();
  if (city) {
    if (!CITIES[city])
      return "暂时不支持「" + city + "」，支持的城市：" + Object.keys(CITIES).join("、");
    return line(city);
  }
  return "世界时钟：\n" + Object.keys(CITIES).map(line).join("\n");
}
module.exports = { tools: TOOLS, callTool };
