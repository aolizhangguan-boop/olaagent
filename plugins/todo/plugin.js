"use strict";
// 待办清单插件：数据存在 ctx.plugin_data_dir/todos.json。
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const TOOLS = [
  { name: "todo_add", description: "添加一条待办",
    parameters: { type: "object", properties: { text: { type: "string" } }, required: ["text"] } },
  { name: "todo_list", description: "查看待办清单",
    parameters: { type: "object", properties: {}, required: [] } },
  { name: "todo_done", description: "把一条待办标记完成（id 从 todo_list 看）",
    parameters: { type: "object", properties: { id: { type: "string" } }, required: ["id"] } },
  { name: "todo_remove", description: "删除一条待办",
    parameters: { type: "object", properties: { id: { type: "string" } }, required: ["id"] } },
];
function file(ctx) { return path.join(ctx.plugin_data_dir, "todos.json"); }
function load(ctx) {
  try { return JSON.parse(fs.readFileSync(file(ctx), "utf8")); } catch (_) { return []; }
}
function save(ctx, items) {
  fs.mkdirSync(ctx.plugin_data_dir, { recursive: true });
  fs.writeFileSync(file(ctx), JSON.stringify(items, null, 2), "utf8");
}
function find(items, key) {
  return items.find(i => i.id === key || i.text === key) ||
         items.find(i => key && i.text.includes(key)) || null;
}
async function callTool(name, args, ctx) {
  args = args || {};
  let items = load(ctx);
  if (name === "todo_add") {
    const text = String(args.text || "").trim();
    if (!text) return "待办内容是空的。";
    const item = { id: crypto.randomBytes(3).toString("hex"), text,
      done: false, created_at: Date.now() / 1000 };
    items.push(item); save(ctx, items);
    return "已记下待办 [" + item.id + "] " + text +
      "（共 " + items.filter(i => !i.done).length + " 条未完成）";
  }
  if (name === "todo_list") {
    if (!items.length) return "待办清单是空的。";
    return "待办清单：\n" + items.map(i =>
      (i.done ? "✓" : "○") + " [" + i.id + "] " + i.text).join("\n");
  }
  if (name === "todo_done" || name === "todo_remove") {
    const key = String(args.id || "").trim();
    const item = find(items, key);
    if (!item) return "没找到这条待办：" + key + "（先 todo_list 看看 id）";
    if (name === "todo_done") {
      item.done = true; save(ctx, items);
      return "已完成：" + item.text;
    }
    items = items.filter(i => i.id !== item.id); save(ctx, items);
    return "已删除待办：" + item.text;
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
