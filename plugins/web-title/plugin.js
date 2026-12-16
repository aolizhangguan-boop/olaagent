"use strict";
// 网页标题抓取插件。需要联网。
const TOOLS = [
    {
        "name": "web_title",
        "description": "抓取网页标题与简介",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "网页地址，如 https://example.com"
                }
            },
            "required": [
                "url"
            ]
        }
    }
];
function decodeEntities(s) {
  return s.replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&");
}
function meta(text, key) {
  const pats = [
    new RegExp('<meta[^>]+(?:name|property)=["\']' + key + '["\'][^>]+content=["\']([^"\']*)["\']', "i"),
    new RegExp('<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:name|property)=["\']' + key + '["\']', "i"),
  ];
  for (const p of pats) {
    const m = p.exec(text);
    if (m) return decodeEntities(m[1]).trim();
  }
  return "";
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "web_title") return "未知工具：" + name;
  let url = String(args.url || "").trim();
  if (!url) return "请给我网页地址，如 https://example.com。";
  if (!/^https?:\/\//.test(url)) url = "https://" + url;
  let resp, text;
  try {
    resp = await fetch(url, { headers: {
      "User-Agent": "Mozilla/5.0 (compatible; OlaAgent/1.0)" } });
    text = (await resp.text()).slice(0, 512 * 1024);
  } catch (e) {
    return "抓取失败（需要联网，可能是地址不对或网站拒绝访问）：" + e.message;
  }
  const m = /<title[^>]*>([\s\S]*?)<\/title>/i.exec(text);
  const title = m ? decodeEntities(m[1].replace(/\s+/g, " ")).trim() : "";
  const desc = meta(text, "description") || meta(text, "og:description");
  const lines = ["网址：" + (resp.url || url) + "（状态码 " + resp.status + "）",
    "标题：" + (title || "（页面没有标题）")];
  if (desc) lines.push("简介：" + desc);
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
