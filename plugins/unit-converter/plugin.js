"use strict";
// 单位换算插件：纯本地计算，支持中文单位名。
const TOOLS = [{
  name: "unit_convert",
  description: "单位换算：长度/重量/温度/时间/数据/面积/体积/速度",
  parameters: { type: "object",
    properties: { value: { type: "number" }, from: { type: "string" },
      to: { type: "string" } },
    required: ["value", "from", "to"] },
}];
const UNITS = {
  "长度": {"毫米":0.001,"mm":0.001,"厘米":0.01,"cm":0.01,"米":1,"m":1,"公里":1000,"千米":1000,"km":1000,"英寸":0.0254,"in":0.0254,"英尺":0.3048,"ft":0.3048,"码":0.9144,"yd":0.9144,"英里":1609.344,"mi":1609.344,"海里":1852},
  "重量": {"克":0.001,"g":0.001,"千克":1,"公斤":1,"kg":1,"斤":0.5,"两":0.05,"吨":1000,"t":1000,"磅":0.45359237,"lb":0.45359237,"盎司":0.0283495,"oz":0.0283495},
  "时间": {"秒":1,"s":1,"分钟":60,"分":60,"min":60,"小时":3600,"h":3600,"天":86400,"日":86400,"周":604800},
  "数据": {"B":1,"字节":1,"KB":1024,"MB":1048576,"GB":1073741824,"TB":1099511627776},
  "面积": {"平方米":1,"平方厘米":0.0001,"公顷":10000,"亩":2000/3,"平方公里":1e6,"平方英尺":0.092903},
  "体积": {"毫升":0.001,"ml":0.001,"升":1,"L":1,"立方米":1000,"加仑":3.78541},
  "速度": {"米/秒":1,"m/s":1,"公里/小时":1/3.6,"km/h":1/3.6,"英里/小时":0.44704,"mph":0.44704,"节":0.514444},
};
const TEMP = {"摄氏度":"c","°c":"c","c":"c","华氏度":"f","°f":"f","f":"f","开尔文":"k","k":"k"};
function find(unit) {
  for (const [cat, table] of Object.entries(UNITS)) {
    if (unit in table) return [cat, table[unit]];
  }
  return [null, null];
}
function fmt(n) { return String(Math.round(n * 1e6) / 1e6); }
function unitConvert(args) {
  const value = Number(args.value);
  const src = String(args.from || "").trim();
  const dst = String(args.to || "").trim();
  if (TEMP[src.toLowerCase()] && TEMP[dst.toLowerCase()]) {
    const s = TEMP[src.toLowerCase()], d = TEMP[dst.toLowerCase()];
    const celsius = s === "c" ? value : s === "f" ? (value - 32) * 5 / 9 : value - 273.15;
    const result = d === "c" ? celsius : d === "f" ? celsius * 9 / 5 + 32 : celsius + 273.15;
    return value + " " + src + " = " + fmt(result) + " " + dst;
  }
  const [catS, fS] = find(src);
  const [catD, fD] = find(dst);
  if (!catS || !catD) {
    const known = [...new Set(Object.values(UNITS).flatMap(t => Object.keys(t)))].sort().join("、");
    return "不认识这个单位（" + src + " -> " + dst + "）。支持：" + known + "、摄氏度/华氏度/开尔文";
  }
  if (catS !== catD) return src + " 是" + catS + "单位，" + dst + " 是" + catD + "单位，不能互转。";
  return value + " " + src + " = " + fmt(value * fS / fD) + " " + dst;
}
async function callTool(name, args, ctx) {
  if (name === "unit_convert") return unitConvert(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
