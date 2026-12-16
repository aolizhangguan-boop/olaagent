"use strict";
// 倒数日插件。离线可用。
const TOOLS = [
    {
        "name": "countdown_add",
        "description": "添加一个倒数日",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "日子名称，如 妈妈生日"
                },
                "date": {
                    "type": "string",
                    "description": "日期，格式 YYYY-MM-DD"
                }
            },
            "required": [
                "name",
                "date"
            ]
        }
    },
    {
        "name": "countdown_list",
        "description": "查看全部倒数日及剩余天数",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "countdown_delete",
        "description": "删除一个倒数日",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "id（从 countdown_list 看）或名称关键词"
                }
            },
            "required": [
                "id"
            ]
        }
    }
];
const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
function dir(ctx) {
  return (ctx && ctx.plugin_data_dir) ||
    path.join(os.homedir(), ".olaagent", "plugin-data", "countdown");
}
function load(ctx) {
  try { return JSON.parse(fs.readFileSync(path.join(dir(ctx), "countdown.json"), "utf8")); }
  catch (_) { return []; }
}
function save(ctx, items) {
  fs.mkdirSync(dir(ctx), { recursive: true });
  fs.writeFileSync(path.join(dir(ctx), "countdown.json"),
    JSON.stringify(items, null, 2), "utf8");
}
function parseDay(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || "").trim());
  if (!m) return null;
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  return (d.getFullYear() === +m[1] && d.getMonth() === +m[2] - 1 &&
    d.getDate() === +m[3]) ? d : null;
}
function line(it) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const delta = Math.round((parseDay(it.date) - today) / 86400000);
  const tail = delta > 0 ? "还有 " + delta + " 天" :
    delta === 0 ? "就是今天！" : "已过 " + (-delta) + " 天";
  return "[" + it.id + "] " + it.name + "：" + it.date + "，" + tail;
}
async function callTool(name, args, ctx) {
  args = args || {};
  let items = load(ctx);
  if (name === "countdown_add") {
    const title = String(args.name || "").trim();
    if (!title) return "倒数日名称是空的。";
    if (!parseDay(args.date)) return "日期格式不对，请用 YYYY-MM-DD，如 2027-01-01。";
    const item = { id: crypto.randomBytes(3).toString("hex"), name: title,
      date: String(args.date).trim() };
    items.push(item);
    items.sort((a, b) => a.date.localeCompare(b.date));
    save(ctx, items);
    return "已记下：" + line(item);
  }
  if (name === "countdown_list") {
    if (!items.length) return "还没有倒数日，先添加一个吧。";
    return "倒数日：\n" + items.map(line).join("\n");
  }
  if (name === "countdown_delete") {
    const key = String(args.id || "").trim();
    const hit = items.find(i => i.id === key || i.name === key) ||
      items.find(i => key && i.name.includes(key));
    if (!hit) return "没找到这个倒数日：" + key;
    save(ctx, items.filter(i => i.id !== hit.id));
    return "已删除倒数日：" + hit.name;
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
