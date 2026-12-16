"use strict";
// 日历提醒插件。离线可用。
const TOOLS = [
    {
        "name": "calendar_add",
        "description": "添加一条日历提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "事项内容，如 交房租"
                },
                "date": {
                    "type": "string",
                    "description": "日期，格式 YYYY-MM-DD，如 2026-12-25"
                },
                "time": {
                    "type": "string",
                    "description": "可选时间，格式 HH:MM，如 09:30"
                }
            },
            "required": [
                "title",
                "date"
            ]
        }
    },
    {
        "name": "calendar_list",
        "description": "查看全部日历提醒（按日期排序）",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "calendar_upcoming",
        "description": "查看未来若干天内的提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "未来天数，默认 7"
                }
            },
            "required": []
        }
    },
    {
        "name": "calendar_delete",
        "description": "删除一条提醒",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "提醒 id（从 calendar_list 看）或标题关键词"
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
    path.join(os.homedir(), ".olaagent", "plugin-data", "calendar");
}
function load(ctx) {
  try { return JSON.parse(fs.readFileSync(path.join(dir(ctx), "calendar.json"), "utf8")); }
  catch (_) { return []; }
}
function save(ctx, items) {
  fs.mkdirSync(dir(ctx), { recursive: true });
  fs.writeFileSync(path.join(dir(ctx), "calendar.json"),
    JSON.stringify(items, null, 2), "utf8");
}
function parseDay(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || "").trim());
  if (!m) return null;
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  if (d.getFullYear() !== +m[1] || d.getMonth() !== +m[2] - 1 || d.getDate() !== +m[3])
    return null;
  return d;
}
const WEEK = ["日", "一", "二", "三", "四", "五", "六"];
function line(it) {
  const d = parseDay(it.date);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const delta = Math.round((d - today) / 86400000);
  const when = delta === 0 ? "今天" : delta === 1 ? "明天" :
    delta > 0 ? "还有 " + delta + " 天" : "已过 " + (-delta) + " 天";
  return "[" + it.id + "] " + it.date + " 周" + WEEK[d.getDay()] +
    (it.time ? " " + it.time : "") + " " + it.title + "（" + when + "）";
}
async function callTool(name, args, ctx) {
  args = args || {};
  let items = load(ctx);
  if (name === "calendar_add") {
    const title = String(args.title || "").trim();
    if (!title) return "提醒内容是空的。";
    if (!parseDay(args.date)) return "日期格式不对，请用 YYYY-MM-DD，如 2026-12-25。";
    const tm = String(args.time || "").trim();
    if (tm && !/^([01]\d|2[0-3]):[0-5]\d$/.test(tm))
      return "时间格式不对，请用 HH:MM，如 09:30。";
    const item = { id: crypto.randomBytes(3).toString("hex"), title,
      date: String(args.date).trim(), time: tm };
    items.push(item);
    items.sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time));
    save(ctx, items);
    return "已记下提醒：" + line(item);
  }
  if (name === "calendar_list") {
    if (!items.length) return "日历里还没有提醒。";
    return "全部提醒：\n" + items.map(line).join("\n");
  }
  if (name === "calendar_upcoming") {
    let days = parseInt(args.days, 10);
    if (isNaN(days) || days < 0) days = 7;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const end = new Date(today.getTime() + days * 86400000);
    const soon = items.filter(i => { const d = parseDay(i.date); return d >= today && d <= end; });
    if (!soon.length) return "未来 " + days + " 天内没有提醒。";
    return "未来 " + days + " 天内的提醒：\n" + soon.map(line).join("\n");
  }
  if (name === "calendar_delete") {
    const key = String(args.id || "").trim();
    const hit = items.find(i => i.id === key || i.title === key) ||
      items.find(i => key && i.title.includes(key));
    if (!hit) return "没找到这条提醒：" + key + "（先 calendar_list 看看 id）";
    save(ctx, items.filter(i => i.id !== hit.id));
    return "已删除提醒：" + hit.title + "（" + hit.date + "）";
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
