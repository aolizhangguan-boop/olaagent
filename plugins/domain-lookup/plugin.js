"use strict";
// 域名查询插件。需要联网。
const TOOLS = [
    {
        "name": "domain_lookup",
        "description": "查询域名的 DNS 解析记录",
        "parameters": {
            "type": "object",
            "properties": {
                "domain": {
                    "type": "string",
                    "description": "域名，如 example.com"
                }
            },
            "required": [
                "domain"
            ]
        }
    }
];
const dns = require("dns").promises;
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "domain_lookup") return "未知工具：" + name;
  let domain = String(args.domain || "").trim().toLowerCase()
    .replace(/^https?:\/\//, "").split("/")[0].replace(/^\.+|\.+$/g, "");
  if (!domain || !domain.includes("."))
    return "请给我要查的域名，如 example.com。";
  const jobs = [
    ["A", () => dns.resolve4(domain)],
    ["AAAA", () => dns.resolve6(domain)],
    ["CNAME", () => dns.resolveCname(domain)],
    ["MX", async () => (await dns.resolveMx(domain))
      .map(m => m.exchange + "（优先级 " + m.priority + "）")],
    ["NS", () => dns.resolveNs(domain)],
    ["TXT", async () => (await dns.resolveTxt(domain)).map(t => t.join(""))],
  ];
  const lines = ["域名 " + domain + " 的 DNS 记录："];
  let got = false;
  for (const [type, fn] of jobs) {
    try {
      const records = await fn();
      if (records && records.length) {
        got = true;
        lines.push(type + "：" + records.join("；"));
      }
    } catch (_) { /* 该类型无记录 */ }
  }
  if (!got)
    return "没查到 " + domain + " 的 DNS 记录（域名可能不存在，或当前网络无法访问 DNS，本工具需网络）。";
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
