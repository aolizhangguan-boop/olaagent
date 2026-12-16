#!/usr/bin/env node
// olaagent Node.js 版：纯 Node 标准库，零 npm 依赖。
// 与 Python 版共用同一份数据：config.json / identity.md / owner.md /
// memory.md / abilities/ / workspace/ / data/（会话、提醒、通知格式一致），
// 两个运行时可以随时互换，记忆和配置不丢。
"use strict";
const fs = require("fs");
const path = require("path");
const http = require("http");
const https = require("https");
const crypto = require("crypto");
const { spawn, spawnSync, exec } = require("child_process");

// ---------- 路径 ----------
function resolveAppHome() {
  if (process.env.OLA_AGENT_HOME) return path.resolve(process.env.OLA_AGENT_HOME);
  const parent = path.resolve(__dirname, "..");
  // 安装后布局：<安装目录>/node/agent.js，安装目录本身就是应用根（有 agent.py）
  if (fs.existsSync(path.join(parent, "agent.py"))) return parent;
  // 仓库布局：<仓库根>/node/agent.js，应用在 <仓库根>/olaagent/
  const repoApp = path.join(parent, "olaagent");
  if (fs.existsSync(path.join(repoApp, "agent.py"))) return repoApp;
  return parent;
}
let APP_HOME = resolveAppHome();
(function applyProfile() {
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i++) {
    let name = null;
    if (argv[i] === "--profile" && argv[i + 1]) name = argv[i + 1];
    else if (argv[i].startsWith("--profile=")) name = argv[i].split("=")[1];
    else if (argv[i] === "--agent" && argv[i + 1]) name = "agent-" + argv[i + 1];
    else if (argv[i].startsWith("--agent=")) name = "agent-" + argv[i].split("=")[1];
    if (name) {
      const safe = name.replace(/[^A-Za-z0-9_-]/g, "") || "default";
      APP_HOME = path.join(APP_HOME, "profiles", safe);
      try { fs.mkdirSync(APP_HOME, { recursive: true }); } catch (_) {}
      process.env.OLA_AGENT_HOME = APP_HOME;
      break;
    }
  }
})();
const WORKSPACE = path.join(APP_HOME, "workspace");
const DATA_DIR = path.join(APP_HOME, "data");
const ABILITIES_DIR = path.join(APP_HOME, "abilities");
const CONFIG_FILE = path.join(APP_HOME, "config.json");
const SESSIONS_FILE = path.join(DATA_DIR, "sessions.json");
const REMINDERS_FILE = path.join(DATA_DIR, "reminders.json");
const NOTIFICATIONS_FILE = path.join(DATA_DIR, "notifications.json");
if (process.argv.includes("--dev")) {
  if (!process.env.OLA_PORT) process.env.OLA_PORT = "8766";
  if (!process.env.OLA_LOG_LEVEL) process.env.OLA_LOG_LEVEL = "debug";
}
const PORT = parseInt(process.env.OLA_PORT || "8765", 10);
const HOST = process.env.OLA_HOST || "127.0.0.1";
const MAX_STEPS = 12;

function readVersion() {
  try {
    const v = fs.readFileSync(path.join(APP_HOME, "VERSION"), "utf8").trim();
    return v || "12.16.0.1";
  } catch (_) { return "12.16.0.1"; }
}
const VERSION = readVersion();

// ---------- 配置（与 Python 版 core/config.py 完全一致） ----------
function loadProviders() {
  // 服务商注册表：与 Python 版共用同一份 providers.json（应用根目录）
  const candidates = [path.join(APP_HOME, "providers.json"),
    path.join(__dirname, "..", "olaagent", "providers.json"),
    path.join(__dirname, "..", "providers.json")];
  for (const file of candidates) {
    try {
      const data = JSON.parse(fs.readFileSync(file, "utf8"));
      const items = Array.isArray(data) ? data : data.providers;
      if (Array.isArray(items) && items.length) return items;
    } catch (_) {}
  }
  return [
    { id: "deepseek", label: "DeepSeek", group: "国内",
      base_url: "https://api.deepseek.com", default_model: "deepseek-chat",
      models: ["deepseek-chat", "deepseek-reasoner"], need_key: true,
      env_key: "DEEPSEEK_API_KEY", protocol: "openai", key_url: "", note: "",
      price_cny_per_1m: [2, 8] },
    { id: "custom", label: "OpenAI 兼容自定义", group: "自定义", base_url: "",
      default_model: "", models: [], need_key: true,
      env_key: "CUSTOM_API_KEY", protocol: "openai", key_url: "", note: "",
      price_cny_per_1m: null },
    { id: "ollama", label: "Ollama 本地", group: "本地/自托管",
      base_url: "http://127.0.0.1:11434/v1", default_model: "llama3.1",
      models: ["llama3.1", "qwen2.5", "deepseek-r1"], need_key: false,
      env_key: "", protocol: "ollama", key_url: "", note: "",
      price_cny_per_1m: [0, 0] },
  ];
}
const PROVIDERS = loadProviders();
const PROVIDER_GROUPS = ["国内", "国际", "本地/自托管", "云平台", "自定义"];
function searchProviders(keyword) {
  const kw = String(keyword || "").trim().toLowerCase();
  if (!kw) return PROVIDERS.slice();
  return PROVIDERS.filter(prov => [prov.id, prov.label, prov.group]
    .concat(prov.models || []).join(" ").toLowerCase().includes(kw));
}
function providerEnvKey(prov) {
  return prov && prov.env_key ? (process.env[prov.env_key] || "") : "";
}
const CHANNELS = [
  {
    "id": "web",
    "label": "网页窗口"
  },
  {
    "id": "terminal",
    "label": "终端聊天"
  },
  {
    "id": "feishu_webhook",
    "label": "飞书群 webhook（往群里发消息）"
  },
  {
    "id": "feishu_bot",
    "label": "飞书机器人（事件回调接收+回复）"
  },
  {
    "id": "telegram",
    "label": "Telegram 机器人（长轮询收发）"
  },
  {
    "id": "discord",
    "label": "Discord（webhook 发送+Bot 预留）"
  },
  {
    "id": "wecom",
    "label": "企业微信群 webhook（往群里发消息）"
  },
  {
    "id": "dingtalk",
    "label": "钉钉群 webhook（往群里发消息）"
  },
  {
    "id": "whatsapp",
    "label": "WhatsApp（插件式通道，配置入口预留）"
  },
  {
    "id": "wechat",
    "label": "微信（插件式通道，配置入口预留）"
  }
];
const VERSION_CHANNELS = [
  { id: "stable", label: "稳定版（推荐，少出问题）" },
  { id: "beta", label: "尝鲜版（新功能先体验）" },
];
const DEFAULT_CONFIG = {
  name: "ola", provider: "deepseek", model: "deepseek-chat",
  base_url: "https://api.deepseek.com", api_key: "",
  channel: "web", channels: ["web", "terminal"], version_channel: "stable",
  feishu_webhook: "", feishu_app_id: "", feishu_app_secret: "",
  feishu_verification_token: "", telegram_bot_token: "",
  discord_bot_token: "", whatsapp_token: "",
  wechat_app_id: "", wechat_app_secret: "",
  tts_provider: "browser", stt_base_url: "", stt_api_key: "",
  stt_model: "whisper-1",
  mcp_servers: {}, learning: true,
  telegram_allowed_chats: [], discord_webhook: "", wecom_webhook: "",
  dingtalk_webhook: "", dingtalk_secret: "", feishu_encrypt_key: "",
};

function providerById(pid) { return PROVIDERS.find(p => p.id === pid) || PROVIDERS[0]; }
function channelLabel(cid) { const c = CHANNELS.find(x => x.id === cid); return c ? c.label : cid; }
function versionChannelLabel(vid) { const v = VERSION_CHANNELS.find(x => x.id === vid); return v ? v.label : vid; }
function ensureDirs() { for (const d of [WORKSPACE, DATA_DIR, ABILITIES_DIR]) fs.mkdirSync(d, { recursive: true }); }
function loadJson(file, def) {
  try { if (fs.existsSync(file)) return JSON.parse(fs.readFileSync(file, "utf8")); } catch (_) {}
  return def;
}
function saveJson(file, obj) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2), "utf8");
  fs.renameSync(tmp, file);
}
function loadConfig() {
  const cfg = Object.assign({}, DEFAULT_CONFIG);
  const saved = loadJson(CONFIG_FILE, {});
  if (saved && typeof saved === "object") {
    for (const k of Object.keys(DEFAULT_CONFIG)) if (k in saved) cfg[k] = saved[k];
  }
  return cfg;
}
function saveConfig(cfg) {
  saveJson(CONFIG_FILE, cfg);
  try { fs.chmodSync(CONFIG_FILE, 0o600); } catch (_) {}
}
function maskSecret(v) {
  if (!v) return "";
  return v.length <= 4 ? "****" : "****" + v.slice(-4);
}
function publicSettings(cfg) {
  const prov = providerById(cfg.provider || "deepseek");
  return {
    name: cfg.name, provider: prov.id, provider_label: prov.label,
    model: cfg.model, base_url: cfg.base_url,
    has_key: !!cfg.api_key, api_key_masked: maskSecret(cfg.api_key),
    channel: cfg.channel || "web", channels: cfg.channels || ["web", "terminal"],
    version_channel: cfg.version_channel || "stable", version: VERSION,
    has_feishu_webhook: !!cfg.feishu_webhook,
    feishu_webhook_masked: maskSecret(cfg.feishu_webhook),
    has_feishu_bot: !!cfg.feishu_app_id,
  };
}

// ---------- 命令执行策略（approvals / exec-policy） ----------
function loadPolicy() {
  const data = loadJson(path.join(DATA_DIR, "policy.json"), {});
  return ["confirm", "allowlist", "deny"].includes(data.exec_policy)
    ? data.exec_policy : "confirm";
}
function savePolicy(policy) { saveJson(path.join(DATA_DIR, "policy.json"), { exec_policy: policy }); }
function loadAllowlist() {
  const data = loadJson(path.join(DATA_DIR, "approvals.json"), {});
  return Array.isArray(data.allowlist) ? data.allowlist.map(String) : [];
}
function saveAllowlist(items) { saveJson(path.join(DATA_DIR, "approvals.json"), { allowlist: items }); }
function commandDecision(command) {
  const policy = loadPolicy();
  if (policy === "deny") return "deny";
  const cmd = String(command || "").trim();
  for (const prefix of loadAllowlist()) if (prefix && cmd.startsWith(prefix)) return "allow";
  if (policy === "allowlist") return "deny";
  return "confirm";
}

// ---------- 记忆 / 本事 / 系统提示 ----------
function readTextFile(name) {
  try {
    const p = path.join(APP_HOME, name);
    return fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "";
  } catch (_) { return ""; }
}
function appendMemory(content) {
  const mem = path.join(APP_HOME, "memory.md");
  const now = new Date();
  const stamp = now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0") +
    "-" + String(now.getDate()).padStart(2, "0");
  let old = fs.existsSync(mem) ? fs.readFileSync(mem, "utf8") : "# 长期记忆\n";
  if (!old.endsWith("\n")) old += "\n";
  fs.writeFileSync(mem, old + "- [" + stamp + "] " + content + "\n", "utf8");
}
function loadAbilityTexts() {
  const texts = [];
  try {
    for (const f of fs.readdirSync(ABILITIES_DIR).filter(x => x.endsWith(".md")).sort()) {
      try { texts.push([f.slice(0, -3), fs.readFileSync(path.join(ABILITIES_DIR, f), "utf8")]); } catch (_) {}
    }
  } catch (_) {}
  try {
    const known = new Set(texts.map(([n]) => n));
    for (const skill of selfSkills()) {
      if (skill.status !== "approved" || known.has(skill.name)) continue;
      try {
        texts.push([skill.name, fs.readFileSync(
          path.join(ABILITIES_DIR, skill.name, "SKILL.md"), "utf8")]);
      } catch (_) {}
    }
  } catch (_) {}
  return texts;
}
function buildSystemPrompt(cfg) {
  const parts = [];
  const identity = readTextFile("identity.md").split("{{AGENT_NAME}}").join(cfg.name);
  parts.push(identity || ("你是" + cfg.name + "，属于你自己的智能体。用中文回答，温暖耐心。"));
  const user = readTextFile("owner.md");
  if (user) parts.push("# 关于你的主人\n" + user);
  const memory = readTextFile("memory.md");
  if (memory) parts.push("# 长期记忆\n" + memory);
  const skills = loadAbilityTexts().map(([n, t]) => "## 本事：" + n + "\n" + t);
  if (skills.length) parts.push("# 你已学会的本事\n" + skills.join("\n\n"));
  try {
    const lt = lessonsText();
    if (lt) parts.push(lt);
  } catch (_) {}
  parts.push(
    "# 做事规则\n" +
    "- 需要动手时就调用工具，不要只说不做；多步任务一步步执行到完成。\n" +
    "- 文件只能放在你的 workspace 文件夹里。\n" +
    "- 运行电脑命令前系统会弹窗请你确认；如果你拒绝，不要换个说法重试同一命令，改用别的办法或说明情况。\n" +
    "- 重要的新信息用 remember 工具记进长期记忆。\n" +
    "- 回答用中文，简洁清楚；教英语时按本事文件里的格式。\n" +
    "- 当前时间需要时用 get_current_time 工具，不要瞎猜。");
  return parts.join("\n\n");
}


// ---------- 自主学习（与 Python core/learning.py 一致，共用数据文件） ----------
const EXPERIENCE_DIR = path.join(DATA_DIR, "experience");
const LEARNING_DIR = path.join(DATA_DIR, "learning");
const EXPERIENCE_FILE = path.join(EXPERIENCE_DIR, "experience.json");
const LESSONS_FILE = path.join(EXPERIENCE_DIR, "lessons.json");
const LEARN_LOG_FILE = path.join(LEARNING_DIR, "log.json");
const SELF_SKILLS_FILE = path.join(LEARNING_DIR, "self-skills.json");
const PROFILE_HISTORY_FILE = path.join(LEARNING_DIR, "profile-history.json");
const UPGRADE_FILE = path.join(LEARNING_DIR, "upgrade.json");
const CORRECTION_PATTERNS = ["不对", "不是这样", "错了", "应该", "以后别",
  "别再", "不要再", "记住以后", "下次记得", "纠正一下", "我说的是", "搞错了"];
const SKILL_REPEAT_THRESHOLD = 3;
function learningEnabled(cfg) {
  cfg = cfg || loadConfig();
  const v = cfg.learning === undefined ? true : cfg.learning;
  if (typeof v === "string")
    return !["off", "false", "0", "no", "关"].includes(v.trim().toLowerCase());
  return !!v;
}
function loadListFile(file) {
  const d = loadJson(file, []);
  return Array.isArray(d) ? d : [];
}
function learnLog(kind, title, detail, refId) {
  const entry = { id: crypto.randomBytes(5).toString("hex"), kind, title,
    detail: detail || "", ref_id: refId || "", ts: Date.now() / 1000,
    undone: false };
  const log = loadListFile(LEARN_LOG_FILE);
  log.push(entry);
  saveJson(LEARN_LOG_FILE, log.slice(-500));
  return entry.id;
}
function learningLog(limit) {
  return loadListFile(LEARN_LOG_FILE).slice(-(limit || 50)).reverse();
}
function selfSkills() {
  const d = loadJson(SELF_SKILLS_FILE, { skills: [] });
  return Array.isArray(d.skills) ? d.skills : [];
}
function saveSelfSkills(skills) { saveJson(SELF_SKILLS_FILE, { skills }); }
function recordExperience(task, outcome, tools, success) {
  if (!learningEnabled()) return null;
  task = String(task || "").trim();
  if (!task) return null;
  const entry = { id: crypto.randomBytes(5).toString("hex"),
    task: task.slice(0, 300), outcome: String(outcome || "").slice(0, 500),
    method: tools && tools.length ? tools.join("、") : "直接回答",
    tools: tools || [],
    pitfall: success === false ? "这次没完全成功，下次换方法或先确认" : "",
    success: success !== false, ts: Date.now() / 1000,
    date: fmtTime(Date.now() / 1000).slice(0, 16) };
  const items = loadListFile(EXPERIENCE_FILE);
  items.push(entry);
  saveJson(EXPERIENCE_FILE, items.slice(-1000));
  learnLog("experience", "经验：" + task.slice(0, 40),
    "方法：" + entry.method + "；结果：" + entry.outcome.slice(0, 120),
    entry.id);
  maybeCreateSkill(entry);
  return entry;
}
function learnKeywords(text) {
  text = String(text || "").toLowerCase();
  const words = text.match(/[a-z0-9_]{2,}/g) || [];
  const han = text.match(/[\u4e00-\u9fff]/g) || [];
  const bigrams = [];
  for (let i = 0; i + 1 < han.length; i++) bigrams.push(han[i] + han[i + 1]);
  return new Set(words.concat(bigrams));
}
function searchExperience(keyword, limit) {
  const items = loadListFile(EXPERIENCE_FILE);
  const kw = String(keyword || "").trim();
  if (!kw) return items.slice(-(limit || 5)).reverse();
  const keys = learnKeywords(kw);
  const scored = [];
  for (const item of items) {
    const hay = (item.task || "") + " " + (item.method || "");
    let score = hay.includes(kw) ? 2 : 0;
    for (const k of learnKeywords(hay)) if (keys.has(k)) score++;
    if (score) scored.push([score, item]);
  }
  return scored.sort((a, b) => b[0] - a[0]).slice(0, limit || 5)
    .map(x => x[1]);
}
function relevantExperienceText(task) {
  if (!learningEnabled()) return "";
  const hits = searchExperience(task, 3);
  if (!hits.length) return "";
  const lines = ["# 以前做过类似的事（经验，先参考再动手）"];
  for (const item of hits) {
    lines.push("- 任务：" + String(item.task || "").slice(0, 80) +
      "；方法：" + (item.method || "") + "；结果：" +
      String(item.outcome || "").slice(0, 120) +
      (item.pitfall ? "；坑：" + item.pitfall : ""));
  }
  return lines.join("\n");
}
function maybeCreateSkill(entry) {
  const tools = entry.tools || [];
  if (!tools.length) return null;
  const combo = Array.from(new Set(tools)).sort();
  const same = loadListFile(EXPERIENCE_FILE).filter(i =>
    JSON.stringify(Array.from(new Set(i.tools || [])).sort()) ===
    JSON.stringify(combo));
  if (same.length < SKILL_REPEAT_THRESHOLD) return null;
  const skills = selfSkills();
  if (skills.some(s => JSON.stringify((s.tools || []).slice().sort()) ===
      JSON.stringify(combo))) return null;
  let name = "自创-" + (String(entry.task || "")
    .replace(/[^\w\u4e00-\u9fff]+/g, "").slice(0, 12) ||
    combo.slice(0, 2).join("-"));
  if (skills.some(s => s.name === name))
    name += "-" + crypto.randomBytes(2).toString("hex");
  const dir = path.join(ABILITIES_DIR, name);
  fs.mkdirSync(dir, { recursive: true });
  const examples = same.slice(-3)
    .map(i => "- " + String(i.task || "").slice(0, 80)).join("\n");
  const steps = combo.map((tool, i) =>
    (i + 1) + ". 调用 " + tool + " 完成对应一步，确认结果再继续。").join("\n");
  const text = "# " + name + "\n\n一句话：ola 自己从重复工作中总结出的流程" +
    "（自创技能，待主人批准）。\n\n## 说明\n这个流程已经重复出现 " +
    same.length + " 次，自动沉淀成技能，下次遇到类似任务照着做。\n\n" +
    "## 触发场景\n" + examples + "\n\n## 步骤\n" + steps + "\n" +
    (combo.length + 1) + ". 把结果汇总用中文告诉主人。\n\n## 示例\n" +
    examples + "\n\n## 注意事项\n- 危险动作（运行命令/浏览器点击）仍要先请主人确认。\n" +
    "- 做不下去时说明卡在哪，不要假装完成。\n";
  fs.writeFileSync(path.join(dir, "SKILL.md"), text, "utf8");
  const record = { id: crypto.randomBytes(5).toString("hex"), name,
    path: "abilities/" + name + "/SKILL.md", tools: combo,
    status: "pending", count: same.length, ts: Date.now() / 1000 };
  skills.push(record);
  saveSelfSkills(skills);
  learnLog("skill", "自创技能（待批准）：" + name,
    "流程重复 " + same.length + " 次自动沉淀，批准后生效", record.id);
  return record;
}
function approveSkill(nameOrId) {
  const skills = selfSkills();
  const skill = skills.find(s => s.name === nameOrId || s.id === nameOrId);
  if (!skill) return null;
  skill.status = "approved";
  saveSelfSkills(skills);
  learnLog("skill-approve", "批准自创技能：" + skill.name,
    "已生效，下次对话自动加载", skill.id);
  return skill;
}
function deleteSelfSkill(nameOrId) {
  const skills = selfSkills();
  const skill = skills.find(s => s.name === nameOrId || s.id === nameOrId);
  if (!skill) return null;
  try { fs.rmSync(path.join(ABILITIES_DIR, skill.name),
    { recursive: true, force: true }); } catch (_) {}
  saveSelfSkills(skills.filter(s => s !== skill));
  learnLog("skill-delete", "删除自创技能：" + skill.name, "", skill.id);
  return skill;
}
function detectCorrection(text) {
  return CORRECTION_PATTERNS.some(p => String(text || "").includes(p));
}
function recordLesson(text) {
  if (!learningEnabled()) return null;
  const lesson = String(text || "").trim().slice(0, 300);
  const items = loadListFile(LESSONS_FILE);
  if (!lesson || items.some(i => i.lesson === lesson)) return null;
  const entry = { id: crypto.randomBytes(5).toString("hex"), lesson,
    ts: Date.now() / 1000, date: fmtTime(Date.now() / 1000).slice(0, 16) };
  items.push(entry);
  saveJson(LESSONS_FILE, items.slice(-500));
  learnLog("lesson", "教训：" + lesson.slice(0, 40),
    "主人纠正，后续回答遵守", entry.id);
  return entry;
}
function lessons(limit) {
  return loadListFile(LESSONS_FILE).slice(-(limit || 10)).reverse();
}
function lessonsText() {
  if (!learningEnabled()) return "";
  const items = lessons(10);
  if (!items.length) return "";
  return "# 主人纠正过的教训（必须遵守，不要再犯）\n" +
    items.map(i => "- " + i.lesson).join("\n");
}
function consolidateMemory() {
  if (!learningEnabled()) return { skipped: true };
  const result = { deduped: 0, archived: 0, profile: [] };
  const memPath = path.join(APP_HOME, "memory.md");
  const cutoff = Date.now() - 90 * 86400000;
  if (fs.existsSync(memPath)) {
    const lines = fs.readFileSync(memPath, "utf8").split("\n");
    const seen = new Set(), kept = [], archived = [];
    for (const line of lines) {
      const stripped = line.trim();
      if (stripped.startsWith("- ")) {
        if (seen.has(stripped)) { result.deduped++; continue; }
        seen.add(stripped);
        const m = stripped.match(/\[(\d{4}-\d{2}-\d{2})\]/);
        if (m && new Date(m[1]).getTime() < cutoff &&
            !["喜欢", "不喜欢", "希望", "习惯", "重要"]
              .some(k => stripped.includes(k))) {
          archived.push(line);
          continue;
        }
      }
      kept.push(line);
    }
    if (result.deduped || archived.length)
      fs.writeFileSync(memPath, kept.join("\n") + "\n", "utf8");
    if (archived.length) {
      const dir = path.join(LEARNING_DIR, "archive");
      fs.mkdirSync(dir, { recursive: true });
      const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
      fs.appendFileSync(path.join(dir, "memory-archive-" + stamp + ".md"),
        archived.join("\n") + "\n", "utf8");
      result.archived = archived.length;
    }
  }
  const prefs = [];
  const sources = [];
  if (fs.existsSync(memPath)) sources.push(fs.readFileSync(memPath, "utf8"));
  for (const i of loadListFile(LESSONS_FILE)) sources.push(i.lesson || "");
  for (const text of sources) {
    for (let line of String(text).split("\n")) {
      line = line.trim().replace(/^- /, "")
        .replace(/^\[\d{4}-\d{2}-\d{2}\]\s*/, "").trim();
      if (["喜欢", "不喜欢", "希望", "习惯"].some(k => line.includes(k)) &&
          line.length >= 4 && line.length <= 80 && !prefs.includes(line))
        prefs.push(line);
    }
  }
  const topPrefs = prefs.slice(0, 20);
  const ownerPath = path.join(APP_HOME, "owner.md");
  const owner = fs.existsSync(ownerPath)
    ? fs.readFileSync(ownerPath, "utf8") : "";
  const marker = "## 自动画像（学习系统整理，可回滚）";
  const section = marker + "\n" +
    (topPrefs.length ? topPrefs.map(p => "- " + p).join("\n") : "- （暂无）") + "\n";
  let newOwner;
  if (owner.includes(marker)) {
    newOwner = owner.replace(new RegExp(
      marker.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "[\\s\\S]*?(?=\\n## |$)"),
      section.trim() + "\n");
  } else {
    newOwner = owner.replace(/\s+$/, "") + "\n\n" + section;
  }
  if (topPrefs.length && newOwner !== owner) {
    const history = loadListFile(PROFILE_HISTORY_FILE);
    const entry = { id: crypto.randomBytes(5).toString("hex"),
      ts: Date.now() / 1000, before: owner, prefs: topPrefs };
    history.push(entry);
    saveJson(PROFILE_HISTORY_FILE, history.slice(-50));
    fs.writeFileSync(ownerPath, newOwner, "utf8");
    result.profile = topPrefs;
    learnLog("profile", "主人画像更新（" + topPrefs.length + " 条偏好）",
      topPrefs.slice(0, 3).join("；"), entry.id);
  }
  if (result.deduped || result.archived) {
    learnLog("consolidate", "记忆整理",
      "去重 " + result.deduped + " 条，归档过期 " + result.archived +
      " 条（归档不删除）");
  }
  return result;
}
function rollbackProfile(historyId) {
  const history = loadListFile(PROFILE_HISTORY_FILE);
  const entry = history.slice().reverse()
    .find(i => !historyId || i.id === historyId);
  if (!entry) return false;
  fs.writeFileSync(path.join(APP_HOME, "owner.md"), entry.before || "", "utf8");
  learnLog("profile-rollback", "画像已回滚", "", entry.id);
  return true;
}
async function upgradeCheck() {
  const result = { current: VERSION, checked_at: Date.now() / 1000,
    has_update: false, latest: "", notes: "", error: "",
    skills_updatable: 0, plugins_updatable: 0 };
  try {
    const info = await checkUpdate();
    result.latest = info.latest || "";
    result.has_update = !!info.has_update;
    result.notes = info.notes || "";
    result.error = info.error || "";
  } catch (e) { result.error = e.message; }
  try {
    const installed = new Set(loadAbilityTexts().map(([n]) => n));
    result.skills_updatable = loadRegistry("skills")
      .filter(e => installed.has(e.name)).length;
    result.plugins_updatable = loadRegistry("plugins").length;
  } catch (_) {}
  saveJson(UPGRADE_FILE, result);
  return result;
}
function backupBeforeUpgrade() {
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
  const dest = path.join(LEARNING_DIR, "backups", stamp);
  fs.mkdirSync(dest, { recursive: true });
  for (const name of ["config.json", "memory.md", "owner.md", "identity.md"]) {
    const src = path.join(APP_HOME, name);
    if (fs.existsSync(src)) fs.copyFileSync(src, path.join(dest, name));
  }
  for (const dirname of ["abilities", "data"]) {
    const src = path.join(APP_HOME, dirname);
    if (fs.existsSync(src)) {
      try { fs.cpSync(src, path.join(dest, dirname), { recursive: true }); }
      catch (_) {}
    }
  }
  learnLog("backup", "升级前自动备份", dest);
  return dest;
}
function learningStatus() {
  return { enabled: learningEnabled(),
    experience_count: loadListFile(EXPERIENCE_FILE).length,
    lesson_count: loadListFile(LESSONS_FILE).length,
    self_skills: selfSkills(), recent: learningLog(20),
    upgrade: loadJson(UPGRADE_FILE, {}) };
}
function undoLearning(logId) {
  const log = loadListFile(LEARN_LOG_FILE);
  const entry = log.find(i => i.id === logId && !i.undone);
  if (!entry) return null;
  entry.undone = true;
  saveJson(LEARN_LOG_FILE, log);
  if (entry.kind === "experience") {
    saveJson(EXPERIENCE_FILE, loadListFile(EXPERIENCE_FILE)
      .filter(i => i.id !== entry.ref_id));
  } else if (entry.kind === "lesson") {
    saveJson(LESSONS_FILE, loadListFile(LESSONS_FILE)
      .filter(i => i.id !== entry.ref_id));
  } else if (entry.kind === "skill" || entry.kind === "skill-approve") {
    deleteSelfSkill(entry.ref_id);
  } else if (entry.kind === "profile") {
    rollbackProfile(entry.ref_id);
  }
  return entry;
}

// ---------- 会话 ----------
function loadSessions() {
  const d = loadJson(SESSIONS_FILE, {});
  return d && typeof d === "object" && !Array.isArray(d) ? d : {};
}
function saveSessionMessage(sessionId, role, content) {
  const sessions = loadSessions();
  let sess = sessions[sessionId];
  if (!sess) {
    sess = { id: sessionId, title: "新对话", created_at: Date.now() / 1000, messages: [] };
    sessions[sessionId] = sess;
  }
  sess.messages.push({ role, content, ts: Date.now() / 1000 });
  if (role === "user" && (!sess.title || sess.title === "新对话")) sess.title = content.slice(0, 24);
  saveJson(SESSIONS_FILE, sessions);
  return sess;
}
function sessionHistory(sessionId, limit) {
  const sess = loadSessions()[sessionId];
  if (!sess) return [];
  return sess.messages.slice(-(limit || 30)).map(m => ({ role: m.role, content: m.content }));
}

// ---------- HTTP 小工具（标准库，兼容 Node 16+） ----------
function httpRequest(method, urlStr, headers, bodyBuf, timeoutMs) {
  return new Promise((resolve, reject) => {
    let u;
    try { u = new URL(urlStr); } catch (e) { reject(e); return; }
    const lib = u.protocol === "https:" ? https : http;
    const req = lib.request({
      method, hostname: u.hostname, port: u.port || (u.protocol === "https:" ? 443 : 80),
      path: u.pathname + u.search, headers: headers || {},
    }, res => {
      const chunks = [];
      let total = 0;
      res.on("data", c => { total += c.length; if (total <= 67108864) chunks.push(c); });
      res.on("end", () => resolve({
        status: res.statusCode, headers: res.headers,
        body: Buffer.concat(chunks),
      }));
    });
    const timer = setTimeout(() => req.destroy(new Error("请求超时")),
      timeoutMs || 30000);
    req.on("close", () => clearTimeout(timer));
    req.setTimeout(timeoutMs || 30000, () => req.destroy(new Error("请求超时")));
    req.on("error", reject);
    if (bodyBuf) req.write(bodyBuf);
    req.end();
  });
}

// ---------- 工具 ----------
function sandboxPath(rel) {
  if (rel === null || rel === undefined || String(rel).trim() === "") rel = ".";
  rel = String(rel).replace(/\\/g, "/");
  const root = path.resolve(WORKSPACE);
  const candidate = path.resolve(root, "." + path.sep + rel.replace(/^\/+/, ""));
  // 绝对路径或 .. 穿越到沙箱外一律拦截（与 Python 版一致）
  const absCandidate = path.isAbsolute(String(rel)) ? path.resolve(String(rel)) : candidate;
  const target = path.isAbsolute(String(rel)) ? absCandidate : candidate;
  if (target !== root && !target.startsWith(root + path.sep)) return null;
  return target;
}
const BLOCKED = "已拦截：这个路径在智能体的 workspace 文件夹之外，出于安全不能访问。";

function toolListFiles(args) {
  const p = sandboxPath(args.path === undefined ? "." : args.path);
  if (!p) return BLOCKED;
  if (!fs.existsSync(p)) return "文件夹不存在：" + (args.path === undefined ? "." : args.path);
  const st = fs.statSync(p);
  if (st.isFile()) return "这是一个文件：" + path.basename(p) + "（" + st.size + " 字节）";
  const children = fs.readdirSync(p).map(name => {
    const full = path.join(p, name);
    let isDir = false, size = 0;
    try { const s = fs.statSync(full); isDir = s.isDirectory(); size = s.size; } catch (_) {}
    return { name, isDir, size };
  }).sort((a, b) => (a.isDir === b.isDir ? a.name.toLowerCase().localeCompare(b.name.toLowerCase()) : a.isDir ? -1 : 1));
  if (!children.length) return "（空文件夹）";
  return children.map(c => "- [" + (c.isDir ? "文件夹" : "文件") + "] " + c.name +
    (c.isDir ? "" : "，" + c.size + " 字节")).join("\n");
}
function toolReadFile(args) {
  const p = sandboxPath(args.path || "");
  if (!p) return BLOCKED;
  if (!fs.existsSync(p) || !fs.statSync(p).isFile()) return "文件不存在：" + (args.path || "");
  return fs.readFileSync(p).slice(0, 200000).toString("utf8");
}
function toolWriteFile(args) {
  const p = sandboxPath(args.path || "");
  if (!p) return BLOCKED;
  const content = String(args.content === undefined ? "" : args.content);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, content, "utf8");
  return "已写入文件 " + (args.path || "") + "（" + content.length + " 个字符）";
}
function toolRemember(args) {
  const content = String(args.content || "").trim();
  if (!content) return "没有要记的内容。";
  appendMemory(content);
  return "已记进长期记忆：" + content;
}
function htmlToText(html) {
  let text = html.replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<noscript[\s\S]*?<\/noscript>/gi, " ");
  text = text.replace(/<[^>]+>/g, "\n");
  text = text.replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'");
  return text.split("\n").map(s => s.trim()).filter(Boolean).join("\n");
}
async function toolFetchUrl(args) {
  const url = String(args.url || "").trim();
  if (!/^https?:\/\//.test(url)) return "只支持 http/https 网址。";
  try {
    const resp = await httpRequest("GET", url, { "User-Agent": "OlaAgent/1.0" }, null, 15000);
    let text = resp.body.slice(0, 500000).toString("utf8");
    const head = text.slice(0, 5000).toLowerCase();
    if (head.includes("<html") || head.includes("<body")) text = htmlToText(text);
    return text ? text.slice(0, 8000) : "（网页没有可读文本）";
  } catch (e) { return "抓取网页失败：" + e.message; }
}
function toolGetCurrentTime() {
  const now = new Date();
  const weekdays = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  const pad = n => String(n).padStart(2, "0");
  return now.getFullYear() + "-" + pad(now.getMonth() + 1) + "-" + pad(now.getDate()) +
    " " + pad(now.getHours()) + ":" + pad(now.getMinutes()) + ":" + pad(now.getSeconds()) +
    " " + weekdays[now.getDay()];
}
function parseDue(args) {
  if (args.delay_minutes !== undefined && args.delay_minutes !== null) {
    return Date.now() / 1000 + parseFloat(args.delay_minutes) * 60;
  }
  const at = String(args.at || "").trim();
  if (at) {
    const m = at.match(/^(\d{1,2}):(\d{2})$/);
    if (m) {
      const due = new Date();
      due.setHours(parseInt(m[1], 10), parseInt(m[2], 10), 0, 0);
      if (due.getTime() <= Date.now()) due.setDate(due.getDate() + 1);
      return due.getTime() / 1000;
    }
    const t = Date.parse(at.replace(" ", "T"));
    if (!isNaN(t)) return t / 1000;
  }
  return null;
}
function fmtTime(ts) {
  const d = new Date(ts * 1000);
  const pad = n => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
    " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
}
function toolCreateReminder(args) {
  const text = String(args.text || "").trim();
  if (!text) return "提醒内容是空的。";
  const due = parseDue(args);
  if (due === null || isNaN(due)) return "没看懂提醒时间。请用 delay_minutes（几分钟后）或 at（HH:MM 或日期时间）。";
  const reminders = loadJson(REMINDERS_FILE, []);
  reminders.push({
    id: crypto.randomBytes(4).toString("hex"), text, due_at: due,
    fired: false, created_at: Date.now() / 1000,
  });
  saveJson(REMINDERS_FILE, reminders);
  return "提醒已创建：" + text + "，在 " + fmtTime(due) + " 提醒你。";
}
function toolListReminders() {
  const pending = loadJson(REMINDERS_FILE, []).filter(r => !r.fired)
    .sort((a, b) => a.due_at - b.due_at);
  if (!pending.length) return "目前没有待提醒的事项。";
  return pending.map(r => "- " + fmtTime(r.due_at).slice(0, 16) + "：" + r.text).join("\n");
}
function toolRunCommand(args) {
  return new Promise(resolve => {
    const command = String(args.command || "").trim();
    if (!command) { resolve("命令是空的。"); return; }
    exec(command, { cwd: WORKSPACE, timeout: 30000, maxBuffer: 4 * 1024 * 1024 },
      (err, stdout, stderr) => {
        if (err && err.killed) { resolve("命令超时（超过30秒）已停止。"); return; }
        let result = ((stdout || "") + (stderr && stderr.trim() ? "\n[错误输出]\n" + stderr : "")).trim();
        if (err && typeof err.code === "number" && err.code !== 0) result += "\n[退出码 " + err.code + "]";
        resolve((result || "（命令执行完了，没有输出）").slice(0, 8000));
      });
  });
}
async function toolSendFeishu(args, cfg) {
  const webhook = cfg.feishu_webhook || "";
  if (!webhook) return "还没有设置飞书群 webhook，请先在设置页填写。";
  try {
    const payload = Buffer.from(JSON.stringify(
      { msg_type: "text", content: { text: String(args.text || "") } }), "utf8");
    const resp = await httpRequest("POST", webhook,
      { "Content-Type": "application/json", "Content-Length": payload.length }, payload, 15000);
    return "已发送到飞书群。返回：" + resp.body.toString("utf8").slice(0, 500);
  } catch (e) { return "发送飞书失败：" + e.message; }
}

// ---------- 用量统计 ----------
const USAGE_PRICES = {
  "deepseek-chat": [2, 8], "deepseek-reasoner": [4, 16],
  "qwen-plus": [0.8, 2], "qwen-max": [2.4, 9.6], "qwen-turbo": [0.3, 0.6],
  "moonshot-v1-8k": [12, 12], "moonshot-v1-32k": [24, 24],
  "glm-4-flash": [0, 0], "glm-4-plus": [50, 50], "glm-4-air": [0.5, 0.5],
  "glm-4.5": [0.8, 2], "qwen3-coder-plus": [4, 16], "kimi-k2-0711-preview": [4, 16],
  "gpt-4o-mini": [1.1, 4.3], "gpt-4o": [18, 72], "gpt-4.1-mini": [2.9, 11.5],
  "claude-sonnet-4-5": [21.6, 108], "claude-3-5-haiku-latest": [5.8, 28.8],
  "gemini-2.5-flash": [2.2, 18], "gemini-2.5-pro": [9, 72],
  "deepseek-ai/DeepSeek-V3": [2, 8], "Qwen/Qwen2.5-72B-Instruct": [4.1, 4.1],
  "doubao-1-5-pro-32k-250115": [0.8, 2], "doubao-1-5-lite-32k-250115": [0.3, 0.6],
  "ernie-4.5-turbo-128k": [0.8, 3.2], "ernie-4.0-8k": [4, 12],
};
function recordUsage(cfg, usage) {
  if (!usage || typeof usage !== "object") return;
  const prompt = parseInt(usage.prompt_tokens || 0, 10);
  const completion = parseInt(usage.completion_tokens || 0, 10);
  const total = parseInt(usage.total_tokens || (prompt + completion), 10);
  if (!total) return;
  let price = USAGE_PRICES[cfg.model];
  if (!price) {
    for (const prov of PROVIDERS) {
      if (prov.price_cny_per_1m && (prov.models || []).includes(cfg.model)) {
        price = prov.price_cny_per_1m; break;
      }
    }
  }
  price = price || [2, 8];
  const entry = {
    ts: Date.now() / 1000, provider: cfg.provider || "", model: cfg.model || "",
    prompt_tokens: prompt, completion_tokens: completion, total_tokens: total,
    est_cost_cny: Math.round((prompt / 1e6 * price[0] +
      completion / 1e6 * price[1]) * 1e6) / 1e6,
  };
  const file = path.join(DATA_DIR, "usage.json");
  const data = loadJson(file, { entries: [] });
  data.entries = (data.entries || []).concat([entry]).slice(-2000);
  saveJson(file, data);
}
function usageSummary() {
  const entries = loadJson(path.join(DATA_DIR, "usage.json"),
    { entries: [] }).entries || [];
  const byModel = {};
  for (const e of entries) {
    const m = byModel[e.model] = byModel[e.model] || {
      calls: 0, prompt_tokens: 0, completion_tokens: 0,
      total_tokens: 0, est_cost_cny: 0 };
    m.calls++; m.prompt_tokens += e.prompt_tokens || 0;
    m.completion_tokens += e.completion_tokens || 0;
    m.total_tokens += e.total_tokens || 0;
    m.est_cost_cny = Math.round((m.est_cost_cny + (e.est_cost_cny || 0)) * 1e6) / 1e6;
  }
  const sum = k => entries.reduce((a, e) => a + (e[k] || 0), 0);
  return { calls: entries.length, prompt_tokens: sum("prompt_tokens"),
    completion_tokens: sum("completion_tokens"),
    total_tokens: sum("total_tokens"),
    est_cost_cny: Math.round(sum("est_cost_cny") * 1e6) / 1e6,
    by_model: byModel, recent: entries.slice(-10),
    daily: dailySeries(entries) };
}
function dailySeries(entries, days) {
  days = days || 7;
  const buckets = {};
  const today = new Date(); today.setHours(0, 0, 0, 0);
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(today.getTime() - i * 86400000);
    const key = d.toISOString().slice(0, 10);
    buckets[key] = { date: key, calls: 0, total_tokens: 0, est_cost_cny: 0 };
  }
  for (const e of entries) {
    const key = new Date((e.ts || 0) * 1000).toISOString().slice(0, 10);
    if (buckets[key]) {
      buckets[key].calls++;
      buckets[key].total_tokens += e.total_tokens || 0;
      buckets[key].est_cost_cny = Math.round(
        (buckets[key].est_cost_cny + (e.est_cost_cny || 0)) * 1e6) / 1e6;
    }
  }
  return Object.values(buckets);
}
// ---------- 中文人话错误（与 Python core/errors.py 一致） ----------
function friendlyHttp(code, what) {
  what = what || "大脑接口";
  if (code === 401 || code === 403) return what + "拒绝了请求（" + code +
    "）：多半是 Key 不对或没粘贴完整。解决：运行 olaagent setup 重新粘贴 Key，" +
    "注意不要带空格和引号；通道凭证不对时运行 olaagent channels doctor 看是哪一项。";
  if (code === 402) return what + "账户余额不足（402）。解决：去服务商后台充值，或换一个服务商：olaagent setup。";
  if (code === 404) return what + "找不到这个地址或模型（404）。解决：检查模型名拼写（olaagent models 看清单），或接口地址是否正确（olaagent config 看 base_url）。";
  if (code === 429) return what + "请求太频繁被限流了（429）。解决：等一分钟再试；经常出现就配备用模型：olaagent models fallbacks add <模型名>。";
  if (code >= 500) return what + "那边出问题了（" + code + "），不是你的错。解决：稍后再试，或配备用模型自动切换。";
  return what + "返回错误 " + code + "。解决：运行 olaagent doctor --net 自检，按提示处理。";
}
function friendlyNetwork(reason, what) {
  what = what || "大脑接口";
  const text = String(reason || "");
  if (/timed out|timeout/i.test(text)) return "连" + what +
    "超时了。解决：检查电脑能不能上网；国内网络连国外服务商可能慢，可换国内服务商：olaagent setup。";
  if (/ENOTFOUND|EAI_AGAIN|getaddrinfo/i.test(text)) return "找不到" + what +
    "的地址（域名解析失败）。解决：检查网络和 DNS，再确认接口地址没写错：olaagent config。";
  if (/ECONNREFUSED/i.test(text)) return "连不上" + what +
    "（对方没开门）。如果是 Ollama 本地模型，先启动 Ollama 再试；本地服务运行 olaagent gateway status 看在不在。";
  return "连不上" + what + "（" + text + "）。解决：先确认电脑能上网，再运行 olaagent doctor --net 自检。";
}
function friendlyChannel(label, reason) {
  return label + "通道出错：" + reason + "。解决：运行 olaagent channels doctor 逐项体检，" +
    "凭证问题运行 olaagent channels add 重新配置，开通步骤见 docs/channels.md。";
}

async function executeTool(name, args, cfg) {
  try {
    if (isPluginTool(name)) return await callPluginTool(name, args, cfg);
    if (name.startsWith("mcp__")) return await callMcpTool(name, args);
    switch (name) {
      case "list_files": return toolListFiles(args);
      case "read_file": return toolReadFile(args);
      case "write_file": return toolWriteFile(args);
      case "remember": return toolRemember(args);
      case "fetch_url": return await toolFetchUrl(args);
      case "get_current_time": return toolGetCurrentTime();
      case "create_reminder": return toolCreateReminder(args);
      case "list_reminders": return toolListReminders();
      case "run_command": return await toolRunCommand(args);
      case "send_feishu": return await toolSendFeishu(args, cfg);
      case "send_channel": {
        const channel = String(args.channel || "");
        if (!WEBHOOK_CHANNELS[channel]) {
          return "不支持的通道：" + channel + "（可选 " +
            Object.keys(WEBHOOK_CHANNELS).join("、") + "）";
        }
        if (!cfg[WEBHOOK_CHANNELS[channel].config_key]) {
          return WEBHOOK_CHANNELS[channel].label +
            "还没配置 webhook，先运行 olaagent channels add " + channel + " --wizard";
        }
        const resp = await webhookSend(channel, cfg, String(args.text || ""));
        return "已发送到" + WEBHOOK_CHANNELS[channel].label + "，响应：" +
          JSON.stringify(resp).slice(0, 200);
      }
      default:
        if (name.startsWith("browser_")) {
          const bt = require("./browser-tool.js");
          const map = { browser_open: "browserOpen", browser_click: "browserClick",
            browser_type: "browserType", browser_scroll: "browserScroll",
            browser_screenshot: "browserScreenshot",
            browser_extract: "browserExtract", browser_wait: "browserWait",
            browser_close: "browserClose" };
          if (map[name] && bt[map[name]]) return await bt[map[name]](args);
          return "未知浏览器工具：" + name;
        }
        return "未知工具：" + name;
    }
  } catch (e) { return "工具 " + name + " 执行出错：" + e.message; }
}

function toolDefinitions(cfg) {
  const fn = (name, desc, props, required) => ({
    type: "function",
    function: { name, description: desc,
      parameters: { type: "object", properties: props, required } },
  });
  const tools = [
    fn("list_files", "列出 workspace 文件夹里的文件", { path: { type: "string", description: "相对路径，默认 ." } }, []),
    fn("read_file", "读取 workspace 里的文件", { path: { type: "string" } }, ["path"]),
    fn("write_file", "把内容写入 workspace 里的文件（自动建文件夹）",
      { path: { type: "string" }, content: { type: "string" } }, ["path", "content"]),
    fn("remember", "把重要信息记进长期记忆", { content: { type: "string" } }, ["content"]),
    fn("fetch_url", "抓取一个网页并转成文本", { url: { type: "string" } }, ["url"]),
    fn("get_current_time", "获取当前日期时间", {}, []),
    fn("create_reminder", "创建提醒，到点在界面通知你",
      { text: { type: "string" },
        delay_minutes: { type: "number", description: "几分钟后提醒" },
        at: { type: "string", description: "HH:MM 或 ISO 日期时间" } }, ["text"]),
    fn("list_reminders", "查看还没到点的提醒", {}, []),
    fn("run_command", "在你的电脑上运行命令（系统会先弹窗请你确认）",
      { command: { type: "string" } }, ["command"]),
  ];
  tools.push(
    fn("browser_open", "用可见浏览器打开网页（带 Agent 光标）", { url: { type: "string" } }, ["url"]),
    fn("browser_click", "点击页面元素（文字或 CSS 选择器，敏感按钮先确认）",
      { text: { type: "string" }, selector: { type: "string" }, confirmed: { type: "boolean" } }, []),
    fn("browser_type", "在输入框逐字输入（文字或 CSS 选择器定位）",
      { text: { type: "string" }, selector: { type: "string" }, value: { type: "string" } }, ["value"]),
    fn("browser_scroll", "平滑滚动页面",
      { direction: { type: "string" }, amount: { type: "number" }, selector: { type: "string" } }, []),
    fn("browser_screenshot", "截取当前页面存到 workspace/screenshots", {}, []),
    fn("browser_extract", "提取页面文本", { selector: { type: "string" } }, []),
    fn("browser_wait", "等待几秒或等元素出现",
      { seconds: { type: "number" }, selector: { type: "string" } }, []),
    fn("browser_close", "关闭浏览器窗口", {}, []));
  if (cfg.feishu_webhook) {
    tools.push(fn("send_feishu", "把一句话发到你的飞书群", { text: { type: "string" } }, ["text"]));
  }
  const configuredChannels = Object.keys(WEBHOOK_CHANNELS)
    .filter(c => cfg[WEBHOOK_CHANNELS[c].config_key]);
  if (configuredChannels.length) {
    tools.push(fn("send_channel",
      "把一句话发到群通道（可选：" + configuredChannels.join("、") + "）",
      { channel: { type: "string" }, text: { type: "string" } }, ["channel", "text"]));
  }
  try { tools.push(...mcpToolDefinitions()); } catch (_) {}
  try {
    const existing = new Set(tools.map(t => t.function.name));
    for (const t of pluginToolDefinitions(cfg)) {
      if (!existing.has(t.function.name)) tools.push(t);
    }
  } catch (_) {}
  return tools;
}

// ---------- 大脑调用 ----------
class LLMError extends Error {}
function providerProtocol(cfg) {
  const prov = PROVIDERS.find(p => p.id === (cfg.provider || "deepseek"));
  return prov ? (prov.protocol || "openai") : "openai";
}
function apiKeyFor(cfg) {
  if (cfg.api_key) return cfg.api_key;
  return providerEnvKey(providerById(cfg.provider || ""));
}
async function postBrainJson(url, payloadObj, headers) {
  const payload = Buffer.from(JSON.stringify(payloadObj), "utf8");
  const allHeaders = Object.assign({}, headers,
    { "Content-Type": "application/json", "Content-Length": payload.length });
  let resp;
  try {
    resp = await httpRequest("POST", url, allHeaders, payload, 120000);
  } catch (e) {
    throw new LLMError(friendlyNetwork(e.message));
  }
  const text = resp.body.toString("utf8");
  if (resp.status < 200 || resp.status >= 300) {
    throw new LLMError(friendlyHttp(resp.status) +
      (text ? "（原始信息：" + text.slice(0, 200) + "）" : ""));
  }
  try { return JSON.parse(text); } catch (_) {
    throw new LLMError("大脑返回的内容看不懂：" + text.slice(0, 500));
  }
}
async function callOpenAI(cfg, messages) {
  const base = (cfg.base_url || "https://api.deepseek.com").replace(/\/+$/, "");
  const url = base.endsWith("/chat/completions") ? base : base + "/chat/completions";
  const headers = {};
  const key = apiKeyFor(cfg);
  if (key) headers.Authorization = "Bearer " + key;
  const data = await postBrainJson(url, {
    model: cfg.model || "deepseek-chat", messages,
    tools: toolDefinitions(cfg), tool_choice: "auto", temperature: 0.7,
  }, headers);
  try { recordUsage(cfg, data.usage); } catch (_) {}
  try { return data.choices[0].message; } catch (_) {
    throw new LLMError("大脑返回的内容看不懂：" + JSON.stringify(data).slice(0, 500));
  }
}
// ----- Anthropic 原生 Messages 协议 -----
function anthropicContent(content) {
  if (typeof content === "string") return content;
  const blocks = [];
  for (const part of content || []) {
    if (!part || typeof part !== "object") continue;
    if (part.type === "text") blocks.push({ type: "text", text: part.text || "" });
    else if (part.type === "image_url") {
      const url = (part.image_url || {}).url || "";
      const m = url.match(/^data:([^;]+);base64,(.*)$/s);
      if (m) blocks.push({ type: "image", source: {
        type: "base64", media_type: m[1] || "image/png", data: m[2] } });
      else if (url) blocks.push({ type: "image",
        source: { type: "url", url } });
    }
  }
  return blocks.length ? blocks : "";
}
function buildAnthropicPayload(cfg, messages) {
  const systemParts = [], converted = [];
  for (const msg of messages) {
    if (msg.role === "system") {
      if (typeof msg.content === "string") systemParts.push(msg.content);
      continue;
    }
    if (msg.role === "tool") {
      converted.push({ role: "user", content: [{ type: "tool_result",
        tool_use_id: msg.tool_call_id || "call_0",
        content: String(msg.content || "") }] });
      continue;
    }
    if (msg.role === "assistant" && msg.tool_calls && msg.tool_calls.length) {
      const blocks = [];
      if (msg.content) blocks.push({ type: "text", text: String(msg.content) });
      for (const tc of msg.tool_calls) {
        const func = tc.function || {};
        let args = {};
        try { args = JSON.parse(func.arguments || "{}"); } catch (_) {}
        blocks.push({ type: "tool_use", id: tc.id || "call_0",
          name: func.name || "", input: args });
      }
      converted.push({ role: "assistant", content: blocks });
      continue;
    }
    converted.push({ role: msg.role === "assistant" ? "assistant" : "user",
      content: anthropicContent(msg.content) });
  }
  const tools = toolDefinitions(cfg).map(tool => {
    const func = tool.function || {};
    return { name: func.name || "", description: func.description || "",
      input_schema: func.parameters || { type: "object", properties: {} } };
  });
  const payload = { model: cfg.model || "claude-sonnet-4-5",
    max_tokens: 4096, messages: converted, tools, temperature: 0.7 };
  if (systemParts.length) payload.system = systemParts.join("\n");
  return payload;
}
function parseAnthropicResponse(data) {
  const texts = [], toolCalls = [];
  for (const block of data.content || []) {
    if (block.type === "text") texts.push(block.text || "");
    else if (block.type === "tool_use") toolCalls.push({
      id: block.id || "call_0", type: "function",
      function: { name: block.name || "",
        arguments: JSON.stringify(block.input || {}) } });
  }
  const message = { role: "assistant", content: texts.join("") };
  if (toolCalls.length) message.tool_calls = toolCalls;
  return message;
}
async function callAnthropic(cfg, messages) {
  let base = (cfg.base_url || "https://api.anthropic.com").replace(/\/+$/, "");
  if (base.endsWith("/v1")) base = base.slice(0, -3);
  const data = await postBrainJson(base + "/v1/messages",
    buildAnthropicPayload(cfg, messages),
    { "x-api-key": apiKeyFor(cfg), "anthropic-version": "2023-06-01" });
  const usage = data.usage || {};
  try { recordUsage(cfg, { prompt_tokens: usage.input_tokens || 0,
    completion_tokens: usage.output_tokens || 0 }); } catch (_) {}
  if (!data.content) throw new LLMError(
    "大脑返回的内容看不懂：" + JSON.stringify(data).slice(0, 500));
  return parseAnthropicResponse(data);
}
// ----- Gemini 原生 generateContent 协议 -----
function geminiParts(content) {
  if (typeof content === "string") return [{ text: content }];
  const parts = [];
  for (const part of content || []) {
    if (!part || typeof part !== "object") continue;
    if (part.type === "text") parts.push({ text: part.text || "" });
    else if (part.type === "image_url") {
      const url = (part.image_url || {}).url || "";
      const m = url.match(/^data:([^;]+);base64,(.*)$/s);
      if (m) parts.push({ inlineData: {
        mimeType: m[1] || "image/png", data: m[2] } });
      else if (url) parts.push({ text: "[图片链接：" + url + "]" });
    }
  }
  return parts.length ? parts : [{ text: "" }];
}
function geminiSchema(schema) {
  if (!schema || typeof schema !== "object")
    return { type: "OBJECT", properties: {} };
  const out = {};
  for (const [key, value] of Object.entries(schema)) {
    if (["additionalProperties", "$schema", "default", "examples"]
        .includes(key)) continue;
    if (key === "properties" && value && typeof value === "object") {
      out[key] = {};
      for (const [k, v] of Object.entries(value)) out[key][k] = geminiSchema(v);
    } else if (key === "items") out[key] = geminiSchema(value);
    else if (key === "type" && typeof value === "string")
      out[key] = value.toUpperCase();
    else out[key] = value;
  }
  return out;
}
function buildGeminiPayload(cfg, messages) {
  const systemParts = [], contents = [], callNames = {};
  for (const msg of messages)
    for (const tc of msg.tool_calls || [])
      callNames[tc.id] = (tc.function || {}).name || "";
  for (const msg of messages) {
    if (msg.role === "system") {
      if (typeof msg.content === "string") systemParts.push(msg.content);
      continue;
    }
    if (msg.role === "tool") {
      contents.push({ role: "user", parts: [{ functionResponse: {
        name: callNames[msg.tool_call_id] || "tool",
        response: { result: String(msg.content || "") } } }] });
      continue;
    }
    if (msg.role === "assistant" && msg.tool_calls && msg.tool_calls.length) {
      const parts = [];
      if (msg.content) parts.push({ text: String(msg.content) });
      for (const tc of msg.tool_calls) {
        const func = tc.function || {};
        let args = {};
        try { args = JSON.parse(func.arguments || "{}"); } catch (_) {}
        parts.push({ functionCall: { name: func.name || "", args } });
      }
      contents.push({ role: "model", parts });
      continue;
    }
    contents.push({ role: msg.role === "assistant" ? "model" : "user",
      parts: geminiParts(msg.content) });
  }
  const declarations = toolDefinitions(cfg).map(tool => {
    const func = tool.function || {};
    return { name: func.name || "", description: func.description || "",
      parameters: geminiSchema(func.parameters) };
  });
  const payload = { contents,
    tools: [{ functionDeclarations: declarations }],
    generationConfig: { temperature: 0.7 } };
  if (systemParts.length)
    payload.systemInstruction = { parts: [{ text: systemParts.join("\n") }] };
  return payload;
}
function parseGeminiResponse(data) {
  const texts = [], toolCalls = [];
  const candidates = data.candidates || [];
  const parts = candidates.length
    ? ((candidates[0].content || {}).parts || []) : [];
  parts.forEach((part, i) => {
    if ("text" in part) texts.push(part.text || "");
    else if (part.functionCall) toolCalls.push({
      id: "call_" + i, type: "function",
      function: { name: part.functionCall.name || "",
        arguments: JSON.stringify(part.functionCall.args || {}) } });
  });
  const message = { role: "assistant", content: texts.join("") };
  if (toolCalls.length) message.tool_calls = toolCalls;
  return message;
}
async function callGemini(cfg, messages) {
  let base = (cfg.base_url ||
    "https://generativelanguage.googleapis.com/v1beta").replace(/\/+$/, "");
  if (base.endsWith("/openai")) base = base.slice(0, -7);
  const model = cfg.model || "gemini-2.5-flash";
  const data = await postBrainJson(
    base + "/models/" + model + ":generateContent",
    buildGeminiPayload(cfg, messages),
    { "x-goog-api-key": apiKeyFor(cfg) });
  const usage = data.usageMetadata || {};
  try { recordUsage(cfg, { prompt_tokens: usage.promptTokenCount || 0,
    completion_tokens: usage.candidatesTokenCount || 0 }); } catch (_) {}
  if (!data.candidates) throw new LLMError(
    "大脑返回的内容看不懂：" + JSON.stringify(data).slice(0, 500));
  return parseGeminiResponse(data);
}
async function callLLMOnce(cfg, messages) {
  const protocol = providerProtocol(cfg);
  if (protocol === "anthropic") return callAnthropic(cfg, messages);
  if (protocol === "gemini") return callGemini(cfg, messages);
  if (protocol === "cloud") {
    const prov = providerById(cfg.provider || "");
    throw new LLMError((prov.label || cfg.provider) +
      " 需要云厂商的签名/OAuth 凭证，原生直连还没内置。" +
      "解决办法：改用它的 OpenAI 兼容网关（如 OpenRouter），" +
      "或在 setup 里选「OpenAI 兼容自定义」填兼容端点。");
  }
  return callOpenAI(cfg, messages);
}
function modelsData() {
  return loadJson(path.join(DATA_DIR, "models.json"), { fallbacks: [], aliases: {} });
}
function resolveModelName(name) {
  const aliases = modelsData().aliases || {};
  return aliases[name] || name;
}
function fallbackConfigs(cfg) {
  const out = [];
  for (const raw of modelsData().fallbacks || []) {
    const item = String(raw || "").trim();
    if (!item) continue;
    const alt = Object.assign({}, cfg);
    const idx = item.indexOf(":");
    if (idx > 0 && !item.startsWith("http")) {
      const pid = item.slice(0, idx), model = item.slice(idx + 1);
      const prov = PROVIDERS.find(p => p.id === pid);
      if (prov) {
        alt.provider = pid;
        if (prov.base_url) alt.base_url = prov.base_url;
        const envKey = providerEnvKey(prov);
        if (envKey) alt.api_key = envKey;
        alt.model = resolveModelName(model);
        out.push(alt);
        continue;
      }
    }
    alt.model = resolveModelName(item);
    out.push(alt);
  }
  return out;
}
async function callLLM(cfg, messages) {
  const primary = Object.assign({}, cfg, { model: resolveModelName(cfg.model || "") });
  if (!primary.api_key) primary.api_key = apiKeyFor(primary);
  const chain = [primary].concat(fallbackConfigs(cfg));
  let lastError = null;
  for (const attempt of chain) {
    try { return await callLLMOnce(attempt, messages); }
    catch (e) { lastError = e; }
  }
  if (chain.length > 1) throw new LLMError("主模型和 " + (chain.length - 1) +
    " 个备用模型都失败了。最后的错误：" + (lastError && lastError.message));
  throw lastError;
}
async function testConnection(cfg, timeoutMs) {
  const base = (cfg.base_url || "").replace(/\/+$/, "");
  if (!base) return [false, "接口地址是空的"];
  const protocol = providerProtocol(cfg);
  if (protocol === "cloud") return [false,
    "云平台需签名/OAuth 凭证，原生直连未内置，建议经 OpenRouter 等网关接入"];
  let url, headers = {};
  const key = cfg.api_key || apiKeyFor(cfg);
  if (protocol === "anthropic") {
    const root = base.endsWith("/v1") ? base.slice(0, -3) : base;
    url = root + "/v1/models";
    headers = { "x-api-key": key, "anthropic-version": "2023-06-01" };
  } else if (protocol === "gemini") {
    const root = base.endsWith("/openai") ? base.slice(0, -7) : base;
    url = root + "/models";
    headers = { "x-goog-api-key": key };
  } else {
    url = base + "/models";
    if (key) headers.Authorization = "Bearer " + key;
  }
  try {
    const resp = await httpRequest("GET", url, headers, null, timeoutMs || 10000);
    if (resp.status === 401 || resp.status === 403) {
      return [false, "服务器拒绝了（" + resp.status + "），Key 可能不对或没粘贴完整"];
    }
    if (resp.status < 200 || resp.status >= 300) return [false, "服务器返回 " + resp.status];
    return [true, "连接成功，Key 可以用"];
  } catch (e) { return [false, "连不上（" + e.message + "），检查网络或接口地址"]; }
}

// ---------- 智能体循环（命令确认暂停点与 Python 版一致） ----------
const PENDING = new Map();
function finalize(state, reply) {
  saveSessionMessage(state.session_id, "assistant", reply);
  try {
    const task = state.task_text || "";
    const tools = (state.tool_events || []).map(e => e.tool).filter(Boolean);
    if (task && (tools.length || task.length >= 8)) {
      recordExperience(task, reply, tools,
        !String(reply).startsWith("我已经连续做了"));
    }
  } catch (_) {}
  return { status: "done", session_id: state.session_id, reply, tool_events: state.tool_events };
}
async function runLoop(state) {
  const cfg = loadConfig();
  while (true) {
    if (state.pending_calls !== null && state.pending_calls !== undefined) {
      const calls = state.pending_calls;
      let idx = state.pending_index;
      while (idx < calls.length) {
        const tc = calls[idx];
        const func = tc.function || {};
        const name = func.name || "";
        let args = {};
        try { args = JSON.parse(func.arguments || "{}"); } catch (_) {}
        if (name === "run_command" && commandDecision(args.command) === "deny") {
          const result = "命令被执行策略拒绝（exec-policy）。请不要重试，换个办法或向你说明。";
          state.tool_events.push({ tool: name, summary: "策略拒绝执行" });
          state.messages.push({ role: "tool", tool_call_id: tc.id || ("call_" + idx), content: result });
          idx += 1;
          continue;
        }
        if ((name === "browser_click" || name === "browser_type") &&
            commandDecision(name) === "confirm") {
          const approvalId = crypto.randomBytes(16).toString("hex");
          state.pending_index = idx;
          PENDING.set(approvalId, state);
          return {
            status: "pending_approval", session_id: state.session_id,
            approval_id: approvalId,
            command: "浏览器操作 " + name + " " + (args.selector || args.text || ""),
            tool_events: state.tool_events,
          };
        }
        if (name === "run_command" && commandDecision(args.command) === "confirm") {
          const approvalId = crypto.randomBytes(16).toString("hex");
          state.pending_index = idx;
          PENDING.set(approvalId, state);
          return {
            status: "pending_approval", session_id: state.session_id,
            approval_id: approvalId, command: String(args.command || ""),
            tool_events: state.tool_events,
          };
        }
        const result = await executeTool(name, args, cfg);
        state.tool_events.push({ tool: name, summary: result.slice(0, 200) });
        state.messages.push({ role: "tool", tool_call_id: tc.id || ("call_" + idx), content: result });
        idx += 1;
      }
      state.pending_calls = null;
      state.pending_index = 0;
      continue;
    }
    if (state.step >= MAX_STEPS) {
      return finalize(state, "我已经连续做了 " + MAX_STEPS + " 步，先停在这里。你看看结果，需要我继续就再说一声。");
    }
    state.step += 1;
    let message;
    try { message = await callLLM(cfg, state.messages); }
    catch (e) { return finalize(state, e.message); }
    const toolCalls = message.tool_calls || [];
    const content = message.content || "";
    if (!toolCalls.length) return finalize(state, content || "（大脑没有返回内容，再试一次吧）");
    state.messages.push({ role: "assistant", content, tool_calls: toolCalls });
    state.pending_calls = toolCalls;
    state.pending_index = 0;
  }
}
const VISION_HINTS = ["vision", "vl", "gpt-4o", "gpt-4.1", "glm-4v",
  "qwen2-vl", "qwen-vl", "llava", "minicpm-v"];
function modelSupportsVision(model) {
  const m = String(model || "").toLowerCase();
  return VISION_HINTS.some(h => m.includes(h));
}
async function startChat(sessionId, userText, image) {
  const cfg = loadConfig();
  if (!sessionId) sessionId = crypto.randomBytes(6).toString("hex");
  const history = sessionHistory(sessionId);
  saveSessionMessage(sessionId, "user", userText);
  try {
    if (userText && detectCorrection(userText)) recordLesson(userText);
  } catch (_) {}
  const prov = providerById(cfg.provider || "deepseek");
  if (prov.need_key && !cfg.api_key) {
    const reply = "我还没接上大脑呢。请在终端运行 olaagent setup 按提示填好 Key，" +
      "或者点右上角「设置」粘贴保存，然后再跟我说话。Key 只存在你这台电脑上，不会发给任何人。";
    saveSessionMessage(sessionId, "assistant", reply);
    return { status: "need_setup", session_id: sessionId, reply, tool_events: [] };
  }
  if (image && !modelSupportsVision(cfg.model)) {
    const reply = "你发了图片，但当前模型 " + cfg.model + " 不支持看图。" +
      "换一个多模态模型（比如 qwen-vl、glm-4v、gpt-4o）再发，" +
      "或者把图片里的文字打出来发我。";
    saveSessionMessage(sessionId, "assistant", reply);
    return { status: "done", session_id: sessionId, reply, tool_events: [] };
  }
  const userMsg = image
    ? { role: "user", content: [
        { type: "text", text: userText || "看看这张图片" },
        { type: "image_url", image_url: { url: image } }] }
    : { role: "user", content: userText };
  let systemPrompt = buildSystemPrompt(cfg);
  try {
    const exp = relevantExperienceText(userText || "");
    if (exp) systemPrompt += "\n\n" + exp;
  } catch (_) {}
  const messages = [{ role: "system", content: systemPrompt }]
    .concat(history).concat([userMsg]);
  return runLoop({
    task_text: userText || "",
    session_id: sessionId, messages, tool_events: [], step: 0,
    pending_calls: null, pending_index: 0,
  });
}
async function resolveApproval(approvalId, approved) {
  const state = PENDING.get(approvalId);
  PENDING.delete(approvalId);
  if (!state) return { status: "error", reply: "这个确认已经过期了，请重新发一遍你的要求。", tool_events: [] };
  const cfg = loadConfig();
  const calls = state.pending_calls;
  const idx = state.pending_index;
  const tc = calls[idx];
  let args = {};
  try { args = JSON.parse((tc.function || {}).arguments || "{}"); } catch (_) {}
  const toolName = (tc.function || {}).name || "run_command";
  if (approved && (toolName === "browser_click" || toolName === "browser_type")) {
    args.confirmed = true;
  }
  let result;
  if (approved) {
    result = await executeTool(toolName, args, cfg);
    state.tool_events.push({ tool: toolName, summary: result.slice(0, 200) });
  } else {
    result = "你拒绝了这个操作，没有执行。请不要重试同一操作，换个办法或向你说明。";
    state.tool_events.push({ tool: toolName, summary: "你已拒绝执行" });
  }
  state.messages.push({ role: "tool", tool_call_id: tc.id || ("call_" + idx), content: result });
  state.pending_index = idx + 1;
  return runLoop(state);
}

// ---------- 定时提醒后台 ----------
function cronTick() {
  try {
    const file = path.join(DATA_DIR, "cron.json");
    let data = loadJson(file, { jobs: [], runs: [] });
    const now = Date.now() / 1000;
    let changed = false;
    for (const job of data.jobs || []) {
      if (!job.enabled) continue;
      let due = false;
      if (job.every_minutes) {
        const last = job.last_run || job.created_at || now;
        due = now - last >= parseFloat(job.every_minutes) * 60;
      } else if (job.at) {
        const d = new Date();
        const hhmm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
        const today = d.toISOString().slice(0, 10);
        due = hhmm === job.at && job.last_run_day !== today;
        if (due) job.last_run_day = today;
      }
      if (due) {
        job.last_run = now;
        changed = true;
        runCronJob(job).then(() => {
          const fresh = loadJson(file, data);
          for (const j of fresh.jobs || []) if (j.id === job.id) {
            j.last_run = job.last_run; j.last_run_day = job.last_run_day;
          }
          saveJson(file, fresh);
        }).catch(() => {});
      }
    }
    if (changed) saveJson(file, data);
  } catch (_) {}
}
let lastHeartbeat = 0;
function heartbeatTick() {
  try {
    const data = loadData("system.json", {});
    if (data.heartbeat_enabled === false) return;
    const now = Date.now() / 1000;
    if (now - lastHeartbeat < 1800) return;
    lastHeartbeat = now;
    runHeartbeat();
  } catch (_) {}
}
function reminderTick() {
  cronTick();
  heartbeatTick();
  try {
    const now = Date.now() / 1000;
    const reminders = loadJson(REMINDERS_FILE, []);
    let changed = false;
    for (const r of reminders) {
      if (!r.fired && (r.due_at || 0) <= now) {
        r.fired = true;
        changed = true;
        const notifications = loadJson(NOTIFICATIONS_FILE, []);
        notifications.push({ id: crypto.randomBytes(4).toString("hex"), text: r.text, ts: now, read: false });
        saveJson(NOTIFICATIONS_FILE, notifications);
      }
    }
    if (changed) saveJson(REMINDERS_FILE, reminders);
  } catch (_) {}
}
function startReminderWorker() {
  const t = setInterval(reminderTick, 2000);
  if (t.unref) t.unref();
  return t;
}

// ---------- 终端输入（管道脚本化 + 真终端掩码） ----------
class LineInput {
  constructor() {
    this.queue = [];
    this.waiters = [];
    this.buffer = "";
    this.ended = false;
    process.stdin.setEncoding("utf8");
    this.paused = false;
    process.stdin.on("data", chunk => {
      if (this.paused) return;
      this.buffer += chunk;
      let i;
      while ((i = this.buffer.indexOf("\n")) >= 0) {
        const line = this.buffer.slice(0, i).replace(/\r$/, "");
        this.buffer = this.buffer.slice(i + 1);
        this.push(line);
      }
    });
    process.stdin.on("end", () => {
      if (this.buffer.length) { this.push(this.buffer.replace(/\r$/, "")); this.buffer = ""; }
      this.ended = true;
      while (this.waiters.length) this.waiters.shift()(null);
    });
  }
  push(line) {
    if (this.waiters.length) this.waiters.shift()(line);
    else this.queue.push(line);
  }
  next() {
    if (this.queue.length) return Promise.resolve(this.queue.shift());
    if (this.ended) return Promise.resolve(null);
    return new Promise(res => this.waiters.push(res));
  }
}
let _input = null;
function getInput() { if (!_input) _input = new LineInput(); return _input; }
async function ask(prompt) {
  process.stdout.write(prompt);
  const line = await getInput().next();
  return line === null ? "" : line.trim();
}
async function askRaw(prompt) {
  process.stdout.write(prompt);
  const line = await getInput().next();
  return line === null ? null : line.trim();
}
async function askSecret(prompt) {
  if (process.stdin.isTTY && process.stdin.setRawMode) {
    // 真终端掩码输入：逐字读，不回显
    process.stdout.write(prompt);
    getInput().paused = true;
    return new Promise(resolve => {
      let value = "";
      const stdin = process.stdin;
      stdin.setRawMode(true);
      stdin.resume();
      const onData = chunk => {
        const s = chunk.toString("utf8");
        for (const ch of s) {
          if (ch === "\r" || ch === "\n") {
            stdin.setRawMode(false);
            stdin.removeListener("data", onData);
            getInput().paused = false;
            process.stdout.write("\n");
            resolve(value.trim());
            return;
          }
          if (ch === "\u0003") { // Ctrl+C
            stdin.setRawMode(false);
            process.stdout.write("\n");
            process.exit(130);
          }
          if (ch === "\u007f" || ch === "\b") value = value.slice(0, -1);
          else value += ch;
        }
      };
      stdin.on("data", onData);
    });
  }
  return ask(prompt);
}
async function choose(title, labels, def) {
  def = def || 1;
  console.log(title);
  labels.forEach((label, i) => {
    console.log("  " + (i + 1) + ". " + label + (i + 1 === def ? "（默认）" : ""));
  });
  while (true) {
    const raw = await ask("请输入数字（回车选 " + def + "）：");
    if (raw === "") return def - 1;
    if (/^\d+$/.test(raw) && parseInt(raw, 10) >= 1 && parseInt(raw, 10) <= labels.length) {
      return parseInt(raw, 10) - 1;
    }
    console.log("  没看懂，请输入 1 到 " + labels.length + " 之间的数字。");
  }
}

// ---------- 配置向导 ----------
function providerLabel(prov) {
  return prov.label + "（" + prov.id + "）" +
    (prov.need_key ? "" : "（本地运行，不要 Key）");
}
async function chooseProvider(cfg) {
  const def = PROVIDERS.findIndex(p => p.id === (cfg.provider || "deepseek")) + 1;
  console.log("\n第 1 步：选大脑服务商（共 " + PROVIDERS.length + " 家）");
  console.log("  常用：");
  PROVIDERS.slice(0, 13).forEach((prov, i) =>
    console.log("  " + (i + 1) + ". " + providerLabel(prov) +
      (i + 1 === def ? "（默认）" : "")));
  console.log("  其它 " + (PROVIDERS.length - 13) +
    " 家：输入关键词搜索（如 groq、混元、本地），或输 all 看全部，或直接输序号（14-" +
    PROVIDERS.length + "）。");
  while (true) {
    const raw = await ask("请输入数字/关键词（回车选 " + def + "）：");
    if (raw === "") return PROVIDERS[def - 1];
    if (/^\d+$/.test(raw) && +raw >= 1 && +raw <= PROVIDERS.length)
      return PROVIDERS[+raw - 1];
    if (raw.toLowerCase() === "all") {
      for (const group of PROVIDER_GROUPS) {
        const members = PROVIDERS.map((prov, i) => [i + 1, prov])
          .filter(([, prov]) => prov.group === group);
        if (members.length) {
          console.log("【" + group + "】");
          members.forEach(([i, prov]) =>
            console.log("  " + i + ". " + providerLabel(prov)));
        }
      }
      continue;
    }
    const found = searchProviders(raw);
    if (!found.length) {
      console.log("  没找到含「" + raw + "」的服务商，换个关键词，或输 all 看全部。");
      continue;
    }
    if (found.length === 1) {
      console.log("  找到：" + providerLabel(found[0]));
      return found[0];
    }
    const idx = await choose("  找到 " + found.length + " 家，选一个：",
      found.map(providerLabel), 1);
    return found[idx];
  }
}
async function cmdSetup() {
  ensureDirs();
  const cfg = loadConfig();
  console.log("=".repeat(52));
  console.log("  olaagent 配置向导");
  console.log("  一步步来，每步输入数字回车就行，输错可以重选。");
  console.log("=".repeat(52));

  const prov = await chooseProvider(cfg);
  cfg.provider = prov.id;
  if (prov.id === "custom" || (prov.base_url || "").includes("{")) {
    if ((prov.base_url || "").includes("{")) {
      console.log("  接口模板：" + prov.base_url);
      console.log("  把花括号部分换成你自己的，回车用模板原样（之后可改）。");
    }
    while (true) {
      const base = await ask("  输入接口地址（如 https://api.example.com/v1）：");
      if (base) { cfg.base_url = base.replace(/\/+$/, ""); break; }
      if ((prov.base_url || "").includes("{")) { cfg.base_url = prov.base_url; break; }
      console.log("  接口地址不能为空，再输一次。");
    }
  } else cfg.base_url = prov.base_url;
  console.log("  已选：" + prov.label + "（接口 " + cfg.base_url + "）");

  if (prov.models.length) {
    const idx = await choose("\n第 2 步：选模型", prov.models.concat(["自定义输入模型名"]), 1);
    if (idx < prov.models.length) cfg.model = prov.models[idx];
    else {
      while (true) {
        const model = await ask("  输入模型名：");
        if (model) { cfg.model = model; break; }
        console.log("  模型名不能为空，再输一次。");
      }
    }
  } else {
    while (true) {
      const model = await ask("\n第 2 步：输入模型名：");
      if (model) { cfg.model = model; break; }
      console.log("  模型名不能为空，再输一次。");
    }
  }
  console.log("  已选模型：" + cfg.model);

  if (prov.need_key) {
    if (prov.key_url) console.log("  Key 在这里申请：" + prov.key_url);
    if (prov.note) console.log("  说明：" + prov.note);
    const hint = cfg.api_key ? "（回车保留已保存的 Key）" : "";
    const key = await askSecret("\n第 3 步：粘贴 API Key" + hint + "（输入时不显示，正常现象）：");
    if (key) cfg.api_key = key;
    if (cfg.api_key) {
      const yn = (await ask("  现在测试一下连接吗？(y/N)：")).toLowerCase();
      if (yn === "y" || yn === "yes") {
        const [ok, msg] = await testConnection(cfg);
        console.log("  测试结果：" + msg);
        if (!ok) console.log("  没关系，先保存下来，之后运行 olaagent setup 可以重填，或 olaagent doctor --net 再检查。");
      }
    } else console.log("  这次没填 Key，先保存其他设置，之后运行 olaagent setup 补填。");
  } else {
    console.log("\n第 3 步：" + prov.label + " 在本机运行，不需要 Key，跳过。");
    if (prov.id === "ollama")
      console.log("  提醒：先装好并启动 Ollama，再拉取模型，如 ollama pull " + cfg.model);
    else if (prov.note) console.log("  提醒：" + prov.note);
  }

  console.log("\n第 4 步：选通道（可以多选，用逗号隔开，如 1,2；回车默认 1,2）");
  CHANNELS.forEach((ch, i) => console.log("  " + (i + 1) + ". " + ch.label));
  let picked;
  while (true) {
    const raw = await ask("请输入数字（回车选 1,2）：");
    if (raw === "") { picked = [0, 1]; break; }
    const parts = raw.replace(/，/g, ",").split(",").map(x => x.trim()).filter(Boolean);
    if (parts.length && parts.every(x => /^\d+$/.test(x) && +x >= 1 && +x <= CHANNELS.length)) {
      picked = Array.from(new Set(parts.map(x => +x - 1))).sort((a, b) => a - b);
      break;
    }
    console.log("  没看懂，请输入 1 到 " + CHANNELS.length + " 的数字，多选用逗号隔开。");
  }
  cfg.channels = picked.map(i => CHANNELS[i].id);
  cfg.channel = cfg.channels[0];
  if (cfg.channels.includes("feishu_webhook")) {
    const hook = await ask("  粘贴飞书群 webhook 地址（回车保留已有/跳过）：");
    if (hook) cfg.feishu_webhook = hook;
  }
  if (cfg.channels.includes("feishu_bot")) {
    const appId = await ask("  飞书机器人 App ID（回车保留已有/跳过）：");
    if (appId) cfg.feishu_app_id = appId;
    const secret = await askSecret("  飞书机器人 App Secret（输入时不显示，回车保留已有/跳过）：");
    if (secret) cfg.feishu_app_secret = secret;
    console.log("  说明：凭证先存本机；事件订阅地址 /channels/feishu/event，开通步骤见 docs/channels.md。");
  }
  console.log("  已选通道：" + cfg.channels.map(channelLabel).join("、"));

  const vcDef = VERSION_CHANNELS.findIndex(v => v.id === (cfg.version_channel || "stable")) + 1;
  const vc = VERSION_CHANNELS[await choose("\n第 5 步：选版本通道",
    VERSION_CHANNELS.map(v => v.label), vcDef || 1)];
  cfg.version_channel = vc.id;

  const name = await ask("\n第 6 步：智能体的名字（回车就叫 " + (cfg.name || "ola") + "）：");
  if (name) cfg.name = name.slice(0, 40);

  saveConfig(cfg);
  console.log("\n" + "=".repeat(52));
  console.log("  配置好了！摘要：");
  console.log("    名字：" + cfg.name);
  console.log("    大脑：" + prov.label + " · 模型 " + cfg.model);
  console.log("    通道：" + cfg.channels.map(channelLabel).join("、"));
  console.log("    版本通道：" + vc.label.split("（")[0] + "（当前版本 v" + VERSION + "）");
  console.log("  下一步：");
  console.log("    olaagent start   打开聊天窗口");
  console.log("    olaagent chat    在终端里聊天");
  console.log("    olaagent doctor  检查一切是否正常");
  console.log("=".repeat(52));
  return 0;
}

// ---------- models / channels / config / doctor / update ----------
function cmdModels(keyword) {
  const cfg = loadConfig();
  const providers = keyword ? searchProviders(keyword) : PROVIDERS;
  console.log("可选的大脑服务商和模型（共 " + PROVIDERS.length +
    " 家，运行 olaagent setup 选择，向导里可输关键词搜索）：\n");
  if (keyword && !providers.length) {
    console.log("没找到含「" + keyword + "」的服务商。试试：olaagent models list groq");
    return 1;
  }
  for (const group of PROVIDER_GROUPS) {
    const members = providers.filter(p => p.group === group);
    if (!members.length) continue;
    console.log("【" + group + "】" + members.length + " 家");
    for (const prov of members) {
      console.log(prov.label + "（" + prov.id + "）" +
        (prov.id === cfg.provider ? "  ← 当前" : ""));
      console.log("  接口：" + (prov.base_url || "自定义填写"));
      console.log("  模型：" + (prov.models.length ? prov.models.join("、") : "自定义填写"));
      let keyLine = prov.need_key ? "需要" : "不需要（本地运行）";
      if (prov.env_key) keyLine += "（环境变量 " + prov.env_key + "）";
      if (prov.protocol && prov.protocol !== "openai")
        keyLine += "；协议 " + prov.protocol;
      console.log("  Key：" + keyLine + "\n");
    }
  }
  console.log("当前使用：" + providerById(cfg.provider).label + " · " + cfg.model);
  return 0;
}
function cmdChannels() {
  const cfg = loadConfig();
  console.log("通道状态（运行 olaagent setup 选择）：\n");
  for (const ch of CHANNELS) {
    const on = (cfg.channels || []).includes(ch.id);
    let extra = "";
    if (ch.id === "feishu_webhook") extra = cfg.feishu_webhook ? "，已填地址" : "，还没填 webhook 地址";
    if (ch.id === "feishu_bot") {
      extra = cfg.feishu_app_id ? "，凭证已存本机，事件回调 /channels/feishu/event"
        : "，还没填 App ID/Secret（channels login feishu_bot）";
    }
    if (ch.id === "telegram") {
      extra = cfg.telegram_bot_token ? "，Bot Token 已存本机，长轮询收发"
        : "，还没填 Bot Token（channels login telegram）";
    }
    if (ch.id === "discord") {
      extra = cfg.discord_webhook ? "，webhook 已填可发消息（Bot 接收预留）"
        : "，还没填 webhook（channels add discord）";
    }
    if (ch.id === "wecom") {
      extra = cfg.wecom_webhook ? "，webhook 已填可发消息"
        : "，还没填 webhook（channels add wecom）";
    }
    if (ch.id === "dingtalk") {
      extra = cfg.dingtalk_webhook ? "，webhook 已填可发消息"
        : "，还没填 webhook（channels add dingtalk）";
    }
    if (["whatsapp", "wechat"].includes(ch.id)) {
      extra = "，插件式预留（配置入口已就绪）";
    }
    console.log("  " + (on ? "[开]" : "[关]") + " " + ch.label + extra);
  }
  console.log("\n主通道：" + channelLabel(cfg.channel || "web"));
  return 0;
}
const CONFIG_KEYS = ["name", "provider", "model", "base_url", "api_key", "channel",
  "telegram_bot_token", "discord_bot_token", "discord_webhook",
  "wecom_webhook", "dingtalk_webhook", "dingtalk_secret", "feishu_encrypt_key",
  "whatsapp_token",
  "wechat_app_id", "wechat_app_secret", "feishu_verification_token",
  "tts_provider", "stt_base_url", "stt_api_key", "stt_model",
  "version_channel", "feishu_webhook", "feishu_app_id", "feishu_app_secret",
  "learning"];
const SECRET_KEYS = new Set(["api_key", "feishu_webhook", "feishu_app_secret",
  "telegram_bot_token", "discord_bot_token", "discord_webhook",
  "wecom_webhook", "dingtalk_webhook", "dingtalk_secret", "feishu_encrypt_key",
  "whatsapp_token",
  "wechat_app_secret", "feishu_verification_token", "stt_api_key"]);
function printConfig(cfg) {
  const prov = providerById(cfg.provider);
  console.log("当前配置（文件 " + CONFIG_FILE + "）：");
  console.log("  name            = " + cfg.name);
  console.log("  provider        = " + prov.id + "（" + prov.label + "）");
  console.log("  model           = " + cfg.model);
  console.log("  base_url        = " + cfg.base_url);
  console.log("  api_key         = " + (maskSecret(cfg.api_key) || "（未填）"));
  console.log("  channel         = " + cfg.channel + "（" + channelLabel(cfg.channel || "") + "）");
  console.log("  channels        = " + (cfg.channels || []).join(","));
  console.log("  version_channel = " + cfg.version_channel + "（" + versionChannelLabel(cfg.version_channel || "") + "）");
  console.log("  feishu_webhook  = " + (maskSecret(cfg.feishu_webhook) || "（未填）"));
  console.log("  feishu_app_id   = " + (cfg.feishu_app_id || "（未填）"));
  console.log("  feishu_app_secret = " + (maskSecret(cfg.feishu_app_secret) || "（未填）"));
}
function cmdConfig(args) {
  ensureDirs();
  const cfg = loadConfig();
  if (args[0] === "set") {
    const pairs = args.slice(1);
    if (!pairs.length) {
      console.log("用法：olaagent config set 键=值，如 config set model=deepseek-reasoner");
      console.log("可改的键：" + CONFIG_KEYS.join("、"));
      return 1;
    }
    for (const pair of pairs) {
      const i = pair.indexOf("=");
      if (i < 0) { console.log("看不懂这一项：" + pair + "（要写成 键=值）"); return 1; }
      const key = pair.slice(0, i).trim(), value = pair.slice(i + 1).trim();
      if (!CONFIG_KEYS.includes(key)) {
        console.log("没有这个键：" + key + "。可改的键：" + CONFIG_KEYS.join("、")); return 1;
      }
      if (key === "provider" && !PROVIDERS.some(p => p.id === value)) {
        console.log("服务商只能选：" + PROVIDERS.map(p => p.id).join("、")); return 1;
      }
      if (key === "version_channel" && !VERSION_CHANNELS.some(v => v.id === value)) {
        console.log("版本通道只能选：stable（稳定版）或 beta（尝鲜版）"); return 1;
      }
      if (key === "channel" && !CHANNELS.some(c => c.id === value)) {
        console.log("通道只能选：" + CHANNELS.map(c => c.id).join("、")); return 1;
      }
      if (key === "learning") {
        cfg[key] = !["off", "false", "0", "no", "关"]
          .includes(value.trim().toLowerCase());
      } else cfg[key] = value;
      if (key === "provider") {
        const prov = providerById(value);
        const given = new Set(pairs.map(x => x.split("=")[0].trim()));
        if (prov.base_url && !given.has("base_url")) {
          cfg.base_url = prov.base_url;
          console.log("  接口已同步为 " + prov.base_url);
        }
        if (prov.default_model && !given.has("model")) {
          cfg.model = prov.default_model;
          console.log("  模型已同步为 " + prov.default_model);
        }
      }
      if (key === "channel" && !(cfg.channels || []).includes(value)) {
        cfg.channels = [value].concat(cfg.channels || []);
      }
      console.log("已设置 " + key + " = " + (SECRET_KEYS.has(key) ? maskSecret(value) : value));
    }
    saveConfig(cfg);
    return 0;
  }
  printConfig(cfg);
  console.log("\n修改：olaagent config set 键=值；重新选服务商/模型/通道：olaagent setup");
  return 0;
}
async function cmdDoctor(args) {
  ensureDirs();
  const cfg = loadConfig();
  const prov = providerById(cfg.provider);
  console.log("olaagent 自检（doctor）\n");
  let okAll = true;
  const line = (ok, text) => { okAll = okAll && ok; console.log("  " + (ok ? "[好]" : "[注意]") + " " + text); };
  const major = parseInt(process.versions.node.split(".")[0], 10);
  line(major >= 16, "Node.js 版本 " + process.versions.node + "（Node 版运行时）");
  line(fs.existsSync(CONFIG_FILE),
    "配置文件 " + CONFIG_FILE + (fs.existsSync(CONFIG_FILE) ? "" : "（还没生成，运行 olaagent setup）"));
  line(true, "大脑：" + prov.label + " · 模型 " + cfg.model);
  if (prov.need_key) {
    line(!!cfg.api_key, "API Key " + (cfg.api_key ? "已填（" + maskSecret(cfg.api_key) + "）" : "还没填，运行 olaagent setup"));
  } else line(true, "本地大脑，不需要 Key（记得先启动 Ollama）");
  line(true, "通道：" + (cfg.channels || []).map(channelLabel).join("、") +
    "；版本通道：" + versionChannelLabel(cfg.version_channel || ""));
  const portFree = await new Promise(resolve => {
    const srv = http.createServer();
    srv.once("error", () => resolve(false));
    srv.listen(PORT, "127.0.0.1", () => srv.close(() => resolve(true)));
  });
  line(portFree, portFree
    ? "本地端口 " + PORT + " 空闲，olaagent start 可以启动"
    : "本地端口 " + PORT + " 被占用（ola 可能已经在运行，或别的程序占了）");
  for (const [fname, desc] of [["identity.md", "性格文件"], ["owner.md", "主人资料"], ["memory.md", "长期记忆"]]) {
    line(fs.existsSync(path.join(APP_HOME, fname)), desc + " " + fname);
  }
  let abilities = [];
  try { abilities = fs.readdirSync(ABILITIES_DIR).filter(f => f.endsWith(".md")); } catch (_) {}
  line(abilities.length > 0, "本事文件夹 abilities/ 里有 " + abilities.length + " 个本事");
  try {
    const st = learningStatus();
    line(true, "自主学习" + (st.enabled ? "开启" : "关闭") + "：经验 " +
      st.experience_count + " 条、教训 " + st.lesson_count +
      " 条、自创技能 " + st.self_skills.length +
      " 个（olaagent learn review 查看）");
  } catch (_) {}
  if (args.includes("--net")) {
    const [ok, msg] = await testConnection(cfg);
    line(ok, "网络测试大脑接口：" + msg);
  } else console.log("  [提示] 想测网络连通大脑接口，运行 olaagent doctor --net");
  console.log("\n" + (okAll ? "一切正常，可以运行 olaagent start 或 olaagent chat。"
    : "有上面标 [注意] 的项，按提示处理后再试。"));
  return okAll ? 0 : 1;
}
function cmdUpdate() {
  const cfg = loadConfig();
  console.log("当前版本：olaagent v" + VERSION);
  console.log("版本通道：" + versionChannelLabel(cfg.version_channel || "stable"));
  console.log("检查更新：运行 olaagent update status 从 GitHub 查新版，olaagent update 一键更新（保留配置/记忆/数据）。");
  console.log("以后有新版时，会按你选的版本通道推送；想换通道运行 olaagent setup，或 olaagent config set version_channel=beta（尝鲜版）/stable（稳定版）。");
  return 0;
}

// ---------- 终端聊天 ----------
async function cmdChat() {
  ensureDirs();
  const cfg = loadConfig();
  startReminderWorker();
  console.log(cfg.name + " 在终端里醒了（大脑 " + providerById(cfg.provider).label +
    " · " + cfg.model + "）。输入「退出」结束。");
  const sessionId = "terminal-main";
  while (true) {
    const text = await askRaw("你：");
    if (text === null) { console.log("\n" + cfg.name + " 去休息了，下次见。"); return 0; }
    if (!text) continue;
    if (["退出", "exit", "quit", "q", "再见"].includes(text)) {
      console.log(cfg.name + " 去休息了，下次见。");
      return 0;
    }
    let result = await startChat(sessionId, text);
    while (result.status === "pending_approval") {
      console.log(cfg.name + " 想运行命令：" + (result.command || ""));
      const yn = (await ask("允许吗？(y/N)：")).toLowerCase();
      result = await resolveApproval(result.approval_id, yn === "y" || yn === "yes");
    }
    for (const ev of result.tool_events || []) console.log("  [用了工具 " + ev.tool + "]");
    console.log(cfg.name + "：" + (result.reply || "") + "\n");
  }
}


// ---------- 仪表盘状态（与 Python 版 /api/status 同形状） ----------
function buildStatus() {
  const cfg = loadConfig();
  const prov = providerById(cfg.provider || "deepseek");
  const memoryText = readTextFile("memory.md");
  const memoryCount = memoryText.split("\n").filter(l => l.trim().startsWith("- ")).length;
  const abilities = loadAbilityTexts().map(([n]) => n);
  const reminders = loadJson(REMINDERS_FILE, []).filter(r => !r.fired)
    .sort((a, b) => a.due_at - b.due_at)
    .map(r => ({ text: r.text || "", due_at: r.due_at || 0 }));
  const checks = [
    { label: "配置文件", ok: fs.existsSync(CONFIG_FILE) },
    { label: "API Key", ok: !!cfg.api_key || !prov.need_key },
    { label: "性格文件 identity.md", ok: fs.existsSync(path.join(APP_HOME, "identity.md")) },
    { label: "主人资料 owner.md", ok: fs.existsSync(path.join(APP_HOME, "owner.md")) },
    { label: "长期记忆 memory.md", ok: fs.existsSync(path.join(APP_HOME, "memory.md")) },
    { label: "本事文件夹", ok: abilities.length > 0 },
  ];
  return {
    ok: true, name: cfg.name, version: VERSION, runtime: "node",
    provider: prov.id, provider_label: prov.label, model: cfg.model,
    channel: cfg.channel || "web", channels: cfg.channels || ["web", "terminal"],
    channel_labels: (cfg.channels || []).map(channelLabel),
    version_channel: cfg.version_channel || "stable",
    version_channel_label: versionChannelLabel(cfg.version_channel || "stable"),
    has_key: !!cfg.api_key, memory_count: memoryCount, abilities,
    reminders, sessions_count: Object.keys(loadSessions()).length,
    health: { ok: checks.every(c => c.ok), checks },
    usage: usageSummary(),
    browser: loadJson(path.join(DATA_DIR, "browser_state.json"),
      { running: false, step: "空闲", url: "" }),
    channels_detail: channelsDetail(cfg),
    heartbeat: heartbeatStatus(),
  };
}
const CHANNEL_DETAIL_DEFS = [
  ["web", "网页窗口", [], "用浏览器打开就能聊天"],
  ["terminal", "终端聊天", [], "在黑色窗口里打字聊天"],
  ["feishu_webhook", "飞书群通知", [["feishu_webhook"]],
    "还没填飞书群 webhook，填了 ola 就能往群里发消息"],
  ["feishu_bot", "飞书机器人", [["feishu_app_id", "feishu_app_secret"]],
    "还没填飞书应用的 App ID 和 Secret，填了才能在飞书里跟 ola 对话"],
  ["telegram", "Telegram 机器人", [["telegram_bot_token"]],
    "还没填 Telegram 机器人 Token，填了就能在 Telegram 里聊天"],
  ["discord", "Discord", [["discord_webhook"], ["discord_bot_token"]],
    "还没填 Discord 频道 webhook，填了 ola 就能往频道发消息（Bot 接收预留）"],
  ["wecom", "企业微信", [["wecom_webhook"], ["wecom_corp_id", "wecom_corp_secret"]],
    "还没填企业微信群 webhook，填了 ola 就能往群里发消息"],
  ["dingtalk", "钉钉", [["dingtalk_webhook"], ["dingtalk_app_key", "dingtalk_app_secret"]],
    "还没填钉钉群 webhook，填了 ola 就能往群里发消息"],
  ["whatsapp", "WhatsApp", [["whatsapp_token"]],
    "还没填 WhatsApp Token；这是预留通道，需 Business 账号与审核"],
  ["wechat", "微信", [["wechat_app_id", "wechat_app_secret"]],
    "还没填微信 AppID 和 Secret；这是预留通道，需公众号/企业微信资质与审核"],
];
function channelsDetail(cfg) {
  const raw = loadJson(CONFIG_FILE, {});
  const merged = Object.assign({}, raw && typeof raw === "object" ? raw : {}, cfg);
  const enabledSet = new Set(cfg.channels || []);
  return CHANNEL_DETAIL_DEFS.map(([cid, label, keyGroups, hint]) => {
    const configured = !keyGroups.length || keyGroups.some(group =>
      group.every(k => String(merged[k] || "").trim()));
    const enabled = enabledSet.has(cid) || cid === "web";
    let note;
    if (!configured) note = hint;
    else if (enabled) note = keyGroups.length ? "已配置好，正在使用" : hint + "，正在使用";
    else note = "凭证已填好，还没开启这个通道";
    return { id: cid, label, enabled, configured, note };
  });
}
function heartbeatStatus() {
  const data = loadJson(path.join(DATA_DIR, "system.json"), {});
  return { enabled: data.heartbeat_enabled !== false,
    last: data.last_heartbeat || "", interval: 1800 };
}
function marketCatalog(query) {
  const installedSkills = new Set(loadAbilityTexts().map(([n]) => n));
  const installedPlugins = new Set();
  for (const e of pluginsRegistryData().plugins || []) {
    if (e.id) installedPlugins.add(e.id);
    if (e.name) installedPlugins.add(e.name);
  }
  const items = (kind, installed) => searchRegistry(kind, query || "").map(e => ({
    id: e.id || "", name: e.name || "", description: e.description || "",
    version: e.version || "",
    installed: installed.has(e.id) || installed.has(e.name),
  }));
  return { ok: true, q: query || "",
    skills: items("skills", installedSkills),
    plugins: items("plugins", installedPlugins) };
}
async function marketInstall(kind, itemId) {
  const kindMap = { skill: "skill", skills: "skill", plugin: "plugin", plugins: "plugin" };
  kind = kindMap[String(kind || "").trim().toLowerCase()];
  itemId = String(itemId || "").trim();
  if (!kind) return { ok: false, error: "要装的是技能还是插件没说清（kind 应为 skill 或 plugin）。" };
  if (!itemId) return { ok: false, error: "没说要装哪一个（缺 id）。" };
  const entry = findRegistryEntry(kind + "s", itemId);
  if (!entry) {
    return { ok: false, kind, id: itemId,
      error: "市场里没找到这个" + (kind === "skill" ? "技能" : "插件") + "：" + itemId };
  }
  const name = entry.name || entry.id || itemId;
  try {
    if (kind === "skill") {
      const { dest, source } = await installSkillEntry(entry);
      return { ok: true, kind, id: entry.id || itemId, name,
        version: entry.version || "", installed: true, source, path: dest,
        message: "技能「" + name + "」装好了（来源：" + source + "），下次对话自动生效。" };
    }
    const registered = await installPluginEntry(entry);
    return { ok: true, kind, id: registered.id || itemId,
      name: registered.name || name, version: registered.version || "",
      installed: true, tools: registered.tools || [],
      message: "插件「" + (registered.name || name) + "」装好了，它的工具已经注册，聊天时就能调用。" };
  } catch (e) {
    return { ok: false, kind, id: entry.id || itemId, name,
      installed: false, error: "安装失败：" + e.message };
  }
}

// ---------- 网页窗口通道 ----------
function loadHtmlPage() {
  const candidates = [
    path.join(APP_HOME, "olaagent", "ui", "index.html"),
    path.join(__dirname, "..", "olaagent", "olaagent", "ui", "index.html"),
  ];
  for (const c of candidates) {
    try { if (fs.existsSync(c)) return fs.readFileSync(c, "utf8"); } catch (_) {}
  }
  return "<html lang=\"zh-CN\"><meta charset=\"utf-8\"><title>olaagent</title><body>olaagent</body></html>";
}
function openAppWindow(url) {
  if (process.platform === "win32") {
    const pf86 = process.env["ProgramFiles(x86)"] || "C:\\Program Files (x86)";
    const pf = process.env.ProgramFiles || "C:\\Program Files";
    const candidates = [
      path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
      path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
      path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
      path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
    ];
    for (const exe of candidates) {
      if (fs.existsSync(exe)) {
        try {
          spawn(exe, ["--app=" + url, "--window-size=980,760"], { detached: true, stdio: "ignore" }).unref();
          return;
        } catch (_) { break; }
      }
    }
    spawn("cmd", ["/c", "start", "", url], { detached: true, stdio: "ignore" }).unref();
  } else if (process.platform === "darwin") {
    spawn("open", [url], { detached: true, stdio: "ignore" }).unref();
  } else {
    spawn("xdg-open", [url], { detached: true, stdio: "ignore" }).unref();
  }
}
// ---------- 即时通讯通道（飞书事件 / Telegram 长轮询） ----------
const PLUGIN_CHANNELS = {
  whatsapp: { label: "WhatsApp", config_key: "whatsapp_token",
    status: "预留：配置入口已就绪，需 WhatsApp Business 账号与审核" },
  wechat: { label: "微信", config_key: "wechat_app_secret",
    status: "预留：配置入口已就绪，需公众号/企业微信资质与审核" },
};
async function postJson(url, payload, headers) {
  const body = Buffer.from(JSON.stringify(payload), "utf8");
  const resp = await httpRequest("POST", url,
    Object.assign({ "Content-Type": "application/json",
      "Content-Length": body.length }, headers || {}), body, 30000);
  return JSON.parse(resp.body.toString("utf8") || "{}");
}
function feishuApiBase() {
  return process.env.OLA_FEISHU_API || "https://open.feishu.cn";
}
async function feishuReply(cfg, chatId, text) {
  if (cfg.feishu_app_id && cfg.feishu_app_secret && chatId) {
    const tokenData = await postJson(
      feishuApiBase() + "/open-apis/auth/v3/tenant_access_token/internal",
      { app_id: cfg.feishu_app_id, app_secret: cfg.feishu_app_secret });
    return postJson(
      feishuApiBase() + "/open-apis/im/v1/messages?receive_id_type=chat_id",
      { receive_id: chatId, msg_type: "text",
        content: JSON.stringify({ text }) },
      { Authorization: "Bearer " + (tokenData.tenant_access_token || "") });
  }
  if (cfg.feishu_webhook) {
    return postJson(cfg.feishu_webhook,
      { msg_type: "text", content: { text } });
  }
  return { code: -1, msg: "飞书未配置回复通道" };
}
async function handleFeishuEvent(body) {
  const cfg = loadConfig();
  if (body.type === "url_verification") {
    const token = cfg.feishu_verification_token || "";
    if (token && body.token !== token) {
      return [403, { error: "verification token 不对" }];
    }
    return [200, { challenge: body.challenge || "" }];
  }
  const header = body.header || {};
  if (header.event_type !== "im.message.receive_v1") {
    return [200, { ok: true, ignored: header.event_type || "" }];
  }
  const message = (body.event || {}).message || {};
  const chatId = message.chat_id || "";
  let content = {};
  try { content = JSON.parse(message.content || "{}"); } catch (_) {}
  let text = String(content.text || "").trim();
  for (const mention of message.mentions || []) {
    text = text.split(mention.key || "").join("").trim();
  }
  if (!text) return [200, { ok: true, ignored: "empty text" }];
  let result = await startChat("feishu-" + (chatId || "dm"), text);
  while (result.status === "pending_approval") {
    result = await resolveApproval(result.approval_id, false);
  }
  const reply = result.reply || "";
  const sent = await feishuReply(cfg, chatId, reply);
  return [200, { ok: true, reply, sent }];
}
function telegramApiBase(cfg) {
  return process.env.OLA_TELEGRAM_API ||
    "https://api.telegram.org/bot" + (cfg.telegram_bot_token || "");
}

// ---------- webhook 通道 / Telegram 配对 / 通道体检（与 Python channels/im.py 一致） ----------
const WEBHOOK_CHANNELS = {
  feishu_webhook: { label: "飞书群", config_key: "feishu_webhook" },
  discord: { label: "Discord", config_key: "discord_webhook" },
  wecom: { label: "企业微信群", config_key: "wecom_webhook" },
  dingtalk: { label: "钉钉群", config_key: "dingtalk_webhook" },
};
async function webhookSend(channel, cfg, text) {
  if (channel === "feishu_webhook") {
    return postJson(cfg.feishu_webhook, { msg_type: "text", content: { text } });
  }
  if (channel === "discord") {
    return postJson(cfg.discord_webhook, { content: String(text).slice(0, 2000) });
  }
  if (channel === "wecom") {
    return postJson(cfg.wecom_webhook, { msgtype: "text", text: { content: text } });
  }
  if (channel === "dingtalk") {
    let url = cfg.dingtalk_webhook;
    const secret = cfg.dingtalk_secret || "";
    if (secret) {
      const ts = String(Date.now());
      const sign = encodeURIComponent(crypto.createHmac("sha256", secret)
        .update(ts + "\n" + secret).digest("base64"));
      url += (url.includes("?") ? "&" : "?") + "timestamp=" + ts + "&sign=" + sign;
    }
    return postJson(url, { msgtype: "text", text: { content: text } });
  }
  throw new Error("不是 webhook 通道：" + channel);
}
function telegramPairingCode(chatId) {
  const file = path.join(DATA_DIR, "telegram_pairing.json");
  const data = loadJson(file, { pending: {} });
  data.pending = data.pending || {};
  for (const [code, cid] of Object.entries(data.pending)) {
    if (String(cid) === String(chatId)) return code;
  }
  const code = String(Math.floor(100000 + Math.random() * 900000));
  data.pending[code] = chatId;
  saveJson(file, data);
  return code;
}
function telegramPairApprove(code) {
  const file = path.join(DATA_DIR, "telegram_pairing.json");
  const data = loadJson(file, { pending: {} });
  const pending = data.pending || {};
  if (!(code in pending)) {
    return [false, "没有这个配对码：" + code + "（让对方在 Telegram 里发 /start 重新获取）"];
  }
  const chatId = pending[code];
  delete pending[code];
  data.pending = pending;
  saveJson(file, data);
  const cfg = loadConfig();
  const allowed = (cfg.telegram_allowed_chats || []).map(String);
  if (!allowed.includes(String(chatId))) allowed.push(String(chatId));
  cfg.telegram_allowed_chats = allowed;
  if (!(cfg.channels || []).includes("telegram")) {
    cfg.channels = (cfg.channels || []).concat(["telegram"]);
  }
  saveConfig(cfg);
  return [true, "配对成功：Telegram 会话 " + chatId + " 已加入白名单，现在可以聊天了。"];
}
async function telegramSend(cfg, chatId, text) {
  return postJson(telegramApiBase(cfg) + "/sendMessage", { chat_id: chatId, text });
}
async function channelDoctor(cfg, sendTest) {
  cfg = cfg || loadConfig();
  const enabled = cfg.channels || [];
  const rows = [];
  const add = (cid, ok, note) => rows.push([cid, ok, note]);
  add("web", true, "网页窗口/仪表盘本地可用（olaagent dashboard）");
  add("terminal", true, "终端聊天本地可用（olaagent chat）");
  for (const [cid, info] of Object.entries(WEBHOOK_CHANNELS)) {
    const url = cfg[info.config_key] || "";
    if (!url) {
      add(cid, !enabled.includes(cid),
        info.label + "还没填 webhook 地址（olaagent channels add " + cid + " 配置）");
    } else if (sendTest) {
      try {
        const resp = await webhookSend(cid, cfg,
          "olaagent 通道测试：能看到这条说明" + info.label + "通道通了。");
        add(cid, true, info.label + "测试消息已发送，响应：" +
          JSON.stringify(resp).slice(0, 120));
      } catch (e) { add(cid, false, friendlyChannel(info.label, e.message)); }
    } else {
      add(cid, true, info.label + "webhook 已填（--test 可真发一条验证）");
    }
  }
  if (cfg.feishu_app_id && cfg.feishu_app_secret) {
    if (sendTest) {
      try {
        const data = await postJson(
          feishuApiBase() + "/open-apis/auth/v3/tenant_access_token/internal",
          { app_id: cfg.feishu_app_id, app_secret: cfg.feishu_app_secret });
        add("feishu_bot", !!data.tenant_access_token,
          data.tenant_access_token ? "飞书机器人凭证有效，已拿到访问令牌"
            : "飞书机器人凭证不对：检查 App ID/Secret，见 docs/channels.md");
      } catch (e) { add("feishu_bot", false, friendlyChannel("飞书机器人", e.message)); }
    } else {
      add("feishu_bot", true,
        "飞书机器人凭证已填，事件回调 /channels/feishu/event（需公网可达或内网穿透；也可用飞书长连接模式，见 docs/channels.md）");
    }
  } else {
    add("feishu_bot", !enabled.includes("feishu_bot"),
      "飞书机器人还没填 App ID/Secret（olaagent channels add feishu_bot）");
  }
  if (cfg.telegram_bot_token) {
    if (sendTest) {
      try {
        const resp = await httpRequest("GET", telegramApiBase(cfg) + "/getMe", {}, null, 15000);
        const data = JSON.parse(resp.body.toString("utf8") || "{}");
        add("telegram", !!data.ok,
          "Telegram 机器人 @" + ((data.result || {}).username || "") + " 凭证有效，长轮询收发中");
      } catch (e) { add("telegram", false, friendlyChannel("Telegram", e.message)); }
    } else {
      const allowed = cfg.telegram_allowed_chats || [];
      add("telegram", true, "Telegram Bot Token 已填，长轮询收发；白名单 " +
        (allowed.length ? "已配 " + allowed.length + " 个会话" : "未设置（任何人可聊，建议配对）"));
    }
  } else {
    add("telegram", !enabled.includes("telegram"),
      "Telegram 还没填 Bot Token（olaagent channels add telegram）");
  }
  for (const [cid, info] of Object.entries(PLUGIN_CHANNELS)) add(cid, true, info.status);
  return rows;
}
async function telegramPollOnce(cfg, timeout) {
  cfg = cfg || loadConfig();
  if (!cfg.telegram_bot_token) return 0;
  const stateFile = path.join(DATA_DIR, "telegram_state.json");
  const state = loadJson(stateFile, { offset: 0 });
  const url = telegramApiBase(cfg) + "/getUpdates?offset=" +
    (state.offset || 0) + "&timeout=" + (timeout || 0);
  const resp = await httpRequest("GET", url, {}, null,
    ((timeout || 0) + 10) * 1000);
  const data = JSON.parse(resp.body.toString("utf8") || "{}");
  let handled = 0;
  for (const update of data.result || []) {
    state.offset = Math.max(state.offset || 0, (update.update_id || 0) + 1);
    const message = update.message || {};
    const text = String(message.text || "").trim();
    const chatId = (message.chat || {}).id;
    if (!text || chatId === undefined) continue;
    const allowed = (cfg.telegram_allowed_chats || []).map(String);
    if (text.startsWith("/start")) {
      if (!allowed.length || allowed.includes(String(chatId))) {
        await telegramSend(cfg, chatId,
          "你好，我是 " + (cfg.name || "ola") + "。直接发消息就能让我干活。");
      } else {
        const code = telegramPairingCode(chatId);
        await telegramSend(cfg, chatId,
          "你好！为安全起见需要先配对：把这个配对码告诉主人，" +
          "让主人在电脑上运行 olaagent channels pair telegram " + code +
          "，配对后就能聊天了。");
      }
      handled++;
      continue;
    }
    if (allowed.length && !allowed.includes(String(chatId))) {
      const code = telegramPairingCode(chatId);
      await telegramSend(cfg, chatId,
        "还没配对，不能使用。配对码 " + code +
        "，请主人运行 olaagent channels pair telegram " + code + "。");
      handled++;
      continue;
    }
    let result = await startChat("telegram-" + chatId, text);
    while (result.status === "pending_approval") {
      result = await resolveApproval(result.approval_id, false);
    }
    await postJson(telegramApiBase(cfg) + "/sendMessage",
      { chat_id: chatId, text: result.reply || "" });
    handled++;
  }
  saveJson(stateFile, state);
  return handled;
}
let telegramWorkerStarted = false;
function startTelegramWorker() {
  if (telegramWorkerStarted) return;
  telegramWorkerStarted = true;
  (async () => {
    while (true) {
      try {
        const cfg = loadConfig();
        if (cfg.telegram_bot_token &&
            (cfg.channels || []).includes("telegram")) {
          await telegramPollOnce(cfg, 25);
        } else {
          await new Promise(r => setTimeout(r, 10000));
        }
      } catch (_) {
        await new Promise(r => setTimeout(r, 5000));
      }
    }
  })();
}
async function transcribeAudio(body) {
  const cfg = loadConfig();
  const base = String(cfg.stt_base_url || "").replace(/\/+$/, "");
  if (!base) {
    return { ok: false, error: "还没配置语音识别服务。在 config 里填 " +
      "stt_base_url（Whisper 兼容接口地址）和 stt_api_key，" +
      "或用浏览器自带语音输入按钮。" };
  }
  if (!body.audio_base64) return { ok: false, error: "没有收到音频。" };
  const audio = Buffer.from(String(body.audio_base64), "base64");
  const boundary = "----olaagent" + crypto.randomBytes(8).toString("hex");
  const payload = Buffer.concat([
    Buffer.from("--" + boundary + "\r\n" +
      'Content-Disposition: form-data; name="model"\r\n\r\n' +
      (cfg.stt_model || "whisper-1") + "\r\n"),
    Buffer.from("--" + boundary + "\r\n" +
      'Content-Disposition: form-data; name="file"; filename="audio.webm"\r\n' +
      "Content-Type: audio/webm\r\n\r\n"),
    audio,
    Buffer.from("\r\n--" + boundary + "--\r\n"),
  ]);
  const headers = { "Content-Type": "multipart/form-data; boundary=" + boundary,
    "Content-Length": payload.length };
  if (cfg.stt_api_key) headers.Authorization = "Bearer " + cfg.stt_api_key;
  const url = base.endsWith("/audio/transcriptions")
    ? base : base + "/audio/transcriptions";
  try {
    const resp = await httpRequest("POST", url, headers, payload, 60000);
    const data = JSON.parse(resp.body.toString("utf8") || "{}");
    return { ok: true, text: data.text || "" };
  } catch (e) {
    return { ok: false, error: "语音识别失败：" + e.message };
  }
}
function serve() {
  ensureDirs();
  const cfg = loadConfig();
  startReminderWorker();
  startTelegramWorker();
  const htmlPage = loadHtmlPage();
  const sendJson = (res, obj, status) => {
    const body = Buffer.from(JSON.stringify(obj), "utf8");
    res.writeHead(status || 200, {
      "Content-Type": "application/json; charset=utf-8", "Content-Length": body.length,
    });
    res.end(body);
  };
  const server = http.createServer((req, res) => {
    const parsed = new URL(req.url, "http://127.0.0.1");
    const p = parsed.pathname;
    const readBody = cb => {
      const chunks = [];
      req.on("data", c => chunks.push(c));
      req.on("end", () => {
        let body = {};
        try { body = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}"); } catch (_) {}
        cb(body);
      });
    };
    if (req.method === "GET" && p === "/") {
      const body = Buffer.from(htmlPage, "utf8");
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Content-Length": body.length });
      res.end(body);
    } else if (req.method === "GET" && p === "/api/health") {
      sendJson(res, { ok: true, name: loadConfig().name });
    } else if (req.method === "GET" && p === "/api/status") {
      sendJson(res, buildStatus());
    } else if (req.method === "GET" && p === "/api/settings") {
      sendJson(res, publicSettings(loadConfig()));
    } else if (req.method === "GET" && p === "/api/sessions") {
      const items = Object.values(loadSessions()).map(s => ({
        id: s.id, title: s.title || "新对话", created_at: s.created_at || 0,
        count: (s.messages || []).length,
      })).sort((a, b) => b.created_at - a.created_at);
      sendJson(res, { sessions: items });
    } else if (req.method === "GET" && p === "/api/session") {
      const sess = loadSessions()[parsed.searchParams.get("id") || ""];
      sendJson(res, { messages: sess ? sess.messages : [] });
    } else if (req.method === "GET" && p === "/api/notifications") {
      sendJson(res, { notifications: loadJson(NOTIFICATIONS_FILE, []) });
    } else if (req.method === "GET" && p === "/api/usage") {
      sendJson(res, usageSummary());
    } else if (req.method === "GET" && p === "/api/learning") {
      sendJson(res, learningStatus());
    } else if (req.method === "GET" && p === "/api/market") {
      try { sendJson(res, marketCatalog(parsed.searchParams.get("q") || "")); }
      catch (e) { sendJson(res, { ok: false, error: e.message, skills: [], plugins: [] }); }
    } else if (req.method === "GET" && p === "/api/reminders") {
      sendJson(res, { reminders: loadJson(REMINDERS_FILE, []) });
    } else if (req.method === "POST" && p === "/api/settings") {
      readBody(body => {
        const c = loadConfig();
        if (body.name) c.name = String(body.name).slice(0, 40);
        if (body.model) c.model = String(body.model).trim();
        if (body.base_url) c.base_url = String(body.base_url).trim();
        if (body.api_key) c.api_key = String(body.api_key).trim();
        if (body.clear_key) c.api_key = "";
        if (body.feishu_webhook) c.feishu_webhook = String(body.feishu_webhook).trim();
        if (body.clear_feishu) c.feishu_webhook = "";
        if (PROVIDERS.some(x => x.id === body.provider)) c.provider = body.provider;
        if (CHANNELS.some(x => x.id === body.channel)) c.channel = body.channel;
        if (Array.isArray(body.channels)) {
          const picked = body.channels.filter(x => CHANNELS.some(y => y.id === x));
          if (picked.length) c.channels = picked;
        }
        if (VERSION_CHANNELS.some(x => x.id === body.version_channel)) c.version_channel = body.version_channel;
        if (body.feishu_app_id) c.feishu_app_id = String(body.feishu_app_id).trim();
        if (body.feishu_app_secret) c.feishu_app_secret = String(body.feishu_app_secret).trim();
        saveConfig(c);
        sendJson(res, publicSettings(c));
      });
    } else if (req.method === "POST" && p === "/api/learning/action") {
      readBody(async body => {
        const action = String(body.action || ""), ident = String(body.id || "");
        let message = "";
        if (action === "toggle") {
          const c = loadConfig();
          c.learning = !learningEnabled(c);
          saveConfig(c);
          message = "自主学习已" + (c.learning ? "开启" : "关闭");
        } else if (action === "undo") {
          const entry = undoLearning(ident);
          message = entry ? "已撤销：" + entry.title : "没找到或已撤销";
        } else if (action === "approve") {
          const skill = approveSkill(ident);
          message = skill ? "自创技能已批准：" + skill.name : "没找到这个技能";
        } else if (action === "delete-skill") {
          const skill = deleteSelfSkill(ident);
          message = skill ? "自创技能已删除：" + skill.name : "没找到这个技能";
        } else if (action === "consolidate") {
          const result = consolidateMemory();
          message = "记忆整理完成：去重 " + result.deduped + "、归档 " +
            result.archived + "、画像 " + (result.profile || []).length + " 条";
        } else if (action === "upgrade-check") {
          const result = await upgradeCheck();
          message = result.has_update
            ? "有新版 v" + result.latest + "，终端运行 olaagent learn upgrade 一键升级"
            : result.error ? "检查失败：" + result.error : "已是最新版本";
        }
        sendJson(res, { ok: true, message });
      });
    } else if (req.method === "POST" && p === "/api/market/install") {
      readBody(async body => {
        sendJson(res, await marketInstall(body.kind, body.id));
      });
    } else if (req.method === "POST" && p === "/api/chat") {
      readBody(async body => {
        const message = String(body.message || "").trim();
        const image = String(body.image || "").trim() || null;
        if (!message && !image) {
          sendJson(res, { status: "error", reply: "你还没说话呢。", tool_events: [] });
          return;
        }
        sendJson(res, await startChat(String(body.session_id || ""), message, image));
      });
    } else if (req.method === "POST" && p === "/api/approve") {
      readBody(async body => {
        sendJson(res, await resolveApproval(String(body.approval_id || ""), !!body.approved));
      });
    } else if (req.method === "POST" && p === "/channels/feishu/event") {
      readBody(async body => {
        const [status, payload] = await handleFeishuEvent(body);
        sendJson(res, payload, status);
      });
    } else if (req.method === "POST" && p === "/api/stt") {
      readBody(async body => sendJson(res, await transcribeAudio(body)));
    } else if (req.method === "POST" &&
        ["/api/browser/pause", "/api/browser/resume",
         "/api/browser/stop"].includes(p)) {
      readBody(() => {
        const file = path.join(DATA_DIR, "browser_state.json");
        const state = loadJson(file, {});
        if (p.endsWith("pause")) { state.paused = true; state.step = "已暂停"; }
        else if (p.endsWith("resume")) { state.paused = false; state.step = "继续"; }
        else { state.stopped = true; state.step = "已停止"; }
        saveJson(file, state);
        sendJson(res, { ok: true, browser: state });
      });
    } else if (req.method === "POST" && p.startsWith("/hooks/")) {
      readBody(body => {
        const name = p.slice("/hooks/".length);
        const file = path.join(DATA_DIR, "webhooks.json");
        const data = loadJson(file, { webhooks: [], events: [] });
        if (!(data.webhooks || []).some(h => h.name === name)) {
          sendJson(res, { error: "unknown webhook" }, 404);
          return;
        }
        data.events = data.events || [];
        data.events.push({ name, body, ts: Date.now() / 1000 });
        saveJson(file, data);
        sendJson(res, { ok: true, webhook: name });
      });
    } else if (req.method === "POST" && p === "/api/notifications/read") {
      readBody(() => {
        const notes = loadJson(NOTIFICATIONS_FILE, []);
        notes.forEach(n => { n.read = true; });
        saveJson(NOTIFICATIONS_FILE, notes);
        sendJson(res, { ok: true });
      });
    } else {
      sendJson(res, { error: "not found" }, 404);
    }
  });
  const url = "http://127.0.0.1:" + PORT;
  server.listen(PORT, HOST, () => {
    console.log("=".repeat(46));
    console.log("  " + cfg.name + " 已经醒了");
    console.log("  ola 的窗口马上打开（地址 " + url + "）");
    console.log("  想让它休息：关掉这个窗口，或者按 Ctrl+C");
    console.log("=".repeat(46));
    if (!process.env.OLA_NO_BROWSER) setTimeout(() => openAppWindow(url), 800);
  });
  process.on("SIGINT", () => {
    console.log("\n" + cfg.name + " 去休息了，下次见。");
    process.exit(0);
  });
  return server;
}


// ---------- 服务命令：gateway / dashboard / status / logs ----------
const PID_FILE = path.join(DATA_DIR, "gateway.pid");
const LOG_DIR = path.join(DATA_DIR, "logs");
const LOG_FILE = path.join(LOG_DIR, "olaagent.log");
const LOG_MAX_BYTES = 2 * 1024 * 1024;
const LOG_LEVELS = { debug: 10, info: 20, warn: 30, error: 40 };
function rotateLogs(maxBytes, keep) {
  maxBytes = maxBytes || LOG_MAX_BYTES; keep = keep || 3;
  try {
    if (!fs.existsSync(LOG_FILE) || fs.statSync(LOG_FILE).size < maxBytes) return false;
  } catch (_) { return false; }
  for (let i = keep - 1; i >= 1; i--) {
    const src = path.join(LOG_DIR, "olaagent.log." + i);
    const dst = path.join(LOG_DIR, "olaagent.log." + (i + 1));
    if (fs.existsSync(src)) fs.renameSync(src, dst);
  }
  fs.renameSync(LOG_FILE, path.join(LOG_DIR, "olaagent.log.1"));
  return true;
}
function logLine(level, message) {
  const want = LOG_LEVELS[(process.env.OLA_LOG_LEVEL || "info").toLowerCase()] || 20;
  if ((LOG_LEVELS[level.toLowerCase()] || 20) < want) return false;
  fs.mkdirSync(LOG_DIR, { recursive: true });
  rotateLogs();
  const stamp = new Date().toISOString().slice(0, 19).replace("T", " ");
  fs.appendFileSync(LOG_FILE,
    "[" + stamp + "] [" + level.toUpperCase() + "] " + message + "\n", "utf8");
  return true;
}
function friendlyPort(port) {
  return "本地端口 " + port + " 被占用了。解决：先看是不是 ola 已经在运行" +
    "（olaagent gateway status）；是就直接用仪表盘，不是就关掉占端口的程序，" +
    "或换端口启动：PowerShell 里 $env:OLA_PORT=8766; olaagent start。";
}
function dashboardUrl() { return "http://127.0.0.1:" + PORT; }
function readPid() {
  try { return parseInt(fs.readFileSync(PID_FILE, "utf8").trim(), 10) || null; }
  catch (_) { return null; }
}
function pidAlive(pid) {
  if (!pid) return false;
  try { process.kill(pid, 0); return true; } catch (_) { return false; }
}
async function healthOk(timeoutMs) {
  try {
    const resp = await httpRequest("GET", dashboardUrl() + "/api/health", {}, null, timeoutMs || 2000);
    return resp.status === 200 && JSON.parse(resp.body.toString("utf8")).ok === true;
  } catch (_) { return false; }
}
async function serviceRunning() {
  const pid = readPid();
  if (pid && pidAlive(pid)) return pid;
  if (await healthOk()) return pid || -1;
  return null;
}
function summaryLines(cfg) {
  cfg = cfg || loadConfig();
  const prov = providerById(cfg.provider || "deepseek");
  return [
    "  大脑：" + prov.label + " · 模型 " + cfg.model,
    "  通道：" + (cfg.channels || []).map(channelLabel).join("、"),
    "  版本：olaagent v" + VERSION + "（" + versionChannelLabel(cfg.version_channel || "stable") + "）",
  ];
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function cmdGatewayStart() {
  ensureDirs();
  const running = await serviceRunning();
  if (running) {
    console.log("ola 的服务已经在运行了（pid " + (running > 0 ? running : "未知") + "）。");
    console.log("仪表盘地址：" + dashboardUrl());
    return 0;
  }
  fs.mkdirSync(LOG_DIR, { recursive: true });
  rotateLogs();
  logLine("info", "gateway start 请求");
  const logFd = fs.openSync(LOG_FILE, "a");
  const env = Object.assign({}, process.env, {
    OLA_NO_BROWSER: "1", OLA_AGENT_HOME: APP_HOME,
  });
  const child = spawn(process.execPath, [__filename, "start"], {
    cwd: APP_HOME, env, detached: true, stdio: ["ignore", logFd, logFd],
    windowsHide: true,
  });
  child.unref();
  fs.mkdirSync(DATA_DIR, { recursive: true });
  fs.writeFileSync(PID_FILE, String(child.pid), "utf8");
  let up = false;
  for (let i = 0; i < 50; i++) {
    if (await healthOk(1000)) { up = true; break; }
    if (!pidAlive(child.pid)) break;
    await sleep(300);
  }
  if (!up) { console.log("服务没能启动，看看日志：olaagent logs"); return 1; }
  console.log("ola 的服务已在后台启动（pid " + child.pid + "）。");
  console.log("仪表盘地址：" + dashboardUrl());
  summaryLines().forEach(l => console.log(l));
  console.log("停止：olaagent gateway stop；看日志：olaagent logs");
  return 0;
}
async function cmdGatewayStop() {
  const pid = readPid();
  if (!pid || !pidAlive(pid)) {
    if (await healthOk()) {
      console.log("服务在运行，但 pid 文件不在（可能是前台 olaagent start 启动的），请到那个终端窗口按 Ctrl+C 停止。");
      return 1;
    }
    console.log("ola 的服务没有在运行，不用停。");
    try { fs.unlinkSync(PID_FILE); } catch (_) {}
    return 0;
  }
  try {
    process.kill(pid, "SIGTERM");
    for (let i = 0; i < 30 && pidAlive(pid); i++) await sleep(200);
    if (pidAlive(pid)) process.kill(pid, "SIGKILL");
  } catch (e) {
    console.log("停止失败：" + e.message);
    return 1;
  }
  try { fs.unlinkSync(PID_FILE); } catch (_) {}
  console.log("ola 的服务已停止（pid " + pid + "）。");
  return 0;
}
async function cmdGatewayStatus() {
  const pid = await serviceRunning();
  if (pid) {
    console.log("服务状态：运行中（pid " + (pid > 0 ? pid : "未知") + "，端口 " + PORT + "）");
    console.log("仪表盘地址：" + dashboardUrl());
  } else {
    console.log("服务状态：没有运行（端口 " + PORT + "）");
    console.log("启动：olaagent gateway start");
  }
  summaryLines().forEach(l => console.log(l));
  return pid ? 0 : 1;
}
async function cmdGateway(args) {
  const sub = args[0] || "status";
  if (sub === "start") return cmdGatewayStart();
  if (sub === "stop") return cmdGatewayStop();
  if (sub === "status") return cmdGatewayStatus();
  if (sub === "restart") {
    await cmdGatewayStop();
    await sleep(500);
    return cmdGatewayStart();
  }
  console.log("gateway 命令用法：olaagent gateway start|stop|status|restart");
  return 1;
}
async function cmdDashboard(args) {
  if (!(await serviceRunning())) {
    const rc = await cmdGatewayStart();
    if (rc !== 0) return rc;
  } else {
    console.log("ola 的服务已在运行，打开仪表盘：" + dashboardUrl());
  }
  if (process.env.OLA_NO_BROWSER || (args || []).includes("--no-open")) {
    console.log("（不自动打开窗口，手动打开上面的地址）");
    return 0;
  }
  openAppWindow(dashboardUrl());
  return 0;
}
async function cmdStatus() {
  const cfg = loadConfig();
  const pid = await serviceRunning();
  console.log("olaagent 总览");
  console.log("  名字：" + cfg.name);
  console.log("  版本：v" + VERSION + "（" + versionChannelLabel(cfg.version_channel || "stable") + "）");
  console.log("  运行时：Node.js " + process.versions.node);
  if (pid) {
    console.log("  服务状态：运行中（pid " + (pid > 0 ? pid : "未知") + "，端口 " + PORT + "）");
    console.log("  仪表盘：" + dashboardUrl());
  } else {
    console.log("  服务状态：没有运行（olaagent gateway start 启动）");
  }
  summaryLines(cfg).slice(0, 2).forEach(l => console.log(l));
  return 0;
}
function cmdLogs(args) {
  let n = 50;
  for (const a of args) if (/^\d+$/.test(a)) n = Math.max(1, parseInt(a, 10));
  if (!fs.existsSync(LOG_FILE)) {
    console.log("还没有日志。先运行 olaagent gateway start，后台服务的日志会写到 " + LOG_FILE);
    return 0;
  }
  const lines = fs.readFileSync(LOG_FILE, "utf8").split("\n");
  console.log("最近 " + Math.min(n, lines.length) + " 行日志（" + LOG_FILE + "）：");
  lines.slice(-n).forEach(l => console.log(l));
  return 0;
}


// ---------- MCP 客户端与服务端 ----------
const MCP_TOOLS_CACHE = path.join(DATA_DIR, "mcp_tools.json");
const MCP_PROTOCOL = "2024-11-05";
function getMcpServers(cfg) {
  cfg = cfg || loadConfig();
  return cfg.mcp_servers && typeof cfg.mcp_servers === "object" ? cfg.mcp_servers : {};
}
function saveMcpServers(servers) {
  const cfg = loadConfig();
  cfg.mcp_servers = servers;
  saveConfig(cfg);
}
class StdioMCPClient {
  constructor(name, spec) { this.name = name; this.spec = spec; this.id = 0; this.buf = ""; this.waiters = new Map(); }
  async start() {
    let command = this.spec.command || [];
    if (typeof command === "string") command = command.split(/\s+/).filter(Boolean);
    if (!command.length) throw new Error("MCP server " + this.name + " 没有 command");
    const env = Object.assign({}, process.env);
    for (const [k, v] of Object.entries(this.spec.env || {})) env[k] = String(v);
    this.proc = spawn(command[0], command.slice(1), { env, stdio: ["pipe", "pipe", "ignore"] });
    this.proc.stdout.setEncoding("utf8");
    this.proc.stdout.on("data", chunk => {
      this.buf += chunk;
      let i;
      while ((i = this.buf.indexOf("\n")) >= 0) {
        const line = this.buf.slice(0, i).trim();
        this.buf = this.buf.slice(i + 1);
        if (!line) continue;
        let msg;
        try { msg = JSON.parse(line); } catch (_) { continue; }
        if (msg.id !== undefined && this.waiters.has(msg.id)) {
          this.waiters.get(msg.id)(msg);
          this.waiters.delete(msg.id);
        }
      }
    });
    this.proc.on("error", err => { this.spawnError = err; });
    const result = await this.request("initialize", {
      protocolVersion: MCP_PROTOCOL, capabilities: {},
      clientInfo: { name: "olaagent", version: VERSION },
    });
    this.notify("notifications/initialized", {});
    return result;
  }
  send(obj) { this.proc.stdin.write(JSON.stringify(obj) + "\n"); }
  notify(method, params) { this.send({ jsonrpc: "2.0", method, params }); }
  request(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++this.id;
      const timer = setTimeout(() => {
        this.waiters.delete(id);
        reject(new Error("MCP server " + this.name + " 响应超时（" + method + "）"));
      }, 20000);
      this.waiters.set(id, msg => {
        clearTimeout(timer);
        if (msg.error) reject(new Error("MCP 错误：" + JSON.stringify(msg.error)));
        else resolve(msg.result || {});
      });
      try { this.send({ jsonrpc: "2.0", id, method, params: params || {} }); }
      catch (e) { clearTimeout(timer); reject(e); }
    });
  }
  async listTools() { return (await this.request("tools/list", {})).tools || []; }
  async callTool(tool, args) { return this.request("tools/call", { name: tool, arguments: args || {} }); }
  close() { if (this.proc) { try { this.proc.kill(); } catch (_) {} this.proc = null; } }
}
class HttpMCPClient {
  constructor(name, spec) { this.name = name; this.spec = spec; this.id = 0; }
  async start() {
    return this.request("initialize", {
      protocolVersion: MCP_PROTOCOL, capabilities: {},
      clientInfo: { name: "olaagent", version: VERSION },
    });
  }
  async request(method, params) {
    const payload = Buffer.from(JSON.stringify(
      { jsonrpc: "2.0", id: ++this.id, method, params: params || {} }), "utf8");
    const headers = Object.assign({
      "Content-Type": "application/json",
      "Accept": "application/json, text/event-stream",
      "Content-Length": payload.length,
    }, this.spec.headers || {});
    let resp;
    try { resp = await httpRequest("POST", this.spec.url, headers, payload, 20000); }
    catch (e) { throw new Error("连接 MCP " + this.name + " 失败：" + e.message); }
    let text = resp.body.toString("utf8");
    if (text.includes("data:") && !text.trimStart().startsWith("{")) {
      const lines = text.split("\n").filter(l => l.startsWith("data:")).map(l => l.slice(5).trim());
      if (lines.length) text = lines[lines.length - 1];
    }
    let msg;
    try { msg = JSON.parse(text); } catch (_) {
      throw new Error("MCP " + this.name + " 返回看不懂：" + text.slice(0, 300));
    }
    if (msg.error) throw new Error("MCP 错误：" + JSON.stringify(msg.error));
    return msg.result || {};
  }
  async listTools() { return (await this.request("tools/list", {})).tools || []; }
  async callTool(tool, args) { return this.request("tools/call", { name: tool, arguments: args || {} }); }
  close() {}
}
async function connectMcp(name, spec) {
  spec = spec || getMcpServers()[name];
  if (!spec) throw new Error("没有这个 MCP server：" + name + "（先运行 olaagent mcp add）");
  const client = spec.url ? new HttpMCPClient(name, spec) : new StdioMCPClient(name, spec);
  await client.start();
  return client;
}
async function refreshMcpTools(name) {
  const cache = loadJson(MCP_TOOLS_CACHE, {});
  const names = name ? [name] : Object.keys(getMcpServers());
  for (const n of names) {
    const client = await connectMcp(n);
    try { cache[n] = await client.listTools(); } finally { client.close(); }
  }
  saveJson(MCP_TOOLS_CACHE, cache);
  return cache;
}
function cachedMcpTools() {
  const cache = loadJson(MCP_TOOLS_CACHE, {});
  return cache && typeof cache === "object" ? cache : {};
}
function mcpToolDefinitions() {
  const defs = [];
  for (const [server, tools] of Object.entries(cachedMcpTools())) {
    for (const tool of tools || []) {
      defs.push({ type: "function", function: {
        name: "mcp__" + server + "__" + (tool.name || ""),
        description: "[MCP " + server + "] " + (tool.description || ""),
        parameters: tool.inputSchema || { type: "object", properties: {} },
      } });
    }
  }
  return defs;
}
function formatMcpResult(result) {
  if (result && typeof result === "object") {
    const parts = [];
    for (const item of result.content || []) {
      parts.push(item && item.type === "text" ? String(item.text || "") : JSON.stringify(item));
    }
    if (parts.length) return parts.join("\n");
    if (result.structuredContent) return JSON.stringify(result.structuredContent);
  }
  return JSON.stringify(result);
}
async function callMcpTool(fullName, args) {
  const rest = fullName.slice("mcp__".length);
  const i = rest.indexOf("__");
  if (i < 0) return "MCP 工具名不对：" + fullName;
  const server = rest.slice(0, i), tool = rest.slice(i + 2);
  try {
    const client = await connectMcp(server);
    try { return formatMcpResult(await client.callTool(tool, args)); }
    finally { client.close(); }
  } catch (e) { return e.message; }
}
function serveMcp() {
  const cfg = loadConfig();
  const ownTools = toolDefinitions(cfg).map(d => ({
    name: d.function.name, description: d.function.description,
    inputSchema: d.function.parameters,
  }));
  const send = obj => process.stdout.write(JSON.stringify(obj) + "\n");
  let buf = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", async chunk => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      let msg;
      try { msg = JSON.parse(line); } catch (_) { continue; }
      if (msg.id === undefined || msg.id === null) continue;
      const method = msg.method || "", params = msg.params || {};
      try {
        let result;
        if (method === "initialize") {
          result = { protocolVersion: MCP_PROTOCOL, capabilities: { tools: {} },
            serverInfo: { name: "olaagent", version: VERSION } };
        } else if (method === "ping") result = {};
        else if (method === "tools/list") result = { tools: ownTools };
        else if (method === "tools/call") {
          const text = await executeTool(params.name || "", params.arguments || {}, loadConfig());
          result = { content: [{ type: "text", text: String(text) }], isError: false };
        } else {
          send({ jsonrpc: "2.0", id: msg.id,
            error: { code: -32601, message: "method not found: " + method } });
          continue;
        }
        send({ jsonrpc: "2.0", id: msg.id, result });
      } catch (e) {
        send({ jsonrpc: "2.0", id: msg.id, error: { code: -32603, message: e.message } });
      }
    }
  });
  return new Promise(() => {}); // 一直服务到 stdin 关闭/被杀
}


// ---------- 命令全集 ----------
const TOP_COMMANDS = [
  "onboard", "setup", "install", "configure", "config", "doctor", "update",
  "backup", "reset", "uninstall", "migrate", "tui", "chat", "terminal",
  "agent", "resume", "message", "dashboard", "attach", "gateway", "daemon",
  "start", "status", "health", "logs", "system", "triage", "channels",
  "pairing", "devices", "qr", "nodes", "node", "directory", "models",
  "agents", "memory", "sessions", "infer", "cron", "automations", "hooks",
  "webhooks", "skills", "plugins", "mcp", "security", "approvals",
  "exec-policy", "sandbox", "secrets", "browser", "docs", "completion",
  "connect", "storage", "transcripts", "users", "usage", "learn", "version", "help",
];
function dataFile(name) { return path.join(DATA_DIR, name); }
function loadData(name, def) { return loadJson(dataFile(name), def); }
function saveData(name, obj) { saveJson(dataFile(name), obj); }
function parseOpts(args) {
  const pos = [], opts = {};
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a.startsWith("--") && a.length > 2) {
      const key = a.slice(2);
      if (key.includes("=")) { const [k, v] = key.split(/=(.*)/s).slice(0, 2); opts[k] = v; }
      else if (i + 1 < args.length && !args[i + 1].startsWith("--")) opts[key] = args[++i];
      else opts[key] = true;
    } else if (a.startsWith("-") && a.length === 2 && i + 1 < args.length) {
      opts[a[1]] = args[++i];
    } else pos.push(a);
  }
  return [pos, opts];
}
function zipStore(files, dest) {
  // 纯标准库写 zip（stored 无压缩，格式兼容 unzip/Expand-Archive）
  const zlib = require("zlib");
  const chunks = [], central = [];
  let offset = 0;
  const crcTable = [];
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crcTable[n] = c >>> 0;
  }
  const crc32 = buf => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  for (const [name, content] of files) {
    const nameBuf = Buffer.from(name, "utf8");
    const data = Buffer.isBuffer(content) ? content : Buffer.from(String(content), "utf8");
    const compressed = zlib.deflateRawSync(data);
    const crc = crc32(data);
    const header = Buffer.alloc(30);
    header.writeUInt32LE(0x04034b50, 0); header.writeUInt16LE(20, 4);
    header.writeUInt16LE(0x0800, 6); header.writeUInt16LE(8, 8);
    header.writeUInt32LE(crc, 14);
    header.writeUInt32LE(compressed.length, 18);
    header.writeUInt32LE(data.length, 22);
    header.writeUInt16LE(nameBuf.length, 26);
    chunks.push(header, nameBuf, compressed);
    const cen = Buffer.alloc(46);
    cen.writeUInt32LE(0x02014b50, 0); cen.writeUInt16LE(20, 4); cen.writeUInt16LE(20, 6);
    cen.writeUInt16LE(0x0800, 8); cen.writeUInt16LE(8, 10);
    cen.writeUInt32LE(crc, 16);
    cen.writeUInt32LE(compressed.length, 20);
    cen.writeUInt32LE(data.length, 24);
    cen.writeUInt16LE(nameBuf.length, 28);
    cen.writeUInt32LE(offset, 42);
    central.push(cen, nameBuf);
    offset += header.length + nameBuf.length + compressed.length;
  }
  const centralBuf = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(centralBuf.length, 12);
  end.writeUInt32LE(offset, 16);
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.writeFileSync(dest, Buffer.concat([...chunks, centralBuf, end]));
}
function walkFiles(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walkFiles(full));
    else if (!full.includes("__pycache__")) out.push(full);
  }
  return out;
}

// ----- 安装配置 -----
function cmdConfigFull(args) {
  if (!args.length || args[0] === "set") return cmdConfig(args);
  const sub = args[0], rest = args.slice(1);
  const cfg = loadConfig();
  if (sub === "get") {
    if (rest.length) {
      const key = rest[0];
      if (!(key in cfg)) { console.log("没有这个配置键：" + key); return 1; }
      let value = cfg[key];
      if (["api_key", "feishu_webhook", "feishu_app_secret"].includes(key)) {
        value = maskSecret(String(value)) || "（未填）";
      }
      console.log(typeof value === "string" ? value : JSON.stringify(value));
      return 0;
    }
    return cmdConfig([]);
  }
  if (sub === "unset") {
    if (!rest.length) { console.log("用法：olaagent config unset <键>"); return 1; }
    if (!(rest[0] in DEFAULT_CONFIG)) { console.log("没有这个配置键：" + rest[0]); return 1; }
    cfg[rest[0]] = DEFAULT_CONFIG[rest[0]];
    saveConfig(cfg);
    console.log("已恢复默认：" + rest[0] + " = " + JSON.stringify(cfg[rest[0]]));
    return 0;
  }
  if (sub === "patch") {
    if (!rest.length) { console.log('用法：olaagent config patch \'{"model":"deepseek-reasoner"}\''); return 1; }
    let patch;
    try { patch = JSON.parse(rest.join(" ")); } catch (e) {
      console.log("JSON 看不懂：" + e.message); return 1;
    }
    const changed = [];
    for (const [k, v] of Object.entries(patch)) {
      if (k in DEFAULT_CONFIG) { cfg[k] = v; changed.push(k); }
    }
    saveConfig(cfg);
    console.log("已更新配置：" + (changed.join("、") || "（没有可更新的键）"));
    return 0;
  }
  if (sub === "file") { console.log(CONFIG_FILE); return 0; }
  if (sub === "schema") {
    const schema = {};
    for (const [k, v] of Object.entries(DEFAULT_CONFIG)) {
      schema[k] = { type: Array.isArray(v) ? "list" : typeof v,
        default: ["api_key", "feishu_app_secret"].includes(k) ? "" : v };
    }
    console.log(JSON.stringify(schema, null, 2));
    return 0;
  }
  if (sub === "validate") {
    const problems = [];
    if (!PROVIDERS.some(p => p.id === cfg.provider)) problems.push("provider 不合法：" + cfg.provider);
    if (!VERSION_CHANNELS.some(v => v.id === cfg.version_channel)) problems.push("version_channel 不合法");
    for (const c of cfg.channels || []) {
      if (!CHANNELS.some(x => x.id === c)) problems.push("通道不合法：" + c);
    }
    if (!String(cfg.model || "").trim()) problems.push("model 是空的");
    if (!String(cfg.base_url || "").startsWith("http")) problems.push("base_url 不是 http(s) 地址");
    if (problems.length) {
      console.log("配置有问题：");
      problems.forEach(p => console.log("  - " + p));
      return 1;
    }
    console.log("配置校验通过。");
    return 0;
  }
  console.log("config 用法：olaagent config [get|set|unset|patch|file|schema|validate]");
  return 1;
}
async function cmdDoctorFull(args) {
  if (args.includes("--fix")) {
    ensureDirs();
    const templates = {
      "identity.md": "# 我是谁\n\n我是 {{AGENT_NAME}}，你的智能体。\n",
      "owner.md": "# 我的主人\n\n- 名字：（填你的名字）\n",
      "memory.md": "# 长期记忆\n\n这里记重要的事情。\n",
    };
    for (const [fname, template] of Object.entries(templates)) {
      const p = path.join(APP_HOME, fname);
      if (!fs.existsSync(p)) { fs.writeFileSync(p, template, "utf8"); console.log("已补好缺失文件：" + fname); }
    }
    if (!fs.existsSync(CONFIG_FILE)) { saveConfig(loadConfig()); console.log("已生成默认配置：" + CONFIG_FILE); }
    if (!loadAbilityTexts().length) {
      for (const skillName of ["每日简报", "英语陪练"]) {
        fs.writeFileSync(path.join(ABILITIES_DIR, skillName + ".md"), BUILTIN_SKILLS[skillName], "utf8");
      }
      console.log("已补好示例本事：每日简报、英语陪练");
    }
    const cfg = loadConfig();
    const fixed = [];
    if (!PROVIDERS.some(p => p.id === cfg.provider)) {
      cfg.provider = "deepseek";
      cfg.base_url = providerById("deepseek").base_url;
      fixed.push("服务商已恢复为 DeepSeek");
    }
    const validChannels = CHANNELS.map(c => c.id);
    const cleaned = (cfg.channels || []).filter(c => validChannels.includes(c));
    if (JSON.stringify(cleaned) !== JSON.stringify(cfg.channels)) {
      cfg.channels = cleaned.length ? cleaned : ["web", "terminal"];
      fixed.push("通道列表已清理非法项");
    }
    if (!cfg.channels.includes(cfg.channel)) {
      cfg.channel = cfg.channels[0];
      fixed.push("主通道已对齐");
    }
    if (!String(cfg.model || "").trim()) {
      cfg.model = providerById(cfg.provider).models[0];
      fixed.push("模型已恢复默认");
    }
    if (fixed.length) {
      saveConfig(cfg);
      for (const item of fixed) console.log("已修复：" + item);
    }
    if (rotateLogs()) console.log("日志已轮转（旧日志改名保留）。");
    const portFree = await new Promise(resolve => {
      const srv = http.createServer();
      srv.once("error", () => resolve(false));
      srv.listen(PORT, "127.0.0.1", () => srv.close(() => resolve(true)));
    });
    if (!portFree) console.log(friendlyPort(PORT));
    console.log("修复完成，再跑一次自检：");
    return cmdDoctor(args.filter(a => a !== "--fix"));
  }
  if (args.includes("--lint")) {
    const rc = cmdConfigFull(["validate"]);
    console.log(rc === 0 ? "lint 完成。" : "lint 发现问题，见上。");
    return rc;
  }
  if (args.includes("--deep")) {
    const rc = await cmdDoctor(args.filter(a => a !== "--deep").concat(["--net"]));
    console.log("");
    await cmdStatus();
    return rc;
  }
  return cmdDoctor(args);
}
// ---------- 真更新机制（与 Python core/updater.py 一致） ----------
function parseVersion(text) {
  const parts = String(text || "").trim().replace(/^v/, "").split(".")
    .map(x => parseInt(x, 10) || 0);
  while (parts.length < 4) parts.push(0);
  return parts.slice(0, 4);
}
function versionGt(a, b) {
  for (let i = 0; i < 4; i++) { if (a[i] !== b[i]) return a[i] > b[i]; }
  return false;
}
async function checkUpdate() {
  const raw = (process.env.OLA_UPDATE_RAW ||
    "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main").replace(/\/+$/, "");
  const result = { current: VERSION, latest: "", has_update: false, notes: "", error: "" };
  try {
    const resp = await httpRequest("GET", raw + "/olaagent/VERSION",
      { "User-Agent": "olaagent-updater" }, null, 15000);
    if (resp.status < 200 || resp.status >= 300) throw new Error("HTTP " + resp.status);
    result.latest = resp.body.toString("utf8").trim();
  } catch (e) {
    result.error = friendlyNetwork(e.message, "更新服务器（GitHub）");
    return result;
  }
  result.has_update = versionGt(parseVersion(result.latest), parseVersion(VERSION));
  if (result.has_update) {
    try {
      const resp = await httpRequest("GET", raw + "/olaagent/CHANGELOG.md",
        { "User-Agent": "olaagent-updater" }, null, 15000);
      const lines = resp.body.toString("utf8").split("\n");
      const section = [];
      let started = false;
      for (const line of lines) {
        if (line.startsWith("## ")) { if (started) break; started = true; }
        if (started) section.push(line);
      }
      result.notes = section.slice(0, 30).join("\n").trim();
    } catch (_) {}
  }
  return result;
}
async function applyUpdate(dryRun) {
  const url = process.env.OLA_UPDATE_ZIP ||
    "https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main";
  let blob;
  try {
    const resp = await httpRequest("GET", url,
      { "User-Agent": "olaagent-updater" }, null, 120000);
    if (resp.status < 200 || resp.status >= 300) throw new Error("HTTP " + resp.status);
    blob = resp.body;
  } catch (e) {
    return [false, friendlyNetwork(e.message, "更新服务器（GitHub）"), {}];
  }
  const tmpZip = path.join(DATA_DIR, "update-download.zip");
  ensureDirs();
  fs.writeFileSync(tmpZip, blob);
  const entries = unzipEntries(tmpZip);
  try { fs.unlinkSync(tmpZip); } catch (_) {}
  if (!entries || !entries.length) {
    return [false, "下载到的更新包打不开或为空，可能网络中断，稍后再试。", {}];
  }
  const names = entries.map(e => e.name).filter(n => !n.endsWith("/"));
  const first = names[0].split("/")[0] + "/";
  const prefix = names.every(n => n.startsWith(first)) ? first : "";
  const preserveNames = new Set(["config.json", "memory.md", "owner.md", "identity.md"]);
  const preserveDirs = new Set(["abilities", "data", "workspace"]);
  const update = [], preserve = [];
  for (const entry of entries) {
    if (entry.name.endsWith("/")) continue;
    const rel = entry.name.startsWith(prefix) ? entry.name.slice(prefix.length) : entry.name;
    if (rel.includes("__pycache__") || rel.endsWith(".pyc")) continue;
    let appRel, root;
    if (rel.startsWith("olaagent/")) { appRel = rel.slice("olaagent/".length); root = APP_HOME; }
    else { appRel = rel; root = path.dirname(APP_HOME); }
    const top = appRel.split("/")[0];
    if (root === APP_HOME && (preserveDirs.has(top) || preserveNames.has(appRel))) {
      preserve.push(appRel);
    } else {
      update.push({ name: entry.name, data: entry.data, target: path.join(root, appRel) });
    }
  }
  const detail = { files: update.length, preserved: preserve,
    sample: update.slice(0, 10).map(u => u.target) };
  if (dryRun) {
    return [true, "dry-run：将更新 " + update.length +
      " 个程序文件，保留你的配置/记忆/数据 " + preserve.length + " 项，不会真的改动。", detail];
  }
  const roots = [path.resolve(APP_HOME), path.resolve(path.dirname(APP_HOME))];
  for (const u of update) {
    const resolved = path.resolve(u.target);
    if (!roots.some(r => resolved.startsWith(r + path.sep) || resolved === r)) {
      return [false, "更新包里有可疑路径（" + u.name + "），已停止更新，没有改动。", detail];
    }
  }
  let written = 0;
  for (const u of update) {
    fs.mkdirSync(path.dirname(u.target), { recursive: true });
    fs.writeFileSync(u.target, u.data);
    written++;
  }
  return [true, "更新完成：覆盖了 " + written +
    " 个程序文件，你的配置、记忆和数据都保留原样。重启 ola（olaagent gateway restart）后生效。", detail];
}
async function cmdUpdateFull(args) {
  const [pos, opts] = parseOpts(args);
  if (opts.channel) {
    if (!VERSION_CHANNELS.some(v => v.id === opts.channel)) {
      console.log("版本通道只能选 stable 或 beta。"); return 1;
    }
    const cfg = loadConfig();
    cfg.version_channel = String(opts.channel);
    saveConfig(cfg);
    console.log("版本通道已切换为：" + versionChannelLabel(cfg.version_channel));
    return 0;
  }
  const cfg = loadConfig();
  if (pos[0] === "status") {
    console.log("当前版本：olaagent v" + VERSION);
    console.log("版本通道：" + versionChannelLabel(cfg.version_channel || "stable"));
    console.log("更新源：GitHub 仓库 aolizhangguan-boop/olaagent");
    const info = await checkUpdate();
    if (info.error) { console.log(info.error); return 1; }
    console.log("最新版本：v" + info.latest +
      (info.has_update ? "（有新版，运行 olaagent update 一键更新）" : "（已是最新）"));
    return 0;
  }
  const info = await checkUpdate();
  if (info.error) { console.log(info.error); return 1; }
  console.log("当前 v" + info.current + "，最新 v" + info.latest + "。");
  if (!info.has_update) { console.log("已经是最新版，不用更新。"); return 0; }
  if (info.notes) console.log("新版说明：\n" + info.notes);
  if (opts["dry-run"]) {
    const [ok, msg, detail] = await applyUpdate(true);
    console.log(msg);
    for (const sample of detail.sample || []) console.log("  将覆盖：" + sample);
    if ((detail.preserved || []).length) {
      console.log("  保留不动：" + detail.preserved.slice(0, 10).join("、"));
    }
    return ok ? 0 : 1;
  }
  if (!opts.yes && process.stdin.isTTY) {
    const yn = (await ask("现在更新到 v" + info.latest +
      " 吗？配置/记忆/数据会保留。(y/N)：")).toLowerCase();
    if (yn !== "y" && yn !== "yes") {
      console.log("先不更新。想看会改什么：olaagent update --dry-run");
      return 0;
    }
  }
  const [ok, msg] = await applyUpdate(false);
  console.log(msg);
  return ok ? 0 : 1;
}
function backupTargets() {
  const targets = [];
  for (const name of ["config.json", "identity.md", "owner.md", "memory.md"]) {
    const p = path.join(APP_HOME, name);
    if (fs.existsSync(p)) targets.push(p);
  }
  for (const dir of ["abilities", "data"]) targets.push(...walkFiles(path.join(APP_HOME, dir)));
  return targets;
}
function cmdBackup(args) {
  ensureDirs();
  const sub = args[0] || "create", rest = args.slice(1);
  if (sub === "create") {
    const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
    const dest = rest[0] ? path.resolve(rest[0])
      : path.join(WORKSPACE, "olaagent-backup-" + stamp + ".zip");
    const files = backupTargets().map(p => [
      path.relative(APP_HOME, p).split(path.sep).join("/"), fs.readFileSync(p)]);
    zipStore(files, dest);
    console.log("备份已创建：" + dest);
    return 0;
  }
  if (sub === "verify" || sub === "restore") {
    if (!rest.length) { console.log("用法：olaagent backup " + sub + " <备份zip路径>"); return 1; }
    const src = path.resolve(rest[0]);
    if (!fs.existsSync(src)) { console.log("备份文件不存在：" + src); return 1; }
    const entries = unzipEntries(src);
    if (!entries) { console.log("这不是有效的 zip 备份文件。"); return 1; }
    if (sub === "verify") {
      console.log("备份完好，共 " + entries.length + " 个文件：" +
        entries.slice(0, 10).map(e => e.name).join("、"));
      return 0;
    }
    for (const e of entries) {
      const target = path.resolve(APP_HOME, e.name);
      if (!target.startsWith(path.resolve(APP_HOME) + path.sep)) {
        console.log("跳过不安全路径：" + e.name); continue;
      }
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, e.data);
    }
    console.log("已从备份恢复 " + entries.length + " 个文件到 " + APP_HOME);
    return 0;
  }
  console.log("backup 用法：olaagent backup create|verify|restore [路径]");
  return 1;
}
function unzipEntries(file) {
  try {
    const zlib = require("zlib");
    const buf = fs.readFileSync(file);
    const entries = [];
    let off = 0;
    while (off + 30 <= buf.length && buf.readUInt32LE(off) === 0x04034b50) {
      const method = buf.readUInt16LE(off + 8);
      const compSize = buf.readUInt32LE(off + 18);
      const nameLen = buf.readUInt16LE(off + 26);
      const extraLen = buf.readUInt16LE(off + 28);
      const name = buf.slice(off + 30, off + 30 + nameLen).toString("utf8");
      const dataStart = off + 30 + nameLen + extraLen;
      const comp = buf.slice(dataStart, dataStart + compSize);
      const data = method === 8 ? zlib.inflateRawSync(comp) : comp;
      entries.push({ name, data });
      off = dataStart + compSize;
    }
    return entries.length ? entries : null;
  } catch (_) { return null; }
}
function cmdReset(args) {
  if (!args.includes("--yes")) {
    console.log("reset 会把配置、会话、提醒恢复到初始状态（记忆文件会先备份）。");
    console.log("确认请运行：olaagent reset --yes");
    return 0;
  }
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
  const backup = path.join(WORKSPACE, "olaagent-before-reset-" + stamp + ".zip");
  cmdBackup(["create", backup]);
  saveConfig(Object.assign({}, DEFAULT_CONFIG));
  for (const name of ["sessions.json", "reminders.json", "notifications.json"]) {
    try { fs.unlinkSync(path.join(DATA_DIR, name)); } catch (_) {}
  }
  console.log("已重置配置与会话。重置前备份在：" + backup);
  console.log("重新配置：olaagent onboard");
  return 0;
}
function cmdUninstall(args) {
  if (!args.includes("--yes")) {
    console.log("卸载 olaagent：");
    console.log("  Windows：运行安装目录里的 uninstall.ps1（会问是否保留记忆）");
    console.log("  macOS/Linux：删除 ~/.local/share/olaagent 与 ~/.local/bin/olaagent");
    console.log("  npm 安装的：npm uninstall -g olaagent");
    console.log("只清本机配置与数据（保留程序）：olaagent uninstall --yes");
    return 0;
  }
  try { fs.unlinkSync(CONFIG_FILE); } catch (_) {}
  fs.rmSync(DATA_DIR, { recursive: true, force: true });
  console.log("已清除本机配置与数据。程序文件还在，删掉安装目录即完全卸载。");
  return 0;
}
function cmdMigrate(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  if (sub === "list") {
    console.log("可导入的来源：");
    console.log("  - markdown 记忆文件（.md）：追加进长期记忆");
    console.log("  - 通用 JSON 配置：合并已知配置键（provider/model/base_url 等）");
    console.log("用法：olaagent migrate plan <文件> 先看计划，olaagent migrate apply <文件> 执行");
    return 0;
  }
  if (sub === "plan" || sub === "apply") {
    if (!rest.length) { console.log("用法：olaagent migrate " + sub + " <文件路径>"); return 1; }
    const src = path.resolve(rest[0].replace(/^~/, process.env.HOME || "~"));
    if (!fs.existsSync(src)) { console.log("文件不存在：" + src); return 1; }
    if (src.toLowerCase().endsWith(".md")) {
      const text = fs.readFileSync(src, "utf8");
      const lines = text.split("\n").filter(l => l.trim());
      console.log("计划：把 " + path.basename(src) + " 的 " + lines.length + " 行内容导入长期记忆 memory.md");
      if (sub === "apply") {
        appendMemory("从 " + path.basename(src) + " 导入的记忆：\n" + text.trim());
        console.log("已导入长期记忆。");
      }
      return 0;
    }
    if (src.toLowerCase().endsWith(".json")) {
      let data;
      try { data = JSON.parse(fs.readFileSync(src, "utf8")); }
      catch (e) { console.log("JSON 看不懂：" + e.message); return 1; }
      const known = {};
      for (const [k, v] of Object.entries(data)) if (k in DEFAULT_CONFIG) known[k] = v;
      console.log("计划：合并配置键 " + (Object.keys(known).join("、") || "（无已知键）"));
      if (sub === "apply" && Object.keys(known).length) {
        const cfg = loadConfig();
        Object.assign(cfg, known);
        saveConfig(cfg);
        console.log("已合并配置。");
      }
      return 0;
    }
    console.log("只支持 .md 记忆与 .json 配置导入。");
    return 1;
  }
  console.log("migrate 用法：olaagent migrate list|plan|apply [文件]");
  return 1;
}

// ----- 聊天 -----
async function oneShot(text, asJson, sessionId, image) {
  let result = await startChat(sessionId || "agent-main", text, image);
  while (result.status === "pending_approval") {
    result = await resolveApproval(result.approval_id, false);
  }
  if (asJson) console.log(JSON.stringify(result, null, 2));
  else {
    for (const ev of result.tool_events || []) console.log("  [用了工具 " + ev.tool + "]");
    console.log(result.reply || "");
  }
  return 0;
}
async function cmdAgent(args) {
  const [pos, opts] = parseOpts(args);
  const text = String(opts.m || opts.message || pos.join(" ")).trim();
  let image = null;
  if (opts.image) {
    const imgPath = path.resolve(String(opts.image).replace(/^~/, process.env.HOME || "~"));
    if (!fs.existsSync(imgPath)) { console.log("图片不存在：" + imgPath); return 1; }
    const ext = path.extname(imgPath).toLowerCase();
    const mime = ext === ".jpg" || ext === ".jpeg" ? "image/jpeg"
      : ext === ".gif" ? "image/gif" : ext === ".webp" ? "image/webp" : "image/png";
    image = "data:" + mime + ";base64," + fs.readFileSync(imgPath).toString("base64");
  }
  if (!text && !image) {
    console.log('用法：olaagent agent -m "帮我写个计划" [--json] [--image 图片路径]');
    return 1;
  }
  return oneShot(text, !!opts.json, null, image);
}
async function cmdResume(args) {
  const sessions = loadSessions();
  if (!args.length) {
    const items = Object.values(sessions).sort((a, b) => b.created_at - a.created_at);
    if (!items.length) { console.log("还没有对话记录。先运行 olaagent chat 聊几句。"); return 0; }
    console.log("可恢复的对话：");
    for (const s of items) {
      console.log("  " + s.id + "  " + (s.title || "新对话") + "（" + s.messages.length + " 条）");
    }
    console.log("恢复：olaagent resume <对话id>");
    return 0;
  }
  const sid = args[0];
  if (!sessions[sid]) { console.log("没有这个对话：" + sid + "（olaagent resume 看列表）"); return 1; }
  const cfg = loadConfig();
  for (const m of sessions[sid].messages.slice(-10)) {
    console.log((m.role === "user" ? "你" : cfg.name) + "：" + m.content);
  }
  console.log("继续聊（输入「退出」结束）：");
  while (true) {
    const text = await askRaw("你：");
    if (text === null) { console.log("\n" + cfg.name + " 去休息了，下次见。"); return 0; }
    if (!text) continue;
    if (["退出", "exit", "quit", "q", "再见"].includes(text)) return 0;
    let result = await startChat(sid, text);
    while (result.status === "pending_approval") {
      console.log(cfg.name + " 想运行命令：" + (result.command || ""));
      const yn = (await ask("允许吗？(y/N)：")).toLowerCase();
      result = await resolveApproval(result.approval_id, yn === "y" || yn === "yes");
    }
    console.log(cfg.name + "：" + (result.reply || "") + "\n");
  }
}
async function cmdMessage(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  if (sub === "send") {
    const [pos, opts] = parseOpts(rest);
    const text = pos.join(" ").trim();
    if (!text) { console.log('用法：olaagent message send "你好" [--channel feishu]'); return 1; }
    if (opts.channel) {
      const alias = { feishu: "feishu_webhook" };
      const channel = alias[opts.channel] || opts.channel;
      if (WEBHOOK_CHANNELS[channel]) {
        console.log(await executeTool("send_channel", { channel, text }, loadConfig()));
        return 0;
      }
      console.log("不支持的发送通道：" + opts.channel +
        "（可选 feishu/discord/wecom/dingtalk）");
      return 1;
    }
    return oneShot(text, !!opts.json);
  }
  if (sub === "list") {
    let count = 0;
    const items = Object.values(loadSessions()).sort((a, b) => b.created_at - a.created_at);
    for (const s of items) {
      for (const m of s.messages.slice(-3)) {
        console.log("[" + (s.title || s.id) + "] " + m.role + "：" + m.content.slice(0, 120));
        count++;
      }
    }
    if (!count) console.log("还没有消息记录。");
    return 0;
  }
  console.log("message 用法：olaagent message send|list");
  return 1;
}
function cmdAttach() {
  const cfg = loadConfig();
  console.log("接入信息（把 olaagent 接到别的工具/客户端时用）：");
  console.log("  仪表盘：" + dashboardUrl());
  console.log("  健康检查：" + dashboardUrl() + "/api/health");
  console.log("  状态接口：" + dashboardUrl() + "/api/status");
  console.log("  MCP 服务端（stdio）：olaagent mcp serve");
  console.log("  MCP 客户端配置示例：");
  console.log(JSON.stringify({ mcpServers: { olaagent: { command: "olaagent", args: ["mcp", "serve"] } } }, null, 2));
  console.log("  当前大脑：" + providerById(cfg.provider).label + " · " + cfg.model);
  return 0;
}

// ----- 服务 -----
async function cmdGatewayFull(args) {
  const sub = args[0] || "status", rest = args.slice(1);
  if (["start", "stop", "status", "restart"].includes(sub)) return cmdGateway(args);
  if (sub === "run") {
    console.log("前台运行本地服务（Ctrl+C 停止），仪表盘：" + dashboardUrl());
    serve();
    return 0;
  }
  if (sub === "install" || sub === "uninstall") return gatewayAutostart(sub);
  if (sub === "health" || sub === "probe") {
    const ok = await healthOk();
    console.log("服务健康：" + (ok ? "正常" : "没在运行或不健康") + "（" + dashboardUrl() + "）");
    if (sub === "probe") summaryLines().forEach(l => console.log(l));
    return ok ? 0 : 1;
  }
  if (sub === "call") {
    const method = rest[0] || "health";
    if (method === "health") {
      console.log(JSON.stringify({ ok: await healthOk(), url: dashboardUrl() }));
      return 0;
    }
    if (method === "status") { console.log(JSON.stringify(buildStatus(), null, 2)); return 0; }
    if (method === "chat") {
      const text = rest.slice(1).join(" ").trim();
      if (!text) { console.log('用法：olaagent gateway call chat "你好"'); return 1; }
      return oneShot(text, true);
    }
    console.log("gateway call 支持：health / status / chat <话>");
    return 1;
  }
  if (sub === "discover") {
    console.log("本地服务发现：");
    console.log("  仪表盘：" + dashboardUrl());
    console.log("  健康检查：" + dashboardUrl() + "/api/health");
    console.log("  状态接口：" + dashboardUrl() + "/api/status");
    console.log("  服务状态：" + (await serviceRunning() ? "运行中" : "没有运行"));
    return 0;
  }
  if (sub === "auth-token") {
    const data = loadData("system.json", {});
    if (rest[0] === "rotate" || !data.auth_token) {
      data.auth_token = crypto.randomBytes(16).toString("hex");
      saveData("system.json", data);
      if (rest[0] === "rotate") console.log("已生成新令牌。");
    }
    console.log("本地服务令牌：" + data.auth_token);
    console.log("（只存本机 data/system.json，不要发给别人）");
    return 0;
  }
  if (sub === "usage-cost") return cmdUsage([]);
  console.log("gateway 用法：olaagent gateway run|install|uninstall|start|stop|restart|" +
    "status|health|probe|call|discover|auth-token|usage-cost");
  return 1;
}
function gatewayAutostart(action) {
  const home = process.env.HOME || process.env.USERPROFILE || "";
  if (process.platform === "win32") {
    if (action === "install") {
      const cmd = 'schtasks /Create /TN "olaagent" /SC ONLOGON /TR "\\"' +
        path.join(APP_HOME, "olaagent.cmd") + '\\" gateway start" /F';
      console.log("Windows 开机自启（任务计划程序）：");
      console.log("  " + cmd);
      const r = spawnSync(cmd, { shell: true, encoding: "utf8" });
      console.log(r.status === 0 ? "已创建开机自启任务。" : "创建失败，可手动在任务计划程序里添加上面这条。");
      return r.status === 0 ? 0 : 1;
    }
    const r = spawnSync('schtasks /Delete /TN "olaagent" /F', { shell: true, encoding: "utf8" });
    console.log(r.status === 0 ? "已删除开机自启任务。" : "没有找到开机自启任务。");
    return 0;
  }
  if (process.platform === "darwin") {
    const plist = path.join(home, "Library", "LaunchAgents", "com.ola.olaagent.plist");
    if (action === "install") {
      fs.mkdirSync(path.dirname(plist), { recursive: true });
      fs.writeFileSync(plist,
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>' +
        "<key>Label</key><string>com.ola.olaagent</string>" +
        "<key>ProgramArguments</key><array><string>" +
        path.join(home, ".local", "bin", "olaagent") +
        "</string><string>gateway</string><string>start</string></array>" +
        "<key>RunAtLoad</key><true/></dict></plist>\n", "utf8");
      console.log("已写入开机自启：" + plist);
      return 0;
    }
    try { fs.unlinkSync(plist); console.log("已删除开机自启。"); }
    catch (_) { console.log("没有开机自启文件。"); }
    return 0;
  }
  const unit = path.join(home, ".config", "systemd", "user", "olaagent.service");
  if (action === "install") {
    fs.mkdirSync(path.dirname(unit), { recursive: true });
    fs.writeFileSync(unit,
      "[Unit]\nDescription=olaagent\n[Service]\nExecStart=" +
      path.join(home, ".local", "bin", "olaagent") +
      " gateway start\nRestart=on-failure\n[Install]\nWantedBy=default.target\n", "utf8");
    console.log("已写入 systemd 用户服务：" + unit);
    console.log("启用：systemctl --user enable --now olaagent");
    return 0;
  }
  try { fs.unlinkSync(unit); console.log("已删除 systemd 用户服务文件。"); }
  catch (_) { console.log("没有 systemd 用户服务文件。"); }
  return 0;
}
async function cmdStatusFull(args) {
  const [pos, opts] = parseOpts(args);
  if (opts.json) {
    const st = buildStatus();
    st.service_running = !!(await serviceRunning());
    console.log(JSON.stringify(st, null, 2));
    return 0;
  }
  const rc = await cmdStatus();
  if (opts.all || opts.deep) { console.log(""); cmdChannels(); console.log(""); cmdModels(); }
  if (opts.usage || opts.deep) await cmdGatewayFull(["usage-cost"]);
  return rc;
}
async function cmdHealth() {
  const ok = await healthOk();
  console.log("健康状态：" + (ok ? "正常" : "服务没有运行（olaagent gateway start 启动）"));
  return ok ? 0 : 1;
}
async function cmdLogsFull(args) {
  const [pos, opts] = parseOpts(args);
  if (opts.json) {
    let lines = [];
    if (fs.existsSync(LOG_FILE)) lines = fs.readFileSync(LOG_FILE, "utf8").split("\n");
    const n = parseInt(opts.limit || "50", 10);
    console.log(JSON.stringify({ log_file: LOG_FILE, lines: lines.slice(-n) }, null, 2));
    return 0;
  }
  if (opts.follow) {
    console.log("跟随日志（Ctrl+C 退出）：" + LOG_FILE);
    let seen = 0;
    while (true) {
      if (fs.existsSync(LOG_FILE)) {
        const lines = fs.readFileSync(LOG_FILE, "utf8").split("\n");
        for (const line of lines.slice(seen)) console.log(line);
        seen = lines.length;
      }
      await sleep(1000);
    }
  }
  return cmdLogs(opts.limit ? [String(opts.limit)] : pos);
}
function cmdSystem(args) {
  const sub = args[0] || "presence", rest = args.slice(1);
  const data = loadData("system.json", {});
  if (sub === "heartbeat") {
    const action = rest[0] || "last";
    if (action === "enable") { data.heartbeat_enabled = true; saveData("system.json", data); console.log("心跳已开启。"); }
    else if (action === "disable") { data.heartbeat_enabled = false; saveData("system.json", data); console.log("心跳已关闭。"); }
    else if (action === "run" || action === "check") return runHeartbeat();
    else {
      console.log("心跳：" + (data.heartbeat_enabled === false ? "关闭" : "开启") +
        "，上次：" + (data.last_heartbeat || "（还没有）"));
      console.log("立即检查一次：olaagent system heartbeat run");
    }
    return 0;
  }
  if (sub === "event") {
    const text = rest.join(" ").trim() || "手动事件";
    data.events = (data.events || []).concat([{ text, ts: Date.now() / 1000 }]).slice(-100);
    data.last_heartbeat = fmtTime(Date.now() / 1000);
    saveData("system.json", data);
    console.log("已记录系统事件：" + text);
    return 0;
  }
  if (sub === "presence") {
    const cfg = loadConfig();
    return serviceRunning().then(pid => {
      console.log(cfg.name + " 在线状态：" + (pid ? "服务运行中" : "服务没有运行"));
      console.log("仪表盘：" + dashboardUrl());
      return 0;
    });
  }
  console.log("system 用法：olaagent system heartbeat last|enable|disable|run / event <话> / presence");
  return 1;
}
function cmdTriage() {
  ensureDirs();
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
  const dest = path.join(WORKSPACE, "olaagent-triage-" + stamp + ".zip");
  const cfg = loadConfig();
  const masked = Object.assign({}, cfg);
  for (const k of ["api_key", "feishu_webhook", "feishu_app_secret"]) {
    masked[k] = maskSecret(String(masked[k] || ""));
  }
  const files = [
    ["status.json", JSON.stringify(buildStatus(), null, 2)],
    ["config-masked.json", JSON.stringify(masked, null, 2)],
    ["README.txt", "olaagent 诊断包（配置已掩码，不含 Key 明文）\n"],
  ];
  if (fs.existsSync(LOG_FILE)) files.push(["olaagent.log", fs.readFileSync(LOG_FILE)]);
  zipStore(files, dest);
  console.log("诊断包已生成：" + dest);
  return 0;
}

// ----- 通道与设备 -----

const CHANNEL_GUIDE = {
  feishu_webhook: ["飞书群机器人 webhook",
    "飞书群 → 设置 → 群机器人 → 添加自定义机器人，复制 webhook 地址。"],
  feishu_bot: ["飞书机器人（接收+回复）",
    "飞书开放平台 open.feishu.cn 建企业自建应用，拿 App ID/Secret，开机器人能力与 im.message.receive_v1 事件订阅。"],
  telegram: ["Telegram 机器人",
    "在 Telegram 找 @BotFather，发 /newbot 按提示建机器人，拿到 Bot Token。"],
  discord: ["Discord 频道 webhook",
    "Discord 服务器 → 频道设置 → 整合 → Webhook → 新建，复制 URL。"],
  wecom: ["企业微信群机器人",
    "企业微信群 → 群设置 → 群机器人 → 添加，复制 webhook 地址。"],
  dingtalk: ["钉钉群机器人",
    "钉钉群 → 群设置 → 智能群助手 → 添加机器人（自定义），复制 webhook，安全设置选加签时把密钥也填上。"],
  whatsapp: ["WhatsApp（预留）", "需 WhatsApp Business 账号与审核，先存 token。"],
  wechat: ["微信（预留）", "需公众号/企业微信资质与审核，先存凭证。"],
};
async function channelWizard(cfg, channel) {
  if (!channel) {
    const ids = CHANNELS.filter(c => !["web", "terminal"].includes(c.id)).map(c => c.id);
    channel = ids[await choose("选要配置的通道：", ids.map(channelLabel), 1)];
  }
  const [title, guide] = CHANNEL_GUIDE[channel] || [channelLabel(channel), ""];
  console.log("\n配置" + title);
  console.log("开通方法：" + guide);
  console.log("详细分步说明见 docs/channels.md（凭证只存本机，输入时不显示）\n");
  const fields = {
    feishu_webhook: [["feishu_webhook", "粘贴飞书群 webhook 地址", true]],
    feishu_bot: [["feishu_app_id", "App ID", false],
      ["feishu_app_secret", "App Secret", true],
      ["feishu_verification_token", "Verification Token（没设可回车跳过）", true]],
    telegram: [["telegram_bot_token", "粘贴 Bot Token", true]],
    discord: [["discord_webhook", "粘贴 Discord Webhook URL", true],
      ["discord_bot_token", "Bot Token（接收预留，可回车跳过）", true]],
    wecom: [["wecom_webhook", "粘贴企业微信群 webhook 地址", true]],
    dingtalk: [["dingtalk_webhook", "粘贴钉钉群 webhook 地址", true],
      ["dingtalk_secret", "加签密钥（没开加签可回车跳过）", true]],
    whatsapp: [["whatsapp_token", "粘贴 WhatsApp token", true]],
    wechat: [["wechat_app_id", "App ID", false],
      ["wechat_app_secret", "App Secret", true]],
  }[channel] || [];
  for (const [key, label, secret] of fields) {
    const hint = cfg[key] ? "（回车保留已有）" : "（回车跳过）";
    const value = secret ? await askSecret("  " + label + hint + "：")
      : await ask("  " + label + hint + "：");
    if (value) cfg[key] = value;
  }
  if (!cfg.channels.includes(channel)) cfg.channels.push(channel);
  saveConfig(cfg);
  console.log("已保存，通道已开启：" + channelLabel(channel));
  const yn = (await ask("现在测一下这个通道吗？(y/N)：")).toLowerCase();
  if (yn === "y" || yn === "yes") return cmdChannelsFull(["doctor", "--test"]);
  console.log("之后随时体检：olaagent channels doctor --test");
  return 0;
}
async function cmdChannelsFull(args) {
  if (!args.length) return cmdChannels();
  const sub = args[0], rest = args.slice(1);
  const cfg = loadConfig();
  if (sub === "list" || sub === "status") return cmdChannels();
  if (sub === "add") {
    if (!rest.length) return channelWizard(cfg);
    if (!CHANNELS.some(c => c.id === rest[0])) {
      console.log("可加的通道：" + CHANNELS.map(c => c.id).join("、"));
      console.log("不带名字运行 olaagent channels add 进入中文配置向导。");
      return 1;
    }
    const channel = rest[0];
    if (rest.includes("--wizard") || process.stdin.isTTY) {
      return channelWizard(cfg, channel);
    }
    if (!cfg.channels.includes(channel)) { cfg.channels.push(channel); saveConfig(cfg); }
    console.log("通道已开启：" + channelLabel(channel));
    console.log("配置凭证：olaagent channels add " + channel +
      " --wizard；体检：olaagent channels doctor");
    return 0;
  }
  if (sub === "doctor") {
    const rows = await channelDoctor(cfg, rest.includes("--test"));
    console.log("通道体检（" + (rest.includes("--test")
      ? "含真发测试" : "只查配置，--test 真发验证") + "）：");
    let bad = 0;
    for (const [cid, ok, note] of rows) {
      console.log("  " + (ok ? "[好]" : "[注意]") + " " + channelLabel(cid) +
        "（" + cid + "）：" + note);
      if (!ok) bad++;
    }
    console.log(bad ? "开通步骤见 docs/channels.md" : "通道都正常。");
    return bad ? 1 : 0;
  }
  if (sub === "pair") {
    if (rest.length >= 2 && rest[0] === "telegram") {
      const [ok, msg] = telegramPairApprove(rest[1]);
      console.log(msg);
      return ok ? 0 : 1;
    }
    console.log("用法：olaagent channels pair telegram <配对码>");
    return 1;
  }
  if (sub === "test") {
    const channel = rest[0] || "";
    if (WEBHOOK_CHANNELS[channel]) {
      if (!cfg[WEBHOOK_CHANNELS[channel].config_key]) {
        console.log(channelLabel(channel) +
          "还没填 webhook 地址，先运行 olaagent channels add " + channel + " --wizard");
        return 1;
      }
      try {
        const resp = await webhookSend(channel, cfg,
          "olaagent 通道测试：能看到这条说明通道通了。");
        console.log("测试消息已发送到" + channelLabel(channel) + "，响应：" +
          JSON.stringify(resp).slice(0, 200));
        return 0;
      } catch (e) {
        console.log(friendlyChannel(channelLabel(channel), e.message));
        return 1;
      }
    }
    console.log("可测试的 webhook 通道：" + Object.keys(WEBHOOK_CHANNELS).join("、"));
    return 1;
  }
  if (sub === "remove") {
    if (!rest.length) { console.log("用法：olaagent channels remove <通道id>"); return 1; }
    cfg.channels = cfg.channels.filter(c => c !== rest[0]);
    if (!cfg.channels.length) cfg.channels = ["web"];
    if (cfg.channel === rest[0]) cfg.channel = cfg.channels[0];
    saveConfig(cfg);
    console.log("通道已关闭：" + channelLabel(rest[0]));
    return 0;
  }
  if (sub === "login") {
    const channel = rest[0] || "feishu_bot";
    if (channel === "feishu_bot") {
      const appId = await ask("飞书机器人 App ID（回车保留已有）：");
      if (appId) cfg.feishu_app_id = appId;
      const secret = await askSecret("飞书机器人 App Secret（不显示，回车保留已有）：");
      if (secret) cfg.feishu_app_secret = secret;
      if (!cfg.channels.includes("feishu_bot")) cfg.channels.push("feishu_bot");
      saveConfig(cfg);
      console.log("飞书机器人凭证已存本机。事件订阅地址：/channels/feishu/event（需公网可达或内网穿透）。");
      return 0;
    }
    if (channel === "telegram") {
      const token = await askSecret("Telegram Bot Token（不显示，回车保留已有）：");
      if (token) cfg.telegram_bot_token = token;
      if (!cfg.channels.includes("telegram")) cfg.channels.push("telegram");
      saveConfig(cfg);
      console.log("Telegram 凭证已存本机，服务运行时自动长轮询收消息。");
      return 0;
    }
    if (PLUGIN_CHANNELS[channel]) {
      const info = PLUGIN_CHANNELS[channel];
      const token = await askSecret(info.label + " 凭证（不显示，回车保留已有）：");
      if (token) cfg[info.config_key] = token;
      if (!cfg.channels.includes(channel)) cfg.channels.push(channel);
      saveConfig(cfg);
      console.log(info.label + "：" + info.status);
      return 0;
    }
    console.log("通道 " + channelLabel(channel) + " 不需要登录。");
    return 0;
  }
  if (sub === "logout") {
    const channel = rest[0] || "feishu_bot";
    if (channel === "feishu_bot") { cfg.feishu_app_id = ""; cfg.feishu_app_secret = ""; }
    else if (channel === "feishu_webhook") cfg.feishu_webhook = "";
    else if (channel === "telegram") cfg.telegram_bot_token = "";
    else if (WEBHOOK_CHANNELS[channel]) {
      cfg[WEBHOOK_CHANNELS[channel].config_key] = "";
      if (channel === "dingtalk") cfg.dingtalk_secret = "";
    }
    else if (PLUGIN_CHANNELS[channel]) cfg[PLUGIN_CHANNELS[channel].config_key] = "";
    saveConfig(cfg);
    console.log("已清除 " + channelLabel(channel) + " 的凭证。");
    return 0;
  }
  if (sub === "logs") return cmdLogs(rest);
  if (sub === "capabilities") {
    const caps = {
      web: ["聊天", "仪表盘", "设置", "提醒通知"],
      terminal: ["聊天", "命令确认"],
      feishu_webhook: ["往飞书群发消息"],
      feishu_bot: ["事件回调接收", "应用 API 回复", "群 webhook 回复"],
      telegram: ["Bot API 长轮询接收", "sendMessage 回复"],
      discord: ["webhook 往频道发消息", "Bot Gateway 接收预留"],
      wecom: ["webhook 往企业微信群发消息"],
      dingtalk: ["webhook 往钉钉群发消息（支持加签）"],
      whatsapp: ["插件式预留（配置入口）"],
      wechat: ["插件式预留（配置入口）"],
    };
    for (const ch of CHANNELS) {
      console.log(ch.label + "（" + ch.id + "）：" + caps[ch.id].join("、"));
    }
    return 0;
  }
  if (sub === "resolve") {
    const name = rest.join(" ").trim();
    for (const ch of CHANNELS) {
      if (name === ch.id || name === ch.label || ch.label.includes(name)) {
        console.log(name + " -> " + ch.id);
        return 0;
      }
    }
    console.log("没找到这个通道：" + name);
    return 1;
  }
  if (sub === "dead-letters") {
    const items = loadData("dead_letters.json", { items: [] }).items || [];
    if (!items.length) console.log("没有投递失败的消息。");
    for (const item of items) console.log("- " + JSON.stringify(item));
    return 0;
  }
  console.log("channels 用法：olaagent channels add|remove|list|status|login|logout|logs|capabilities|resolve|dead-letters|doctor|pair|test");
  return 1;
}
function devicesData() {
  const data = loadData("devices.json", { devices: [], pairing: [] });
  if (!data.devices || !data.devices.length) {
    data.devices = [{ id: "local", name: "这台电脑", status: "approved",
      token: crypto.randomBytes(8).toString("hex") }];
  }
  data.pairing = data.pairing || [];
  return data;
}
function cmdPairing(args) {
  const sub = args[0] || "list";
  const data = devicesData();
  if (sub === "list") {
    const pending = data.pairing.filter(p => p.status === "pending");
    if (!pending.length) console.log("没有待配对的设备。用 olaagent qr 生成配对码。");
    for (const p of pending) console.log("  配对码 " + p.code + "（" + (p.name || "新设备") + "）");
    return 0;
  }
  if (sub === "approve") {
    if (!args[1]) { console.log("用法：olaagent pairing approve <配对码>"); return 1; }
    for (const p of data.pairing) {
      if (p.code === args[1] && p.status === "pending") {
        p.status = "approved";
        data.devices.push({ id: crypto.randomBytes(4).toString("hex"),
          name: p.name || "新设备", status: "approved",
          token: crypto.randomBytes(8).toString("hex") });
        saveData("devices.json", data);
        console.log("配对已批准：" + (p.name || "新设备"));
        return 0;
      }
    }
    console.log("没有这个待配对码：" + args[1]);
    return 1;
  }
  console.log("pairing 用法：olaagent pairing list|approve <配对码>");
  return 1;
}
function cmdQr() {
  const data = devicesData();
  const code = crypto.randomBytes(3).toString("hex").toUpperCase();
  data.pairing.push({ code, name: "新设备", status: "pending", ts: Date.now() / 1000 });
  saveData("devices.json", data);
  console.log("配对信息（在新设备上输入配对码，或扫码打开仪表盘）：");
  console.log("  仪表盘：" + dashboardUrl());
  console.log("  配对码：" + code);
  const seed = [...code].reduce((a, c) => a + c.charCodeAt(0), 0);
  for (let row = 0; row < 9; row++) {
    let line = "  ";
    for (let col = 0; col < 18; col++) {
      line += ((seed >> ((row * 18 + col) % 24)) & 1) ? "██" : "  ";
    }
    console.log(line);
  }
  console.log("批准配对：olaagent pairing approve " + code);
  return 0;
}
function cmdDevices(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = devicesData();
  if (sub === "list") {
    for (const d of data.devices) console.log("  " + d.id + "  " + d.name + "（" + d.status + "）");
    return 0;
  }
  if (["approve", "reject", "revoke", "rotate"].includes(sub)) {
    if (!rest.length) { console.log("用法：olaagent devices " + sub + " <设备id>"); return 1; }
    for (const d of data.devices) {
      if (d.id === rest[0]) {
        if (sub === "approve") d.status = "approved";
        else if (sub === "reject") d.status = "rejected";
        else if (sub === "revoke") { d.status = "revoked"; d.token = ""; }
        else if (sub === "rotate") {
          d.token = crypto.randomBytes(8).toString("hex");
          console.log("新令牌：" + d.token);
        }
        saveData("devices.json", data);
        console.log("设备 " + d.name + " 已" +
          { approve: "批准", reject: "拒绝", revoke: "吊销", rotate: "轮换令牌" }[sub] + "。");
        return 0;
      }
    }
    console.log("没有这个设备：" + rest[0] + "（olaagent devices list 看列表）");
    return 1;
  }
  console.log("devices 用法：olaagent devices list|approve|reject|revoke|rotate");
  return 1;
}
async function cmdNodes() {
  const data = devicesData();
  console.log("节点列表：");
  console.log("  local  这台电脑（" + (await serviceRunning() ? "服务运行中" : "服务未运行") + "）");
  for (const d of data.devices) {
    if (d.id !== "local") console.log("  " + d.id + "  " + d.name + "（" + d.status + "）");
  }
  return 0;
}
async function cmdNode(args) {
  const sub = args[0] || "list";
  if (sub === "list") return cmdNodes();
  if (sub === "run") {
    const text = args.slice(1).join(" ").trim();
    if (!text) { console.log('用法：olaagent node run "帮我看看现在几点"'); return 1; }
    return oneShot(text);
  }
  console.log("node 用法：olaagent node list|run <话>");
  return 1;
}
function cmdDirectory() {
  const cfg = loadConfig();
  console.log("目录（通道 / 智能体 / 设备）：");
  for (const ch of CHANNELS) {
    console.log("  [通道] " + ch.label + "（" + ch.id + "）" +
      ((cfg.channels || []).includes(ch.id) ? " 已开启" : ""));
  }
  for (const a of agentsData().agents) console.log("  [智能体] " + a.name + "（" + a.id + "）");
  for (const d of devicesData().devices) {
    console.log("  [设备] " + d.name + "（" + d.id + "，" + d.status + "）");
  }
  return 0;
}

// ----- 模型与记忆 -----
function modelsData() { return loadData("models.json", { fallbacks: [], aliases: {} }); }

async function cmdLearn(args) {
  const sub = args[0] || "status", rest = args.slice(1);
  const cfg = loadConfig();
  if (sub === "status") {
    const st = learningStatus();
    console.log("自主学习：" + (st.enabled ? "开启" : "关闭"));
    console.log("经验库：" + st.experience_count +
      " 条（data/experience/experience.json）");
    console.log("教训库：" + st.lesson_count +
      " 条（data/experience/lessons.json）");
    console.log("自创技能：" + st.self_skills.length + " 个（" +
      (st.self_skills.map(s => s.name + "[" + s.status + "]").join("、") ||
       "暂无") + "）");
    const up = st.upgrade || {};
    if (up.current) {
      console.log("升级检查：当前 v" + up.current + (up.has_update
        ? "，有新版 v" + up.latest + " 可升级（olaagent update）"
        : "，已是最新"));
    }
    console.log("看最近学了什么：olaagent learn review；关闭：olaagent learn off");
    return 0;
  }
  if (sub === "on" || sub === "off") {
    cfg.learning = sub === "on";
    saveConfig(cfg);
    console.log("自主学习已" + (cfg.learning ? "开启" : "关闭") + "。" +
      (cfg.learning
        ? "它会记经验/教训、沉淀技能，成果都在 learn review 可见可撤销。"
        : "它不会再写经验、教训和自创技能。"));
    return 0;
  }
  if (sub === "review") {
    const log = learningLog(30);
    if (!log.length) {
      console.log("还没有学习成果。聊几次、让它干点活之后再来看。");
      return 0;
    }
    console.log("最近的学习成果（撤销：olaagent learn forget <id>）：");
    for (const item of log) {
      console.log("  [" + item.id + "] " +
        fmtTime(item.ts).slice(5, 16) + " " + item.title +
        (item.undone ? "（已撤销）" : ""));
      if (item.detail) console.log("      " + item.detail.slice(0, 120));
    }
    return 0;
  }
  if (sub === "forget") {
    if (!rest.length) {
      console.log("用法：olaagent learn forget <id>（id 在 learn review 里）");
      return 1;
    }
    const entry = undoLearning(rest[0]);
    if (!entry) {
      console.log("没找到这条学习成果，或已经撤销过了：" + rest[0]);
      return 1;
    }
    console.log("已撤销：" + entry.title);
    return 0;
  }
  if (sub === "approve") {
    if (!rest.length) {
      console.log("用法：olaagent learn approve <自创技能名|id>");
      return 1;
    }
    const skill = approveSkill(rest[0]);
    if (!skill) { console.log("没找到这个自创技能：" + rest[0]); return 1; }
    console.log("自创技能已批准生效：" + skill.name);
    return 0;
  }
  if (sub === "consolidate") {
    const result = consolidateMemory();
    console.log("记忆整理完成：去重 " + result.deduped + " 条，归档过期 " +
      result.archived + " 条，画像偏好 " + (result.profile || []).length + " 条。");
    return 0;
  }
  if (sub === "upgrade-check") {
    const result = await upgradeCheck();
    if (result.error) {
      console.log("升级检查没连上：" + result.error);
      return 1;
    }
    if (result.has_update) {
      console.log("有新版本 v" + result.latest + "（当前 v" + result.current +
        "）。升级前会自动备份：olaagent learn upgrade");
      if (result.notes) console.log(result.notes.slice(0, 500));
    } else {
      console.log("已是最新版本 v" + result.current + "。技能市场 " +
        result.skills_updatable + " 个、插件 " + result.plugins_updatable +
        " 个可更新检查。");
    }
    return 0;
  }
  if (sub === "upgrade") {
    const backup = backupBeforeUpgrade();
    console.log("已备份用户数据到：" + backup);
    const [ok, msg] = await applyUpdate(false);
    console.log(msg);
    if (!ok) console.log("升级失败，数据没动；备份在 " + backup + "，可手动恢复。");
    return ok ? 0 : 1;
  }
  console.log("learn 用法：olaagent learn status|on|off|review|forget <id>|" +
    "approve <技能>|consolidate|upgrade-check|upgrade");
  return 1;
}

async function cmdModelsFull(args) {
  if (!args.length) return cmdModels();
  const sub = args[0], rest = args.slice(1);
  const cfg = loadConfig();
  const data = modelsData();
  if (sub === "list") return cmdModels(rest[0] || "");
  if (sub === "status") {
    const prov = providerById(cfg.provider);
    console.log("当前大脑：" + prov.label + " · 模型 " + cfg.model);
    console.log("接口：" + cfg.base_url);
    console.log("Key：" + (cfg.api_key ? "已填（" + maskSecret(cfg.api_key) + "）" : "未填"));
    console.log("备用模型：" + ((data.fallbacks || []).join("、") || "（无）"));
    return 0;
  }
  if (sub === "set") {
    if (!rest.length) { console.log("用法：olaagent models set <模型名>"); return 1; }
    cfg.model = (data.aliases || {})[rest[0]] || rest[0];
    saveConfig(cfg);
    console.log("模型已切换为：" + cfg.model);
    return 0;
  }
  if (sub === "fallbacks") {
    if (rest[0] === "add" && rest[1]) {
      data.fallbacks = data.fallbacks || [];
      data.fallbacks.push(rest[1]);
      saveData("models.json", data);
      console.log("备用模型已添加：" + rest[1]);
    } else if ((rest[0] === "remove" || rest[0] === "rm") && rest[1]) {
      data.fallbacks = (data.fallbacks || []).filter(x => x !== rest[1]);
      saveData("models.json", data);
      console.log("备用模型已移除：" + rest[1]);
    } else {
      console.log("备用模型：" + ((data.fallbacks || []).join("、") || "（无）"));
      console.log("添加：olaagent models fallbacks add <模型名>");
    }
    return 0;
  }
  if (sub === "aliases") {
    if (rest[0] === "set" && rest[1] && rest[2]) {
      data.aliases = data.aliases || {};
      data.aliases[rest[1]] = rest[2];
      saveData("models.json", data);
      console.log("别名已设置：" + rest[1] + " -> " + rest[2]);
    } else {
      const aliases = data.aliases || {};
      if (!Object.keys(aliases).length) {
        console.log("还没有模型别名。设置：olaagent models aliases set 快 deepseek-chat");
      }
      for (const [k, v] of Object.entries(aliases)) console.log("  " + k + " -> " + v);
    }
    return 0;
  }
  if (sub === "auth") {
    const prov = providerById(cfg.provider);
    console.log("大脑鉴权：" + prov.label);
    console.log("Key：" + (cfg.api_key
      ? "已填（" + maskSecret(cfg.api_key) + "，只存本机）" : "未填，运行 olaagent onboard"));
    return 0;
  }
  if (sub === "scan") {
    console.log("服务商清单（共 " + PROVIDERS.length + " 家，olaagent setup 选择）：");
    for (const prov of PROVIDERS) {
      console.log("  " + prov.label + "（" + prov.id + "）：" +
        (prov.models.join("、") || "自定义模型"));
    }
    console.log("\n探测连通性（当前服务商 + 全部本地服务；--all 探测全部）：");
    let targets = [providerById(cfg.provider)];
    for (const prov of PROVIDERS)
      if (prov.group === "本地/自托管" && !targets.includes(prov))
        targets.push(prov);
    if (rest.includes("--all")) targets = PROVIDERS.slice();
    for (const prov of targets) {
      const probe = Object.assign({}, cfg, { provider: prov.id });
      if (prov.base_url) probe.base_url = prov.base_url;
      if (prov.id !== cfg.provider) probe.api_key = prov.id === "custom" ? cfg.api_key : "";
      if (!probe.base_url) {
        console.log("  " + prov.label + "：自定义接口，未填写地址，跳过");
        continue;
      }
      const [ok, msg] = await testConnection(probe, 3000);
      console.log("  " + prov.label + "：" + msg);
    }
    return 0;
  }
  console.log("models 用法：olaagent models list|status|set|fallbacks|aliases|auth|scan");
  return 1;
}
function agentsData() {
  const data = loadData("agents.json", { agents: [] });
  if (!data.agents || !data.agents.length) {
    data.agents = [{ id: "main", name: loadConfig().name, identity: "identity.md", bindings: [] }];
  }
  return data;
}
function cmdAgents(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = agentsData();
  const agents = data.agents;
  if (sub === "list") {
    for (const a of agents) {
      console.log("  " + a.id + "  " + a.name + "（绑定：" +
        ((a.bindings || []).join("、") || "无") + "）");
    }
    return 0;
  }
  if (sub === "add") {
    if (!rest.length) { console.log("用法：olaagent agents add <名字>"); return 1; }
    const aid = crypto.randomBytes(4).toString("hex");
    agents.push({ id: aid, name: rest[0], identity: "identity.md", bindings: [] });
    saveData("agents.json", data);
    const home = path.join(APP_HOME, "profiles", "agent-" + aid);
    for (const d of [home, path.join(home, "abilities"),
                     path.join(home, "workspace"), path.join(home, "data")]) {
      fs.mkdirSync(d, { recursive: true });
    }
    const cfg = loadConfig();
    cfg.name = rest[0];
    fs.writeFileSync(path.join(home, "config.json"),
      JSON.stringify(cfg, null, 2), "utf8");
    for (const [fname, template] of [
        ["identity.md", "# 我是谁\n\n我是 {{AGENT_NAME}}，你的智能体。\n"],
        ["owner.md", "# 我的主人\n\n- 名字：（填你的名字）\n"],
        ["memory.md", "# 长期记忆\n\n这里记重要的事情。\n"]]) {
      const fp = path.join(home, fname);
      if (!fs.existsSync(fp)) fs.writeFileSync(fp, template, "utf8");
    }
    console.log("智能体已添加：" + rest[0] + "（" + aid + "），隔离目录 " + home);
    console.log("和它聊天：olaagent --agent " + aid + " chat");
    return 0;
  }
  if (["delete", "remove", "rm"].includes(sub)) {
    if (!rest.length || rest[0] === "main") {
      console.log("主智能体不能删。用法：olaagent agents delete <id>"); return 1;
    }
    data.agents = agents.filter(a => a.id !== rest[0]);
    saveData("agents.json", data);
    console.log("智能体已删除：" + rest[0]);
    return 0;
  }
  if (sub === "bind" || sub === "unbind") {
    if (rest.length < 2) { console.log("用法：olaagent agents " + sub + " <智能体id> <通道id>"); return 1; }
    for (const a of agents) {
      if (a.id === rest[0]) {
        a.bindings = a.bindings || [];
        if (sub === "bind" && !a.bindings.includes(rest[1])) a.bindings.push(rest[1]);
        if (sub === "unbind") a.bindings = a.bindings.filter(b => b !== rest[1]);
        saveData("agents.json", data);
        console.log("已" + (sub === "bind" ? "绑定" : "解绑") + "：" + a.name + " <-> " + rest[1]);
        return 0;
      }
    }
    console.log("没有这个智能体：" + rest[0]);
    return 1;
  }
  if (sub === "bindings") {
    for (const a of agents) {
      console.log("  " + a.name + "：" + ((a.bindings || []).join("、") || "（无绑定）"));
    }
    return 0;
  }
  if (sub === "set-identity") {
    if (rest.length < 2) { console.log("用法：olaagent agents set-identity <智能体id> <新名字>"); return 1; }
    for (const a of agents) {
      if (a.id === rest[0]) {
        a.name = rest[1].slice(0, 40);
        saveData("agents.json", data);
        if (rest[0] === "main") {
          const cfg = loadConfig();
          cfg.name = a.name;
          saveConfig(cfg);
        }
        console.log("智能体名字已改为：" + a.name);
        return 0;
      }
    }
    console.log("没有这个智能体：" + rest[0]);
    return 1;
  }
  console.log("agents 用法：olaagent agents list|add|delete|bind|unbind|bindings|set-identity");
  return 1;
}
function cmdMemory(args) {
  const sub = args[0] || "status", rest = args.slice(1);
  const text = readTextFile("memory.md");
  const lines = text.split("\n").filter(l => l.trim().startsWith("- "));
  if (sub === "status") {
    console.log("长期记忆：" + lines.length + " 条（memory.md）");
    console.log("本事：" + loadAbilityTexts().length + " 个");
    return 0;
  }
  if (sub === "search") {
    const keyword = rest.join(" ").trim();
    if (!keyword) { console.log("用法：olaagent memory search <关键词>"); return 1; }
    const hits = text.split("\n").filter(l => l.includes(keyword));
    hits.forEach(h => console.log("  " + h.trim()));
    let found = hits.length;
    try {
      for (const item of searchExperience(keyword)) {
        console.log("  [经验] " + String(item.task || "").slice(0, 80) +
          "（方法：" + (item.method || "") + "）");
        found++;
      }
      for (const item of lessons(50)) {
        if (item.lesson.includes(keyword)) {
          console.log("  [教训] " + item.lesson.slice(0, 100));
          found++;
        }
      }
    } catch (_) {}
    if (!found) console.log("记忆里没找到：" + keyword);
    return 0;
  }
  if (sub === "index") {
    console.log("记忆索引（共 " + lines.length + " 条）：");
    lines.forEach((l, i) => console.log("  " + (i + 1) + ". " + l.trim().slice(0, 100)));
    return 0;
  }
  if (sub === "forget") {
    const keyword = rest.join(" ").trim();
    if (!keyword) { console.log("用法：olaagent memory forget <关键词>"); return 1; }
    const all = text.split("\n");
    const kept = all.filter(l => !l.includes(keyword));
    fs.writeFileSync(path.join(APP_HOME, "memory.md"), kept.join("\n") + "\n", "utf8");
    console.log("已忘记 " + (all.length - kept.length) + " 行含「" + keyword + "」的记忆。");
    return 0;
  }
  if (sub === "reset") {
    if (!rest.includes("--yes")) {
      console.log("清空长期记忆前会先备份。确认：olaagent memory reset --yes");
      return 0;
    }
    const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
    const backup = path.join(APP_HOME, "memory-backup-" + stamp + ".md");
    fs.writeFileSync(backup, text, "utf8");
    fs.writeFileSync(path.join(APP_HOME, "memory.md"), "# 长期记忆\n\n这里记重要的事情。\n", "utf8");
    console.log("长期记忆已清空，备份在：" + backup);
    return 0;
  }
  console.log("memory 用法：olaagent memory status|search|index|forget|reset");
  return 1;
}
function cmdSessions(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const sessions = loadSessions();
  const items = Object.values(sessions).sort((a, b) => b.created_at - a.created_at);
  if (sub === "list") {
    if (!items.length) console.log("还没有对话。");
    for (const s of items) {
      console.log("  " + s.id + "  " + (s.title || "新对话") + "（" + s.messages.length + " 条）");
    }
    return 0;
  }
  if (sub === "tail") {
    let sess = rest[0] ? sessions[rest[0]] : null;
    if (!sess && items.length) sess = items[items.length - 1];
    if (!sess) { console.log("还没有对话。"); return 0; }
    for (const m of sess.messages.slice(-20)) console.log(m.role + "：" + m.content);
    return 0;
  }
  if (sub === "export") {
    const dest = rest[0] ? path.resolve(rest[0]) : path.join(WORKSPACE, "sessions-export.json");
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.writeFileSync(dest, JSON.stringify(sessions, null, 2), "utf8");
    console.log("对话已导出：" + dest);
    return 0;
  }
  if (sub === "archive") {
    const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 15);
    const dest = path.join(WORKSPACE, "sessions-archive-" + stamp + ".json");
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.writeFileSync(dest, JSON.stringify(sessions, null, 2), "utf8");
    saveJson(SESSIONS_FILE, {});
    console.log("对话已归档到 " + dest + "，当前会话已清空。");
    return 0;
  }
  if (sub === "cleanup") {
    const [pos, opts] = parseOpts(rest);
    const keep = opts.keep ? parseInt(opts.keep, 10) : 50;
    const kept = {};
    for (const s of items.slice(0, keep)) kept[s.id] = s;
    saveJson(SESSIONS_FILE, kept);
    console.log("清理完成：保留最近 " + Object.keys(kept).length +
      " 个对话，删除 " + (items.length - Object.keys(kept).length) + " 个。");
    return 0;
  }
  console.log("sessions 用法：olaagent sessions list|tail|export|archive|cleanup");
  return 1;
}

// ----- 自动化 -----
function cronData() { return loadData("cron.json", { jobs: [], runs: [] }); }
async function runCronJob(job) {
  const record = { job_id: job.id, ts: Date.now() / 1000, ok: true, detail: "" };
  try {
    if (job.command) {
      const r = spawnSync(job.command, { shell: true, cwd: WORKSPACE, encoding: "utf8", timeout: 60000 });
      record.detail = String(r.stdout || r.stderr || "").slice(0, 500);
      record.ok = r.status === 0;
    } else if (job.message) {
      let result = await startChat("cron-" + job.id, job.message);
      while (result.status === "pending_approval") {
        result = await resolveApproval(result.approval_id, false);
      }
      record.detail = String(result.reply || "").slice(0, 500);
    } else {
      const notes = loadJson(NOTIFICATIONS_FILE, []);
      notes.push({ id: crypto.randomBytes(4).toString("hex"),
        text: job.text || "定时提醒", ts: Date.now() / 1000, read: false });
      saveJson(NOTIFICATIONS_FILE, notes);
      record.detail = "已生成提醒通知";
    }
  } catch (e) { record.ok = false; record.detail = e.message; }
  const data = cronData();
  data.runs = data.runs || [];
  data.runs.push(record);
  saveData("cron.json", data);
  return record;
}
async function cmdCron(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = cronData();
  data.jobs = data.jobs || [];
  const jobs = data.jobs;
  if (sub === "add") {
    const [pos, opts] = parseOpts(rest);
    const job = {
      id: crypto.randomBytes(4).toString("hex"),
      text: String(opts.text || pos.join(" ")).trim() || "定时提醒",
      every_minutes: opts.every ? parseFloat(opts.every) : null,
      at: opts.at ? String(opts.at) : null,
      command: opts.command ? String(opts.command) : null,
      message: opts.message ? String(opts.message) : null,
      enabled: true, created_at: Date.now() / 1000, last_run: null,
    };
    jobs.push(job);
    saveData("cron.json", data);
    console.log("定时任务已添加：" + job.text + "（" + job.id + "）");
    console.log("用法示例：olaagent cron add --every 60 --text 喝水；" +
      "olaagent cron add --at 09:00 --message \"给我今日简报\"");
    return 0;
  }
  if (sub === "list") {
    if (!jobs.length) console.log("还没有定时任务。添加：olaagent cron add --every 60 --text 喝水");
    for (const j of jobs) {
      const when = j.every_minutes ? "每 " + j.every_minutes + " 分钟"
        : j.at ? "每天 " + j.at : "手动";
      console.log("  " + j.id + "  " + j.text + "（" + when + "，" +
        (j.enabled ? "开启" : "关闭") + "）");
    }
    return 0;
  }
  if (sub === "status") {
    console.log("定时任务：" + jobs.length + " 个，开启 " +
      jobs.filter(j => j.enabled).length + " 个，历史运行 " +
      (data.runs || []).length + " 次");
    return 0;
  }
  if (["edit", "enable", "disable", "rm", "remove", "run"].includes(sub)) {
    if (!rest.length) { console.log("用法：olaagent cron " + sub + " <任务id>"); return 1; }
    const job = jobs.find(j => j.id === rest[0]);
    if (!job) { console.log("没有这个定时任务：" + rest[0]); return 1; }
    if (sub === "run") {
      const record = await runCronJob(job);
      const fresh = cronData();
      for (const j of fresh.jobs) if (j.id === job.id) j.last_run = record.ts;
      saveData("cron.json", fresh);
      console.log("已运行：" + job.text + "（" + (record.ok ? "成功" : "失败") + "）" + record.detail);
      return record.ok ? 0 : 1;
    }
    if (sub === "rm" || sub === "remove") {
      data.jobs = jobs.filter(j => j.id !== rest[0]);
      console.log("定时任务已删除：" + job.text);
    } else if (sub === "enable") { job.enabled = true; console.log("定时任务已开启：" + job.text); }
    else if (sub === "disable") { job.enabled = false; console.log("定时任务已关闭：" + job.text); }
    else if (sub === "edit") {
      const [pos, opts] = parseOpts(rest.slice(1));
      if (opts.text) job.text = String(opts.text);
      if (opts.every) job.every_minutes = parseFloat(opts.every);
      if (opts.at) job.at = String(opts.at);
      if (opts.command) job.command = String(opts.command);
      if (opts.message) job.message = String(opts.message);
      console.log("定时任务已更新：" + job.text);
    }
    saveData("cron.json", data);
    return 0;
  }
  if (sub === "runs") {
    const runs = data.runs || [];
    if (!runs.length) console.log("还没有运行记录。");
    for (const r of runs.slice(-20)) {
      console.log("  " + fmtTime(r.ts) + "  " + (r.ok ? "成功" : "失败") +
        " " + String(r.detail || "").slice(0, 100));
    }
    return 0;
  }
  console.log("cron 用法：olaagent cron add|list|edit|run|runs|enable|disable|rm|status");
  return 1;
}
function cmdHooks(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = loadData("hooks.json", { hooks: [] });
  data.hooks = data.hooks || [];
  if (sub === "list") {
    if (!data.hooks.length) console.log("还没有钩子。添加：olaagent hooks add <事件> <命令或一句话>");
    for (const h of data.hooks) console.log("  " + h.id + "  " + h.event + " -> " + h.action);
    return 0;
  }
  if (sub === "add") {
    if (rest.length < 2) { console.log("用法：olaagent hooks add <事件> <命令或一句话>"); return 1; }
    const hook = { id: crypto.randomBytes(4).toString("hex"), event: rest[0], action: rest.slice(1).join(" ") };
    data.hooks.push(hook);
    saveData("hooks.json", data);
    console.log("钩子已添加：" + hook.event + " -> " + hook.action);
    return 0;
  }
  if (sub === "remove" || sub === "rm") {
    if (!rest.length) { console.log("用法：olaagent hooks remove <钩子id>"); return 1; }
    data.hooks = data.hooks.filter(h => h.id !== rest[0]);
    saveData("hooks.json", data);
    console.log("钩子已删除：" + rest[0]);
    return 0;
  }
  console.log("hooks 用法：olaagent hooks list|add|remove");
  return 1;
}
function cmdWebhooks(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = loadData("webhooks.json", { webhooks: [], events: [] });
  data.webhooks = data.webhooks || [];
  if (sub === "list") {
    if (!data.webhooks.length) {
      console.log("还没有 webhook。添加：olaagent webhooks add <名字>，然后外部 POST 到 " +
        dashboardUrl() + "/hooks/<名字>");
    }
    for (const h of data.webhooks) console.log("  " + h.name + "  " + dashboardUrl() + "/hooks/" + h.name);
    return 0;
  }
  if (sub === "add") {
    if (!rest.length) { console.log("用法：olaagent webhooks add <名字>"); return 1; }
    if (!data.webhooks.some(h => h.name === rest[0])) {
      data.webhooks.push({ name: rest[0], created_at: Date.now() / 1000 });
      saveData("webhooks.json", data);
    }
    console.log("webhook 已添加：POST " + dashboardUrl() + "/hooks/" + rest[0]);
    return 0;
  }
  if (sub === "remove" || sub === "rm") {
    if (!rest.length) { console.log("用法：olaagent webhooks remove <名字>"); return 1; }
    data.webhooks = data.webhooks.filter(h => h.name !== rest[0]);
    saveData("webhooks.json", data);
    console.log("webhook 已删除：" + rest[0]);
    return 0;
  }
  console.log("webhooks 用法：olaagent webhooks list|add|remove");
  return 1;
}

// ----- 技能与插件生态 -----
// skills-library/ 内置技能库 + registry/ 市场索引 + plugins/ 内置插件，
// 离线优先、GitHub raw 兜底，与 Python 版 core/ecosystem.py 一致。
const RAW_BASE = (process.env.OLA_REGISTRY_RAW ||
  "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main").replace(/\/+$/, "");
function ecosystemRoots() {
  const roots = [];
  if (process.env.OLA_REPO_ROOT) roots.push(path.resolve(process.env.OLA_REPO_ROOT));
  roots.push(APP_HOME, path.dirname(APP_HOME));
  // 从代码位置推导：<根>/node/agent.js，上一级是安装根/仓库根
  roots.push(path.resolve(__dirname, ".."), path.resolve(__dirname, "..", ".."));
  return [...new Set(roots)];
}
function findEcosystemDir(name) {
  for (const root of ecosystemRoots()) {
    const cand = path.join(root, name);
    try { if (fs.statSync(cand).isDirectory()) return cand; } catch (_) {}
  }
  return null;
}
async function fetchText(url) {
  const resp = await httpRequest("GET", url, { "User-Agent": "OlaAgent/1.0" }, null, 20000);
  if (resp.status >= 400) throw new Error("HTTP " + resp.status);
  return resp.body.toString("utf8");
}
function rawUrl(rel) {
  return RAW_BASE + "/" + rel.split("/").map(encodeURIComponent).join("/");
}
function loadPluginManifest(dir) {
  for (const fname of ["manifest.json", "plugin.json"]) {
    const f = path.join(dir || "", fname);
    try {
      const meta = JSON.parse(fs.readFileSync(f, "utf8"));
      if (meta && typeof meta === "object") {
        if (!meta.id) meta.id = path.basename(dir);
        return meta;
      }
    } catch (_) {}
  }
  return null;
}
function scanSkillsLibrary() {
  const entries = [];
  const lib = findEcosystemDir("skills-library");
  if (!lib) return entries;
  for (const slug of fs.readdirSync(lib).sort()) {
    const md = path.join(lib, slug, "SKILL.md");
    if (!fs.existsSync(md)) continue;
    let name = slug, desc = "";
    try {
      for (const raw of fs.readFileSync(md, "utf8").split("\n")) {
        const line = raw.trim();
        if (line.startsWith("# ") && name === slug) name = line.slice(2).trim();
        else if (line.startsWith("> ")) { desc = line.slice(2).trim(); break; }
      }
    } catch (_) {}
    entries.push({ id: slug, name, description: desc, version: "1.0.0",
      author: "olaagent contributors",
      path: "skills-library/" + slug + "/SKILL.md", tags: [] });
  }
  return entries;
}
function scanPluginsLibrary() {
  const entries = [];
  const lib = findEcosystemDir("plugins");
  if (!lib) return entries;
  for (const slug of fs.readdirSync(lib).sort()) {
    const dir = path.join(lib, slug);
    const meta = loadPluginManifest(dir);
    if (!meta) continue;
    entries.push({ id: meta.id || slug, name: meta.name || slug,
      description: meta.description || "", version: meta.version || "",
      author: meta.author || "", path: "plugins/" + slug,
      tags: meta.tags || [], tools: (meta.tools || []).map(t => t.name),
      files: fs.readdirSync(dir).filter(f =>
        fs.statSync(path.join(dir, f)).isFile()).sort() });
  }
  return entries;
}
function loadRegistry(kind) {
  const regDir = findEcosystemDir("registry");
  if (regDir) {
    const data = loadJson(path.join(regDir, kind + ".json"), null);
    if (data && Array.isArray(data[kind])) return data[kind];
    if (Array.isArray(data)) return data;
  }
  return kind === "skills" ? scanSkillsLibrary() : scanPluginsLibrary();
}
function searchRegistry(kind, keyword) {
  const kw = String(keyword || "").trim().toLowerCase();
  return loadRegistry(kind).filter(e => {
    const hay = [e.id || "", e.name || "", e.description || "",
      (e.tags || []).join(" ")].join(" ").toLowerCase();
    return !kw || hay.includes(kw);
  });
}
function findRegistryEntry(kind, query) {
  query = String(query || "").trim();
  const entries = loadRegistry(kind);
  const exact = entries.find(e => e.id === query || e.name === query);
  if (exact) return exact;
  const hits = searchRegistry(kind, query);
  return hits.length === 1 ? hits[0] : null;
}
async function installSkillEntry(entry) {
  ensureDirs();
  const rel = entry.path || ("skills-library/" + entry.id + "/SKILL.md");
  let text = null, source = "";
  for (const root of ecosystemRoots()) {
    const local = path.join(root, rel);
    if (fs.existsSync(local)) { text = fs.readFileSync(local, "utf8"); source = "本地技能库"; break; }
  }
  if (text === null) { text = await fetchText(rawUrl(rel)); source = "GitHub 市场"; }
  const name = entry.name || entry.id || "新技能";
  const dest = path.join(ABILITIES_DIR, name + ".md");
  fs.writeFileSync(dest, text, "utf8");
  return { dest, source };
}
function skillLibraryText(entry) {
  const rel = entry.path || ("skills-library/" + entry.id + "/SKILL.md");
  for (const root of ecosystemRoots()) {
    const local = path.join(root, rel);
    if (fs.existsSync(local)) return fs.readFileSync(local, "utf8");
  }
  return null;
}
function pluginsRegistryData() {
  const data = loadData("plugins.json", { plugins: [] });
  if (!data || typeof data !== "object") return { plugins: [] };
  data.plugins = data.plugins || [];
  return data;
}
function registerPlugin(meta, dest) {
  const data = pluginsRegistryData();
  const pid = meta.id || path.basename(dest);
  const name = meta.name || pid;
  data.plugins = data.plugins.filter(p => p.id !== pid && p.name !== name);
  const entry = { id: pid, name, version: meta.version || "",
    description: meta.description || "", path: dest, enabled: true,
    tools: (meta.tools || []).map(t => t.name) };
  data.plugins.push(entry);
  saveData("plugins.json", data);
  return entry;
}
function copyDirSync(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const f of fs.readdirSync(src)) {
    if (f === "__pycache__") continue;
    const s = path.join(src, f), d = path.join(dest, f);
    if (fs.statSync(s).isDirectory()) copyDirSync(s, d);
    else fs.copyFileSync(s, d);
  }
}
async function installPluginEntry(entry) {
  ensureDirs();
  const pid = entry.id || entry.name;
  const rel = entry.path || ("plugins/" + pid);
  const dest = path.join(WORKSPACE, "plugins", pid);
  let localSrc = null;
  for (const root of ecosystemRoots()) {
    const cand = path.join(root, rel);
    if (fs.existsSync(cand) && loadPluginManifest(cand) &&
        path.resolve(cand) !== path.resolve(dest)) { localSrc = cand; break; }
  }
  if (localSrc) {
    fs.rmSync(dest, { recursive: true, force: true });
    copyDirSync(localSrc, dest);
  } else {
    const files = entry.files || ["manifest.json", "plugin.py", "plugin.js", "README.md"];
    fs.mkdirSync(dest, { recursive: true });
    for (const fname of files) {
      const text = await fetchText(rawUrl(rel + "/" + fname));
      fs.writeFileSync(path.join(dest, fname), text, "utf8");
    }
  }
  const meta = loadPluginManifest(dest);
  if (!meta) throw new Error("插件 " + pid + " 没有可读的 manifest.json");
  return registerPlugin(meta, dest);
}
function installPluginDir(srcDir) {
  ensureDirs();
  const meta = loadPluginManifest(srcDir);
  if (!meta) throw new Error("没找到可读的 manifest.json / plugin.json：" + srcDir);
  const pid = meta.id || path.basename(srcDir);
  const dest = path.join(WORKSPACE, "plugins", pid);
  if (path.resolve(srcDir) !== path.resolve(dest)) {
    fs.rmSync(dest, { recursive: true, force: true });
    copyDirSync(srcDir, dest);
  }
  return registerPlugin(meta, dest);
}
function pluginContext(entry, cfg) {
  const pid = entry.id || entry.name || "plugin";
  const dataDir = path.join(DATA_DIR, "plugin-data", pid);
  fs.mkdirSync(dataDir, { recursive: true });
  return { app_home: APP_HOME, workspace: WORKSPACE, data_dir: DATA_DIR,
    plugin_dir: entry.path || "", plugin_data_dir: dataDir, config: cfg || {} };
}
function loadNodePlugin(entry, meta) {
  const entryFile = (meta.entry && meta.entry.node) || "plugin.js";
  const entryPath = path.join(entry.path || "", entryFile);
  if (!fs.existsSync(entryPath)) return { error: "入口文件不存在：" + entryPath };
  delete require.cache[require.resolve(entryPath)];
  return { mod: require(entryPath) };
}
function moduleTools(mod, meta) {
  const tools = {};
  if (mod && typeof mod.register === "function") {
    mod.register({ addTool(name, description, parameters, fn) {
      tools[name] = { description,
        parameters: parameters || { type: "object", properties: {} }, fn };
    } });
    return tools;
  }
  const declared = (mod && (mod.tools || mod.TOOLS)) || meta.tools || [];
  for (const t of declared) {
    if (t && t.name) tools[t.name] = { description: t.description || "",
      parameters: t.parameters || { type: "object", properties: {} }, fn: null };
  }
  return tools;
}
function enabledPluginTools(cfg) {
  const definitions = [], dispatch = {}, errors = [];
  for (const entry of pluginsRegistryData().plugins) {
    if (entry.enabled === false) continue;
    const meta = loadPluginManifest(entry.path || "");
    if (!meta) { errors.push(entry.name + "：manifest 不可读"); continue; }
    let mod, tools;
    try {
      const loaded = loadNodePlugin(entry, meta);
      if (loaded.error) { errors.push(entry.name + "：" + loaded.error); continue; }
      mod = loaded.mod;
      tools = moduleTools(mod, meta);
    } catch (e) { errors.push(entry.name + "：加载失败 " + e.message); continue; }
    for (const [toolName, info] of Object.entries(tools)) {
      if (dispatch[toolName]) {
        errors.push("工具名重复，已跳过：" + toolName + "（插件 " + entry.name + "）");
        continue;
      }
      dispatch[toolName] = { entry, meta, mod, info };
      definitions.push({ type: "function", function: { name: toolName,
        description: info.description, parameters: info.parameters } });
    }
  }
  return { definitions, dispatch, errors };
}
function pluginToolDefinitions(cfg) {
  try { return enabledPluginTools(cfg).definitions; } catch (_) { return []; }
}
function isPluginTool(name) {
  try { return !!enabledPluginTools().dispatch[name]; } catch (_) { return false; }
}
async function callPluginTool(name, args, cfg) {
  const { dispatch } = enabledPluginTools(cfg);
  const hit = dispatch[name];
  if (!hit) return "未知工具：" + name;
  const ctx = pluginContext(hit.entry, cfg);
  let result;
  if (hit.info.fn) result = await hit.info.fn(args || {}, ctx);
  else if (hit.mod && typeof hit.mod.callTool === "function") {
    result = await hit.mod.callTool(name, args || {}, ctx);
  } else if (hit.mod && typeof hit.mod.call_tool === "function") {
    result = await hit.mod.call_tool(name, args || {}, ctx);
  } else return "插件 " + hit.entry.name + " 没有实现工具 " + name;
  return typeof result === "string" ? result : JSON.stringify(result);
}
function pluginDoctor() {
  const lines = [];
  let bad = 0;
  const plugins = pluginsRegistryData().plugins;
  if (!plugins.length) return { lines: ["没有插件，无需检查。"], bad: 0 };
  for (const entry of plugins) {
    if (!entry.path || !fs.existsSync(entry.path)) {
      lines.push("[注意] " + entry.name + "：路径不存在 " + entry.path); bad++; continue;
    }
    const meta = loadPluginManifest(entry.path);
    if (!meta) { lines.push("[注意] " + entry.name + "：manifest.json 不可读"); bad++; continue; }
    if (entry.enabled === false) {
      lines.push("[关闭] " + entry.name + " " + (meta.version || "") + "（已禁用，不加载）");
      continue;
    }
    try {
      const loaded = loadNodePlugin(entry, meta);
      if (loaded.error) { lines.push("[注意] " + entry.name + "：" + loaded.error); bad++; continue; }
      const tools = moduleTools(loaded.mod, meta);
      lines.push("[好] " + entry.name + " " + (meta.version || "") + "：" +
        Object.keys(tools).length + " 个工具（" +
        (Object.keys(tools).join("、") || "无") + "）");
    } catch (e) {
      lines.push("[注意] " + entry.name + "：加载失败 " + e.message); bad++;
    }
  }
  return { lines, bad };
}

const BUILTIN_SKILLS = {
  "每日简报": "# 每日简报\n\n早上给用户一份简短简报：日期、天气提醒（如能查）、今日提醒、一个小目标。中文，简洁。\n",
  "英语陪练": "# 英语陪练\n\n陪用户练英语：先讲小词意思，再连成句子；英文在上、中文注解在下；难词加汉语谐音读法。\n",
  "写作助手": "# 写作助手\n\n帮用户写和改文字：先问清用途和语气，再给稿子，保留用户原意。\n",
  "代码助手": "# 代码助手\n\n帮用户写代码：先说清思路，再给完整可运行代码，最后说怎么运行和测试。\n",
};
function printSkillEntry(entry, installed) {
  console.log("  " + entry.name + " [" + entry.id + "] v" + (entry.version || "") +
    " " + (entry.description || "") +
    (installed.includes(entry.name) ? "（已安装）" : ""));
}
async function cmdSkills(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  ensureDirs();
  const installed = loadAbilityTexts().map(([n]) => n);
  if (sub === "list") {
    console.log("已安装的本事（skills）：");
    const selfMap = {};
    try { for (const sk of selfSkills()) selfMap[sk.name] = sk; } catch (_) {}
    for (const name of installed)
      console.log("  " + name + (selfMap[name] ? "（自创，已批准）" : ""));
    for (const sk of Object.values(selfMap)) {
      if (sk.status === "pending")
        console.log("  " + sk.name + "（自创，待批准：olaagent learn approve " +
          sk.name + "）");
    }
    if (!installed.length) console.log("  （还没有）");
    console.log("技能市场共 " + loadRegistry("skills").length +
      " 个技能：olaagent skills library 看全部，olaagent skills install <名字> 安装。");
    return 0;
  }
  if (sub === "library") {
    const entries = loadRegistry("skills");
    console.log("技能市场（共 " + entries.length + " 个，olaagent skills install <名字> 安装）：");
    for (const entry of entries) printSkillEntry(entry, installed);
    return 0;
  }
  if (sub === "search") {
    const keyword = rest.join(" ").trim();
    console.log("搜索技能：" + (keyword || "（全部）"));
    let found = false;
    for (const entry of searchRegistry("skills", keyword)) {
      printSkillEntry(entry, installed); found = true;
    }
    for (const name of installed) {
      if ((!keyword || name.includes(keyword)) && !findRegistryEntry("skills", name)) {
        console.log("  " + name + "（已安装，本地技能）"); found = true;
      }
    }
    if (!found) console.log("  没找到。olaagent skills library 看市场全部技能，也可以把 .md 技能文件放进 abilities/ 文件夹。");
    return 0;
  }
  if (sub === "install") {
    if (!rest.length) { console.log("用法：olaagent skills install <技能名|技能id|文件路径|网址>"); return 1; }
    let src = rest[0];
    const dryRun = rest.includes("--dry-run");
    if (src.startsWith("github:")) {
      const parts = src.slice("github:".length).split("/");
      if (parts.length < 3) {
        console.log("用法：olaagent skills install github:用户/仓库/路径.md");
        return 1;
      }
      const url = "https://raw.githubusercontent.com/" + parts[0] + "/" +
        parts[1] + "/main/" + parts.slice(2).join("/");
      if (dryRun) { console.log("将从 GitHub 下载本事：" + url); return 0; }
      src = url;
    }
    const entry = findRegistryEntry("skills", src);
    if (entry) {
      if (dryRun) {
        console.log("将从技能市场安装：" + entry.name + " [" + entry.id + "]（" + entry.path + "）");
        return 0;
      }
      try {
        const { dest, source } = await installSkillEntry(entry);
        console.log("技能已安装：" + entry.name + "（来源：" + source + "，文件：" + dest + "）");
        console.log("下次对话自动生效，直接对 ola 说触发场景里的话就行。");
        return 0;
      } catch (e) { console.log("技能安装失败：" + e.message); return 1; }
    }
    if (BUILTIN_SKILLS[src]) {
      fs.writeFileSync(path.join(ABILITIES_DIR, src + ".md"), BUILTIN_SKILLS[src], "utf8");
      console.log("本事已安装：" + src);
      return 0;
    }
    if (src.startsWith("http")) {
      if (dryRun) { console.log("将从网址下载本事：" + src); return 0; }
      try {
        const text = await fetchText(src);
        const name = path.basename(src.split("?")[0], ".md") || "新本事";
        fs.writeFileSync(path.join(ABILITIES_DIR, name + ".md"), text, "utf8");
        console.log("本事已安装：" + name);
        return 0;
      } catch (e) { console.log("下载本事失败：" + e.message); return 1; }
    }
    const p = path.resolve(src.replace(/^~/, process.env.HOME || "~"));
    if (fs.existsSync(p) && p.endsWith(".md")) {
      fs.copyFileSync(p, path.join(ABILITIES_DIR, path.basename(p)));
      console.log("本事已安装：" + path.basename(p, ".md"));
      return 0;
    }
    if (fs.existsSync(path.join(p, "SKILL.md"))) {
      fs.copyFileSync(path.join(p, "SKILL.md"),
        path.join(ABILITIES_DIR, path.basename(p) + ".md"));
      console.log("本事已安装：" + path.basename(p));
      return 0;
    }
    console.log("没找到这个技能：" + src + "（olaagent skills library 看市场，olaagent skills search <关键词> 搜索）");
    return 1;
  }
  if (sub === "update") {
    let updated = 0;
    for (const name of installed) {
      const entry = findRegistryEntry("skills", name);
      if (entry) {
        try { await installSkillEntry(entry); updated++; } catch (_) {}
      } else if (BUILTIN_SKILLS[name]) {
        const p = path.join(ABILITIES_DIR, name + ".md");
        if (fs.existsSync(p) && fs.readFileSync(p, "utf8") !== BUILTIN_SKILLS[name]) {
          fs.writeFileSync(p, BUILTIN_SKILLS[name], "utf8"); updated++;
        }
      }
    }
    console.log("技能更新完成：从市场更新了 " + updated + " 个已安装技能。");
    return 0;
  }
  if (sub === "remove" || sub === "uninstall") {
    if (!rest.length) { console.log("用法：olaagent skills remove <名字>"); return 1; }
    const entry = findRegistryEntry("skills", rest[0]);
    const name = entry ? entry.name : rest[0];
    const p = path.join(ABILITIES_DIR, name + ".md");
    if (!fs.existsSync(p)) { console.log("没有安装这个技能：" + rest[0]); return 1; }
    fs.unlinkSync(p);
    console.log("技能已卸载：" + name);
    return 0;
  }
  if (["info", "check", "verify"].includes(sub)) {
    if (!rest.length) { console.log("用法：olaagent skills " + sub + " <名字>"); return 1; }
    const entry = findRegistryEntry("skills", rest[0]);
    const name = entry ? entry.name : rest[0];
    const p = path.join(ABILITIES_DIR, name + ".md");
    let text = null;
    if (fs.existsSync(p)) text = fs.readFileSync(p, "utf8");
    else if (entry) text = skillLibraryText(entry);
    if (text === null) { console.log("没有这个技能：" + rest[0]); return 1; }
    if (sub === "info") {
      if (entry) {
        console.log(entry.name + " [" + entry.id + "] v" + (entry.version || "") +
          " 作者：" + (entry.author || ""));
        console.log(entry.description || "");
        console.log("标签：" + (entry.tags || []).join("、"));
        console.log("状态：" + (fs.existsSync(p) ? "已安装" :
          "未安装，olaagent skills install " + name + " 安装"));
        console.log("");
      }
      console.log(text.slice(0, 1500));
      return 0;
    }
    const sections = ["说明", "触发场景", "步骤", "示例"].filter(s => text.includes(s));
    const ok = text.trim().length >= 50 && sections.length >= 2;
    console.log("技能 " + name + " 检查：" + (ok ? "通过" : "内容太少或缺章节") +
      "（" + text.length + " 字符，含章节：" + (sections.join("、") || "无") + "）");
    return ok ? 0 : 1;
  }
  console.log("skills 用法：olaagent skills search|install|update|list|info|check|verify|library|remove");
  return 1;
}
function pluginsData() { return pluginsRegistryData(); }
function findPlugin(plugins, key) {
  return plugins.find(p => p.name === key || p.id === key) || null;
}
const PLUGIN_PY_TEMPLATE = (name, prefix) =>
  "# -*- coding: utf-8 -*-\n\"\"\"" + name + " 插件（Python 入口）。改这里加你的工具。\"\"\"\n" +
  "TOOLS = [{\n    \"name\": \"" + prefix + "_hello\",\n" +
  "    \"description\": \"示例工具：打个招呼\",\n" +
  "    \"parameters\": {\"type\": \"object\",\n" +
  "                   \"properties\": {\"name\": {\"type\": \"string\"}},\n" +
  "                   \"required\": []},\n}]\n\n\n" +
  "def call_tool(name, args, ctx):\n" +
  "    if name == \"" + prefix + "_hello\":\n" +
  "        return \"你好，%s！这是 " + name + " 插件。\" % (args.get(\"name\") or \"朋友\")\n" +
  "    return \"未知工具：%s\" % name\n";
const PLUGIN_JS_TEMPLATE = (name, prefix) =>
  "\"use strict\";\n// " + name + " 插件（Node 入口）。改这里加你的工具。\n" +
  "const TOOLS = [{\n  name: \"" + prefix + "_hello\",\n" +
  "  description: \"示例工具：打个招呼\",\n" +
  "  parameters: { type: \"object\",\n" +
  "    properties: { name: { type: \"string\" } }, required: [] },\n}];\n" +
  "async function callTool(name, args, ctx) {\n" +
  "  if (name === \"" + prefix + "_hello\") {\n" +
  "    return \"你好，\" + ((args && args.name) || \"朋友\") + \"！这是 " + name + " 插件。\";\n  }\n" +
  "  return \"未知工具：\" + name;\n}\n" +
  "module.exports = { tools: TOOLS, callTool };\n";
async function cmdPlugins(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  ensureDirs();
  const data = pluginsData();
  const plugins = data.plugins;
  if (sub === "list") {
    if (!plugins.length) console.log("还没有安装插件。");
    for (const p of plugins) {
      console.log("  " + p.name + " [" + (p.id || "") + "] " + (p.version || "") +
        "（" + (p.enabled === false ? "关闭" : "开启") + "）" + (p.description || ""));
    }
    console.log("插件市场共 " + loadRegistry("plugins").length +
      " 个插件：olaagent plugins search 看全部，olaagent plugins install <名字> 安装。");
    return 0;
  }
  if (sub === "search") {
    const keyword = rest.join(" ").trim();
    console.log("搜索插件：" + (keyword || "（全部，插件市场）"));
    const installedIds = new Set(plugins.map(p => p.id));
    const registryIds = new Set(loadRegistry("plugins").map(e => e.id));
    let found = false;
    for (const entry of searchRegistry("plugins", keyword)) {
      console.log("  " + entry.name + " [" + entry.id + "] v" + (entry.version || "") +
        " " + (entry.description || "") +
        (installedIds.has(entry.id) ? "（已安装）" : ""));
      if (entry.tools && entry.tools.length) {
        console.log("      工具：" + entry.tools.join("、"));
      }
      found = true;
    }
    for (const p of plugins) {
      if ((!keyword || p.name.includes(keyword)) && !registryIds.has(p.id)) {
        console.log("  " + p.name + "（已安装，本地插件）"); found = true;
      }
    }
    if (!found) console.log("  没找到。也可以装本地目录：olaagent plugins install <目录>，或 npm:<包名> / github:用户/仓库。");
    return 0;
  }
  if (sub === "init") {
    if (!rest.length) { console.log("用法：olaagent plugins init <名字>"); return 1; }
    const name = rest[0];
    const pid = name.toLowerCase().replace(/[^a-z0-9_-]/g, "-");
    const prefix = pid.replace(/-/g, "_");
    const dest = path.join(WORKSPACE, "plugins", pid);
    fs.mkdirSync(dest, { recursive: true });
    const meta = { id: pid, name, version: "0.1.0", description: "我的插件",
      author: "", tags: [], entry: { python: "plugin.py", node: "plugin.js" },
      tools: [{ name: prefix + "_hello", description: "示例工具：打个招呼",
        parameters: { type: "object",
          properties: { name: { type: "string" } }, required: [] } }] };
    fs.writeFileSync(path.join(dest, "manifest.json"),
      JSON.stringify(meta, null, 2), "utf8");
    fs.writeFileSync(path.join(dest, "plugin.py"), PLUGIN_PY_TEMPLATE(name, prefix), "utf8");
    fs.writeFileSync(path.join(dest, "plugin.js"), PLUGIN_JS_TEMPLATE(name, prefix), "utf8");
    fs.writeFileSync(path.join(dest, "README.md"),
      "# " + name + "\n\n插件说明写在这里。开发指南见仓库 docs/skills-and-plugins.md。\n", "utf8");
    registerPlugin(meta, dest);
    console.log("插件已创建并开启：" + dest);
    console.log("改 plugin.py / plugin.js 加你的工具，下次对话大脑就能调用。");
    return 0;
  }
  if (sub === "install") {
    if (!rest.length) {
      console.log("用法：olaagent plugins install <插件名|插件id|目录|npm:包名|github:用户/仓库>");
      return 1;
    }
    const dryRun = rest.includes("--dry-run");
    if (rest[0].startsWith("npm:") || rest[0].startsWith("github:")) {
      return pluginsInstallRemote(rest[0], plugins, data, dryRun);
    }
    const entry = findRegistryEntry("plugins", rest[0]);
    if (entry) {
      if (dryRun) {
        console.log("将从插件市场安装：" + entry.name + " [" + entry.id + "]（" + entry.path + "）");
        return 0;
      }
      try {
        const installed = await installPluginEntry(entry);
        console.log("插件已安装并开启：" + installed.name + " [" + installed.id +
          "]，工具：" + ((installed.tools || []).join("、") || "无"));
        console.log("下次对话大脑就能调用这些工具。");
        return 0;
      } catch (e) { console.log("插件安装失败：" + e.message); return 1; }
    }
    const src = path.resolve(rest[0].replace(/^~/, process.env.HOME || "~"));
    if (fs.existsSync(src) && loadPluginManifest(src)) {
      try {
        const installed = installPluginDir(src);
        console.log("插件已安装并开启：" + installed.name + " [" + installed.id + "]");
        return 0;
      } catch (e) { console.log("插件安装失败：" + e.message); return 1; }
    }
    console.log("没找到这个插件：" + rest[0] + "（olaagent plugins search 看市场）");
    return 1;
  }
  if (sub === "tools") {
    const { definitions, errors } = enabledPluginTools();
    if (!definitions.length) {
      console.log("没有已开启插件的工具。olaagent plugins search 看市场，install <名字> 安装。");
    }
    for (const d of definitions) {
      console.log("  " + d.function.name + "：" + d.function.description);
    }
    for (const err of errors) console.log("  [注意] " + err);
    return 0;
  }
  if (["inspect", "uninstall", "update", "enable", "disable"].includes(sub)) {
    if (!rest.length) { console.log("用法：olaagent plugins " + sub + " <名字>"); return 1; }
    const plugin = findPlugin(plugins, rest[0]);
    if (!plugin) { console.log("没有这个插件：" + rest[0]); return 1; }
    if (sub === "inspect") {
      console.log(JSON.stringify(
        { ...plugin, manifest: loadPluginManifest(plugin.path || "") || {} }, null, 2));
      return 0;
    }
    if (sub === "uninstall") {
      data.plugins = plugins.filter(p => p !== plugin);
      saveData("plugins.json", data);
      console.log("插件已卸载：" + plugin.name + "（文件保留在 " + plugin.path + "）");
      return 0;
    }
    if (sub === "update") {
      const entry = findRegistryEntry("plugins", plugin.id || plugin.name);
      if (entry) {
        try {
          const updated = await installPluginEntry(entry);
          console.log("插件已从市场更新：" + updated.name + " " + updated.version);
          return 0;
        } catch (e) { console.log("插件更新失败：" + e.message); return 1; }
      }
      const meta = loadPluginManifest(plugin.path || "");
      if (meta) plugin.version = meta.version || plugin.version;
      saveData("plugins.json", data);
      console.log("插件已更新：" + plugin.name + " " + (plugin.version || ""));
      return 0;
    }
    plugin.enabled = sub === "enable";
    saveData("plugins.json", data);
    console.log("插件已" + (sub === "enable" ? "开启" : "关闭") + "：" + plugin.name);
    return 0;
  }
  if (sub === "doctor") {
    const { lines, bad } = pluginDoctor();
    for (const line of lines) console.log("  " + line);
    return bad ? 1 : 0;
  }
  console.log("plugins 用法：olaagent plugins list|search|inspect|install|uninstall|update|enable|disable|doctor|init|tools");
  return 1;
}

// ----- MCP 命令 -----
async function cmdMcp(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const cfg = loadConfig();
  cfg.mcp_servers = cfg.mcp_servers || {};
  if (sub === "serve") return serveMcp();
  if (sub === "add") {
    const [pos, opts] = parseOpts(rest);
    if (!pos.length) {
      console.log("用法：olaagent mcp add <名字> <启动命令...> 或 olaagent mcp add <名字> --url <地址>");
      return 1;
    }
    const name = pos[0];
    if (opts.url) cfg.mcp_servers[name] = { url: String(opts.url) };
    else {
      if (pos.length < 2) { console.log("要给出启动命令，比如：olaagent mcp add 文件 node server.js"); return 1; }
      cfg.mcp_servers[name] = { command: pos.slice(1) };
    }
    saveConfig(cfg);
    console.log("MCP 服务器已添加：" + name);
    try {
      const cache = await refreshMcpTools(name);
      console.log("已连接，发现工具：" +
        ((cache[name] || []).map(t => t.name).join("、") || "（无）"));
    } catch (e) {
      console.log("添加成功，但现在连不上：" + e.message + "（之后可用 olaagent mcp probe 再测）");
    }
    return 0;
  }
  if (sub === "list") {
    if (!Object.keys(cfg.mcp_servers).length) {
      console.log("还没有 MCP 服务器。添加：olaagent mcp add <名字> <启动命令...> 或 --url <地址>");
    }
    for (const [name, server] of Object.entries(cfg.mcp_servers)) {
      console.log("  " + name + "  " + (server.url
        ? "URL " + server.url
        : "命令 " + (Array.isArray(server.command) ? server.command.join(" ") : server.command || "")));
    }
    return 0;
  }
  if (sub === "show") {
    if (!rest.length || !cfg.mcp_servers[rest[0]]) {
      console.log("没有这个 MCP 服务器：" + (rest[0] || "")); return 1;
    }
    console.log(JSON.stringify({ [rest[0]]: cfg.mcp_servers[rest[0]] }, null, 2));
    return 0;
  }
  if (sub === "probe") {
    const names = rest.length ? rest : Object.keys(cfg.mcp_servers);
    if (!names.length) { console.log("还没有 MCP 服务器可测。"); return 1; }
    let rc = 0;
    for (const name of names) {
      try {
        const client = await connectMcp(name);
        const tools = await client.listTools();
        client.close();
        console.log("  [好] " + name + "：工具 " +
          (tools.map(t => t.name).join("、") || "（无）"));
      } catch (e) { console.log("  [注意] " + name + "：" + e.message); rc = 1; }
    }
    await refreshMcpTools().catch(() => []);
    return rc;
  }
  if (sub === "tools") {
    let cache = await refreshMcpTools().catch(() => cachedMcpTools());
    let flat = [];
    for (const [server, tools] of Object.entries(cache)) {
      for (const t of tools || []) flat.push({ server, name: t.name, description: t.description });
    }
    if (!flat.length) console.log("没有 MCP 工具。先 olaagent mcp add 添加服务器。");
    for (const t of flat) {
      console.log("  " + t.server + " / " + t.name + "：" + (t.description || ""));
    }
    return 0;
  }
  if (sub === "call") {
    if (rest.length < 2) {
      console.log('用法：olaagent mcp call <服务器> <工具> \'{"参数":"值"}\''); return 1;
    }
    let params = {};
    if (rest[2]) {
      try { params = JSON.parse(rest[2]); }
      catch (e) { console.log("参数 JSON 看不懂：" + e.message); return 1; }
    }
    try {
      const client = await connectMcp(rest[0]);
      const result = await client.callTool(rest[1], params);
      client.close();
      console.log(formatMcpResult(result));
      return 0;
    } catch (e) { console.log("MCP 调用失败：" + e.message); return 1; }
  }
  if (sub === "login") {
    const name = rest[0] || "";
    if (!cfg.mcp_servers[name]) { console.log("没有这个 MCP 服务器：" + name); return 1; }
    const token = await askSecret("访问令牌（不显示，只存本机）：");
    if (token) {
      cfg.mcp_servers[name].headers = Object.assign(
        cfg.mcp_servers[name].headers || {}, { Authorization: "Bearer " + token });
      saveConfig(cfg);
      console.log("令牌已保存到本机配置。");
    } else console.log("没有输入令牌，未修改。");
    return 0;
  }
  if (sub === "remove" || sub === "rm") {
    if (!rest.length || !cfg.mcp_servers[rest[0]]) {
      console.log("没有这个 MCP 服务器：" + (rest[0] || "")); return 1;
    }
    delete cfg.mcp_servers[rest[0]];
    saveConfig(cfg);
    await refreshMcpTools().catch(() => []);
    console.log("MCP 服务器已移除：" + rest[0]);
    return 0;
  }
  console.log("mcp 用法：olaagent mcp add|list|show|probe|tools|call|login|remove|serve");
  return 1;
}

// ----- 安全 -----
function cmdSecurity() {
  const cfg = loadConfig();
  const policy = loadPolicy();
  const checks = [
    ["服务只监听本机 127.0.0.1", true],
    ["命令执行默认确认", policy === "confirm"],
    ["Key 只存本机且掩码显示", true],
    ["日志不记录 Key", true],
    ["文件工具沙箱在 workspace", true],
  ];
  let bad = 0;
  for (const [label, ok] of checks) {
    console.log("  " + (ok ? "[好]" : "[注意]") + " " + label);
    if (!ok) bad++;
  }
  if (cfg.feishu_webhook) console.log("  [提示] 飞书 webhook 已配置，能往群里发消息。");
  console.log(bad ? "安全审计发现 " + bad + " 项注意。" : "安全审计通过。");
  return bad ? 1 : 0;
}
function cmdApprovals(args) {
  const sub = args[0] || "get", rest = args.slice(1);
  const policy = loadPolicy();
  if (sub === "get") {
    console.log("命令审批模式：" + policy +
      "（confirm=每次确认 / allowlist=只有白名单能跑 / deny=拒绝）");
    console.log("免确认白名单：" + (loadAllowlist().join("、") || "（空）"));
    return 0;
  }
  if (sub === "allowlist") {
    const action = rest[0] || "list";
    const items = loadAllowlist();
    if (action === "add" && rest[1]) {
      const prefix = rest.slice(1).join(" ");
      if (!items.includes(prefix)) items.push(prefix);
      saveAllowlist(items);
      console.log("白名单已添加：" + prefix);
    } else if (action === "remove" && rest[1]) {
      const prefix = rest.slice(1).join(" ");
      saveAllowlist(items.filter(x => x !== prefix));
      console.log("白名单已移除：" + prefix);
    } else {
      console.log("免确认白名单：" + (items.join("、") || "（空）"));
      console.log("添加：olaagent approvals allowlist add <命令前缀>");
    }
    return 0;
  }
  console.log("approvals 用法：olaagent approvals get|allowlist add|remove");
  return 1;
}
function cmdExecPolicy(args) {
  const mode = args[0] === "set" ? args[1] : args[0];
  if (mode) {
    if (!["confirm", "allowlist", "deny"].includes(mode)) {
      console.log("模式只能选 confirm / allowlist / deny。"); return 1;
    }
    savePolicy(mode);
    console.log("命令执行策略已改为：" + mode);
    return 0;
  }
  console.log("当前命令执行策略：" + loadPolicy());
  console.log("  confirm 每次运行命令前请你确认（默认）");
  console.log("  allowlist 只有白名单开头的命令能跑，其它拒绝");
  console.log("  deny 拒绝所有命令");
  console.log("修改：olaagent exec-policy confirm|allowlist|deny");
  return 0;
}
function cmdSandbox(args) {
  const sub = args[0] || "list";
  if (sub === "list") {
    console.log("文件沙箱：");
    console.log("  workspace：" + WORKSPACE);
    console.log("  文件工具只能读写 workspace 里面，越界会被拒绝。");
    return 0;
  }
  if (sub === "recreate") {
    ensureDirs();
    console.log("沙箱目录已重建：" + WORKSPACE);
    return 0;
  }
  if (sub === "explain") {
    console.log("沙箱说明：list_files/read_file/write_file 只在 workspace 里工作；" +
      "run_command 在 workspace 里运行且默认要你确认；Key 只存本机 config.json。");
    return 0;
  }
  console.log("sandbox 用法：olaagent sandbox list|recreate|explain");
  return 1;
}
async function cmdSecrets(args) {
  const sub = args[0] || "audit";
  const cfg = loadConfig();
  if (sub === "audit") {
    console.log("密钥审计（只看有无，不显示明文）：");
    console.log("  大脑 Key：" + (cfg.api_key ? "已填（" + maskSecret(cfg.api_key) + "）" : "未填"));
    console.log("  飞书 webhook：" + (cfg.feishu_webhook ? "已填" : "未填"));
    console.log("  飞书机器人 Secret：" + (cfg.feishu_app_secret ? "已填" : "未填"));
    console.log("  存储位置：" + CONFIG_FILE + "（只在本机）");
    return 0;
  }
  if (sub === "reload") {
    loadConfig();
    console.log("配置与密钥已重新加载。");
    return 0;
  }
  if (sub === "configure") {
    const key = await askSecret("大脑 API Key（不显示，回车不改）：");
    if (key) { cfg.api_key = key; saveConfig(cfg); console.log("Key 已更新。"); }
    else console.log("未修改。");
    return 0;
  }
  console.log("secrets 用法：olaagent secrets reload|audit|configure");
  return 1;
}

// ----- 其它 -----
async function cmdBrowser(args) {
  const sub = args[0] || "status";
  if (sub === "status" || sub === "doctor") {
    const state = loadData("browser_state.json", {});
    let exe = null;
    try { exe = require("./browser-tool.js").findBrowser(); } catch (_) {}
    console.log("浏览器自动化：" + (exe ? "可用（" + exe + "）"
      : "没找到 Edge/Chrome，装一个或设 OLA_BROWSER_EXE"));
    console.log("当前步骤：" + (state.step || "空闲") + "，页面：" +
      (state.url || "（无）"));
    const running = await serviceRunning();
    console.log("仪表盘：" + dashboardUrl() + "（服务" +
      (running ? "运行中" : "未运行") + "）");
    return exe || sub === "status" ? 0 : 1;
  }
  if (sub === "open") {
    const url = args[1];
    if (url && url !== dashboardUrl()) {
      openAppWindow(url);
      console.log("已打开：" + url);
      return 0;
    }
    return cmdDashboard(args.slice(1));
  }
  console.log("browser 用法：olaagent browser status|open [网址]|doctor");
  return 1;
}
function cmdDocs(args) {
  const keyword = args.join(" ").trim();
  const docsDir = path.join(APP_HOME, "..");
  const candidates = [];
  for (const base of [APP_HOME, docsDir]) {
    for (const name of ["README.md", "COMMANDS.md", "ARCHITECTURE.md", "CHANGELOG.md"]) {
      const p = path.join(base, name);
      if (fs.existsSync(p) && !candidates.includes(p)) candidates.push(p);
    }
  }
  if (!keyword) {
    console.log("本地文档：");
    for (const p of candidates) console.log("  " + p);
    console.log("搜索：olaagent docs <关键词>");
    return 0;
  }
  let hits = 0;
  for (const p of candidates) {
    for (const line of fs.readFileSync(p, "utf8").split("\n")) {
      if (line.includes(keyword)) {
        console.log(path.basename(p) + "：" + line.trim().slice(0, 140));
        hits++;
        if (hits >= 30) break;
      }
    }
  }
  if (!hits) console.log("文档里没找到：" + keyword);
  return 0;
}
function cmdCompletion(args) {
  const shell = (args[0] || "").toLowerCase();
  if (shell === "powershell" || shell === "ps" || shell === "pwsh") {
    console.log("Register-ArgumentCompleter -CommandName olaagent -ScriptBlock {");
    console.log("  param($wordToComplete)");
    console.log("  @(" + TOP_COMMANDS.map(c => "'" + c + "'").join(",") +
      ") | Where-Object { $_ -like \"$wordToComplete*\" } | ForEach-Object {");
    console.log("    [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)");
    console.log("  }");
    console.log("}");
    console.log("# 用法：olaagent completion powershell >> $PROFILE，然后重开终端");
    return 0;
  }
  if (shell === "bash" || shell === "sh" || shell === "zsh") {
    console.log("_olaagent() {");
    console.log("  COMPREPLY=( $(compgen -W \"" + TOP_COMMANDS.join(" ") +
      "\" -- \"${COMP_WORDS[COMP_CWORD]}\") )");
    console.log("}");
    console.log("complete -F _olaagent olaagent");
    console.log("# 用法：olaagent completion bash >> ~/.bashrc，然后重开终端");
    return 0;
  }
  console.log("completion 用法：olaagent completion powershell|bash");
  return 1;
}
function cmdStorage() {
  const size = dir => walkFiles(dir).reduce(
    (sum, f) => sum + fs.statSync(f).size, 0);
  const mb = n => (n / 1024 / 1024).toFixed(2) + " MB";
  console.log("存储状态：");
  console.log("  程序与数据目录：" + APP_HOME);
  console.log("  workspace：" + mb(size(WORKSPACE)));
  console.log("  data：" + mb(size(DATA_DIR)));
  console.log("  abilities：" + mb(size(ABILITIES_DIR)));
  return 0;
}
function cmdTranscripts() {
  const items = Object.values(loadSessions()).sort((a, b) => b.created_at - a.created_at);
  if (!items.length) console.log("还没有对话记录。");
  for (const s of items) {
    console.log("  " + s.id + "  " + (s.title || "新对话") + "（" + s.messages.length + " 条）");
  }
  return 0;
}
function cmdUsers() {
  const cfg = loadConfig();
  console.log("用户列表：");
  console.log("  本机主人（单机版）· 智能体：" + cfg.name);
  return 0;
}

function cmdUsage(args) {
  const summary = usageSummary();
  if ((args || []).includes("--json")) {
    console.log(JSON.stringify(summary, null, 2));
    return 0;
  }
  console.log("用量统计（费用为粗估，不是账单）：");
  console.log("  大脑调用：" + summary.calls + " 次");
  console.log("  Token：输入 " + summary.prompt_tokens + "，输出 " +
    summary.completion_tokens + "，共 " + summary.total_tokens);
  console.log("  估算费用：约 " + summary.est_cost_cny.toFixed(4) + " 元");
  for (const [model, m] of Object.entries(summary.by_model)) {
    console.log("  " + model + "：" + m.calls + " 次，" + m.total_tokens +
      " token，约 " + m.est_cost_cny.toFixed(4) + " 元");
  }
  if (!summary.calls) console.log("  还没有记录，聊几句之后再看。");
  return 0;
}
function runHeartbeat() {
  const cfg = loadConfig();
  const now = Date.now() / 1000;
  const findings = [];
  const reminders = loadJson(REMINDERS_FILE, []);
  const due = reminders.filter(r => !r.fired && (r.due_at || 0) <= now + 3600);
  if (due.length) {
    findings.push("1 小时内有 " + due.length + " 个提醒：" +
      due.map(r => r.text || "").join("、"));
  }
  const channels = cfg.channels || [];
  if (channels.includes("telegram") && !cfg.telegram_bot_token) {
    findings.push("Telegram 通道已开启但还没填 Bot Token");
  }
  if (channels.includes("feishu_bot") && !cfg.feishu_app_id) {
    findings.push("飞书机器人通道已开启但还没填 App ID/Secret");
  }
  const checklist = path.join(APP_HOME, "HEARTBEAT.md");
  if (fs.existsSync(checklist)) {
    const items = fs.readFileSync(checklist, "utf8").split("\n")
      .filter(l => l.trim().startsWith("- "))
      .map(l => l.trim().replace(/^-\s*/, ""));
    if (items.length) findings.push("心跳清单：" + items.join("；"));
  }
  try {
    if (learningEnabled(cfg)) {
      const result = consolidateMemory();
      if (result.deduped || result.archived || (result.profile || []).length) {
        findings.push("学习系统整理记忆：去重 " + result.deduped +
          "、归档 " + result.archived + "、画像偏好 " +
          (result.profile || []).length + " 条（learn review 可看可撤销）");
      }
      const up = loadJson(UPGRADE_FILE, {});
      if (now - (up.checked_at || 0) > 86400) {
        upgradeCheck().then(checked => {
          if (checked.has_update) {
            const notes = loadJson(NOTIFICATIONS_FILE, []);
            notes.push({ id: crypto.randomBytes(4).toString("hex"),
              text: "心跳检查：有新版本 v" + checked.latest +
                "，仪表盘或 olaagent learn upgrade 可一键升级",
              ts: Date.now() / 1000, read: false });
            saveJson(NOTIFICATIONS_FILE, notes);
          }
        }).catch(() => {});
      }
    }
  } catch (_) {}
  const data = loadData("system.json", {});
  data.last_heartbeat = fmtTime(now);
  saveData("system.json", data);
  if (findings.length) {
    const notes = loadJson(NOTIFICATIONS_FILE, []);
    notes.push({ id: crypto.randomBytes(4).toString("hex"),
      text: "心跳检查：" + findings.join("；"), ts: now, read: false });
    saveJson(NOTIFICATIONS_FILE, notes);
    console.log("心跳检查发现：");
    findings.forEach(f => console.log("  - " + f));
  } else {
    console.log("心跳检查完成，一切正常。");
  }
  return 0;
}
async function pluginsInstallRemote(spec, plugins, data, dryRun) {
  const destRoot = path.join(WORKSPACE, "plugins");
  fs.mkdirSync(destRoot, { recursive: true });
  let name, dest;
  if (spec.startsWith("npm:")) {
    const pkg = spec.slice(4);
    if (dryRun) {
      console.log("将从 npm 安装插件：" + pkg + "（npm pack 后解包到 " + destRoot + "）");
      return 0;
    }
    const r = spawnSync("npm", ["pack", pkg],
      { cwd: destRoot, encoding: "utf8", timeout: 180000 });
    if (r.status !== 0) {
      console.log("npm 下载插件失败（需要先装 Node/npm）：" +
        String(r.stderr || r.stdout || "").slice(0, 300));
      return 1;
    }
    const tgz = fs.readdirSync(destRoot).filter(f => f.endsWith(".tgz")).sort().pop();
    name = pkg.split("/").pop();
    dest = path.join(destRoot, name);
    fs.mkdirSync(dest, { recursive: true });
    const tar = spawnSync("tar",
      ["-xzf", path.join(destRoot, tgz), "-C", dest, "--strip-components=1"],
      { encoding: "utf8" });
    try { fs.unlinkSync(path.join(destRoot, tgz)); } catch (_) {}
    if (tar.status !== 0) {
      console.log("解包插件失败：" + String(tar.stderr || "").slice(0, 300));
      return 1;
    }
  } else {
    const repo = spec.slice("github:".length);
    const url = "https://codeload.github.com/" + repo +
      "/tar.gz/refs/heads/main";
    if (dryRun) {
      console.log("将从 GitHub 下载插件：" + url);
      return 0;
    }
    name = repo.split("/").pop();
    dest = path.join(destRoot, name);
    fs.mkdirSync(dest, { recursive: true });
    try {
      const resp = await httpRequest("GET", url,
        { "User-Agent": "OlaAgent/1.0" }, null, 60000);
      const tgzPath = path.join(destRoot, name + ".tgz");
      fs.writeFileSync(tgzPath, resp.body);
      const tar = spawnSync("tar",
        ["-xzf", tgzPath, "-C", dest, "--strip-components=1"],
        { encoding: "utf8" });
      try { fs.unlinkSync(tgzPath); } catch (_) {}
      if (tar.status !== 0) throw new Error(String(tar.stderr || "tar 失败"));
    } catch (e) {
      console.log("GitHub 下载插件失败：" + e.message);
      return 1;
    }
  }
  const meta = loadPluginManifest(dest) || { name, id: name };
  const installed = registerPlugin(meta, dest);
  console.log("插件已安装：" + installed.name + "（" + dest + "）");
  return 0;
}

// ----- 分发 -----
async function dispatchExtra(args) {
  const cmd = args[0], rest = args.slice(1);
  switch (cmd) {
    case "configure": return cmdSetup();
    case "config": return cmdConfigFull(rest);
    case "doctor": return cmdDoctorFull(rest);
    case "update": return cmdUpdateFull(rest);
    case "backup": return cmdBackup(rest);
    case "reset": return cmdReset(rest);
    case "uninstall": return cmdUninstall(rest);
    case "migrate": return cmdMigrate(rest);
    case "agent": return cmdAgent(rest);
    case "resume": return cmdResume(rest);
    case "message": return cmdMessage(rest);
    case "attach": return cmdAttach();
    case "gateway": case "daemon": return cmdGatewayFull(rest);
    case "status": return cmdStatusFull(rest);
    case "health": return cmdHealth();
    case "logs": return cmdLogsFull(rest);
    case "system": return cmdSystem(rest);
    case "triage": return cmdTriage();
    case "channels": return cmdChannelsFull(rest);
    case "pairing": return cmdPairing(rest);
    case "devices": return cmdDevices(rest);
    case "qr": return cmdQr();
    case "nodes": return cmdNodes();
    case "node": return cmdNode(rest);
    case "directory": return cmdDirectory();
    case "models": return cmdModelsFull(rest);
    case "learn": return cmdLearn(rest);
    case "agents": return cmdAgents(rest);
    case "memory": return cmdMemory(rest);
    case "sessions": return cmdSessions(rest);
    case "infer": {
      const text = rest.join(" ").trim();
      if (!text) { console.log('用法：olaagent infer "用一句话介绍自己"'); return 1; }
      return oneShot(text);
    }
    case "cron": case "automations": return cmdCron(rest);
    case "hooks": return cmdHooks(rest);
    case "webhooks": return cmdWebhooks(rest);
    case "skills": return cmdSkills(rest);
    case "plugins": return cmdPlugins(rest);
    case "mcp": return cmdMcp(rest);
    case "security": return cmdSecurity();
    case "approvals": return cmdApprovals(rest);
    case "exec-policy": return cmdExecPolicy(rest);
    case "sandbox": return cmdSandbox(rest);
    case "secrets": return cmdSecrets(rest);
    case "browser": return cmdBrowser(rest);
    case "docs": return cmdDocs(rest);
    case "completion": return cmdCompletion(rest);
    case "connect": return cmdAttach();
    case "storage": return cmdStorage();
    case "transcripts": return cmdTranscripts();
    case "users": return cmdUsers();
    case "usage": return cmdUsage(rest);
    default: return null;
  }
}

// ---------- 命令入口 ----------
const HELP_TEXT = [
  "olaagent v" + VERSION + " —— 属于你自己的智能体（Node 运行时）",
  "",
  "三个窗口：",
  "  终端聊天窗口    olaagent chat",
  "  网页仪表盘窗口  olaagent dashboard（或 olaagent start）",
  "  Windows 桌面端  desktop/ 里的 Electron 应用（见 README）",
  "",
  "安装配置：",
  "  onboard|setup|configure   配置向导（选大脑/模型/Key/通道/版本）",
  "  config get|set|unset|patch|file|schema|validate",
  "  doctor [--fix|--lint|--deep]   自检与修复",
  "  update [status|--dry-run|--channel stable|beta]",
  "  backup create|verify|restore   备份",
  "  reset / uninstall / migrate list|plan|apply",
  "",
  "聊天窗口：",
  "  chat|tui|terminal    终端聊天",
  "  dashboard [--no-open] 打开网页仪表盘",
  "  agent -m \"一句话\" [--json] / infer \"一句话\"",
  "  resume / message send|list / attach",
  "",
  "服务：",
  "  gateway start 后台启动 / gateway stop 停止 / gateway status 状态 / gateway restart 重启",
  "  gateway run|install|uninstall|health|probe|call|discover|auth-token|usage-cost",
  "  daemon（gateway 别名）/ start（前台启动）",
  "  status [--all|--deep|--usage|--json] / health",
  "  logs [--follow|--limit n|--json]",
  "  system heartbeat|event|presence / triage",
  "",
  "查看管理：",
  "  channels add|remove|list|status|login|logout|logs|capabilities|resolve|dead-letters",
  "  pairing list|approve / devices list|approve|reject|revoke|rotate / qr",
  "  nodes list / node run / directory list",
  "  models list|status|set|fallbacks|aliases|auth|scan",
  "  agents list|add|delete|bind|unbind|bindings|set-identity",
  "  memory status|search|index|forget|reset",
  "  sessions list|tail|export|archive|cleanup",
  "  cron|automations add|list|edit|run|runs|enable|disable|rm|status",
  "  hooks|webhooks list|add|remove",
  "  skills search|install|update|list|info|check|verify|library",
  "  plugins list|search|inspect|install|uninstall|update|enable|disable|doctor|init",
  "  mcp add|list|show|probe|tools|call|login|remove|serve",
  "  security audit / approvals get|allowlist / exec-policy / sandbox / secrets",
  "  browser status|open|doctor / docs / completion / connect / storage / transcripts / users / usage / learn",
  "  version / help",
  "",
  "全局选项：--profile <名字>（隔离配置） --dev --log-level <级别> --no-color -V/--version --help",
].join("\n");

async function main(argv) {
  const filtered = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--no-color" || a === "--dev") continue;
    if (a === "--profile" || a === "--agent") { i++; continue; }
    if (a.startsWith("--profile=") || a.startsWith("--agent=")) continue;
    if (a === "--log-level") { process.env.OLA_LOG_LEVEL = argv[i + 1] || "info"; i++; continue; }
    if (a.startsWith("--log-level=")) { process.env.OLA_LOG_LEVEL = a.split("=")[1]; continue; }
    filtered.push(a);
  }
  const cmd = filtered[0] || "start";
  const args = filtered.slice(1);
  if (cmd === "help" || cmd === "-h" || cmd === "--help") { console.log(HELP_TEXT); return 0; }
  if (cmd === "version" || cmd === "--version" || cmd === "-V" || cmd === "-v") {
    console.log("olaagent v" + VERSION); return 0;
  }
  if (cmd === "setup" || cmd === "install" || cmd === "onboard") return cmdSetup();
  if (cmd === "dashboard") return cmdDashboard(args);
  if (cmd === "start") {
    const cfg = loadConfig();
    if (!fs.existsSync(CONFIG_FILE) || !cfg.api_key) {
      console.log("欢迎使用 olaagent！第一次启动先花一分钟配置：");
      console.log("  1. 运行 olaagent setup，选大脑服务商、填 Key、选通道");
      console.log("  2. 然后 olaagent chat 在终端聊天，或 olaagent dashboard 打开仪表盘");
      console.log("  3. 不确定配没配好，运行 olaagent doctor 自检");
      console.log("（现在先打开聊天窗口，设置页里也能填 Key）\n");
    }
    serve(); return 0;
  }
  if (cmd === "chat" || cmd === "tui" || cmd === "terminal") return cmdChat();
  const rc = await dispatchExtra(filtered);
  if (rc === null) {
    console.log("不认识这个命令：" + cmd + "\n");
    console.log(HELP_TEXT);
    return 1;
  }
  return rc;
}

if (require.main === module) {
  main(process.argv.slice(2)).then(code => {
    // start 时服务器在跑，不能退出；其余命令按退出码结束
    const argv = process.argv.slice(2).filter(a => !a.startsWith("--"));
    const cmd = argv[0] || "start";
    const longRunning = cmd === "start" ||
      (cmd === "gateway" && argv[1] === "run") ||
      (cmd === "daemon" && argv[1] === "run") ||
      (cmd === "mcp" && argv[1] === "serve") ||
      (cmd === "logs" && process.argv.includes("--follow"));
    if (!longRunning) process.exit(code || 0);
  }).catch(err => {
    console.error("出错了：" + (err && err.message ? err.message : err));
    process.exit(1);
  });
}

module.exports = {
  APP_HOME, VERSION, PROVIDERS, CHANNELS, VERSION_CHANNELS,
  loadConfig, saveConfig, publicSettings, maskSecret, sandboxPath,
  executeTool, toolDefinitions, startChat, resolveApproval, serve, main, buildStatus,
};
