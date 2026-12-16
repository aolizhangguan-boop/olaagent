"use strict";
// 文本统计插件：中英文字数/词数/句数/段落/阅读时长/高频词，纯本地。
const TOOLS = [{
  name: "text_stats",
  description: "统计一段文本的字数/词数/句数/段落/阅读时长/高频词，中英文都支持",
  parameters: { type: "object",
    properties: { text: { type: "string" } }, required: ["text"] },
}];
const STOP = new Set("的了是我在和与就都而及或一个没有我们你们他们她它这那有不人也到说要去你会着看好自己之");
function topCounts(items, n) {
  const counts = new Map();
  for (const item of items) counts.set(item, (counts.get(item) || 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, n);
}
function textStats(args) {
  const text = String(args.text || "");
  if (!text.trim()) return "请给我要统计的文本。";
  const total = [...text].length;
  const noSpace = [...text.replace(/\s/g, "")].length;
  const cjk = text.match(/[㐀-鿿豈-﫿]/g) || [];
  const words = text.match(/[A-Za-z]+(?:'[A-Za-z]+)?/g) || [];
  const numbers = text.match(/\d+(?:\.\d+)?/g) || [];
  const sentences = text.split(/[。！？!?…]+|\.(?=\s|$)/)
    .filter((s) => s.trim()).length;
  const paragraphs = text.trim().split(/\n\s*\n/)
    .filter((p) => p.trim()).length;
  const lines = text.split("\n").length;
  // 阅读时长估算：中文约 400 字/分钟，英文约 200 词/分钟
  const minutes = cjk.length / 400 + words.length / 200;
  const readTime = minutes < 1 ? "不到 1 分钟"
    : minutes < 60 ? "约 " + minutes.toFixed(1) + " 分钟"
    : "约 " + (minutes / 60).toFixed(1) + " 小时";
  const out = [
    "文本统计：",
    "- 总字符数：" + total + "（不含空白 " + noSpace + "）",
    "- 中文字数：" + cjk.length,
    "- 英文词数：" + words.length,
    "- 数字个数：" + numbers.length,
    "- 句数：" + sentences + "，段落数：" + paragraphs + "，行数：" + lines,
    "- 预估阅读时长：" + readTime + "（中文 400 字/分钟、英文 200 词/分钟估算）",
  ];
  const topEn = topCounts(words.map((w) => w.toLowerCase()), 5)
    .filter(([, n]) => n > 1);
  if (topEn.length)
    out.push("- 英文高频词：" + topEn.map(([w, n]) => w + "×" + n).join("、"));
  const topZh = topCounts(cjk.filter((c) => !STOP.has(c)), 5)
    .filter(([, n]) => n > 1);
  if (topZh.length)
    out.push("- 中文高频字：" + topZh.map(([c, n]) => c + "×" + n).join("、"));
  return out.join("\n");
}
async function callTool(name, args, ctx) {
  if (name === "text_stats") return textStats(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
