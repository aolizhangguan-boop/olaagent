"use strict";
// 笔记插件：数据存在 ctx.plugin_data_dir/notes.json。
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const TOOLS = [
  { name: "note_add", description: "保存一条笔记",
    parameters: { type: "object",
      properties: { title: { type: "string" }, content: { type: "string" } },
      required: ["content"] } },
  { name: "note_list", description: "列出所有笔记标题",
    parameters: { type: "object", properties: {}, required: [] } },
  { name: "note_search", description: "按关键词搜索笔记",
    parameters: { type: "object", properties: { keyword: { type: "string" } },
      required: ["keyword"] } },
  { name: "note_delete", description: "删除一条笔记",
    parameters: { type: "object", properties: { id: { type: "string" } },
      required: ["id"] } },
];
function file(ctx) { return path.join(ctx.plugin_data_dir, "notes.json"); }
function load(ctx) {
  try { return JSON.parse(fs.readFileSync(file(ctx), "utf8")); } catch (_) { return []; }
}
function save(ctx, notes) {
  fs.mkdirSync(ctx.plugin_data_dir, { recursive: true });
  fs.writeFileSync(file(ctx), JSON.stringify(notes, null, 2), "utf8");
}
async function callTool(name, args, ctx) {
  args = args || {};
  let notes = load(ctx);
  if (name === "note_add") {
    const content = String(args.content || "").trim();
    if (!content) return "笔记内容是空的。";
    const title = String(args.title || "").trim() || content.slice(0, 20);
    const note = { id: crypto.randomBytes(3).toString("hex"), title, content,
      created_at: Date.now() / 1000 };
    notes.push(note); save(ctx, notes);
    return "笔记已保存 [" + note.id + "] " + title;
  }
  if (name === "note_list") {
    if (!notes.length) return "还没有笔记。";
    return "共 " + notes.length + " 条笔记：\n" + notes.map(n => {
      const d = new Date(n.created_at * 1000);
      const when = String(d.getMonth() + 1).padStart(2, "0") + "-" +
        String(d.getDate()).padStart(2, "0") + " " +
        String(d.getHours()).padStart(2, "0") + ":" +
        String(d.getMinutes()).padStart(2, "0");
      return "[" + n.id + "] " + n.title + "（" + when + "）";
    }).join("\n");
  }
  if (name === "note_search") {
    const kw = String(args.keyword || "").trim();
    const hits = notes.filter(n => n.title.includes(kw) || n.content.includes(kw));
    if (!hits.length) return "没找到包含「" + kw + "」的笔记。";
    return hits.map(n => "[" + n.id + "] " + n.title + "\n" + n.content).join("\n\n");
  }
  if (name === "note_delete") {
    const key = String(args.id || "").trim();
    const hit = notes.find(n => n.id === key || n.title === key);
    if (!hit) return "没找到这条笔记：" + key;
    notes = notes.filter(n => n.id !== hit.id); save(ctx, notes);
    return "已删除笔记：" + hit.title;
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
