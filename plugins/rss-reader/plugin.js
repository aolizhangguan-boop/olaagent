"use strict";
// RSS阅读插件。需要联网。
const TOOLS = [
    {
        "name": "rss_read",
        "description": "读取 RSS/Atom 订阅源的最新条目",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "订阅源地址，如 https://example.com/feed.xml"
                },
                "count": {
                    "type": "integer",
                    "description": "返回条数，默认 5，最多 20"
                }
            },
            "required": [
                "url"
            ]
        }
    }
];
function decodeEntities(s) {
  return s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&").trim();
}
function tagText(block, tag) {
  const m = new RegExp("<" + tag + "(?:\\s[^>]*)?>([\\s\\S]*?)</" + tag + ">", "i")
    .exec(block);
  return m ? decodeEntities(m[1].replace(/<[^>]+>/g, "")) : "";
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "rss_read") return "未知工具：" + name;
  let url = String(args.url || "").trim();
  if (!url) return "请给我 RSS 订阅源地址。";
  if (!/^https?:\/\//.test(url)) url = "https://" + url;
  let count = parseInt(args.count, 10);
  if (isNaN(count)) count = 5;
  count = Math.max(1, Math.min(20, count));
  let text;
  try {
    const resp = await fetch(url, { headers: { "User-Agent": "OlaAgent/1.0" } });
    text = (await resp.text()).slice(0, 2 * 1024 * 1024);
  } catch (e) {
    return "RSS 读取失败（需要联网，可能是地址不对）：" + e.message;
  }
  const blocks = text.match(/<(item|entry)(?:\s[^>]*)?>[\s\S]*?<\/\1>/gi) || [];
  if (!blocks.length) return "这个地址返回的不是有效的 RSS/Atom 订阅源，或里面没有文章条目。";
  const head = text.split(/<(item|entry)[\s>]/i)[0];
  const feedTitle = tagText(head, "title") || url;
  const lines = ["📰 " + feedTitle + "（最新 " + Math.min(count, blocks.length) + " 条）"];
  blocks.slice(0, count).forEach((block, i) => {
    const title = tagText(block, "title") || "（无标题）";
    let link = tagText(block, "link");
    if (!link) {
      const m = /<link[^>]+href=["']([^"']+)["']/i.exec(block);
      if (m) link = m[1];
    }
    const when = tagText(block, "pubDate") || tagText(block, "published") ||
      tagText(block, "updated");
    lines.push((i + 1) + ". " + title +
      (link ? "\n   " + link : "") + (when ? "\n   " + when : ""));
  });
  return lines.join("\n");
}
module.exports = { tools: TOOLS, callTool };
