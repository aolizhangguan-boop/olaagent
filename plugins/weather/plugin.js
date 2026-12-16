"use strict";
// 天气查询插件：Open-Meteo 免费接口，无需 Key。
const https = require("https");
const TOOLS = [{
  name: "weather_query",
  description: "查询城市实时天气与未来3天预报",
  parameters: { type: "object",
    properties: { city: { type: "string", description: "城市名，如 北京" } },
    required: ["city"] },
}];
const CODES = {0:"晴",1:"多云",2:"多云",3:"阴",45:"雾",48:"雾凇",51:"毛毛雨",53:"毛毛雨",55:"毛毛雨",56:"冻雨",57:"冻雨",61:"小雨",63:"中雨",65:"大雨",66:"冻雨",67:"冻雨",71:"小雪",73:"中雪",75:"大雪",77:"雪粒",80:"阵雨",81:"阵雨",82:"暴雨",85:"阵雪",86:"阵雪",95:"雷阵雨",96:"雷阵雨伴冰雹",99:"雷阵雨伴冰雹"};
function getJson(url) {
  return new Promise((resolve, reject) => {
    https.get(url, { headers: { "User-Agent": "OlaAgent/1.0" } }, (resp) => {
      let body = "";
      resp.on("data", (c) => body += c);
      resp.on("end", () => { try { resolve(JSON.parse(body)); } catch (e) { reject(e); } });
    }).on("error", reject);
  });
}
async function weatherQuery(args) {
  const city = String(args.city || "").trim();
  if (!city) return "请告诉我要查哪个城市的天气。";
  let geo, fc;
  try {
    geo = await getJson("https://geocoding-api.open-meteo.com/v1/search?name=" +
      encodeURIComponent(city) + "&count=1&language=zh&format=json");
    const results = geo.results || [];
    if (!results.length) return "没找到城市「" + city + "」，换个写法试试（比如加上市/区）。";
    var place = results[0];
    fc = await getJson("https://api.open-meteo.com/v1/forecast?latitude=" + place.latitude +
      "&longitude=" + place.longitude +
      "&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m" +
      "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max" +
      "&timezone=auto&forecast_days=3");
  } catch (e) { return "天气查询失败（可能是网络问题）：" + e.message; }
  const cur = fc.current || {};
  const lines = [(place.name || city) + (place.admin1 ? "（" + place.admin1 + "）" : "") +
    " 现在：" + (CODES[cur.weather_code] || "未知天气") + "，" +
    Math.round(cur.temperature_2m) + "°C（体感 " + Math.round(cur.apparent_temperature) +
    "°C），湿度 " + cur.relative_humidity_2m + "%，风速 " +
    Math.round(cur.wind_speed_10m) + " km/h"];
  const daily = fc.daily || {};
  (daily.time || []).forEach((day, i) => {
    lines.push(day + "：" + (CODES[daily.weather_code[i]] || "未知") + "，" +
      Math.round(daily.temperature_2m_min[i]) + "~" +
      Math.round(daily.temperature_2m_max[i]) + "°C，降水概率 " +
      daily.precipitation_probability_max[i] + "%");
  });
  return lines.join("\n");
}
async function callTool(name, args, ctx) {
  if (name === "weather_query") return weatherQuery(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
