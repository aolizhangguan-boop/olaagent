"use strict";
// Markdown转HTML插件。离线可用。
const TOOLS = [
    {
        "name": "md_to_html",
        "description": "把 Markdown 转成 HTML",
        "parameters": {
            "type": "object",
            "properties": {
                "markdown": {
                    "type": "string",
                    "description": "Markdown 文本"
                }
            },
            "required": [
                "markdown"
            ]
        }
    }
];
function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
function inline(text) {
  const codes = [];
  text = escapeHtml(text);
  text = text.replace(/`([^`]+)`/g, (_, c) => {
    codes.push("<code>" + c + "</code>");
    return "\x00" + (codes.length - 1) + "\x00";
  });
  text = text.replace(/!\[([^\]]*)\]\((https?:\/\/[^)\s]+)\)/g,
    '<img src="$2" alt="$1">');
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+|mailto:[^)\s]+)\)/g,
    '<a href="$2">$1</a>');
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, "<em>$1</em>");
  text = text.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return text.replace(/\x00(\d+)\x00/g, (_, i) => codes[+i]);
}
function convert(md) {
  const out = [], lines = md.split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      i++;
      const buf = [];
      while (i < lines.length && !lines[i].trim().startsWith("```"))
        buf.push(lines[i++]);
      i++;
      out.push("<pre><code>" + escapeHtml(buf.join("\n")) + "</code></pre>");
      continue;
    }
    let m = /^(#{1,6})\s+(.*)$/.exec(line);
    if (m) {
      out.push("<h" + m[1].length + ">" + inline(m[2].trim()) +
        "</h" + m[1].length + ">");
      i++;
      continue;
    }
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { out.push("<hr>"); i++; continue; }
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i]))
        items.push("<li>" + inline(lines[i++].replace(/^\s*[-*+]\s+/, "").trim()) + "</li>");
      out.push("<ul>\n" + items.join("\n") + "\n</ul>");
      continue;
    }
    if (/^\s*\d+[.、)]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.、)]\s+/.test(lines[i]))
        items.push("<li>" + inline(lines[i++].replace(/^\s*\d+[.、)]\s+/, "").trim()) + "</li>");
      out.push("<ol>\n" + items.join("\n") + "\n</ol>");
      continue;
    }
    if (line.trim().startsWith(">")) {
      const buf = [];
      while (i < lines.length && lines[i].trim().startsWith(">"))
        buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push("<blockquote>" + inline(buf.join(" ").trim()) + "</blockquote>");
      continue;
    }
    if (!line.trim()) { i++; continue; }
    const buf = [line.trim()];
    i++;
    while (i < lines.length && lines[i].trim() &&
      !/^(#{1,6}\s|```|\s*[-*+]\s|\s*\d+[.、)]\s|>)/.test(lines[i]))
      buf.push(lines[i++].trim());
    out.push("<p>" + inline(buf.join(" ")) + "</p>");
  }
  return out.join("\n");
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "md_to_html") return "未知工具：" + name;
  const md = String(args.markdown || "");
  if (!md.trim()) return "请给我要转换的 Markdown 文本。";
  return convert(md);
}
module.exports = { tools: TOOLS, callTool };
