"use strict";
// IP查询插件。需要联网。
const TOOLS = [
    {
        "name": "ip_lookup",
        "description": "查询 IP 归属地，不填则查本机出口 IP",
        "parameters": {
            "type": "object",
            "properties": {
                "ip": {
                    "type": "string",
                    "description": "可选，要查的 IP 或域名，如 8.8.8.8；不填查自己"
                }
            },
            "required": []
        }
    }
];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "ip_lookup") return "未知工具：" + name;
  const ip = String(args.ip || "").trim();
  const url = "http://ip-api.com/json/" + encodeURIComponent(ip) +
    "?lang=zh-CN&fields=status,message,country,regionName,city,zip,lat,lon,timezone,isp,org,as,query";
  let data;
  try {
    const resp = await fetch(url, { headers: { "User-Agent": "OlaAgent/1.0" } });
    data = await resp.json();
  } catch (e) {
    return "IP 查询失败（需要联网，可能是网络问题）：" + e.message;
  }
  if (data.status !== "success")
    return "查不到这个 IP「" + (ip || "本机") + "」：" + (data.message || "未知原因");
  const lines = [
    "IP：" + (data.query || ip),
    "归属地：" + [data.country, data.regionName, data.city, data.zip]
      .filter(Boolean).join(" "),
    "运营商：" + (data.isp || "") +
      (data.org && data.org !== data.isp ? "（" + data.org + "）" : ""),
    "时区：" + (data.timezone || "") + "，经纬度：" +
      (data.lat != null ? data.lat : "?") + ", " + (data.lon != null ? data.lon : "?"),
  ];
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
