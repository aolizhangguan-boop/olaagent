"use strict";
// 番茄钟插件：状态存 plugin_data_dir，到点提醒写进 data/reminders.json。
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const TOOLS = [
  { name: "pomodoro_start", description: "开始专注倒计时（默认25分钟），到点提醒",
    parameters: { type: "object",
      properties: { minutes: { type: "number" }, label: { type: "string" } },
      required: [] } },
  { name: "pomodoro_status", description: "查看倒计时还剩多久",
    parameters: { type: "object", properties: {}, required: [] } },
  { name: "pomodoro_cancel", description: "取消当前倒计时",
    parameters: { type: "object", properties: {}, required: [] } },
];
function stateFile(ctx) { return path.join(ctx.plugin_data_dir, "pomodoro.json"); }
function loadState(ctx) {
  try { return JSON.parse(fs.readFileSync(stateFile(ctx), "utf8")); } catch (_) { return null; }
}
function saveState(ctx, state) {
  fs.mkdirSync(ctx.plugin_data_dir, { recursive: true });
  if (!state) { try { fs.unlinkSync(stateFile(ctx)); } catch (_) {} return; }
  fs.writeFileSync(stateFile(ctx), JSON.stringify(state, null, 2), "utf8");
}
function remindersFile(ctx) { return path.join(ctx.data_dir, "reminders.json"); }
function loadReminders(ctx) {
  try { return JSON.parse(fs.readFileSync(remindersFile(ctx), "utf8")); } catch (_) { return []; }
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name === "pomodoro_start") {
    const minutes = Number(args.minutes || 25);
    const label = String(args.label || "专注").trim();
    const due = Date.now() / 1000 + minutes * 60;
    const rid = crypto.randomBytes(4).toString("hex");
    const reminders = loadReminders(ctx);
    reminders.push({ id: rid, text: "番茄钟到点：" + label + "，休息一下吧",
      due_at: due, fired: false, created_at: Date.now() / 1000 });
    fs.mkdirSync(ctx.data_dir, { recursive: true });
    fs.writeFileSync(remindersFile(ctx), JSON.stringify(reminders, null, 2), "utf8");
    saveState(ctx, { label, minutes, due_at: due, reminder_id: rid,
      started_at: Date.now() / 1000 });
    const d = new Date(due * 1000);
    const when = String(d.getHours()).padStart(2, "0") + ":" +
      String(d.getMinutes()).padStart(2, "0");
    return "番茄钟开始：" + label + "，" + minutes + " 分钟，" + when + " 到点提醒你。";
  }
  if (name === "pomodoro_status") {
    const state = loadState(ctx);
    if (!state) return "现在没有进行中的番茄钟。";
    const left = state.due_at - Date.now() / 1000;
    if (left <= 0) {
      saveState(ctx, null);
      return "番茄钟「" + state.label + "」已经到点了，休息一下吧。";
    }
    return "番茄钟「" + state.label + "」还剩 " + Math.floor(left / 60) +
      " 分 " + Math.floor(left % 60) + " 秒。";
  }
  if (name === "pomodoro_cancel") {
    const state = loadState(ctx);
    if (!state) return "现在没有进行中的番茄钟。";
    const reminders = loadReminders(ctx).filter(r => r.id !== state.reminder_id);
    fs.writeFileSync(remindersFile(ctx), JSON.stringify(reminders, null, 2), "utf8");
    saveState(ctx, null);
    return "番茄钟已取消：" + state.label;
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
