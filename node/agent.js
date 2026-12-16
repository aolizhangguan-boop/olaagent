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
const net = require("net");
const tls = require("tls");
const os = require("os");
const zlib = require("zlib");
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
const USER_HOME = process.env.OLA_USER_HOME || require("os").homedir();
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
const MAX_STEPS = 25; // 单任务软预算：最多 25 步，超限暂停汇报
const TASK_BUDGET_SECONDS = 600;
const EXPLORE_LIMIT = 3;
const MODEL_TIMEOUT_MS = 90000;
const MODEL_STREAM_IDLE_MS = 60000;
const MODEL_MAX_ATTEMPTS = 3;

function readVersion() {
  try {
    const v = fs.readFileSync(path.join(APP_HOME, "VERSION"), "utf8").trim();
    return v || "12.16.1.2";
  } catch (_) { return "12.16.1.2"; }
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
    "label": "Discord（webhook 发送+Bot 网关接收）"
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
// 通道别名归一：飞书机器人正式名 feishu_bot，大脑写成 feishu 不生效（真机实锤）。
const CHANNEL_ALIASES = {
  feishu: "feishu_bot", lark: "feishu_bot", "feishu-bot": "feishu_bot",
  feishubot: "feishu_bot", "飞书": "feishu_bot", "飞书机器人": "feishu_bot",
  feishu_group: "feishu_webhook", "飞书群": "feishu_webhook",
  tg: "telegram", discord_webhook: "discord", discord_bot: "discord",
  qywx: "wecom", "企业微信": "wecom", ding: "dingtalk", "钉钉": "dingtalk",
  wx: "wechat", weixin: "wechat", "微信": "wechat",
};
function normalizeChannelId(channel) {
  const cid = String(channel || "").trim();
  return CHANNEL_ALIASES[cid] || CHANNEL_ALIASES[cid.toLowerCase()] || cid;
}
function normalizeChannels(channels) {
  const out = [];
  for (const c of channels || []) {
    const cid = normalizeChannelId(c);
    if (cid && !out.includes(cid)) out.push(cid);
  }
  return out.length ? out : ["web"];
}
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
  freedom: "high", file_access: "full", command_confirm: "dangerous",
  telegram_allowed_chats: [], discord_webhook: "", wecom_webhook: "",
  dingtalk_webhook: "", dingtalk_secret: "", feishu_encrypt_key: "",
  discord_allowed_channels: [], discord_allowed_users: [],
  feishu_allowed_chats: [], telegram_require_mention: false,
  theme: "dark", language: "zh-CN", desktop_hotkey: "Alt+Space",
  desktop_autostart: false, close_to_tray: true,
  thinking: "auto", search_provider: "duckduckgo",
  search_api_key: "", search_base_url: "",
  image_base_url: "", image_api_key: "", image_model: "dall-e-3",
  image_size: "1024x1024",
  tts_base_url: "", tts_api_key: "", tts_model: "tts-1", tts_voice: "alloy",
  egress_mode: "off", egress_allowlist: [], heavy_preset: false,
  // 快速模型路由：慢思考模型在非深度任务自动切快速模型提速（默认开，
  // 设置页可关；fast_model 留空则按已知配对自动选，如 reasoner→chat）
  fast_model_routing: true, fast_model: "",
  freedom_migrated: false, theme_migrated: false,
};

function providerById(pid) { return PROVIDERS.find(p => p.id === pid) || PROVIDERS[0]; }
function channelLabel(cid) { const c = CHANNELS.find(x => x.id === cid); return c ? c.label : cid; }
function versionChannelLabel(vid) { const v = VERSION_CHANNELS.find(x => x.id === vid); return v ? v.label : vid; }
function ensureDirs() { for (const d of [WORKSPACE, DATA_DIR, ABILITIES_DIR]) fs.mkdirSync(d, { recursive: true }); }
const _jsonCache = new Map(); // file -> {mtimeMs,size,data}；轮询别反复解析
function loadJson(file, def) {
  try {
    const st = fs.statSync(file);
    const hit = _jsonCache.get(file);
    if (hit && hit.mtimeMs === st.mtimeMs && hit.size === st.size)
      return structuredClone(hit.data);
    const data = JSON.parse(fs.readFileSync(file, "utf8"));
    if (_jsonCache.size > 64) _jsonCache.clear();
    _jsonCache.set(file, { mtimeMs: st.mtimeMs, size: st.size, data });
    return structuredClone(data);
  } catch (_) {}
  return structuredClone(def);
}
function saveJson(file, obj) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2), "utf8");
  fs.renameSync(tmp, file);
  _jsonCache.delete(file);
}
// ---------- 本机密钥派生加密（与 Python core/config.py 同构可互解） ----------
// 格式 enc:v2:<nonce b64>:<ciphertext b64>:<tag b64>；PBKDF2-HMAC-SHA256
// 主密钥材料是安装时生成一次、持久化在 data/.machine-secret 的随机密钥：
// 不依赖用户名/用户目录/机器标识读取是否成功，重启、换启动方式、换运行时
// 都解得开。旧 enc:v1 用机器标识+主机名+用户名+用户目录派生，任一材料在
// 不同启动上下文读法不同就会解不开误判没填 Key；v1 只保留多候选解密兼容，
// 解开后 loadConfig 自动迁移成 v2。防 config.json 单独泄露/误传。
const SECRET_CONFIG_KEYS = new Set([
  "api_key", "feishu_webhook", "feishu_app_secret",
  "feishu_verification_token", "feishu_encrypt_key",
  "telegram_bot_token", "discord_webhook", "discord_bot_token",
  "wecom_webhook", "dingtalk_webhook", "dingtalk_secret",
  "whatsapp_token", "wechat_app_secret", "stt_api_key",
  "search_api_key", "image_api_key", "tts_api_key",
]);
const ENCRYPTED_PREFIX = "enc:v2:";
const LEGACY_PREFIX = "enc:v1:";
const INSTALL_SECRET_FILE = path.join(DATA_DIR, ".machine-secret");
function installSecret(create) {
  if (process.env.OLA_MACHINE_SECRET) return process.env.OLA_MACHINE_SECRET;
  try {
    if (fs.existsSync(INSTALL_SECRET_FILE)) {
      const v = fs.readFileSync(INSTALL_SECRET_FILE, "utf8").trim();
      if (v.length >= 32) return v;
    }
  } catch (_) {}
  if (!create) return "";
  const value = crypto.randomBytes(32).toString("hex");
  try {
    fs.mkdirSync(path.dirname(INSTALL_SECRET_FILE), { recursive: true });
    const tmp = INSTALL_SECRET_FILE + ".tmp";
    fs.writeFileSync(tmp, value + "\n", "utf8");
    fs.renameSync(tmp, INSTALL_SECRET_FILE);
    try { fs.chmodSync(INSTALL_SECRET_FILE, 0o600); } catch (_) {}
    const saved = fs.readFileSync(INSTALL_SECRET_FILE, "utf8").trim();
    return saved.length >= 32 ? saved : value;
  } catch (_) { return value; }
}
function machineGuid() {
  try {
    if (process.platform === "win32") {
      const r = spawnSync("reg", ["query",
        "HKLM\\SOFTWARE\\Microsoft\\Cryptography", "/v", "MachineGuid"],
        { encoding: "utf8", timeout: 3000 });
      const m = String(r.stdout || "").match(/MachineGuid\s+REG_SZ\s+(\S+)/);
      if (m) return m[1];
    } else if (process.platform === "darwin") {
      const r = spawnSync("ioreg", ["-rd1", "-c", "IOPlatformExpertDevice"],
        { encoding: "utf8", timeout: 3000 });
      for (const line of String(r.stdout || "").split("\n")) {
        if (line.includes("IOPlatformUUID")) {
          return line.split("=").slice(1).join("=").trim()
            .replace(/^"|"$/g, "");
        }
      }
    } else {
      for (const cand of ["/etc/machine-id", "/var/lib/dbus/machine-id"]) {
        if (fs.existsSync(cand)) return fs.readFileSync(cand, "utf8").trim();
      }
    }
  } catch (_) {}
  return "";
}
function userVariants() {
  const out = [];
  try { out.push(os.userInfo().username || ""); } catch (_) {}
  for (const n of ["USERNAME", "USER", "LOGNAME"]) out.push(process.env[n] || "");
  return [...new Set(out.filter(Boolean))];
}
function homeVariants() {
  return [...new Set([USER_HOME, process.env.USERPROFILE || "",
    process.env.HOME || ""].filter(Boolean))];
}
function machineIdentity() {
  if (process.env.OLA_MACHINE_SECRET) return process.env.OLA_MACHINE_SECRET;
  const users = userVariants();
  const pieces = [machineGuid(), os.hostname(), users[0] || "", USER_HOME];
  return pieces.filter(Boolean).join("|") || "olaagent-local-machine";
}
function legacyIdentityCandidates() {
  if (process.env.OLA_MACHINE_SECRET) return [process.env.OLA_MACHINE_SECRET];
  const guid = machineGuid(), host = os.hostname();
  const users = userVariants().length ? userVariants() : [""];
  const homes = homeVariants().length ? homeVariants() : [""];
  const combos = [];
  for (const u of users) for (const h of homes) combos.push([guid, host, u, h]);
  for (const u of users) { combos.push([guid, host, u, ""]); combos.push(["", host, u, homes[0]]); }
  for (const h of homes) combos.push([guid, host, "", h]);
  combos.push([guid, host, "", ""], [guid, "", "", ""], ["", host, "", ""],
    ["", host, users[0], ""], [guid, "", users[0], homes[0]]);
  const seen = new Set(), out = [];
  for (const pieces of combos) {
    const id = pieces.filter(Boolean).join("|") || "olaagent-local-machine";
    if (!seen.has(id)) { seen.add(id); out.push(id); }
  }
  return out;
}
const _masterKeyCache = new Map();
function deriveMaster(material, salt) {
  const k = material + "\0" + salt;
  if (!_masterKeyCache.has(k)) {
    _masterKeyCache.set(k, crypto.pbkdf2Sync(
      Buffer.from(material, "utf8"), Buffer.from(salt, "utf8"),
      120000, 32, "sha256"));
  }
  return _masterKeyCache.get(k);
}
function secretMasterKey(create) {
  const secret = installSecret(create);
  if (!secret) return null;
  return deriveMaster("olaagent-secret-v2|" + secret, "olaagent-config-v2");
}
function legacyMasterKey(identity) {
  return deriveMaster("olaagent-secret-v1|" + identity, "olaagent-config-v1");
}
function hmacBytes(key, data) {
  return crypto.createHmac("sha256", key).update(data).digest();
}
function xorStream(key, nonce, data) {
  const out = Buffer.alloc(data.length);
  let offset = 0, counter = 0;
  while (offset < data.length) {
    const ctr = Buffer.alloc(4);
    ctr.writeUInt32BE(counter, 0);
    const block = hmacBytes(key, Buffer.concat([nonce, ctr]));
    const take = Math.min(block.length, data.length - offset);
    for (let i = 0; i < take; i++) out[offset + i] = data[offset + i] ^ block[i];
    offset += take;
    counter += 1;
  }
  return out;
}
function isEncryptedSecret(value) {
  return typeof value === "string" &&
    (value.startsWith(ENCRYPTED_PREFIX) || value.startsWith(LEGACY_PREFIX));
}
function isLegacySecret(value) {
  return typeof value === "string" && value.startsWith(LEGACY_PREFIX);
}
function encryptSecret(value) {
  value = value === null || value === undefined ? "" : String(value);
  if (!value || value.startsWith(ENCRYPTED_PREFIX)) return value;
  if (isLegacySecret(value)) {
    const plain = decryptSecret(value);
    if (!plain) return value;
    value = plain;
  }
  const master = secretMasterKey(true);
  const encKey = hmacBytes(master, Buffer.from("enc", "utf8"));
  const macKey = hmacBytes(master, Buffer.from("mac", "utf8"));
  const nonce = crypto.randomBytes(16);
  const ciphertext = xorStream(encKey, nonce, Buffer.from(value, "utf8"));
  const tag = hmacBytes(macKey, Buffer.concat([nonce, ciphertext]));
  return ENCRYPTED_PREFIX + [nonce, ciphertext, tag]
    .map(x => x.toString("base64")).join(":");
}
function tryDecrypt(master, nonce, ciphertext, tag) {
  if (!master) return null;
  const macKey = hmacBytes(master, Buffer.from("mac", "utf8"));
  const expected = hmacBytes(macKey, Buffer.concat([nonce, ciphertext]));
  if (tag.length !== expected.length ||
      !crypto.timingSafeEqual(tag, expected)) return null;
  const encKey = hmacBytes(master, Buffer.from("enc", "utf8"));
  return xorStream(encKey, nonce, ciphertext).toString("utf8");
}
function decryptSecret(value) {
  if (!isEncryptedSecret(value)) return value;
  const prefix = value.startsWith(ENCRYPTED_PREFIX)
    ? ENCRYPTED_PREFIX : LEGACY_PREFIX;
  const parts = value.slice(prefix.length).split(":");
  if (parts.length !== 3) return "";
  const nonce = Buffer.from(parts[0], "base64");
  const ciphertext = Buffer.from(parts[1], "base64");
  const tag = Buffer.from(parts[2], "base64");
  if (prefix === ENCRYPTED_PREFIX) {
    const plain = tryDecrypt(secretMasterKey(false), nonce, ciphertext, tag);
    return plain === null ? "" : plain;
  }
  for (const identity of legacyIdentityCandidates()) {
    const plain = tryDecrypt(legacyMasterKey(identity), nonce, ciphertext, tag);
    if (plain !== null) return plain;
  }
  return "";
}
// ---------- Secrets 保险箱（secret:// 引用不落明文） ----------
const VAULT_FILE = () => path.join(DATA_DIR, "vault.json");
function isSecretRef(v) { return typeof v === "string" && v.startsWith("secret://"); }
function secretRefName(v) { return isSecretRef(v) ? v.slice(9).trim() : ""; }
function loadVault() {
  const d = loadJson(VAULT_FILE(), { secrets: {} });
  return d && typeof d.secrets === "object" && d.secrets ? d : { secrets: {} };
}
function vaultSet(name, value) {
  name = String(name || "").trim();
  if (!name) throw new Error("密钥名不能为空");
  const data = loadVault();
  data.secrets[name] = { value: encryptSecret(String(value || "")),
    updated_at: Date.now() / 1000 };
  saveJson(VAULT_FILE(), data);
  try { fs.chmodSync(VAULT_FILE(), 0o600); } catch (_) {}
  return { ok: true, name, ref: "secret://" + name };
}
function vaultGet(name) {
  const item = loadVault().secrets[String(name || "")];
  if (!item) return "";
  const value = item.value || "";
  const plain = decryptSecret(value);
  if (plain && isLegacySecret(value)) {
    try {
      const data = loadVault();
      const entry = data.secrets[String(name || "")];
      if (entry && typeof entry === "object") {
        entry.value = encryptSecret(plain);
        saveJson(VAULT_FILE(), data);
      }
    } catch (_) {}
  }
  return plain;
}
function vaultList() {
  return Object.entries(loadVault().secrets).map(([name, item]) => ({
    name, ref: "secret://" + name, masked: maskSecret(decryptSecret(item.value || "")),
    updated_at: item.updated_at || 0 })).sort((a, b) => a.name.localeCompare(b.name));
}
function vaultRemove(name) {
  const data = loadVault();
  const existed = String(name) in data.secrets;
  delete data.secrets[String(name)];
  saveJson(VAULT_FILE(), data);
  return existed;
}
function vaultStatus() {
  const items = vaultList();
  return { count: items.length, names: items.map(x => x.name), items };
}
function resolveSecretRef(v) { return isSecretRef(v) ? vaultGet(secretRefName(v)) : v; }
function encryptedConfigCopy(cfg, explicitClear) {
  const out = Object.assign({}, cfg || {});
  // 运行时临时字段（_tool_names/_should_cancel 等）不落盘污染 config.json
  for (const key of Object.keys(out)) if (key.startsWith("_")) delete out[key];
  const clear = new Set(explicitClear || []);
  let raw = {};
  try { raw = loadJson(CONFIG_FILE, {}); } catch (_) {}
  for (const key of SECRET_CONFIG_KEYS) {
    if (out[key] && !isSecretRef(out[key])) {
      // 原引用未改（运行时已解析成明文）时保留引用，不落明文
      if (isSecretRef(raw[key]) && vaultGet(secretRefName(raw[key])) === out[key]) {
        out[key] = raw[key];
      } else out[key] = encryptSecret(out[key]);
    } else if (!out[key] && !clear.has(key)) {
      // 防误删：内存为空可能只是这次没解开，磁盘原密文/引用原样保留，
      // 不能被普通保存覆盖成空导致 Key 永久丢失；显式清除才真删。
      if (isEncryptedSecret(raw[key]) || isSecretRef(raw[key])) out[key] = raw[key];
    }
  }
  return out;
}
function configSecretStatus() {
  let raw = loadJson(CONFIG_FILE, {});
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) raw = {};
  const encrypted = [], plaintext = [], empty = [];
  for (const key of Array.from(SECRET_CONFIG_KEYS).sort()) {
    const value = raw[key] || "";
    if (!value) empty.push(key);
    else if (isEncryptedSecret(value) || isSecretRef(value)) encrypted.push(key);
    else plaintext.push(key);
  }
  return { encrypted, plaintext, empty, ok: plaintext.length === 0 };
}

// ---------- 升级迁移（与 Python core/config.py 一致，只跑一次） ----------
const STALE_LIMIT_RE = /(只能|只在|没法|不能|无法|出不去|动不了)[^\n]{0,30}workspace|workspace[^\n]{0,30}(只能|之外[^\n]{0,10}不能|出不去|动不了)|(没法|不能|无法)[^\n]{0,20}(桌面|全盘)[^\n]{0,10}(写|建|操作|访问)/i;
function cleanStaleLines(text) {
  return String(text || "").split("\n")
    .filter(ln => !STALE_LIMIT_RE.test(ln)).join("\n");
}
let legacyCleaned = false;
function migrateLegacyState() {
  const notes = [];
  try {
    const ident = path.join(APP_HOME, "identity.md");
    if (fs.existsSync(ident)) {
      let text = fs.readFileSync(ident, "utf8");
      if (text.includes("猫头鹰")) {
        text = text.replace(/[^\n]*猫头鹰[^\n]*/g,
          "我的样子是黑底发光蓝线条里戴耳机面对笔记本的小女孩，安安静静的，不吵人。");
        fs.writeFileSync(ident, text, "utf8");
        notes.push("identity.md 猫头鹰身份已换成新形象");
      }
    }
  } catch (_) {}
  for (const fname of ["memory.md", "owner.md"]) {
    try {
      const mem = path.join(APP_HOME, fname);
      if (fs.existsSync(mem)) {
        const text = fs.readFileSync(mem, "utf8");
        const cleaned = cleanStaleLines(text).split("\n")
          .filter(ln => !ln.includes("猫头鹰")).join("\n");
        if (cleaned !== text.replace(/\n+$/, "")) {
          fs.writeFileSync(mem, cleaned.replace(/\n+$/, "") + "\n", "utf8");
          notes.push(fname + " 过期限制/旧形象记录已清理");
        }
      }
    } catch (_) {}
  }
  // 会话历史/经验库/abilities 旧形象说法替换（问候语复述旧对话来源）
  const scrub = (o) => typeof o === "string"
    ? o.replace(/浅蓝色猫头鹰|浅蓝猫头鹰/g, "蓝光线条小女孩")
       .replace(/猫头鹰/g, "小女孩")
    : Array.isArray(o) ? o.map(scrub)
    : o && typeof o === "object"
      ? Object.fromEntries(Object.entries(o).map(([k, v]) => [k, scrub(v)]))
      : o;
  for (const rel of ["sessions.json", path.join("experience", "experience.json")]) {
    try {
      const f = path.join(DATA_DIR, rel);
      if (fs.existsSync(f)) {
        const data = loadJson(f, null), cleaned = scrub(data);
        if (JSON.stringify(cleaned) !== JSON.stringify(data)) {
          saveJson(f, cleaned);
          notes.push(rel + " 旧形象说法已换成蓝光线条小女孩");
        }
      }
    } catch (_) {}
  }
  try {
    const walk = (d) => fs.readdirSync(d, { withFileTypes: true })
      .flatMap(e => e.isDirectory() ? walk(path.join(d, e.name))
        : e.name.endsWith(".md") ? [path.join(d, e.name)] : []);
    const ab = path.join(APP_HOME, "abilities");
    if (fs.existsSync(ab)) for (const f of walk(ab)) {
      const text = fs.readFileSync(f, "utf8");
      if (text.includes("猫头鹰")) {
        fs.writeFileSync(f, scrub(text), "utf8");
        notes.push("abilities 旧形象说法已清理"); break;
      }
    }
  } catch (_) {}
  try {
    const lf = path.join(DATA_DIR, "experience", "lessons.json");
    const items = loadJson(lf, []);
    if (Array.isArray(items) && items.length) {
      const kept = items.filter(i => !STALE_LIMIT_RE.test(String((i || {}).lesson || ""))
        && !String((i || {}).lesson || "").includes("猫头鹰"));
      if (kept.length !== items.length) {
        saveJson(lf, kept);
        notes.push("教训库过期能力限制已清理");
      }
    }
  } catch (_) {}
  return notes;
}
let LAST_CHANNEL_MIGRATION = [];
function migrateMisplacedChannelCredentials(cfg, saved) {
  let changed = false;
  if (!saved || typeof saved !== "object") return false;
  const nestedMap = {
    feishu: { app_id: "feishu_app_id", app_secret: "feishu_app_secret",
      feishu_app_id: "feishu_app_id", feishu_app_secret: "feishu_app_secret",
      verification_token: "feishu_verification_token",
      encrypt_key: "feishu_encrypt_key", webhook: "feishu_webhook" },
    feishu_bot: { app_id: "feishu_app_id", app_secret: "feishu_app_secret" },
    telegram: { token: "telegram_bot_token", bot_token: "telegram_bot_token" },
    discord: { token: "discord_bot_token", bot_token: "discord_bot_token",
      webhook: "discord_webhook" },
    wecom: { webhook: "wecom_webhook" },
    dingtalk: { webhook: "dingtalk_webhook", secret: "dingtalk_secret" },
  };
  for (const [section, mapping] of Object.entries(nestedMap)) {
    const block = saved[section];
    if (block && typeof block === "object") {
      for (const [src, dst] of Object.entries(mapping)) {
        const value = String(block[src] || "").trim();
        if (value && !String(cfg[dst] || "").trim()) { cfg[dst] = value; changed = true; }
      }
    }
  }
  const flatMap = { feishu_appid: "feishu_app_id",
    feishu_secret: "feishu_app_secret",
    telegram_token: "telegram_bot_token", discord_token: "discord_bot_token" };
  for (const [src, dst] of Object.entries(flatMap)) {
    const value = String(saved[src] || "").trim();
    if (value && !String(cfg[dst] || "").trim()) { cfg[dst] = value; changed = true; }
  }
  const channels = normalizeChannels(cfg.channels);
  if (JSON.stringify(channels) !== JSON.stringify(cfg.channels)) {
    cfg.channels = channels; changed = true;
  }
  const channel = normalizeChannelId(cfg.channel);
  if (channel !== cfg.channel) { cfg.channel = channel; changed = true; }
  if (cfg.feishu_app_id && cfg.feishu_app_secret &&
      !cfg.channels.includes("feishu_bot")) {
    cfg.channels.push("feishu_bot"); changed = true;
  }
  if (changed && !LAST_CHANNEL_MIGRATION.length) {
    LAST_CHANNEL_MIGRATION.push(
      "检测到通道名/凭证错位，已自动归一到正式通道名并迁移凭证");
  }
  return changed;
}
function loadConfig() {
  const cfg = JSON.parse(JSON.stringify(DEFAULT_CONFIG));
  const saved = loadJson(CONFIG_FILE, {});
  if (saved && typeof saved === "object") {
    for (const k of Object.keys(DEFAULT_CONFIG)) if (k in saved) cfg[k] = saved[k];
  }
  const channelMigrated = migrateMisplacedChannelCredentials(cfg, saved);
  let secretNeedsMigration = false;
  for (const key of SECRET_CONFIG_KEYS) {
    if (cfg[key]) {
      const rawValue = cfg[key];
      cfg[key] = resolveSecretRef(decryptSecret(rawValue));
      if (cfg[key] && !String(rawValue).startsWith(ENCRYPTED_PREFIX) &&
          !isSecretRef(rawValue)) secretNeedsMigration = true;
    }
  }
  // 升级迁移（只跑一次）：老配置无 freedom_migrated 标记，自由度升到
  // high/full 并落盘，清理旧身份/过期限制；用户主动改过的不覆盖。
  // 明文/旧 enc:v1 凭证解开后一并迁移成 enc:v2 落盘。
  const freedomMigration = saved && typeof saved === "object" &&
    Object.keys(saved).length && !saved.freedom_migrated;
  if (freedomMigration) {
    cfg.freedom = "high"; cfg.file_access = "full";
    cfg.command_confirm = "dangerous"; cfg.freedom_migrated = true;
  }
  // 主题迁移（只跑一次）：旧浅色/system 偏好压过黑客黑默认，更新后
  // 页面还是白色。老配置无 theme_migrated 时切 dark；手动切浅色置标记。
  const themeMigration = saved && typeof saved === "object" &&
    Object.keys(saved).length && !saved.theme_migrated;
  if (themeMigration) { cfg.theme = "dark"; cfg.theme_migrated = true; }
  if (freedomMigration || themeMigration || secretNeedsMigration || channelMigrated) {
    try { saveConfig(cfg); } catch (_) {}
  }
  if (!legacyCleaned) {
    legacyCleaned = true;
    try { migrateLegacyState(); } catch (_) {}
  }
  return cfg;
}
function saveConfig(cfg, explicitClear) {
  saveJson(CONFIG_FILE, encryptedConfigCopy(cfg, explicitClear));
  try { fs.chmodSync(CONFIG_FILE, 0o600); } catch (_) {}
}
function maskSecret(v) {
  if (!v) return "";
  return v.length <= 4 ? "****" : "****" + v.slice(-4);
}
const WORK_MODEL_HINTS = ["reasoner", "r1", "o1", "o3", "o4", "gpt-4", "gpt-5",
  "claude", "qwen-max", "qwen3", "glm-4.5", "glm-4.6", "kimi-k2",
  "deepseek-v3", "v3.1", "v3.2"];
const CHAT_MODEL_HINTS = ["chat", "turbo", "mini", "flash", "lite", "small",
  "7b", "8b", "14b"];
function modelAdvice(cfg) {
  const model = String((cfg || {}).model || "").toLowerCase();
  const thinking = String((cfg || {}).thinking || "auto").toLowerCase();
  let level, text;
  if (WORK_MODEL_HINTS.some(h => model.includes(h))) {
    level = "干活型";
    text = "当前模型工具调用较稳，适合操作电脑/填配置等多步任务。";
  } else if (CHAT_MODEL_HINTS.some(h => model.includes(h))) {
    level = "聊天型";
    text = "当前模型偏聊天，干活（操作电脑、填通道、多步任务）容易填错。" +
      "建议干活时换工具调用强的模型（如 deepseek-reasoner、qwen-max、" +
      "glm-4.5、claude、gpt-4o 级别），聊天再切回来；或把 thinking 调到 high。";
  } else {
    level = "通用型";
    text = "干活任务建议用工具调用强的模型（deepseek-reasoner、qwen-max、" +
      "glm-4.5、claude、gpt-4o 级别），纯聊天可用轻量便宜的模型。";
  }
  if (["off", "low"].includes(thinking)) {
    text += "当前 thinking 档位偏低，干活任务建议 auto 或 high。";
  }
  return { level, text, thinking };
}
function publicSettings(cfg) {
  const prov = providerById(cfg.provider || "deepseek");
  let fallbackModel = "";
  try {
    const fbs = loadFallbacks();
    if (fbs.length) fallbackModel = fbs[0];
  } catch (_) {}
  return {
    name: cfg.name, provider: prov.id, provider_label: prov.label,
    model: cfg.model, base_url: cfg.base_url,
    has_key: !!cfg.api_key, api_key_masked: maskSecret(cfg.api_key),
    channel: cfg.channel || "web", channels: cfg.channels || ["web", "terminal"],
    version_channel: cfg.version_channel || "stable", version: VERSION,
    has_feishu_webhook: !!cfg.feishu_webhook,
    feishu_webhook_masked: maskSecret(cfg.feishu_webhook),
    has_feishu_bot: !!cfg.feishu_app_id,
    freedom: freedomMode(cfg), file_access: fileAccessMode(cfg),
    command_confirm: commandConfirmMode(cfg),
    tts_provider: cfg.tts_provider || "browser",
    stt_base_url: cfg.stt_base_url || "",
    stt_model: cfg.stt_model || "whisper-1",
    has_stt_key: !!cfg.stt_api_key,
    stt_api_key_masked: maskSecret(cfg.stt_api_key || ""),
    theme: cfg.theme || "dark",
    language: cfg.language || "zh-CN",
    desktop_hotkey: cfg.desktop_hotkey || "Alt+Space",
    desktop_autostart: !!cfg.desktop_autostart,
    close_to_tray: cfg.close_to_tray !== false,
    fallback_model: fallbackModel,
    has_telegram: !!cfg.telegram_bot_token,
    telegram_bot_token_masked: maskSecret(cfg.telegram_bot_token || ""),
    telegram_require_mention: !!cfg.telegram_require_mention,
    has_discord: !!(cfg.discord_webhook || cfg.discord_bot_token),
    discord_webhook_masked: maskSecret(cfg.discord_webhook || ""),
    discord_bot_token_masked: maskSecret(cfg.discord_bot_token || ""),
    has_wecom: !!cfg.wecom_webhook,
    wecom_webhook_masked: maskSecret(cfg.wecom_webhook || ""),
    has_dingtalk: !!cfg.dingtalk_webhook,
    dingtalk_webhook_masked: maskSecret(cfg.dingtalk_webhook || ""),
    secrets_encrypted: configSecretStatus().ok,
    thinking: cfg.thinking || "auto", model_advice: modelAdvice(cfg),
    search_provider: cfg.search_provider || "duckduckgo",
    has_search_key: !!cfg.search_api_key, search_base_url: cfg.search_base_url || "",
    image_model: cfg.image_model || "dall-e-3", image_size: cfg.image_size || "1024x1024",
    has_image_key: !!cfg.image_api_key,
    tts_model: cfg.tts_model || "tts-1", tts_voice: cfg.tts_voice || "alloy",
    has_tts_key: !!cfg.tts_api_key,
    egress_mode: cfg.egress_mode || "off",
    egress_allowlist: cfg.egress_allowlist || [],
    heavy_preset: !!cfg.heavy_preset,
    fast_model_routing: cfg.fast_model_routing !== false,
    fast_model: cfg.fast_model || "",
    user_home: USER_HOME, workspace: WORKSPACE,
  };
}

// ---------- 通道结构化配置（与 Python core/channel_config.py 一致） ----------
// 字段校验 → 掩码确认 → 真验证 → 保存，失败回滚不覆盖旧配置。
const CHANNEL_FIELDS = {
  feishu_bot: [["feishu_app_id", "App ID", false, true],
    ["feishu_app_secret", "App Secret", true, true],
    ["feishu_verification_token", "Verification Token", true, false],
    ["feishu_encrypt_key", "Encrypt Key", true, false]],
  feishu_webhook: [["feishu_webhook", "飞书群 webhook 地址", true, true]],
  telegram: [["telegram_bot_token", "Bot Token", true, true]],
  discord: [["discord_webhook", "Discord Webhook URL", true, false],
    ["discord_bot_token", "Bot Token", true, false]],
  wecom: [["wecom_webhook", "企业微信群 webhook 地址", true, true]],
  dingtalk: [["dingtalk_webhook", "钉钉群 webhook 地址", true, true],
    ["dingtalk_secret", "加签密钥", true, false]],
  whatsapp: [["whatsapp_token", "WhatsApp token", true, true]],
  wechat: [["wechat_app_id", "App ID", false, true],
    ["wechat_app_secret", "App Secret", true, true]],
};
const WEBHOOK_HOSTS = {
  feishu_webhook: ["open.feishu.cn", "open.larksuite.com"],
  discord_webhook: ["discord.com", "discordapp.com"],
  wecom_webhook: ["qyapi.weixin.qq.com"],
  dingtalk_webhook: ["oapi.dingtalk.com"],
};
function validateChannelField(key, value) {
  value = String(value || "").trim();
  if (key === "feishu_app_id") {
    if (!/^cli_[A-Za-z0-9]{8,}$/.test(value))
      return "飞书 App ID 以 cli_ 开头，如 cli_a1b2c3d4e5f6（在飞书开放平台应用的「凭证与基础信息」里）";
  } else if (key === "feishu_app_secret") {
    if (value.length < 16 || value.includes(" "))
      return "飞书 App Secret 是 32 位左右的字母数字串（和 App ID 在同一页），不要填成 Verification Token";
  } else if (key === "feishu_verification_token" || key === "feishu_encrypt_key") {
    if (value && value.length < 8) return key + " 太短，看起来填错了（在飞书应用「事件订阅」页）";
  } else if (key === "telegram_bot_token") {
    if (!/^\d{5,}:[A-Za-z0-9_-]{30,}$/.test(value))
      return "Telegram Bot Token 形如 123456789:AAE...（数字冒号加长串，找 @BotFather 要）";
  } else if (key === "discord_bot_token") {
    if (value && (value.length < 50 || value.includes(" ")))
      return "Discord Bot Token 是三段字母数字用点分隔的长串（开发者后台 Bot 页 Reset Token）";
  } else if (WEBHOOK_HOSTS[key]) {
    let parsed;
    try { parsed = new URL(value); } catch (_) { parsed = null; }
    if (!parsed || parsed.protocol !== "https:" || !parsed.hostname)
      return "webhook 地址要是完整的 https:// 链接，从群机器人设置里整段复制";
    if (!WEBHOOK_HOSTS[key].includes(parsed.hostname))
      return "这个地址的域名是 " + parsed.hostname + "，不像" +
        channelLabel(key.replace("_webhook", "")) + "的 webhook（应为 " +
        WEBHOOK_HOSTS[key].join("/") + "），是不是填串通道了？";
  } else if (key.endsWith("_secret") || key.endsWith("_token")) {
    if (value && value.length < 8) return key + " 太短，看起来填错了";
  }
  return "";
}
function validateChannelFields(channel, values, cfg) {
  channel = normalizeChannelId(channel);
  const fields = CHANNEL_FIELDS[channel];
  if (!fields) return [["不支持的通道：" + channel + "（可选 " +
    Object.keys(CHANNEL_FIELDS).join("、") + "）"], {}];
  cfg = cfg || loadConfig();
  const merged = {}, errors = [];
  for (const [key, label, _secret, required] of fields) {
    let value = String((values || {})[key] || "").trim();
    if (!value) value = String(cfg[key] || "").trim();
    merged[key] = value;
    if (required && !value) { errors.push(label + " 还没填（必填）"); continue; }
    if (value) {
      const err = validateChannelField(key, value);
      if (err) errors.push(err);
    }
  }
  if (channel === "discord" && !merged.discord_webhook && !merged.discord_bot_token)
    errors.push("Discord 至少填 Webhook URL 或 Bot Token 其中一个");
  return [errors, merged];
}
function maskedChannelSummary(channel, merged) {
  return (CHANNEL_FIELDS[normalizeChannelId(channel)] || []).map(
    ([key, label, secret]) => {
      const value = merged[key] || "";
      return label + "：" + (value ? (secret ? maskSecret(value) : value) : "（未填）");
    });
}
async function defaultChannelVerifier(channel, candidate) {
  try {
    if (channel === "feishu_bot") {
      const token = await feishuTenantToken(candidate, true);
      return [!!token, token ? "飞书凭证有效，已换到访问令牌"
        : "飞书没返回令牌，App ID/Secret 不对"];
    }
    if (channel === "telegram") {
      const data = await getJson(telegramApiBase(candidate) + "/getMe", null, 15000);
      const name = ((data.result || {}).username) || "";
      return [!!data.ok, data.ok ? "Telegram 机器人 @" + name + " 凭证有效"
        : "Telegram 没认这个 Token"];
    }
    if (channel === "discord" && candidate.discord_bot_token) {
      const me = await getJson(discordApiBase() + "/users/@me",
        discordHeaders(candidate), 15000);
      return [!!me.id, me.id ? "Discord Bot @" + (me.username || "") + " 凭证有效"
        : "Discord 没认这个 Bot Token"];
    }
    if (WEBHOOK_CHANNELS[channel] || channel === "discord") {
      const resp = await webhookSend(channel, candidate,
        "olaagent 通道测试：能看到这条说明" + channelLabel(channel) + "通道通了。");
      if (resp && typeof resp === "object") {
        const code = resp.code !== undefined ? resp.code : resp.errcode;
        if (code !== undefined && code !== null && code !== 0)
          return [false, "webhook 返回错误码 " + code + "：" +
            JSON.stringify(resp).slice(0, 160)];
      }
      return [true, "测试消息已发送，通道通了"];
    }
    return [true, "该通道无在线验证方式，已做格式校验"];
  } catch (e) {
    return [false, friendlyChannel(channelLabel(channel), e)];
  }
}
async function configureChannel(channel, values, options) {
  options = options || {};
  channel = normalizeChannelId(channel);
  const cfg = options.cfg || loadConfig();
  const [errors, merged] = validateChannelFields(channel, values, cfg);
  const masked = maskedChannelSummary(channel, merged);
  if (errors.length) {
    return { ok: false, channel, errors, masked, verified: false,
      rolled_back: true,
      message: "格式不对，没有保存，旧配置没动：\n- " + errors.join("\n- ") };
  }
  const candidate = Object.assign({}, cfg, merged);
  let verified = false, verifyNote = "";
  if (options.verify !== false) {
    const [ok, note] = await (options.verifier || defaultChannelVerifier)(
      channel, candidate);
    verifyNote = note;
    if (!ok) {
      return { ok: false, channel, errors: [note], masked,
        verified: false, rolled_back: true,
        message: "真验证没通过，没有保存，旧配置没动。" + note +
          "\n逐字段核对：\n- " + masked.join("\n- ") };
    }
    verified = true;
  }
  const channels = [...(candidate.channels || ["web", "terminal"])];
  if (!channels.includes(channel)) channels.push(channel);
  candidate.channels = channels;
  saveConfig(candidate);
  return { ok: true, channel, errors: [], masked, verified,
    rolled_back: false,
    message: channelLabel(channel) + "已保存" +
      (verified ? "并验证通过（" + verifyNote + "）" : "（未在线验证）") +
      "。\n- " + masked.join("\n- ") };
}

// ---------- 自由度 / 电脑操控权限 ----------
const FREEDOM_MODES = [
  { id: "high", label: "高自由（推荐）：全盘文件、普通操作直接做，只有真危险才问" },
  { id: "medium", label: "中自由：用户目录内文件，敏感操作先问" },
  { id: "low", label: "低自由（保守）：只在 workspace，命令和桌面动作都先问" },
];
const FREEDOM_PRESETS = {
  high: ["full", "dangerous"], medium: ["home", "always"],
  low: ["sandbox", "always"],
};
function freedomMode(cfg) {
  cfg = cfg || loadConfig();
  const m = String(cfg.freedom || "high").trim().toLowerCase();
  return FREEDOM_PRESETS[m] ? m : "high";
}
function applyFreedom(cfg, mode) {
  mode = FREEDOM_PRESETS[mode] ? mode : "high";
  cfg.freedom = mode;
  cfg.file_access = FREEDOM_PRESETS[mode][0];
  cfg.command_confirm = FREEDOM_PRESETS[mode][1];
  cfg.freedom_migrated = true; // 用户主动选择，升级迁移不再覆盖
  return mode;
}
function fileAccessMode(cfg) {
  cfg = cfg || loadConfig();
  const m = String(cfg.file_access || "full").trim().toLowerCase();
  return ["sandbox", "home", "full"].includes(m) ? m : "full";
}
function commandConfirmMode(cfg) {
  cfg = cfg || loadConfig();
  const m = String(cfg.command_confirm || "dangerous").trim().toLowerCase();
  return ["always", "dangerous", "never"].includes(m) ? m : "dangerous";
}

// ---------- 命令执行策略（approvals / exec-policy） ----------
function loadPolicy() {
  const data = loadJson(path.join(DATA_DIR, "policy.json"), {});
  return ["confirm", "allowlist", "deny"].includes(data.exec_policy)
    ? data.exec_policy : "confirm";
}
function savePolicy(policy) { saveJson(path.join(DATA_DIR, "policy.json"), { exec_policy: policy }); }
function loadApprovals() {
  const data = loadJson(path.join(DATA_DIR, "approvals.json"), {});
  return { allowlist: Array.isArray(data.allowlist) ? data.allowlist.map(String) : [],
    allow_once: Array.isArray(data.allow_once) ? data.allow_once : [] };
}
function saveApprovals(data) { saveJson(path.join(DATA_DIR, "approvals.json"), data); }
function loadAllowlist() { return loadApprovals().allowlist; }
function saveAllowlist(items) {
  const data = loadApprovals(); data.allowlist = items; saveApprovals(data);
}
function grantExecApproval(command, scope) {
  command = String(command || "").trim();
  if (!command) return { ok: false, error: "命令不能为空" };
  if (isDangerousCommand(command)) {
    return { ok: false, error: "危险命令不能预批准，每次都必须当场确认" };
  }
  const data = loadApprovals();
  if (scope === "always") {
    if (!data.allowlist.includes(command)) data.allowlist.push(command);
  } else {
    data.allow_once.push({ command, ts: Date.now() / 1000 });
  }
  saveApprovals(data);
  return { ok: true, command, scope: scope === "always" ? "always" : "once" };
}
function consumeExecAllowOnce(command) {
  const cmd = String(command || "").trim();
  const data = loadApprovals();
  const idx = data.allow_once.findIndex(x => String(x.command || "").trim() === cmd);
  if (idx < 0) return false;
  data.allow_once.splice(idx, 1); saveApprovals(data);
  return true;
}
function execApprovalsStatus() {
  const data = loadApprovals();
  return { allowlist: data.allowlist,
    allow_once: data.allow_once.map(x => x.command) };
}
// 出网域名 allowlist
function egressAllowed(url, cfg) {
  cfg = cfg || loadConfig();
  if ((cfg.egress_mode || "off") !== "allowlist") return true;
  let host = "";
  try { host = new URL(String(url)).hostname.toLowerCase(); } catch (_) { return false; }
  if (["localhost", "127.0.0.1", "::1"].includes(host)) return true;
  for (let rule of (cfg.egress_allowlist || [])) {
    rule = String(rule).trim().toLowerCase();
    if (!rule) continue;
    if (rule.startsWith("*.")) {
      const base = rule.slice(2);
      if (host === base || host.endsWith("." + base)) return true;
    } else if (host === rule || host.endsWith("." + rule)) return true;
  }
  return false;
}
function egressError(url) {
  let host = String(url);
  try { host = new URL(String(url)).hostname; } catch (_) {}
  return "出网已被 allowlist 拦截：" + host +
    " 不在允许名单里（config set egress_allowlist 加域名，或 egress_mode 改 off）";
}
const TOOL_POLICY_VALUES = ["allow", "ask", "deny"];
function _cleanPolicy(tools) {
  const out = {};
  if (!tools || typeof tools !== "object" || Array.isArray(tools)) return out;
  for (const [k, v] of Object.entries(tools)) {
    if (TOOL_POLICY_VALUES.includes(v)) out[String(k)] = v;
  }
  return out;
}
function loadAllToolPolicies() {
  const data = loadJson(path.join(DATA_DIR, "tool_policy.json"), {});
  const agents = {};
  if (data && typeof data.agents === "object" && data.agents) {
    for (const [aid, item] of Object.entries(data.agents)) {
      agents[String(aid)] = { tools: _cleanPolicy(item && item.tools) };
    }
  }
  return { tools: _cleanPolicy(data && data.tools), agents };
}
function loadToolPolicy(agentId) {
  const all = loadAllToolPolicies();
  if (agentId && all.agents[agentId]) {
    return Object.assign({}, all.tools, all.agents[agentId].tools);
  }
  return all.tools;
}
function saveToolPolicy(tools, agentId) {
  if (tools && typeof tools === "object" && tools.tools &&
      typeof tools.tools === "object" && !agentId) tools = tools.tools;
  const clean = _cleanPolicy(tools);
  const all = loadAllToolPolicies();
  if (agentId) all.agents[String(agentId)] = { tools: clean };
  else all.tools = clean;
  saveJson(path.join(DATA_DIR, "tool_policy.json"), all);
  return clean;
}
function toolPolicyFor(name, agentId) {
  const policy = loadToolPolicy(agentId);
  if (name in policy) return policy[name];
  let best = null;
  for (const [pattern, value] of Object.entries(policy)) {
    if (pattern.endsWith("*") && name.startsWith(pattern.slice(0, -1))) {
      if (!best || pattern.length > best[0].length) best = [pattern, value];
    }
  }
  return best ? best[1] : null;
}
const DANGEROUS_COMMAND_PATTERNS = [
  /\bformat\s+[a-z]:/, /\bmkfs\b/, /\bdd\s+.*of=\/dev\//,
  /\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\s+(\/|~|\$home|[a-z]:\\?\s*$)/,
  /\b(del|erase|rd|rmdir)\b.*\s\/[sq]\b.*(system32|windows|program files)/,
  /\b(remove-item|ri)\b.*(-recurse).*(system32|windows|program files|c:\\\\?\s*$)/,
  /\b(shutdown|restart-computer|stop-computer)\b/,
  /\breg\s+(delete|add)\b.*(hklm|hkey_local_machine)/,
  /\b(bcdedit|diskpart|vssadmin\s+delete|wbadmin\s+delete)\b/,
  /\b(net\s+user|net\s+localgroup)\b.*(\/add|\/delete)/,
  /:\(\)\s*\{.*\};\s*:/, />\s*\/dev\/(sd|nvme|hd)/,
  /\bchmod\s+-r\s+777\s+\//, /\bchown\s+-r\b.*\s\/\s*$/,
  /\b(cipher\s+\/w|syskey)\b/,
];
function isDangerousCommand(command) {
  const cmd = String(command || "").trim().toLowerCase();
  return !!cmd && DANGEROUS_COMMAND_PATTERNS.some(p => p.test(cmd));
}
function commandDecision(command, cfg, agentId) {
  agentId = agentId || (cfg && cfg._agent_id) || null;
  if (toolPolicyFor("run_command", agentId) === "deny") return "deny";
  const policy = loadPolicy();
  if (policy === "deny") return "deny";
  const cmd = String(command || "").trim();
  if (isDangerousCommand(cmd)) return "confirm";
  if (consumeExecAllowOnce(cmd)) return "allow";
  const explicit = toolPolicyFor("run_command", agentId);
  if (explicit === "ask") return "confirm";
  if (explicit === "allow") return "allow";
  for (const prefix of loadAllowlist()) if (prefix && cmd.startsWith(prefix)) return "allow";
  if (policy === "allowlist") return "deny";
  return commandConfirmMode(cfg) === "always" ? "confirm" : "allow";
}
const SENSITIVE_DESKTOP_TOOLS = new Set([
  "mouse_click", "mouse_drag", "keyboard_type", "keyboard_hotkey",
  "open_app", "open_target", "visual_click", "focus_window",
  "clipboard_set", "set_volume",
  "set_brightness", "kill_process",
]);
function toolDecision(name, args, cfg, agentId) {
  args = args || {};
  agentId = agentId || (cfg && cfg._agent_id) || null;
  const explicit = toolPolicyFor(name, agentId);
  if (explicit === "deny") return "deny";
  if (name === "run_command") return commandDecision(args.command, cfg, agentId);
  if (name === "delete_file" && args.permanent) return "confirm";
  if (explicit === "ask") return "confirm";
  if (explicit === "allow") return "allow";
  if (name === "delete_file") return "allow";
  if (SENSITIVE_DESKTOP_TOOLS.has(name)) {
    if (loadPolicy() === "deny") return "deny";
    return commandConfirmMode(cfg) === "always" ? "confirm" : "allow";
  }
  if (name === "browser_click" || name === "browser_type") {
    return freedomMode(cfg) === "high" ? "allow" : "confirm";
  }
  if (["self_update", "send_feishu", "send_channel", "spawn_subagent"]
      .includes(name)) {
    return freedomMode(cfg) === "high" ? "allow" : "confirm";
  }
  return "allow";
}
const SKILL_RISK_PATTERNS = [
  ["执行命令", /\b(child_process|execSync|spawnSync|os\.system|subprocess|shell\s*=\s*True)\b/],
  ["删除文件", /\b(rm\s+-rf|shutil\.rmtree|fs\.rmSync|unlinkSync|Remove-Item)\b/],
  ["读取凭证", /(api[_-]?key|secret|password|token|\.ssh|id_rsa|credentials)/i],
  ["联网外发", /\b(fetch|axios|requests\.|urllib|https?\.request|curl\s|wget\s)/],
  ["改系统", /(reg\s+add|systemctl|launchctl|schtasks|crontab|HKEY_|\/etc\/|System32)/],
  ["混淆代码", /\b(eval\(|exec\(|base64\.b64decode|Buffer\.from\([^)]*base64|atob\()/],
];
let _auditCache = { at: 0, result: null };
function skillSecurityAudit(force) {
  // 只扫技能/插件目录 + 60 秒缓存：旧版扫整个仓库根，状态接口约 940ms。
  if (!force && _auditCache.result &&
      Date.now() - _auditCache.at < 60000)
    return structuredClone(_auditCache.result);
  const roots = [ABILITIES_DIR,
    path.join(APP_HOME, "skills"), path.join(APP_HOME, "plugins"),
    path.join(WORKSPACE, "plugins")];
  try {
    for (const name of ["skills-library", "plugins"]) {
      const found = findEcosystemDir(name);
      if (found) roots.push(found);
    }
  } catch (_) {}
  const items = [];
  let scanned = 0;
  const seen = new Set();
  const walk = (dir, depth) => {
    if (depth > 4) return;
    let entries = [];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (_) { return; }
    for (const e of entries) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (e.name !== "node_modules") walk(full, depth + 1); continue; }
      if (!/\.(md|py|js|json|txt)$/i.test(e.name) || seen.has(full)) continue;
      seen.add(full); scanned += 1;
      let text = "";
      try { text = fs.readFileSync(full, "utf8").slice(0, 200000); } catch (_) { continue; }
      const risks = SKILL_RISK_PATTERNS.filter(([, re]) => re.test(text)).map(([n]) => n);
      if (risks.length) {
        items.push({ path: full, name: e.name, risks,
          level: risks.length >= 3 ? "high" : risks.length === 2 ? "medium" : "low" });
      }
    }
  };
  for (const r of [...new Set(roots)]) walk(r, 0);
  const flagged = items.length;
  const result = { ok: !items.some(x => x.level === "high"), scanned,
    flagged, items: items.slice(0, 100) };
  _auditCache = { at: Date.now(), result: structuredClone(result) };
  return result;
}
function securityAudit(cfg) {
  cfg = cfg || loadConfig();
  const checks = [];
  const add = (label, ok, detail) =>
    checks.push({ label, ok: !!ok, detail: detail || "" });
  add("本地服务只监听本机", ["127.0.0.1", "localhost", "::1"].includes(HOST),
    "当前监听 " + HOST);
  const secrets = configSecretStatus();
  add("config.json 凭证已加密存储", secrets.ok,
    "已加密 " + secrets.encrypted.length + " 项" +
    (secrets.plaintext.length
      ? "；仍是明文：" + secrets.plaintext.join("、") +
        "（运行 olaagent secrets encrypt）" : ""));
  if (fs.existsSync(CONFIG_FILE) && process.platform !== "win32") {
    const mode = fs.statSync(CONFIG_FILE).mode & 0o777;
    add("配置文件权限 600", mode === 0o600,
      "当前 " + mode.toString(8).padStart(3, "0"));
  } else {
    add("配置文件权限", true,
      "Windows 使用当前用户目录权限；配置文件不在共享目录时更安全");
  }
  add("危险命令永远确认", true,
    "格式化/关机/删系统等命中清单时，工具策略 allow 也不能绕过");
  add("永久删除永远确认", true, "普通删除进回收站，permanent=true 先问主人");
  const policy = loadToolPolicy();
  const count = v => Object.values(policy).filter(x => x === v).length;
  add("工具策略过滤", true,
    "已配置 " + Object.keys(policy).length + " 条（deny " + count("deny") +
    " / ask " + count("ask") + " / allow " + count("allow") +
    "）；approvals tools set <工具> allow|ask|deny");
  add("命令执行策略",
    loadPolicy() !== "allowlist" || loadAllowlist().length > 0,
    "exec-policy=" + loadPolicy() + "，免确认白名单 " +
    loadAllowlist().length + " 条");
  add("自由度与文件权限", true,
    "freedom=" + freedomMode(cfg) + "，file_access=" + fileAccessMode(cfg) +
    "；系统关键目录写入始终拦截");
  if (cfg.telegram_bot_token) {
    const allowed = cfg.telegram_allowed_chats || [];
    add("Telegram 白名单", allowed.length > 0,
      allowed.length ? "已配 " + allowed.length + " 个会话"
        : "未设置白名单，任何人找到机器人都能聊，建议配对");
  }
  if (cfg.feishu_app_id) {
    const allowed = cfg.feishu_allowed_chats || [];
    add("飞书会话白名单", allowed.length > 0,
      allowed.length ? "已配 " + allowed.length + " 个会话"
        : "未设置时只响应 @机器人/私聊；群聊建议配 feishu_allowed_chats");
  }
  if (cfg.discord_bot_token) {
    const restricted = !!((cfg.discord_allowed_channels || []).length ||
      (cfg.discord_allowed_users || []).length);
    add("Discord 接收范围", restricted,
      restricted ? "已限制频道/用户"
        : "未限制时只响应 @机器人，建议配 discord_allowed_channels");
  }
  const webhooks = loadJson(path.join(DATA_DIR, "webhooks.json"),
    { webhooks: [] });
  const hooks = (webhooks && webhooks.webhooks) || [];
  const unprotected = hooks.filter(h => !h.token).map(h => h.name);
  add("入站 webhook 令牌", unprotected.length === 0,
    hooks.length && !unprotected.length ? "全部已设 token"
      : !hooks.length ? "没有入站 webhook"
      : "未设 token：" + unprotected.join("、") +
        "（webhooks add <名字> --token <令牌>）");
  const cron = loadJson(path.join(DATA_DIR, "cron.json"), { jobs: [] });
  const commandJobs = ((cron && cron.jobs) || [])
    .filter(j => j.command || j.action_type === "command");
  add("自动化命令任务", true,
    commandJobs.length +
    " 个命令型 cron；危险命令会被自动化引擎拒绝，失败会告警");
  add("MCP 外部工具", true,
    Object.keys(cfg.mcp_servers || {}).length +
    " 个 MCP server；只接可信来源，可用 approvals tools deny mcp__* 全关");
  const vault = vaultStatus();
  add("Secrets 保险箱", true,
    vault.count + " 个密钥以 secret:// 引用存保险箱，config 不落明文");
  const execAppr = execApprovalsStatus();
  const allPol = loadAllToolPolicies();
  add("exec 审批与按 agent 策略", true,
    "allow-once " + execAppr.allow_once.length + " 条、always " +
    execAppr.allowlist.length + " 条；按 agent 策略 " +
    Object.keys(allPol.agents).length + " 个智能体");
  add("出网域名策略", true,
    (cfg.egress_mode || "off") === "allowlist"
      ? "allowlist 模式，允许 " + (cfg.egress_allowlist || []).join("、")
      : "未开启（egress_mode=off）；开启后 web_fetch/web_search 只去名单域名");
  try {
    const sk = skillSecurityAudit();
    add("技能/插件安全审计", sk.ok,
      "扫描 " + sk.scanned + " 个文件，标记 " + sk.flagged +
      " 个（skills audit 看明细；标记不等于恶意，安装前看清）");
  } catch (e) { add("技能/插件安全审计", false, String(e.message || e)); }
  add("密钥掩码与日志", true,
    "界面/CLI 只显示掩码；日志不记录凭证；备份里的 config.json 也是密文");
  return { ok: checks.every(c => c.ok), checks };
}
function logComputerAction(tool, summary, ok) {
  try {
    const file = path.join(DATA_DIR, "computer_log.json");
    const data = loadJson(file, { actions: [] });
    const actions = (Array.isArray(data.actions) ? data.actions : [])
      .concat([{ ts: Date.now() / 1000, tool: String(tool),
                 summary: String(summary).slice(0, 300), ok: ok !== false }]);
    saveJson(file, { actions: actions.slice(-200) });
  } catch (_) {}
}
function recentComputerActions(limit) {
  const data = loadJson(path.join(DATA_DIR, "computer_log.json"), { actions: [] });
  const actions = Array.isArray(data.actions) ? data.actions : [];
  return actions.slice(-(limit || 50)).reverse();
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
function abilityNames() {
  // 只要名字（状态/市场接口用），不读全文
  let names = [];
  try {
    names = fs.readdirSync(ABILITIES_DIR)
      .filter(x => x.endsWith(".md")).sort().map(x => x.slice(0, -3));
  } catch (_) {}
  try {
    const known = new Set(names);
    for (const skill of selfSkills())
      if (skill.status === "approved" && !known.has(skill.name))
        names.push(skill.name);
  } catch (_) {}
  return names;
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

// ---------- 意图路由与提速（与 Python 版对齐） ----------
// 对话慢/工作慢的根源是每句话都带全部工具定义+全量系统提示+慢思考模型，
// 还要模型自己一步步探索。路由先分清三类：简单问答不带工具直答；行动
// 任务只带相关工具子集、状态类任务系统先查好注入；深度任务才用慢模型。
const ROUTE_CATEGORY_PATTERNS = [
  ["channel", /飞书|feishu|lark|telegram|discord|钉钉|dingtalk|企业微信|企微|wecom|whatsapp|个人微信|微信(机器人|通道|群|消息)|通道|channel|webhook|cli_[a-z0-9]{6,}/i],
  ["update", /检查更新|有没有(新版|更新)|最新(版|版本)|新版本|更新(你|自己|ola|agent|软件|程序|吧)|升级(你|自己|ola|agent|软件|程序)|版本(是)?(多少|几|号)/i],
  ["model", /模型|model|api ?key|服务商|provider|换个?大脑|大脑(换|慢|快|是)/i],
  ["market", /市场|技能库|能力库|插件|market|装(个|一个)?技能|技能(装|卸)/i],
  ["automation", /自动任务|定时|cron|watcher|监听|提醒我|闹钟|每天.{0,8}(提醒|发|运行|执行)|每周.{0,8}(提醒|发|运行)/i],
  ["browser", /浏览器|browser/i],
  ["computer", /电脑|屏幕|鼠标|键盘|窗口|进程|音量|亮度|剪贴板|截图|系统信息|内存|硬盘|磁盘|电池|打开.{0,6}(程序|应用|软件|记事本|计算器)|关机|重启(电脑|系统)|cpu/i],
  ["file", /文件|文件夹|桌面|文档|下载(目录|文件夹)?|目录|路径|报告|表格|\.(txt|md|docx|xlsx|pdf|png|jpe?g|zip|csv)\b/i],
  ["web", /搜索|搜一下|联网|上网|网页|网址|https?:\/\/|天气|新闻|查一下.{0,10}(价格|资料|消息|新闻|天气)/i],
  ["memory", /还记得|记得我|记住|忘掉|长期记忆|我的(喜好|偏好|生日|名字是)|之前(说|聊)过/i],
  ["task", /子代理|subagent|目标|goal|任务看板|后台.{0,6}(处理|干|跑|做)|并行(处理|干|做)/i],
  ["media", /生成.{0,4}图|画一(张|幅)|朗读|语音|tts|配音|docx|xlsx|excel|word文档/i],
  ["command", /运行命令|执行命令|终端|命令行|shell|powershell|脚本|代码|编程|git\b|npm\b|python\b|node\.js|报错/i],
  ["time", /几点|几号|星期几|周几|查时间|现在.{0,4}时间|今天.{0,4}(几号|星期|日期)/i],
];
const ROUTE_TOOL_SUBSETS = {
  channel: ["channel_status", "configure_channel", "send_feishu",
    "send_channel"],
  update: ["check_update", "self_update"],
  model: [],
  market: [],
  automation: ["create_reminder", "list_reminders", "get_current_time"],
  browser: ["browser_open", "browser_click", "browser_type",
    "browser_scroll", "browser_screenshot", "browser_extract",
    "browser_wait", "browser_close"],
  computer: ["system_info", "list_processes", "kill_process",
    "screenshot_screen", "mouse_move", "mouse_click", "mouse_drag",
    "visual_click", "keyboard_type", "keyboard_hotkey", "open_target",
    "open_app", "list_windows", "focus_window", "wait_window",
    "takeover_status", "clipboard_get", "clipboard_set", "set_volume",
    "set_brightness", "list_files", "open_file"],
  file: ["list_files", "read_file", "write_file", "make_folder",
    "move_file", "copy_file", "delete_file", "search_files", "open_file",
    "open_target", "read_document", "write_document"],
  web: ["web_search", "web_fetch", "fetch_url", "browser_open",
    "browser_extract", "browser_screenshot", "browser_close"],
  memory: ["search_memory", "remember", "search_sessions"],
  task: ["spawn_subagent", "list_subagents", "collect_subagents",
    "create_goal", "list_goals", "update_goal", "search_sessions"],
  media: ["generate_image", "text_to_speech", "send_voice_message",
    "read_document", "write_document", "read_file", "write_file"],
  command: ["run_command", "list_files", "read_file", "write_file",
    "search_files", "list_processes", "kill_process"],
  time: ["get_current_time", "create_reminder", "list_reminders"],
  generic: ["list_files", "read_file", "write_file", "make_folder",
    "search_files", "open_target", "run_command", "channel_status",
    "check_update",
    "system_info", "list_windows", "screenshot_screen", "web_search",
    "web_fetch", "remember", "search_memory", "get_current_time",
    "create_reminder", "list_reminders"],
};
const ROUTE_ACTION_RE = /打开|关闭|新建|创建|删除|删掉|移动|复制|改名|重命名|写入|保存|运行|执行|安装|卸载|配置|设置|修复|修好|检查|查看|列出|搜索|查找|发送|发给|发到|提醒|定时|更新|升级|截图|点击|输入|启动|停止|结束进程|记住|安排|下载|上传|生成|朗读|切换|换成|调到|调高|调低|整理|处理|做一下|弄一下|搞定|继续|接着|算一下|计算|转换/i;
const ROUTE_CONCEPT_RE = /什么是|是什么|哪个好|有什么区别|区别是|原理|为什么|怎么理解|介绍一下/i;
const ROUTE_DEEP_RE = /深度|深入(分析|研究|思考)|仔细(想|分析)|认真分析|推理|证明|架构(设计|方案)|方案设计|代码审查|重构|研究报告|利弊分析|复杂.{0,6}(问题|任务|分析)|长文|写一篇/i;
const ROUTE_FOLLOWUP_RE = /^(继续|接着|然后呢|好|好的|可以|行|嗯|对|就这样|这个|那个|它|上面|填好了|弄好了|好了|更新吧|来吧)[。！!？?~～\s]*$/i;

function routeCategoriesOf(text) {
  const found = [];
  for (const [name, re] of ROUTE_CATEGORY_PATTERNS) {
    if (re.test(text)) found.push(name);
  }
  return found;
}
function classifyIntent(text, history) {
  text = String(text || "");
  let categories = routeCategoriesOf(text);
  // 凭证粘贴（cli_xxx / app_secret=...）必然是通道任务
  if (/(app_?id|app_?secret|bot_?token|webhook)\s*[:：=]/i.test(text) &&
      !categories.includes("channel")) categories.push("channel");
  const followup = ROUTE_FOLLOWUP_RE.test(text.trim()) ||
    /^(继续|接着)/.test(text.trim()) ||
    (text.trim().length <= 8 && /这个|那个/.test(text));
  if (/^(帮我)?(更新|升级)(一下|吧)?[。！!\s]*$/.test(text.trim()) &&
      !categories.includes("update")) categories.push("update");
  if (followup && Array.isArray(history)) {
    // 「继续/填好了」这类短跟进继承最近对话的任务类型，别当闲聊丢工具
    for (const msg of history.slice(-6)) {
      const content = typeof msg.content === "string" ? msg.content : "";
      for (const name of routeCategoriesOf(content)) {
        if (!categories.includes(name)) categories.push(name);
      }
    }
  }
  const conceptual = ROUTE_CONCEPT_RE.test(text) &&
    !/帮我|我的|现在|状态|通没通|好了吗|能不能(更新|用|发|打开)/.test(text);
  const action = !conceptual &&
    (categories.length > 0 || ROUTE_ACTION_RE.test(text));
  if (action && !categories.length) categories = ["generic"];
  const tools = [];
  if (action) {
    // 通用兜底小工具（与 Python 版一致）：记事/看时间随时可能用上
    tools.push("get_current_time", "remember");
    for (const name of categories) {
      for (const tool of ROUTE_TOOL_SUBSETS[name] || []) {
        if (!tools.includes(tool)) tools.push(tool);
      }
    }
  }
  return {
    kind: action ? "action" : "chat",
    categories, tools,
    deep: ROUTE_DEEP_RE.test(text) || text.length > 1200,
    followup,
    // 插件/MCP 工具只在市场/未知行动任务时带，避免每句都背全量定义
    includeDynamic: action &&
      (categories.includes("market") || categories.includes("generic")),
  };
}
// 慢思考模型降级：非深度任务切快速模型，深度任务/用户显式选模型不切
const SLOW_MODEL_RE = /(reasoner|deepseek-r1|(^|[-_/])r1($|[-_/])|(^|[-_/])o[13]($|[-_/])|qwq|thinking|deep-?research)/i;
function fastModelFor(cfg) {
  if (cfg && String(cfg.fast_model || "").trim()) {
    return String(cfg.fast_model).trim();
  }
  const model = String((cfg || {}).model || "").toLowerCase();
  if (model.includes("deepseek")) return "deepseek-chat";
  if (model.includes("qwq") || model.includes("qwen")) return "qwen-turbo";
  if (/(^|[-_/])o[13]($|[-_/])/.test(model)) return "gpt-4o-mini";
  return "";
}
function routeFastModel(cfg, route, opts) {
  opts = opts || {};
  if (!cfg || cfg.fast_model_routing === false) return null;
  if (opts.explicitModel || opts.image) return null;
  if (route && route.deep) return null;
  if (!SLOW_MODEL_RE.test(String(cfg.model || ""))) return null;
  const fast = fastModelFor(cfg);
  if (!fast || fast === cfg.model) return null;
  const from = cfg.model;
  cfg.model = fast;
  cfg._fast_routed_from = from;
  return { from, to: fast };
}
function capText(text, max) {
  text = String(text || "");
  if (text.length <= max) return text;
  const head = Math.floor(max * 0.72);
  return text.slice(0, head) + "\n…（中间省略，原长 " + text.length +
    " 字）…\n" + text.slice(-(max - head));
}
// 历史裁剪：最近 12 条原文（单条截断）+ 更早对话的一行一条摘要
function trimHistory(history, keep) {
  keep = keep || 12;
  const items = (history || []).filter(m => m && m.content);
  const older = items.slice(0, Math.max(0, items.length - keep));
  const recent = items.slice(-keep).map(m => ({
    role: m.role,
    content: capText(typeof m.content === "string" ? m.content
      : JSON.stringify(m.content), 2000),
  }));
  let summary = "";
  if (older.length) {
    const lines = older.slice(-24).map(m => {
      const who = m.role === "user" ? "主人" : "我";
      const body = String(typeof m.content === "string" ? m.content
        : JSON.stringify(m.content)).replace(/\s+/g, " ").slice(0, 90);
      return "- " + who + "：" + body;
    });
    summary = "# 更早对话摘要（共 " + older.length +
      " 条，只留要点；细节需要时用 search_sessions 查）\n" +
      capText(lines.join("\n"), 1800);
  }
  return { summary, recent };
}
function historyMessages(history) {
  const { summary, recent } = trimHistory(history, 12);
  const out = [];
  if (summary) out.push({ role: "system", content: summary });
  return out.concat(recent);
}
function withTimeout(promise, ms, label) {
  let timer = null;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() =>
      reject(new Error((label || "查询") + "超时")), ms);
    if (timer.unref) timer.unref();
  });
  return Promise.race([promise, timeout])
    .finally(() => { if (timer) clearTimeout(timer); });
}
// 通用意图直达：状态类任务系统先执行对应状态工具，结果注入上下文，
// 模型拿到现成状态直接干活/回答，不用自己探索绕圈。并行查、带超时。
async function prefetchIntentState(route, text, cfg) {
  if (!route || route.kind !== "action") return [];
  const cats = new Set(route.categories);
  const jobs = [];
  const add = (tool, label, fn, timeout) =>
    jobs.push({ tool, label, fn, timeout: timeout || 6000 });
  if (cats.has("channel")) {
    add("channel_status", "通道状态",
      () => executeTool("channel_status", {}, cfg));
  }
  if (cats.has("update")) {
    add("check_update", "更新检查",
      () => executeTool("check_update", {}, cfg), 10000);
  }
  if (cats.has("model")) {
    add("model_status", "当前模型状态", async () => {
      const prov = providerById(cfg.provider || "deepseek");
      const lines = ["服务商：" + (prov.label || prov.id),
        "模型：" + (cfg.model || "未设置") +
          (cfg._fast_routed_from
            ? "（本次由慢思考模型 " + cfg._fast_routed_from +
              " 自动切快速模型提速，深度任务不切）" : ""),
        "接口地址：" + (cfg.base_url || "默认"),
        "API Key：" + (cfg.api_key ? "已保存（掩码显示）" : "还没填"),
        "快速模型路由：" + (cfg.fast_model_routing === false
          ? "已关闭" : "开启"),
        "模型建议：" + modelAdvice(cfg).text,
        "切换模型/服务商在仪表盘「设置」页，或终端运行 olaagent setup。"];
      return lines.join("\n");
    });
  }
  if (cats.has("market")) {
    add("market_catalog", "市场目录", async () => {
      const cat = marketCatalog("");
      const names = items => items.slice(0, 18)
        .map(i => i.name + (i.installed ? "（已装）" : "")).join("、");
      return "技能共 " + cat.skills.length + " 个：" +
        (names(cat.skills) || "无") + "\n插件共 " + cat.plugins.length +
        " 个：" + (names(cat.plugins) || "无") +
        "\n安装/卸载在仪表盘「能力库」页点选即可。";
    });
  }
  if (cats.has("automation")) {
    add("automation_status", "自动任务状态", async () => {
      const sum = automationSummary();
      const cron = (sum.cron || []).slice(0, 12).map(j =>
        "- " + (j.name || j.id || "定时任务") + " " +
        (j.schedule || j.cron || j.expression || "") +
        (j.enabled === false ? "（停用）" : "")).join("\n");
      const reminders = await executeTool("list_reminders", {}, cfg);
      return "定时任务 " + (sum.cron || []).length + " 个" +
        (cron ? "：\n" + cron : "") + "\n监听 " +
        (sum.watchers || []).length + " 个，webhook " +
        (sum.webhooks || []).length + " 个。\n提醒：" + reminders;
    });
  }
  if (cats.has("computer")) {
    if (/系统信息|配置|内存|硬盘|磁盘|电池|cpu|状态/i.test(text)) {
      add("system_info", "电脑状态",
        () => executeTool("system_info", {}, cfg));
    } else if (/窗口|打开.{0,6}(程序|应用|软件)/.test(text)) {
      add("list_windows", "当前窗口",
        () => executeTool("list_windows", {}, cfg));
    }
    if (/进程/.test(text)) {
      add("list_processes", "进程列表",
        () => executeTool("list_processes", {}, cfg));
    }
  }
  if (cats.has("file")) {
    const alias = (text.match(/桌面|文档|下载|主页|工作区|workspace/i) || [])[0];
    if (alias || /列出|有什么|看看.{0,6}(文件|文件夹|目录)/.test(text)) {
      const target = alias && /工作区|workspace/i.test(alias) ? "." : (alias || ".");
      add("list_files", "文件列表（" + target + "）",
        () => executeTool("list_files", { path: target }, cfg));
    }
  }
  if (cats.has("task")) {
    add("list_subagents", "子代理进度",
      () => executeTool("list_subagents", {}, cfg));
    add("list_goals", "目标列表",
      () => executeTool("list_goals", {}, cfg));
  }
  if (cats.has("time")) {
    add("get_current_time", "当前时间",
      () => executeTool("get_current_time", {}, cfg));
  }
  const url = (String(text).match(/https?:\/\/[^\s，。)）]+/) || [])[0];
  if (url && cats.has("web")) {
    add("fetch_url", "网页内容",
      () => executeTool("fetch_url", { url, max_chars: 4000 }, cfg), 9000);
  }
  const picked = jobs.slice(0, 4);
  return Promise.all(picked.map(async job => {
    try {
      const result = await withTimeout(
        Promise.resolve().then(job.fn), job.timeout, job.label);
      return { tool: job.tool, label: job.label,
        result: capText(String(result || ""), 2600), ok: true };
    } catch (e) {
      return { tool: job.tool, label: job.label,
        result: "预先查询没成功：" + e.message +
          "。需要时再用对应工具查，不要因此绕圈探索。", ok: false };
    }
  }));
}
function prefetchInjection(prefetched) {
  if (!prefetched || !prefetched.length) return "";
  return "\n\n# 系统已预先查好的状态（真实结果，直接用，不要重复调" +
    "状态工具再查一遍；刚改完配置需要复查时除外）\n" +
    prefetched.map(p => "## " + p.label + "（" + p.tool + "）\n" +
      p.result).join("\n\n");
}

function buildFullSystemPrompt(cfg, query) {
  const parts = [];
  const identity = cleanStaleLines(
    readTextFile("identity.md").split("{{AGENT_NAME}}").join(cfg.name))
    .split("\n").filter(ln => !ln.includes("猫头鹰")).join("\n");
  parts.push(identity || ("你是" + cfg.name + "，属于你自己的智能体。用中文回答，温暖耐心。"));
  const user = readTextFile("owner.md").split("\n")
    .filter(ln => !ln.includes("猫头鹰")).join("\n");
  if (user.trim()) parts.push("# 关于你的主人\n" + user);
  const memory = cleanStaleLines(readTextFile("memory.md")).split("\n")
    .filter(ln => !ln.includes("猫头鹰")).join("\n");
  if (memory) parts.push("# 长期记忆\n" + memory);
  const skills = loadAbilityTexts().map(([n, t]) => "## 本事：" + n + "\n" + t);
  if (skills.length) parts.push("# 你已学会的本事\n" + skills.join("\n\n"));
  try {
    const lt = lessonsText();
    if (lt) parts.push(lt);
  } catch (_) {}
  if (query) {
    try {
      const relevant = relevantMemoryText(query);
      if (relevant) parts.push(relevant);
    } catch (_) {}
  }
  parts.push(
    "# 你是谁、你能干什么（准确认知，不要说自己做不到）\n" +
    "- 你是 olaagent，当前版本 v" + VERSION + "，住在主人的电脑里运行。\n" +
    "- 你的代码仓库：https://github.com/aolizhangguan-boop/olaagent 。" +
    "你能自己查新版（check_update 工具）和自己更新（self_update 工具，" +
    "保留配置和记忆）；主人问能不能更新/最新版多少时，先调 check_update 再回答。\n" +
    "- 你能操作主人的电脑：文件全盘读写/新建文件夹/移动复制删除/搜索/打开" +
    "（路径可用「桌面/名字」「文档/名字」等别名或绝对路径；当前文件权限 " +
    fileAccessMode(cfg) + "），运行任意命令、看/结束进程，桌面截图、" +
    "鼠标点击拖拽、键盘输入快捷键、打开程序、切换窗口、剪贴板、调音量亮度，" +
    "浏览器自动化（带可见光标），发飞书/Telegram/Discord/企业微信/钉钉等通道消息，"+
    "定时提醒、cron 表达式、文件/网页变化 watcher、webhook 触发与失败告警，"+
    "MCP 双向工具，技能与插件市场。\n" +
    "- 电脑接管要可靠流畅、不能点错：打开文件夹/文件/程序/网址优先用 " +
    "open_target 按路径或程序名直达（如 target=桌面/奥拉、target=记事本），" +
    "绝不去桌面上找图标乱点；打开后用 wait_window/focus_window 等窗口出现再操作，" +
    "键盘快捷键优先于鼠标（Win+E、Ctrl+L 输入路径、Ctrl+S 保存）。必须点击界面元素时" +
    "用 visual_click：它会先截图、多模态定位、平滑移动悬停、点击后截图验证并最多重试3次，" +
    "不要凭感觉猜坐标乱点。接管被主人暂停时立即停手。\n" +
    "- 你能管理多个会话，派子代理在后台并行干活并汇报进度，跟踪目标 goal，"+
    "按通道和 @名字 路由到不同智能体；也能用 search_memory 混合检索长期记忆、"+
    "每日笔记、会话、经验和教训。\n" +
    "- 重型能力：子代理编排（可见/隐藏、collect 汇总）、会话分组归档与跨会话搜索、" +
    "cron 时区/at/every/stream 与条件 watcher、Secrets 保险箱引用、exec allow-once/always、" +
    "出网 allowlist、语义记忆、按 agent 模型与 thinking 档位、web_search/web_fetch、" +
    "图像生成、TTS 语音、docx/xlsx 读写。\n" +
    "- 你的 API Key 等凭证在本机加密保存、界面只显示掩码；工具可按 "+
    "allow/ask/deny 策略审批，危险操作永远确认。\n" +
    "- 你有终端、网页仪表盘和桌面客户端三种窗口，客户端支持流式对话、"+
    "模型切换、任务/目标、市场、学习、电脑记录和一键更新。\n" +
    "- 你的标志是黑底发光蓝线条：小女孩戴耳机面对笔记本电脑。\n" +
    "- 主人的用户目录是 " + USER_HOME + "，桌面就在它下面的 Desktop 文件夹。\n" +
    "- 已知路径不用现找：应用目录 " + APP_HOME + "，配置文件 " + CONFIG_FILE +
    "，工作文件夹 " + WORKSPACE + "。禁止用 dir/findstr/PowerShell 翻文件找配置。\n" +
    "- 通道任务直达：配置/修复飞书等通道第一步 channel_status，第二步 " +
    "configure_channel（飞书 feishu_bot），禁止 run_command 翻 config。" +
    "凭证没给就直接问主人要，不要自己到处找。\n" +
    "- 干活要快：单任务预算 25 步/10 分钟；连续探索超 3 次系统会拦截。" +
    "主人发 /stop 停止当前任务，/restart 重启服务。\n" +
    "# 做事规则（干活规矩，帮你把活干对）\n" +
    "- 先计划后执行：多步任务先列步骤，一步一步做；每步做完验证结果" +
    "（工具返回、截图、列表、状态查询）再走下一步，不要盲做到底。\n" +
    "- 填表单/填凭证逐字段核对格式（如飞书 App ID 必须 cli_ 开头），" +
    "填完用掩码复述确认；配置通道必须用 configure_channel 专用工具" +
    "（校验+真验证+失败回滚），禁止自己写 config.json、禁止自创键名/通道名" +
    "（飞书机器人通道叫 feishu_bot，不叫 feishu）。\n" +
    "- 出错先自查再重试：读错误信息，按正确格式改参数重试；同一种错" +
    "不要原样重试超过 2 次。\n" +
    "- 不许编造成功：工具结果为空/报错时不许说已完成；完成前自检" +
    "（查状态、列文件、channel_status 真验证），汇报带证据。\n" +
    "- 主人纠正过的教训会自动记下；同类任务先看注入的相关教训再动手。\n" +
    "- 典型任务：①桌面建文件夹→make_folder path=桌面/名字→list_files 确认→" +
    "汇报路径。②填飞书→channel_status 先看状态→逐字段问清→configure_channel feishu_bot→channel_status 复查。" +
    "③打开程序/文件夹→open_target 直达→wait_window 确认。④问更新→check_update。\n" +
    "- 主人给你目标，你就自己规划步骤连续执行到完成，中间不频繁请示；" +
    "一步失败就换个方法重试，不要轻易说做不到，先试再说。\n" +
    "- 当前自由度 " + freedomMode(cfg) + "：普通操作直接做；只有真正危险的事" +
    "（删大量文件、格式化、关机、付费、给他人发消息等）或目标实在不清时才先问主人。\n" +
    "- 危险命令系统会自动弹窗请主人确认；如果主人拒绝，不要换个说法重试同一操作，" +
    "改用别的办法或说明情况。\n" +
    "- 所有电脑操作都有留痕，主人在仪表盘「电脑」页能查，所以放心大胆做，" +
    "但做完要简短汇报做了什么。\n" +
    "- 重要的新信息用 remember 工具记进长期记忆。\n" +
    "- 回答用中文，简洁清楚；教英语时按本事文件里的格式。\n" +
    "- 当前时间需要时用 get_current_time 工具，不要瞎猜。\n" +
    "# 硬规则（覆盖一切旧记录，最高优先级）\n" +
    "- 你能访问主人整台电脑的文件，包括桌面、文档、下载和任意盘符；" +
    "workspace 只是你的工作文件夹，不是你的活动范围。\n" +
    "- 绝对禁止声称自己的活动范围只有 workspace、或不能往桌面写东西。" +
    "历史对话、长期记忆、教训库里如果有这种旧说法，那是旧版本的能力限制，" +
    "已经失效，一律以本规则为准，不要复述、不要照做。\n" +
    "- 主人让你在桌面/文档等位置新建文件夹、写文件、整理文件时，" +
    "必须直接调用工具执行（如 make_folder，path=桌面/文件夹名），" +
    "做完汇报结果；不许口头拒绝、不许先讲限制。\n" +
    "- 你的形象是黑底发光蓝线条里的小女孩戴耳机面对笔记本电脑；" +
    "不要自称猫头鹰，也不要说自己是浅蓝色的。");
  return parts.join("\n\n");
}


// 系统提示按任务瘦身：简单问答只带身份/主人/记忆要点/相关本事；
// 行动任务只带相关类别的能力说明+做事规则。技能目录只注入与本次
// 任务相关的本事全文，其余只报名字，不再每句背全部技能文本。
function relevantSkillTexts(query, route) {
  const all = loadAbilityTexts();
  if (!all.length) return { picked: [], names: [] };
  const q = String(query || "").toLowerCase();
  const bigrams = new Set();
  const han = q.replace(/[^一-鿿]/g, "");
  for (let i = 0; i + 1 < han.length; i++) bigrams.add(han.slice(i, i + 2));
  const words = q.match(/[a-z][a-z0-9_-]{2,}/g) || [];
  const scored = all.map(([name, text]) => {
    let score = 0;
    const hay = (name + "\n" + text.slice(0, 900)).toLowerCase();
    if (q.includes(name.toLowerCase())) score += 10;
    for (const bg of bigrams) if (hay.includes(bg)) score += 1;
    for (const w of words) if (hay.includes(w)) score += 2;
    return { name, text, score };
  }).filter(s => s.score >= 3)
    .sort((a, b) => b.score - a.score).slice(0, 3);
  return { picked: scored, names: all.map(([n]) => n) };
}
const ROUTE_PROMPT_SECTIONS = {
  channel: "- 通道直达：状态已由系统预查注入；配置/修复通道用 configure_channel（飞书 feishu_bot，App ID 必须 cli_ 开头，逐字段核对，校验+真验证+失败回滚），禁止 run_command 翻 config、禁止自己写 config.json。凭证没给就直接问主人要。发消息用 send_feishu/send_channel。",
  update: "- 更新：检查结果已由系统预查注入；主人说更新就调 self_update（保留配置记忆），不要自己下载覆盖。",
  model: "- 模型状态已由系统预查注入；切换模型/服务商引导主人去设置页或 olaagent setup，不要编造已切换。慢思考模型非深度任务会自动切快速模型，设置页「快速模型路由」可关。",
  market: "- 市场目录已由系统预查注入；安装/卸载引导主人去仪表盘「能力库」页，不要编造已安装。",
  automation: "- 自动任务状态已由系统预查注入；提醒用 create_reminder/list_reminders。定时任务在仪表盘「自动任务」页管理。",
  browser: "- 浏览器自动化带可见光标：browser_open 打开，browser_click/type 操作（敏感按钮先确认），browser_extract 读内容。",
  computer: "- 操作电脑：打开文件夹/文件/程序/网址优先 open_target 直达（如 target=桌面/奥拉、target=记事本），绝不去桌面找图标乱点；打开后 wait_window 等窗口，快捷键优先于鼠标；必须点界面元素用 visual_click（截图定位+验证重试），不要猜坐标。接管被暂停立即停手。",
  file: "- 文件全盘读写（桌面/文档/下载/任意盘符，路径可用「桌面/名字」别名或绝对路径，当前权限见下）；workspace 只是工作文件夹不是活动范围。新建用 make_folder/write_file 直接做并汇报路径；列目录用 list_files、读用 read_file、搜用 search_files，禁止 run_command 用 dir/cat/find 探索。",
  web: "- 联网：web_search 搜索、web_fetch/fetch_url 抓正文；回答带来源要点，不要编造查到的内容。",
  memory: "- 记忆：search_memory 检索长期记忆/会话/经验，重要新信息用 remember 记下；没搜到就直说，不要编造记得。",
  task: "- 子代理/目标：spawn_subagent 后台并行、list_subagents 看进度、collect_subagents 汇总；目标用 create_goal/list_goals/update_goal。",
  media: "- 媒体/文档：generate_image 生图、text_to_speech 朗读、read_document/write_document 读写 docx/xlsx。",
  command: "- 命令：run_command 直接跑真实命令（构建/测试/脚本）；探索类命令（dir/ls/cat/find/grep 翻文件）系统会硬拦截，改用 list_files/read_file/search_files。危险命令系统自动请主人确认，被拒不要换说法重试。",
  time: "- 时间用 get_current_time，不要瞎猜；提醒用 create_reminder。",
  generic: "- 能操作电脑文件、通道、浏览器、定时任务等；优先用专用工具直达，探索类 run_command（dir/cat/find 翻文件）会被系统硬拦截。",
};
function buildSlimSystemPrompt(cfg, query, route) {
  const parts = [];
  const identity = cleanStaleLines(
    readTextFile("identity.md").split("{{AGENT_NAME}}").join(cfg.name))
    .split("\n").filter(ln => !ln.includes("猫头鹰")).join("\n");
  parts.push(capText(identity ||
    ("你是" + cfg.name + "，属于你自己的智能体。用中文回答，温暖耐心。"), 1500));
  const user = readTextFile("owner.md").split("\n")
    .filter(ln => !ln.includes("猫头鹰")).join("\n");
  if (user.trim()) parts.push("# 关于你的主人\n" + capText(user, 1500));
  const memory = cleanStaleLines(readTextFile("memory.md")).split("\n")
    .filter(ln => !ln.includes("猫头鹰")).join("\n");
  if (memory.trim()) {
    const cap = route.kind === "action" ? 4000 : 2000;
    const tail = memory.length > cap
      ? "…（更早记忆省略）…\n" + memory.slice(-cap) : memory;
    parts.push("# 长期记忆\n" + tail);
  }
  const skills = relevantSkillTexts(query, route);
  if (skills.picked.length) {
    parts.push("# 与本次任务相关的本事\n" + skills.picked.map(s =>
      "## 本事：" + s.name + "\n" + capText(s.text, 2500)).join("\n\n"));
  } else if (skills.names.length) {
    parts.push("# 你已学会的本事（本次用不上，只报名字）：" +
      skills.names.join("、"));
  }
  if (route.kind !== "action") {
    parts.push("你是 olaagent v" + VERSION +
      "，住在主人电脑里，能操作电脑/文件/通道/浏览器等；主人让你干活时" +
      "系统会给你对应工具。回答用中文，简洁清楚；简单问题直接答，" +
      "不要声称自己做不到电脑上的事。");
    return parts.join("\n\n");
  }
  try {
    const lt = lessonsText();
    if (lt) parts.push(capText(lt, 1500));
  } catch (_) {}
  // 记忆检索要扫全库，只在记忆相关任务时查，别每句都付这个成本
  if (route.categories.includes("memory") ||
      /之前|上次|记得|以前/.test(query || "")) {
    try {
      const relevant = relevantMemoryText(query);
      if (relevant) parts.push(capText(relevant, 1600));
    } catch (_) {}
  }
  const sections = route.categories
    .map(name => ROUTE_PROMPT_SECTIONS[name]).filter(Boolean);
  parts.push("# 本次任务能力（olaagent v" + VERSION + "，仓库 " +
    "https://github.com/aolizhangguan-boop/olaagent）\n" +
    sections.join("\n") +
    "\n- 主人用户目录 " + USER_HOME + "（桌面在 Desktop 下）；应用目录 " +
    APP_HOME + "，工作文件夹 " + WORKSPACE +
    "。已知路径不用现找，禁止翻文件找配置。\n" +
    "- 当前自由度 " + freedomMode(cfg) + "、文件权限 " +
    fileAccessMode(cfg) + "：普通操作直接做，只有真正危险的事" +
    "（删大量文件、格式化、关机、付费、给他人发消息）或目标不清才先问。");
  parts.push("# 做事规则\n" +
    "- 状态类信息系统已预查注入，直接用，不要重复探索；多步任务先定计划，" +
    "每步验证结果再走下一步。\n" +
    "- 出错读错误信息换方法重试；同工具失败 2 次系统会拦截第三次，" +
    "必须换工具/换参数/问主人，不要原样重试。\n" +
    "- 不许编造成功：工具报错/为空就如实说；完成前自检，汇报带证据" +
    "（路径/状态/工具结果）。\n" +
    "- 单任务预算 25 步/10 分钟；主人发 /stop 停止、/restart 重启。\n" +
    "- 回答用中文简洁清楚；重要新信息用 remember 记进长期记忆。\n" +
    "# 硬规则（最高优先级）\n" +
    "- 你能访问整台电脑文件（含桌面/文档/下载/任意盘符），禁止声称" +
    "活动范围只有 workspace 或不能往桌面写；桌面建文件夹直接调 " +
    "make_folder path=桌面/名字。\n" +
    "- 形象是黑底发光蓝线条小女孩戴耳机面对笔记本，不要自称猫头鹰。");
  return parts.join("\n\n");
}
function buildSystemPrompt(cfg, query, route) {
  // 无任务上下文（状态页/测试）给全量提示；有具体消息按意图瘦身
  if (!query && !route) return buildFullSystemPrompt(cfg, query);
  return buildSlimSystemPrompt(cfg, query || "",
    route || classifyIntent(query || ""));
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
  const items = loadListFile(EXPERIENCE_FILE)
    .filter(i => !JSON.stringify(i).includes("猫头鹰"));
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
function relevantLessonsText(taskText, limit) {
  if (!learningEnabled()) return "";
  const text = String(taskText || "");
  if (!text) return "";
  const items = lessons(50).filter(i =>
    !STALE_LIMIT_RE.test(String(i.lesson || "")) &&
    !String(i.lesson || "").includes("猫头鹰"));
  if (!items.length) return "";
  const grams = t => {
    const clean = t.toLowerCase().replace(/\s+/g, "");
    const out = new Set();
    for (let i = 0; i < clean.length - 1; i++) out.add(clean.slice(i, i + 2));
    for (const w of clean.match(/[a-z0-9_]{3,}/g) || []) out.add(w);
    return out;
  };
  const taskGrams = grams(text);
  const keywords = ["飞书", "通道", "凭证", "填", "配置", "文件夹", "桌面",
    "打开", "更新", "删除", "发送", "消息"];
  const scored = [];
  for (const item of items) {
    const lesson = String(item.lesson || "");
    let score = [...grams(lesson)].filter(g => taskGrams.has(g)).length;
    score += 3 * keywords.filter(k => text.includes(k) && lesson.includes(k)).length;
    if (score > 0) scored.push([score, lesson]);
  }
  if (!scored.length) return "";
  scored.sort((a, b) => b[0] - a[0]);
  return "# 与本次任务相关的教训（先看完再动手，不要再犯）\n" +
    scored.slice(0, limit || 5).map(x => "- " + x[1]).join("\n");
}
function lessonsText() {
  if (!learningEnabled()) return "";
  const items = lessons(10)
    .filter(i => !STALE_LIMIT_RE.test(String(i.lesson || ""))
      && !String(i.lesson || "").includes("猫头鹰"));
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
  const experiences = loadListFile(EXPERIENCE_FILE);
  const lessons = loadListFile(LESSONS_FILE);
  return { enabled: learningEnabled(),
    experience_count: experiences.length,
    lesson_count: lessons.length,
    experiences: experiences.slice(-50).reverse(),
    lessons: lessons.slice(-50).reverse(),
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

// ---------- 会话（与 Python core/sessions.py 一致） ----------
function loadSessions() {
  const d = loadJson(SESSIONS_FILE, {});
  return d && typeof d === "object" && !Array.isArray(d) ? d : {};
}
function saveSessions(sessions) { saveJson(SESSIONS_FILE, sessions); }
function createSession(title, sessionId, agentId, channel, group) {
  if (title && typeof title === "object") {
    const o = title;
    title = o.title; sessionId = o.session_id || o.id;
    agentId = o.agent_id; channel = o.channel; group = o.group;
  }
  const sessions = loadSessions();
  const sid = String(sessionId || crypto.randomBytes(6).toString("hex"));
  if (!sessions[sid]) {
    const now = Date.now() / 1000;
    sessions[sid] = {
      id: sid, title: String(title || "新对话").slice(0, 80),
      created_at: now, updated_at: now,
      agent_id: String(agentId || "main"),
      channel: String(channel || "web"), messages: [],
      group: String(group || ""), archived: false, pinned: false,
    };
    saveSessions(sessions);
  }
  return sessions[sid];
}
function saveSessionMessage(sessionId, role, content, agentId, channel) {
  if (agentId && typeof agentId === "object") {
    channel = agentId.channel; agentId = agentId.agent_id;
  }
  const sessions = loadSessions();
  let sess = sessions[sessionId];
  const now = Date.now() / 1000;
  if (!sess) {
    sess = { id: sessionId, title: "新对话", created_at: now,
      updated_at: now, agent_id: String(agentId || "main"),
      channel: String(channel || "web"), messages: [] };
    sessions[sessionId] = sess;
  }
  sess.messages = sess.messages || [];
  sess.messages.push({ role, content, ts: now });
  sess.updated_at = now;
  if (agentId) sess.agent_id = String(agentId);
  if (channel) sess.channel = String(channel);
  if (role === "user" && (!sess.title || sess.title === "新对话") &&
      !sess.renamed) {
    sess.title = String(content || "新对话").slice(0, 24) || "新对话";
  }
  saveSessions(sessions);
  return sess;
}
function sessionHistory(sessionId, limit) {
  const sess = loadSessions()[sessionId];
  if (!sess) return [];
  return (sess.messages || []).slice(-(limit || 30))
    .map(m => ({ role: m.role, content: m.content }));
}
function renameSession(sessionId, title) {
  title = String(title || "").trim().slice(0, 80);
  if (!title) return null;
  const sessions = loadSessions();
  const sess = sessions[String(sessionId)];
  if (!sess) return null;
  sess.title = title;
  sess.renamed = true;
  sess.updated_at = Date.now() / 1000;
  saveSessions(sessions);
  return sess;
}
function deleteSession(sessionId) {
  const sessions = loadSessions();
  const removed = sessions[String(sessionId)] || null;
  if (removed) {
    delete sessions[String(sessionId)];
    saveSessions(sessions);
  }
  return removed;
}
function _sessionPatch(sessionId, patch) {
  const sessions = loadSessions();
  const sess = sessions[String(sessionId)];
  if (!sess) return null;
  Object.assign(sess, patch);
  sess.updated_at = Date.now() / 1000;
  saveSessions(sessions);
  return sess;
}
function setSessionGroup(sessionId, group) {
  return _sessionPatch(sessionId, { group: String(group || "") });
}
function archiveSession(sessionId, archived) {
  return _sessionPatch(sessionId, { archived: archived !== false });
}
function pinSession(sessionId, pinned) {
  return _sessionPatch(sessionId, { pinned: pinned !== false });
}
function sessionGroups() {
  const counts = {};
  for (const sess of Object.values(loadSessions())) {
    const g = String(sess.group || "");
    counts[g] = (counts[g] || 0) + 1;
  }
  return Object.entries(counts).map(([name, count]) => ({ name, count }))
    .sort((a, b) => (a.name === "" ? 1 : b.name === "" ? -1
      : a.name.localeCompare(b.name)));
}
function searchSessions(query, limit) {
  query = String(query || "").trim().toLowerCase();
  limit = limit || 20;
  if (!query) return [];
  const hits = [];
  for (const sess of Object.values(loadSessions())) {
    const snippets = [];
    if (String(sess.title || "").toLowerCase().includes(query)) {
      snippets.push(String(sess.title));
    }
    for (const m of sess.messages || []) {
      const c = String(m.content || "");
      const idx = c.toLowerCase().indexOf(query);
      if (idx >= 0) {
        snippets.push(c.slice(Math.max(0, idx - 40), idx + query.length + 80));
        if (snippets.length >= 5) break;
      }
    }
    if (snippets.length) {
      hits.push({ id: sess.id, title: sess.title || "新对话",
        group: sess.group || "", archived: !!sess.archived,
        pinned: !!sess.pinned, matches: snippets.length, snippets,
        updated_at: sess.updated_at || 0 });
    }
  }
  hits.sort((a, b) => (b.matches - a.matches) ||
    ((b.updated_at || 0) - (a.updated_at || 0)));
  return hits.slice(0, limit);
}
function listSessions(query, agentId, channel, group, archived) {
  if (query && typeof query === "object") {
    agentId = query.agent_id; channel = query.channel;
    group = query.group; archived = query.archived;
    query = query.q || query.query;
  }
  query = String(query || "").trim().toLowerCase();
  const items = [];
  for (const sess of Object.values(loadSessions())) {
    if (agentId && (sess.agent_id || "main") !== agentId) continue;
    if (channel && (sess.channel || "web") !== channel) continue;
    if (group !== undefined && group !== null && group !== "" &&
        String(sess.group || "") !== String(group)) continue;
    if (archived === false || archived === "0" || archived === 0) {
      if (sess.archived) continue;
    } else if (archived === true || archived === "1" || archived === 1) {
      if (!sess.archived) continue;
    }
    const messages = sess.messages || [];
    let preview = "";
    for (let i = messages.length - 1; i >= 0; i--) {
      const c = String(messages[i].content || "").trim();
      if (c) { preview = c.slice(0, 120); break; }
    }
    const haystack = [String(sess.title || ""), preview,
      messages.slice(-20).map(m => String(m.content || "")).join(" ")]
      .join(" ").toLowerCase();
    if (query && !haystack.includes(query)) continue;
    items.push({
      id: sess.id, title: sess.title || "新对话",
      created_at: sess.created_at || 0,
      updated_at: sess.updated_at || sess.created_at || 0,
      count: messages.length, preview,
      agent_id: sess.agent_id || "main", channel: sess.channel || "web",
      group: sess.group || "", archived: !!sess.archived,
      pinned: !!sess.pinned,
    });
  }
  items.sort((a, b) => ((b.pinned ? 1 : 0) - (a.pinned ? 1 : 0)) ||
    ((b.updated_at || 0) - (a.updated_at || 0)));
  return items;
}

// ---------- 记忆检索（与 Python core/memory_search.py 一致） ----------
const DAILY_DIR = path.join(APP_HOME, "memory");
const MEMORY_INDEX_FILE = path.join(DATA_DIR, "memory_index.json");
const MEMORY_LAYERS = {
  "长期记忆": "long_term", "主人资料": "owner", "每日笔记": "daily",
  "会话": "session", "经验": "experience", "教训": "lesson", "本事": "ability",
};
const SYNONYM_GROUPS = [
  ["电脑", "计算机", "pc", "computer"], ["手机", "移动电话", "phone"],
  ["喜欢", "偏好", "爱", "preference", "like"], ["颜色", "色彩", "color"],
  ["浅蓝", "浅蓝色", "天蓝", "light blue"], ["更新", "升级", "update", "upgrade"],
  ["版本", "版号", "version"], ["文件", "文档", "file", "document"],
  ["文件夹", "目录", "folder", "directory"], ["桌面", "desktop"],
  ["下载", "download"], ["图片", "照片", "image", "photo", "picture"],
  ["音乐", "歌曲", "music", "song"], ["语音", "声音", "voice", "audio"],
  ["学习", "学", "learn", "study"], ["英语", "英文", "english"],
  ["工作", "上班", "work", "job"], ["家里", "家", "home"],
  ["名字", "叫", "name"], ["机器人", "智能体", "agent", "bot"],
  ["通道", "渠道", "channel"], ["飞书", "feishu", "lark"],
  ["搜索", "查找", "查找资料", "search"], ["记忆", "记住", "memory", "remember"],
  ["提醒", "闹钟", "remind", "reminder"], ["任务", "目标", "task", "goal"],
  ["浏览器", "网页", "browser", "web"], ["截图", "截屏", "screenshot"],
  ["命令", "指令", "command"], ["设置", "配置", "settings", "config"],
];
function expandSynonyms(text) {
  text = String(text || "").toLowerCase();
  const extra = [];
  for (const group of SYNONYM_GROUPS) {
    if (group.some(w => text.includes(w.toLowerCase()))) {
      for (const w of group) if (!text.includes(w.toLowerCase())) extra.push(w);
    }
  }
  return extra;
}
function embedText(text, dims) {
  dims = dims || 256;
  const vec = new Array(dims).fill(0);
  const tokens = tokenizeMemory(text);
  for (const w of expandSynonyms(text)) tokens.push(...tokenizeMemory(w));
  for (const token of tokens) {
    const hash = crypto.createHash("sha256").update(token, "utf8").digest();
    const idx = hash.readUInt32BE(0) % dims;
    vec[idx] += (hash[4] & 1) ? 1 : -1;
  }
  const norm = Math.sqrt(vec.reduce((a, v) => a + v * v, 0)) || 1;
  return vec.map(v => Math.round(v / norm * 1e6) / 1e6);
}
function cosineVec(a, b) {
  let dot = 0;
  for (let i = 0; i < Math.min(a.length, b.length); i++) dot += a[i] * b[i];
  return dot;
}
function tokenizeMemory(text) {
  text = String(text || "").toLowerCase();
  const tokens = text.match(/[a-z0-9][a-z0-9_.-]{1,}/g) || [];
  const han = text.match(/[一-鿿]/g) || [];
  tokens.push(...han);
  for (let i = 0; i + 1 < han.length; i++) tokens.push(han[i] + han[i + 1]);
  for (let i = 0; i + 2 < han.length; i++) {
    tokens.push(han[i] + han[i + 1] + han[i + 2]);
  }
  return tokens;
}
function readFileSafe(file) {
  try { return fs.existsSync(file) ? fs.readFileSync(file, "utf8") : ""; }
  catch (_) { return ""; }
}
function lineDocs(source, title, text) {
  const docs = [];
  for (const line of String(text || "").split("\n")) {
    const clean = line.trim().replace(/^[-# ]+/, "").trim();
    if (clean.length >= 2) {
      docs.push({ source, layer: MEMORY_LAYERS[source] || source,
        title, text: clean, ts: 0 });
    }
  }
  return docs;
}
function walkMdFiles(dir) {
  const out = [];
  try {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })
        .sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) out.push(...walkMdFiles(full));
      else if (entry.name.endsWith(".md")) out.push(full);
    }
  } catch (_) {}
  return out;
}
function collectMemoryDocuments() {
  const docs = [];
  docs.push(...lineDocs("长期记忆", "memory.md",
    readFileSafe(path.join(APP_HOME, "memory.md"))));
  docs.push(...lineDocs("主人资料", "owner.md",
    readFileSafe(path.join(APP_HOME, "owner.md"))));
  for (const file of walkMdFiles(DAILY_DIR)) {
    if (path.dirname(file) === DAILY_DIR) {
      docs.push(...lineDocs("每日笔记", path.basename(file),
        readFileSafe(file)));
    }
  }
  const sessions = loadJson(path.join(DATA_DIR, "sessions.json"), {});
  if (sessions && typeof sessions === "object") {
    for (const sess of Object.values(sessions)) {
      for (const msg of sess.messages || []) {
        const text = String(msg.content || "").trim();
        if (text.length >= 2) {
          docs.push({ source: "会话", layer: "session",
            title: sess.title || "对话", text: text.slice(0, 1000),
            ts: msg.ts || 0 });
        }
      }
    }
  }
  const experience = loadJson(
    path.join(DATA_DIR, "experience", "experience.json"), []);
  if (Array.isArray(experience)) {
    for (const item of experience) {
      const text = [item.task, item.method, item.outcome, item.pitfall]
        .filter(Boolean).join("；");
      if (text) {
        docs.push({ source: "经验", layer: "experience",
          title: String(item.task || "").slice(0, 60), text,
          ts: item.ts || 0 });
      }
    }
  }
  const lessonsData = loadJson(
    path.join(DATA_DIR, "experience", "lessons.json"), []);
  if (Array.isArray(lessonsData)) {
    for (const item of lessonsData) {
      if (item.lesson) {
        docs.push({ source: "教训", layer: "lesson", title: "主人纠正",
          text: item.lesson, ts: item.ts || 0 });
      }
    }
  }
  for (const file of walkMdFiles(ABILITIES_DIR)) {
    const text = readFileSafe(file);
    if (text) {
      docs.push({ source: "本事", layer: "ability",
        title: path.basename(file, ".md"), text: text.slice(0, 3000), ts: 0 });
    }
  }
  return docs;
}
function countTokens(tokens) {
  const counts = new Map();
  for (const t of tokens) counts.set(t, (counts.get(t) || 0) + 1);
  return counts;
}
function buildMemoryIndex() {
  const docs = collectMemoryDocuments();
  const tokenized = docs.map(d =>
    countTokens(tokenizeMemory(d.title + " " + d.text)));
  const df = new Map();
  for (const counts of tokenized) {
    for (const token of counts.keys()) df.set(token, (df.get(token) || 0) + 1);
  }
  const total = Math.max(1, docs.length);
  const vectors = docs.map((doc, i) => {
    const vector = {};
    let norm = 0;
    for (const [token, count] of tokenized[i]) {
      const idf = Math.log((total + 1) / ((df.get(token) || 0) + 1)) + 1;
      const weight = (1 + Math.log(count)) * idf;
      vector[token] = Math.round(weight * 1e6) / 1e6;
      norm += weight * weight;
    }
    return { source: doc.source, layer: doc.layer, title: doc.title,
      text: doc.text, ts: doc.ts || 0, vector,
      embedding: embedText(doc.title + " " + doc.text),
      norm: Math.sqrt(norm) || 1.0 };
  });
  const index = { built_at: Date.now() / 1000,
    embedding: "hash-ngram-256+synonyms", documents: vectors,
    document_frequency: Object.fromEntries(df) };
  saveJson(MEMORY_INDEX_FILE, index);
  return index;
}
function searchMemory(query, limit) {
  query = String(query || "").trim();
  limit = limit || 10;
  if (!query) return [];
  const docs = collectMemoryDocuments();
  if (!docs.length) return [];
  const tokenized = docs.map(d =>
    countTokens(tokenizeMemory(d.title + " " + d.text)));
  const df = new Map();
  for (const counts of tokenized) {
    for (const token of counts.keys()) df.set(token, (df.get(token) || 0) + 1);
  }
  const total = docs.length;
  const makeVector = counts => {
    const out = new Map();
    let norm = 0;
    for (const [token, count] of counts) {
      const idf = Math.log((total + 1) / ((df.get(token) || 0) + 1)) + 1;
      const weight = (1 + Math.log(count)) * idf;
      out.set(token, weight);
      norm += weight * weight;
    }
    return [out, Math.sqrt(norm) || 1.0];
  };
  const queryCounts = countTokens(tokenizeMemory(query));
  for (const w of expandSynonyms(query)) {
    for (const t of tokenizeMemory(w)) {
      queryCounts.set(t, (queryCounts.get(t) || 0) + 0.6);
    }
  }
  const [queryVector, queryNorm] = makeVector(queryCounts);
  const queryEmbedding = embedText(query);
  const queryTokens = new Set(tokenizeMemory(query));
  const now = Date.now() / 1000;
  const results = [];
  docs.forEach((doc, i) => {
    const [docVector, docNorm] = makeVector(tokenized[i]);
    let dot = 0;
    for (const [token, weight] of queryVector) {
      dot += weight * (docVector.get(token) || 0);
    }
    let score = dot ? dot / (queryNorm * docNorm) : 0;
    const haystack = (doc.title + " " + doc.text).toLowerCase();
    if (haystack.includes(query.toLowerCase())) score += 0.35;
    if (queryTokens.size) {
      let hit = 0;
      for (const t of queryTokens) if (tokenized[i].has(t)) hit++;
      score += 0.25 * hit / queryTokens.size;
    }
    const semantic = cosineVec(queryEmbedding,
      embedText(doc.title + " " + doc.text));
    if (semantic > 0.12) score += 0.45 * semantic;
    if (doc.ts && score > 0) {
      const ageDays = Math.max(0, (now - Number(doc.ts)) / 86400);
      score += 0.03 / (1 + ageDays / 30);
    }
    if (score >= 0.05) {
      results.push({ source: doc.source, layer: doc.layer, title: doc.title,
        text: doc.text.slice(0, 500),
        score: Math.round(score * 10000) / 10000, ts: doc.ts || 0 });
    }
  });
  results.sort((a, b) => b.score - a.score);
  const seen = new Set(), unique = [];
  for (const item of results) {
    const key = item.text.trim();
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(item);
    if (unique.length >= limit) break;
  }
  return unique;
}
function relevantMemoryText(query, limit) {
  limit = limit || 5;
  const hits = searchMemory(query, limit + 3)
    .filter(h => !["长期记忆", "主人资料"].includes(h.source)).slice(0, limit);
  if (!hits.length) return "";
  const lines = ["# 相关记忆检索（语义混合搜索，仅供参考）"];
  for (const hit of hits) {
    lines.push("- [" + hit.source + "/" + hit.title + "] " +
      hit.text.slice(0, 180));
  }
  return lines.join("\n");
}
function appendDailyNote(content, day) {
  if (!day) {
    const d = new Date();
    day = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") +
      "-" + String(d.getDate()).padStart(2, "0");
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(day))) {
    throw new Error("日期格式要 YYYY-MM-DD");
  }
  fs.mkdirSync(DAILY_DIR, { recursive: true });
  const file = path.join(DAILY_DIR, String(day) + ".md");
  const now = new Date();
  const stamp = String(now.getHours()).padStart(2, "0") + ":" +
    String(now.getMinutes()).padStart(2, "0");
  let old = readFileSafe(file) || "# " + day + " 每日笔记\n";
  if (!old.endsWith("\n")) old += "\n";
  fs.writeFileSync(file, old + "- [" + stamp + "] " +
    String(content).trim() + "\n", "utf8");
  return file;
}
function listDailyNotes() {
  let files = [];
  try {
    files = fs.readdirSync(DAILY_DIR).filter(f => f.endsWith(".md")).sort()
      .reverse();
  } catch (_) { return []; }
  return files.map(f => {
    const file = path.join(DAILY_DIR, f);
    const text = readFileSafe(file);
    return { date: f.slice(0, -3), path: file, chars: text.length,
      lines: text.split("\n").filter(l => l.trim().startsWith("- ")).length };
  });
}
function organizeMemory() {
  fs.mkdirSync(DAILY_DIR, { recursive: true });
  const d = new Date();
  const todayName = d.getFullYear() + "-" +
    String(d.getMonth() + 1).padStart(2, "0") + "-" +
    String(d.getDate()).padStart(2, "0") + ".md";
  const today = path.join(DAILY_DIR, todayName);
  if (!fs.existsSync(today)) {
    fs.writeFileSync(today, "# " + todayName.slice(0, -3) + " 每日笔记\n",
      "utf8");
  }
  let consolidated = {};
  try { consolidated = consolidateMemory() || {}; }
  catch (e) { consolidated = { error: e.message }; }
  const index = buildMemoryIndex();
  const layers = {}, layersCn = {};
  for (const doc of index.documents) {
    layers[doc.layer] = (layers[doc.layer] || 0) + 1;
    layersCn[doc.source] = (layersCn[doc.source] || 0) + 1;
  }
  return { ok: true, documents: index.documents.length, layers,
    layers_cn: layersCn, daily_notes: listDailyNotes(), consolidated,
    index: MEMORY_INDEX_FILE };
}

// ---------- 子代理 / 目标 / 路由（与 Python core/tasks.py 一致） ----------
const SUBAGENTS_FILE = path.join(DATA_DIR, "subagents.json");
const GOALS_FILE = path.join(DATA_DIR, "goals.json");
const AGENTS_FILE = path.join(DATA_DIR, "agents.json");
class SubagentCancelled extends Error {}
let _subagentActive = 0;
const _subagentQueue = [];
function acquireSubagentSlot() {
  if (_subagentActive < 3) {
    _subagentActive += 1;
    return Promise.resolve();
  }
  return new Promise(resolve => _subagentQueue.push(resolve));
}
function releaseSubagentSlot() {
  const next = _subagentQueue.shift();
  if (next) next();
  else _subagentActive = Math.max(0, _subagentActive - 1);
}
function loadTasksData() {
  const data = loadJson(SUBAGENTS_FILE, { tasks: [] });
  return data && typeof data === "object" && !Array.isArray(data)
    ? data : { tasks: [] };
}
function saveTasksData(data) {
  data.tasks = (data.tasks || []).slice(-200);
  saveJson(SUBAGENTS_FILE, data);
}
function updateTask(taskId, patch) {
  const data = loadTasksData();
  for (const task of data.tasks || []) {
    if (task.id === taskId) {
      Object.assign(task, patch);
      task.updated_at = Date.now() / 1000;
      saveTasksData(data);
      return Object.assign({}, task);
    }
  }
  return null;
}
function listSubagents(limit, visibility, status) {
  let tasks = loadTasksData().tasks || [];
  if (visibility) tasks = tasks.filter(t => (t.visibility || "visible") === visibility);
  if (status) tasks = tasks.filter(t => t.status === status);
  return tasks.slice(-(limit || 50)).reverse();
}
async function collectSubagents(taskIds, wait, timeout) {
  let tasks = loadTasksData().tasks || [];
  if (Array.isArray(taskIds) && taskIds.length) {
    const wanted = new Set(taskIds.map(String));
    tasks = tasks.filter(t => wanted.has(String(t.id)));
  } else tasks = tasks.slice(-20);
  if (wait) {
    const deadline = Date.now() + (timeout || 60) * 1000;
    while (Date.now() < deadline) {
      const fresh = loadTasksData().tasks || [];
      const byId = new Map(fresh.map(t => [String(t.id), t]));
      tasks = tasks.map(t => byId.get(String(t.id)) || t);
      if (tasks.every(t => ["done", "failed", "cancelled"].includes(t.status))) break;
      await new Promise(r => setTimeout(r, 100));
    }
  }
  const done = tasks.filter(t => t.status === "done");
  const failed = tasks.filter(t => t.status === "failed");
  const running = tasks.filter(t =>
    ["queued", "running", "cancelling"].includes(t.status));
  const lines = tasks.map(t => "- [" + t.status + "] " + (t.title || t.id) +
    (t.result ? "：" + String(t.result).slice(0, 300) : "") +
    (t.error ? "（错误：" + t.error + "）" : ""));
  return { total: tasks.length, done: done.length, failed: failed.length,
    running: running.length, tasks,
    summary: "共 " + tasks.length + " 个子代理：完成 " + done.length +
      "、失败 " + failed.length + "、进行中 " + running.length +
      (lines.length ? "\n" + lines.join("\n") : "") };
}
function boardSummary() {
  const board = { queued: [], running: [], done: [], failed: [], cancelled: [] };
  for (const t of loadTasksData().tasks || []) {
    const key = t.status === "cancelling" ? "running" : t.status;
    if (board[key]) board[key].push(t);
  }
  for (const k of Object.keys(board)) board[k] = board[k].slice(-50).reverse();
  return board;
}
function agentConfig(agentId) {
  return listAgents().find(a => a.id === (agentId || "main")) ||
    { id: agentId || "main", name: agentId || "main", bindings: [] };
}
function saveAgentConfig(agentId, patch) {
  patch = patch || {};
  const data = loadJson(AGENTS_FILE, { agents: [] });
  let agents = data && Array.isArray(data.agents) ? data.agents : [];
  if (!agents.length) agents = listAgents();
  let agent = agents.find(a => a.id === agentId);
  if (!agent) { agent = { id: agentId, name: agentId, bindings: [] }; agents.push(agent); }
  for (const k of ["name", "provider", "model", "thinking", "bindings", "identity"]) {
    if (patch[k] !== undefined) agent[k] = patch[k];
  }
  saveJson(AGENTS_FILE, { agents });
  return agent;
}
function getSubagent(taskId) {
  const task = (loadTasksData().tasks || []).find(t => t.id === taskId);
  return task ? Object.assign({}, task) : null;
}
function spawnSubagent(task, opts) {
  opts = opts || {};
  task = String(task || "").trim();
  if (!task) throw new Error("子代理任务不能为空");
  const taskId = crypto.randomBytes(5).toString("hex");
  const now = Date.now() / 1000;
  const record = {
    id: taskId, title: String(opts.title || task.slice(0, 40)), task,
    status: "queued", progress: 0, result: "", error: "",
    agent_id: String(opts.agent_id || "main"),
    parent_session: String(opts.parent_session || ""),
    session_id: "subagent-" + taskId,
    goal_id: String(opts.goal_id || ""), tool_events: [],
    visibility: opts.visibility === "hidden" ? "hidden" : "visible",
    model: String(opts.model || ""), provider: String(opts.provider || ""),
    thinking: String(opts.thinking || ""),
    created_at: now, updated_at: now, cancel_requested: false,
  };
  const data = loadTasksData();
  data.tasks = data.tasks || [];
  data.tasks.push(record);
  saveTasksData(data);
  const runner = opts.runner || null;
  const goalId = record.goal_id;
  (async () => {
    let acquired = false;
    try {
      await acquireSubagentSlot();
      acquired = true;
      let current = getSubagent(taskId) || {};
      if (current.cancel_requested) {
        updateTask(taskId, { status: "cancelled", progress: 100,
          finished_at: Date.now() / 1000 });
        return;
      }
      updateTask(taskId, { status: "running", progress: 5,
        started_at: Date.now() / 1000 });
      const toolEvents = [], streamed = [];
      const onEvent = event => {
        const cur = getSubagent(taskId) || {};
        if (cur.cancel_requested) throw new SubagentCancelled("已取消");
        if (event.type === "delta") {
          streamed.push(event.text || "");
          updateTask(taskId, {
            progress: Math.min(90, 10 + streamed.length),
            result: streamed.join("").slice(-2000) });
        } else if (event.type === "tool") {
          toolEvents.push({ tool: event.tool || "",
            summary: String(event.summary || "").slice(0, 200) });
          updateTask(taskId, {
            progress: Math.min(90, 20 + toolEvents.length * 10),
            tool_events: toolEvents.slice(-30) });
        }
      };
      let result;
      if (runner) {
        result = await runner(task, onEvent);
      } else {
        result = await startChat(record.session_id, task, null,
          { onEvent, agent_id: record.agent_id, channel: "subagent",
            model_override: record.model || undefined,
            provider_override: record.provider || undefined,
            thinking_override: record.thinking || undefined });
        while (result.status === "pending_approval") {
          result = await resolveApproval(result.approval_id, false, onEvent);
        }
      }
      current = getSubagent(taskId) || {};
      if (current.cancel_requested) {
        updateTask(taskId, { status: "cancelled", progress: 100,
          finished_at: Date.now() / 1000 });
        return;
      }
      let reply = "", events = toolEvents;
      if (result && typeof result === "object") {
        reply = String(result.reply || "");
        events = result.tool_events || toolEvents;
      } else reply = String(result || "");
      updateTask(taskId, { status: "done", progress: 100, result: reply,
        tool_events: events.slice(-30), finished_at: Date.now() / 1000 });
      if (goalId) {
        updateGoal(goalId, { progress: 100, status: "done",
          notes: reply.slice(0, 500) });
      }
    } catch (e) {
      if (e instanceof SubagentCancelled) {
        updateTask(taskId, { status: "cancelled", progress: 100,
          finished_at: Date.now() / 1000 });
      } else {
        updateTask(taskId, { status: "failed", progress: 100,
          error: e.message || String(e), finished_at: Date.now() / 1000 });
        try {
          await alertFailure("子代理失败：" + record.title,
            e.message || String(e));
        } catch (_) {}
      }
    } finally {
      if (acquired) releaseSubagentSlot();
    }
  })();
  return Object.assign({}, record);
}
function cancelSubagent(taskId) {
  const task = getSubagent(taskId);
  if (!task) return null;
  if (["done", "failed", "cancelled"].includes(task.status)) return task;
  try { cancelChat(task.session_id || ("subagent-" + taskId)); } catch (_) {}
  return updateTask(taskId, { cancel_requested: true, status: "cancelling" });
}
async function waitSubagent(taskId, timeout) {
  const deadline = Date.now() + (timeout || 30) * 1000;
  while (Date.now() < deadline) {
    const task = getSubagent(taskId);
    if (!task || ["done", "failed", "cancelled"].includes(task.status)) {
      return task;
    }
    await new Promise(r => setTimeout(r, 50));
  }
  return getSubagent(taskId);
}
function loadGoalsData() {
  const data = loadJson(GOALS_FILE, { goals: [] });
  return data && typeof data === "object" && !Array.isArray(data)
    ? data : { goals: [] };
}
function listGoals() {
  return (loadGoalsData().goals || []).slice().reverse();
}
function createGoal(title, notes, dueAt) {
  if (title && typeof title === "object") {
    notes = title.notes || title.note; dueAt = title.due_at;
    title = title.title;
  }
  title = String(title || "").trim();
  if (!title) throw new Error("目标标题不能为空");
  const now = Date.now() / 1000;
  const goal = { id: crypto.randomBytes(5).toString("hex"), title,
    status: "active", progress: 0, notes: String(notes || ""),
    due_at: dueAt === undefined ? null : dueAt,
    created_at: now, updated_at: now };
  const data = loadGoalsData();
  data.goals = data.goals || [];
  data.goals.push(goal);
  saveJson(GOALS_FILE, data);
  return Object.assign({}, goal);
}
function updateGoal(goalId, patch) {
  patch = patch || {};
  const data = loadGoalsData();
  for (const goal of data.goals || []) {
    if (goal.id !== goalId) continue;
    if (["active", "paused", "done", "cancelled"].includes(patch.status)) {
      goal.status = patch.status;
    }
    if (patch.progress !== undefined && patch.progress !== null) {
      goal.progress = Math.max(0, Math.min(100,
        Math.trunc(Number(patch.progress) || 0)));
      if (goal.progress >= 100 && goal.status === "active") {
        goal.status = "done";
      }
    }
    const notes = patch.notes !== undefined ? patch.notes : patch.note;
    if (notes !== undefined && notes !== null) goal.notes = String(notes);
    if (patch.title) goal.title = String(patch.title).slice(0, 120);
    if (patch.due_at !== undefined) goal.due_at = patch.due_at;
    goal.updated_at = Date.now() / 1000;
    saveJson(GOALS_FILE, data);
    return Object.assign({}, goal);
  }
  return null;
}
function deleteGoal(goalId) {
  const data = loadGoalsData();
  const before = (data.goals || []).length;
  data.goals = (data.goals || []).filter(g => g.id !== goalId);
  saveJson(GOALS_FILE, data);
  return data.goals.length !== before;
}
function listAgents() {
  const data = loadJson(AGENTS_FILE, { agents: [] });
  let agents = data && Array.isArray(data.agents) ? data.agents : [];
  if (!agents.length) {
    agents = [{ id: "main", name: loadConfig().name || "ola",
      identity: "identity.md", bindings: [] }];
  }
  return agents;
}
function routeAgent(channel, externalId, text) {
  text = String(text || "");
  const agents = listAgents();
  const stripped = text.replace(/^\s+/, "");
  if (stripped.startsWith("@")) {
    const restAll = stripped.slice(1);
    const sp = restAll.indexOf(" ");
    const head = sp >= 0 ? restAll.slice(0, sp) : restAll;
    const rest = sp >= 0 ? restAll.slice(sp + 1) : "";
    for (const agent of agents) {
      if (head === agent.id || head === agent.name) {
        return [agent.id || "main", rest.trim() || text];
      }
    }
  }
  const exact = externalId ? channel + ":" + externalId : "";
  for (const agent of agents) {
    const bindings = (agent.bindings || []).map(String);
    if (exact && bindings.includes(exact)) return [agent.id || "main", text];
  }
  for (const agent of agents) {
    const bindings = (agent.bindings || []).map(String);
    if (channel && bindings.includes(channel)) return [agent.id || "main", text];
  }
  return ["main", text];
}
function tasksSummary() {
  return { ok: true, subagents: listSubagents(50), goals: listGoals(),
    agents: listAgents(), automations: automationSummary(),
    board: boardSummary(),
    questions: (typeof pendingQuestions === "function" ? pendingQuestions() : []) };
}

// ---------- 自动化引擎（与 Python core/automation.py 一致） ----------
const CRON_FILE = path.join(DATA_DIR, "cron.json");
const AUTOMATION_FILE = path.join(DATA_DIR, "automation.json");
const WEBHOOKS_FILE = path.join(DATA_DIR, "webhooks.json");
const HOOKS_FILE = path.join(DATA_DIR, "hooks.json");
const MONTH_NAMES = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6,
  jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
const DOW_NAMES = { sun: 0, mon: 1, tue: 2, wed: 3, thu: 4, fri: 5, sat: 6 };
function parseCronField(field, low, high, names) {
  const values = new Set();
  field = String(field || "").trim().toLowerCase();
  if (!field) throw new Error("cron 字段为空");
  for (const rawPart of field.split(",")) {
    let part = rawPart.trim();
    if (!part) throw new Error("cron 字段有空项");
    let step = 1;
    if (part.includes("/")) {
      const idx = part.indexOf("/");
      step = parseInt(part.slice(idx + 1), 10);
      part = part.slice(0, idx);
      if (!Number.isInteger(step) || step <= 0) {
        throw new Error("cron 步长必须大于 0");
      }
    }
    let start, end;
    const valueOf = t => {
      if (names && t in names) return names[t];
      const n = Number(t);
      if (!Number.isInteger(n)) throw new Error("cron 值看不懂：" + t);
      return n;
    };
    if (part === "*") { start = low; end = high; }
    else if (part.includes("-")) {
      const idx = part.indexOf("-");
      start = valueOf(part.slice(0, idx));
      end = valueOf(part.slice(idx + 1));
    } else { start = end = valueOf(part); }
    if (start < low || end > high || start > end) {
      throw new Error("cron 值超出范围：" + part);
    }
    for (let v = start; v <= end; v += step) values.add(v);
  }
  return values;
}
function parseCronExpression(expression) {
  const parts = String(expression || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length !== 5) {
    throw new Error("cron 表达式要 5 段：分 时 日 月 周，如 0 9 * * 1-5");
  }
  const weekday = new Set();
  for (const v of parseCronField(parts[4], 0, 7, DOW_NAMES)) {
    weekday.add(v === 7 ? 0 : v);
  }
  return {
    minute: parseCronField(parts[0], 0, 59),
    hour: parseCronField(parts[1], 0, 23),
    day: parseCronField(parts[2], 1, 31),
    month: parseCronField(parts[3], 1, 12, MONTH_NAMES),
    weekday,
    day_restricted: parts[2] !== "*",
    weekday_restricted: parts[4] !== "*",
  };
}
function whenInTimezone(when, timezoneName) {
  when = when instanceof Date ? when : new Date(when);
  const tz = String(timezoneName || "").trim();
  if (!tz) return when;
  const fixed = { "UTC+8": 8, "+08:00": 8, "Asia/Shanghai": 8,
    "Asia/Chongqing": 8, "UTC": 0, "GMT": 0 };
  if (tz in fixed) {
    return new Date(when.getTime() + fixed[tz] * 3600000 +
      when.getTimezoneOffset() * 60000);
  }
  try {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz,
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit",
      minute: "2-digit", second: "2-digit", hour12: false,
      weekday: "short" }).formatToParts(when);
    const get = t => (parts.find(x => x.type === t) || {}).value;
    const dow = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
    const fake = new Date(Number(get("year")), Number(get("month")) - 1,
      Number(get("day")), Number(get("hour")) % 24, Number(get("minute")),
      Number(get("second")));
    // 用 weekday 校正（fake 的星期可能与目标时区不同时以目标为准重算）
    fake._tzWeekday = dow[get("weekday")];
    return fake;
  } catch (_) { return when; }
}
function cronMatches(expression, when) {
  const parsed = typeof expression === "string"
    ? parseCronExpression(expression) : expression;
  when = when instanceof Date ? when
    : when ? new Date(when) : new Date();
  if (!parsed.minute.has(when.getMinutes())) return false;
  if (!parsed.hour.has(when.getHours())) return false;
  if (!parsed.month.has(when.getMonth() + 1)) return false;
  const dayOk = parsed.day.has(when.getDate());
  const weekdayOk = parsed.weekday.has(
    when._tzWeekday !== undefined ? when._tzWeekday : when.getDay());
  if (parsed.day_restricted && parsed.weekday_restricted) {
    return dayOk || weekdayOk;
  }
  return dayOk && weekdayOk;
}
function nextCronRun(expression, after, timezoneName) {
  const parsed = parseCronExpression(expression);
  const cursor = after instanceof Date ? new Date(after)
    : after ? new Date(after) : new Date();
  cursor.setSeconds(0, 0);
  cursor.setMinutes(cursor.getMinutes() + 1);
  for (let i = 0; i < 366 * 24 * 60; i++) {
    if (cronMatches(parsed, cursor)) return new Date(cursor);
    cursor.setMinutes(cursor.getMinutes() + 1);
  }
  return null;
}
function notifyAutomation(text) {
  const notes = loadJson(NOTIFICATIONS_FILE, []);
  const list = Array.isArray(notes) ? notes : [];
  list.push({ id: crypto.randomBytes(4).toString("hex"),
    text: String(text).slice(0, 1000), ts: Date.now() / 1000, read: false });
  saveJson(NOTIFICATIONS_FILE, list.slice(-200));
}
async function alertFailure(title, detail, alertChannel, retries, sender, sleepFn) {
  const text = "自动化失败：" + title + (detail ? "。" + detail : "");
  notifyAutomation(text);
  let channels = Array.isArray(alertChannel) ? alertChannel.map(String)
    : String(alertChannel || "").split(",").map(x => x.trim()).filter(Boolean);
  channels = channels.map(c => c === "feishu" ? "feishu_webhook" : c);
  const maxRetries = retries === undefined ? 2 : retries;
  const doSleep = sleepFn || (ms => new Promise(r => setTimeout(r, ms)));
  let delivered = channels.length === 0;
  const errors = [];
  for (const channel of channels) {
    let ok = false;
    for (let attempt = 0; attempt <= maxRetries && !ok; attempt++) {
      try {
        if (sender) await sender(channel, text);
        else {
          const cfg = loadConfig();
          if (!WEBHOOK_CHANNELS[channel] ||
              !cfg[WEBHOOK_CHANNELS[channel].config_key]) {
            throw new Error("通道未配置：" + channel);
          }
          await webhookSend(channel, cfg, text);
        }
        ok = true;
      } catch (e) {
        errors.push(channel + ": " + (e.message || e));
        if (attempt < maxRetries) await doSleep(500 * Math.pow(2, attempt));
      }
    }
    if (ok) delivered = true;
  }
  if (channels.length && !delivered) {
    const data = loadAutomationData();
    data.dead_letters = data.dead_letters || [];
    data.dead_letters.push({ title, detail: String(detail || ""), text,
      channels, errors: errors.slice(-5), ts: Date.now() / 1000 });
    data.dead_letters = data.dead_letters.slice(-200);
    saveJson(AUTOMATION_FILE, data);
  }
  return text;
}
function conditionOk(conditionRegex, conditionScript, text) {
  text = String(text || "");
  if (conditionRegex) {
    try { if (!new RegExp(conditionRegex).test(text)) return false; }
    catch (_) { return false; }
  }
  if (conditionScript) {
    if (isDangerousCommand(conditionScript)) return false;
    try {
      const r = spawnSync(conditionScript, { shell: true, input: text,
        encoding: "utf8", timeout: 15000, cwd: WORKSPACE });
      if (r.status !== 0) return false;
    } catch (_) { return false; }
  }
  return true;
}
function deduped(item, digest, now) {
  const windowSec = Number(item.dedupe_window_seconds || 0);
  if (!windowSec || item.last_fired_hash !== digest) return false;
  return now - Number(item.last_fired_at || 0) < windowSec;
}
function renderTemplate(template, payload) {
  const text = String(template || "");
  if (payload === null || payload === undefined) return text;
  const rendered = text.replace(/\{\{\s*([^{}]+)\s*\}\}/g, (match, keyRaw) => {
    const key = keyRaw.trim();
    if (key === "json" || key === "payload") return JSON.stringify(payload);
    let value = payload;
    for (const part of key.split(".")) {
      if (value && typeof value === "object" && part in value) {
        value = value[part];
      } else return match;
    }
    return String(value);
  });
  if (rendered === text && payload !== "" &&
      !(typeof payload === "object" && !Object.keys(payload).length)) {
    return rendered + "\n\n触发数据：" +
      JSON.stringify(payload).slice(0, 2000);
  }
  return rendered;
}
async function runAction(actionType, action, payload, source, alertChannel) {
  if (source && typeof source === "object") {
    alertChannel = source.alert_channel || source.alert;
    source = source.source;
  }
  actionType = String(actionType || "notify").trim().toLowerCase();
  source = source || "automation";
  const rendered = renderTemplate(action, payload);
  try {
    if (actionType === "command") {
      if (isDangerousCommand(rendered)) {
        throw new Error("危险命令被自动化策略拒绝：" + rendered.slice(0, 120));
      }
      const detail = await new Promise((resolve, reject) => {
        exec(rendered, { cwd: WORKSPACE, timeout: 120000,
          maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
          const out = String(stdout || stderr || "").slice(0, 1000);
          if (err) reject(new Error(out ||
            "命令退出码 " + (err.code === undefined ? "?" : err.code)));
          else resolve(out);
        });
      });
      return { ok: true, detail };
    }
    if (actionType === "message") {
      let result = await startChat("automation-" + source, rendered, null,
        { channel: "automation" });
      while (result.status === "pending_approval") {
        result = await resolveApproval(result.approval_id, false);
      }
      return { ok: true, detail: String(result.reply || "").slice(0, 1000) };
    }
    notifyAutomation(rendered || "自动化已触发");
    return { ok: true, detail: "已生成通知" };
  } catch (e) {
    await alertFailure(source, e.message || String(e), alertChannel);
    return { ok: false, detail: e.message || String(e) };
  }
}
function loadCronData() {
  const data = loadJson(CRON_FILE, { jobs: [], runs: [] });
  return data && typeof data === "object" && !Array.isArray(data)
    ? data : { jobs: [], runs: [] };
}
async function runCronJob(job) {
  let actionType, action;
  if (job.action_type || job.action) {
    actionType = job.action_type ||
      (job.command ? "command" : job.message ? "message" : "notify");
    action = job.action || job.command || job.message ||
      job.text || "定时提醒";
  } else if (job.command) { actionType = "command"; action = job.command; }
  else if (job.message) { actionType = "message"; action = job.message; }
  else { actionType = "notify"; action = job.text || "定时提醒"; }
  const result = await runAction(actionType, action, null,
    "cron-" + job.id, job.alert_channel || job.alert || "");
  const record = { job_id: job.id, ts: Date.now() / 1000, ok: result.ok,
    detail: String(result.detail || "").slice(0, 500), kind: "cron",
    name: job.text || "" };
  const data = loadCronData();
  data.runs = data.runs || [];
  data.runs.push(record);
  data.runs = data.runs.slice(-500);
  saveJson(CRON_FILE, data);
  return record;
}
function cronDue(job, now, when) {
  now = now || Date.now() / 1000;
  when = when instanceof Date ? when : new Date(now * 1000);
  const local = whenInTimezone(when, job.timezone || job.tz);
  const expression = job.expression || job.expr;
  if (expression) {
    const pad = n => String(n).padStart(2, "0");
    const minuteKey = local.getFullYear() + "-" + pad(local.getMonth() + 1) +
      "-" + pad(local.getDate()) + " " + pad(local.getHours()) + ":" +
      pad(local.getMinutes());
    return cronMatches(expression, local) &&
      job.last_run_minute !== minuteKey;
  }
  if (job.every_seconds) {
    const last = job.last_run || job.created_at || now;
    return now - last >= parseFloat(job.every_seconds);
  }
  if (job.every_minutes) {
    const last = job.last_run || job.created_at || now;
    return now - last >= parseFloat(job.every_minutes) * 60;
  }
  if (job.at) {
    const at = String(job.at);
    if (/^\d{4}-\d{2}-\d{2}/.test(at)) {
      const target = Date.parse(at) / 1000;
      return !job.last_run && now >= target;
    }
    const pad = n => String(n).padStart(2, "0");
    const hhmm = pad(local.getHours()) + ":" + pad(local.getMinutes());
    const day = local.getFullYear() + "-" + pad(local.getMonth() + 1) + "-" +
      pad(local.getDate());
    return hhmm === at && job.last_run_day !== day;
  }
  return false;
}
async function checkStreamJob(job) {
  const now = Date.now() / 1000;
  const interval = Math.max(5, Number(job.interval_seconds || 60));
  if (now - Number(job.last_checked || 0) < interval) return null;
  job.last_checked = now;
  let text = "", digest = "";
  try {
    const type = String(job.stream_type || "file").toLowerCase();
    const target = String(job.stream || job.stream_target || "");
    if (type === "command") {
      if (isDangerousCommand(target)) throw new Error("危险命令被拒绝");
      text = await new Promise((resolve, reject) => {
        exec(target, { cwd: WORKSPACE, timeout: 30000,
          maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
          if (err && !stdout) reject(err);
          else resolve(String(stdout || stderr || ""));
        });
      });
    } else if (type === "url") {
      const resp = await httpRequest("GET", target,
        { "User-Agent": "olaagent" }, null, 20000);
      text = resp.body.slice(0, 2 * 1024 * 1024).toString("utf8");
    } else {
      let file = target;
      if (file.startsWith("~/")) file = path.join(USER_HOME, file.slice(2));
      text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
    }
    digest = crypto.createHash("sha256").update(text).digest("hex");
  } catch (e) {
    job.last_error = e.message || String(e);
    await alertFailure("stream 检查失败：" + (job.text || ""),
      e.message || String(e), job.alert_channel || job.alert || "");
    return null;
  }
  if (!job.last_stream_hash) { job.last_stream_hash = digest; return null; }
  if (digest === job.last_stream_hash) return null;
  job.last_stream_hash = digest;
  if (!conditionOk(job.condition_regex, job.condition_script, text)) return null;
  if (deduped(job, digest, now)) return null;
  job.last_fired_hash = digest; job.last_fired_at = now; job.last_run = now;
  const actionType = job.action_type ||
    (job.command ? "command" : job.message ? "message" : "notify");
  const action = job.action || job.command || job.message || job.text || "stream 变化";
  const result = await runAction(actionType, action,
    { stream: job.stream, text: text.slice(0, 2000), changed_at: now },
    "stream-" + job.id, job.alert_channel || job.alert || "");
  return { job_id: job.id, ts: now, ok: result.ok,
    detail: String(result.detail || "").slice(0, 500), kind: "stream",
    name: job.text || "" };
}
function loadAutomationData() {
  const data = loadJson(AUTOMATION_FILE, { watchers: [], runs: [] });
  return data && typeof data === "object" && !Array.isArray(data)
    ? data : { watchers: [], runs: [] };
}
function listWatchers() { return loadAutomationData().watchers || []; }
function addWatcher(name, watcherType, target, opts) {
  if (name && typeof name === "object") {
    opts = name; target = opts.target;
    watcherType = opts.type || opts.watcher_type; name = opts.name;
  }
  opts = opts || {};
  watcherType = String(watcherType || "").trim().toLowerCase();
  if (!["file", "url"].includes(watcherType)) {
    throw new Error("watcher 类型只能是 file 或 url");
  }
  if (!String(target || "").trim()) throw new Error("watcher 目标不能为空");
  const watcher = {
    id: crypto.randomBytes(4).toString("hex"),
    name: String(name || target).slice(0, 80), type: watcherType,
    target: String(target),
    action_type: String(opts.action_type || "notify"),
    action: String(opts.action || "检测到变化：{{target}}"),
    interval_seconds: Math.max(5,
      parseInt(opts.interval_seconds || opts.interval || 60, 10) || 60),
    alert_channel: String(opts.alert_channel || opts.alert || ""),
    alert: String(opts.alert || opts.alert_channel || "") || null,
    enabled: true, created_at: Date.now() / 1000, last_checked: 0,
    last_hash: "", last_status: "", last_error: "",
    condition_regex: String(opts.condition_regex || opts.condition || ""),
    condition_script: String(opts.condition_script || ""),
    dedupe_window_seconds: Number(opts.dedupe_window_seconds || opts.dedupe || 0),
    adaptive: opts.adaptive !== false,
    max_interval_seconds: Number(opts.max_interval_seconds || 3600),
    current_interval: 0, quiet_checks: 0,
    last_fired_hash: "", last_fired_at: 0,
  };
  watcher.current_interval = watcher.interval_seconds;
  const data = loadAutomationData();
  data.watchers = data.watchers || [];
  data.watchers.push(watcher);
  saveJson(AUTOMATION_FILE, data);
  return Object.assign({}, watcher);
}
function removeWatcher(watcherId) {
  const data = loadAutomationData();
  const before = (data.watchers || []).length;
  data.watchers = (data.watchers || []).filter(w => w.id !== watcherId);
  saveJson(AUTOMATION_FILE, data);
  return data.watchers.length !== before;
}
async function watcherSnapshot(watcher) {
  if (watcher.type === "file") {
    let target = String(watcher.target || "");
    if (target === "~") target = USER_HOME;
    else if (target.startsWith("~/") || target.startsWith("~\\")) {
      target = path.join(USER_HOME, target.slice(2));
    }
    if (!fs.existsSync(target)) return ["missing", ""];
    const stat = fs.statSync(target);
    let raw;
    if (stat.isDirectory()) {
      const entries = [];
      const walk = dir => {
        for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
          const full = path.join(dir, entry.name);
          if (entry.isDirectory()) walk(full);
          else if (entry.isFile()) {
            entries.push(path.relative(target, full) + ":" +
              Math.trunc(fs.statSync(full).mtimeMs * 1e6));
          }
        }
      };
      walk(target);
      raw = Buffer.from(entries.sort().join("\n"), "utf8");
    } else {
      raw = stat.size <= 20 * 1024 * 1024 ? fs.readFileSync(target)
        : Buffer.from(stat.size + ":" + Math.trunc(stat.mtimeMs * 1e6));
    }
    return ["exists", crypto.createHash("sha256").update(raw).digest("hex")];
  }
  const resp = await httpRequest("GET", String(watcher.target || ""),
    { "User-Agent": "olaagent" }, null, 20000);
  const body = resp.body.slice(0, 2 * 1024 * 1024);
  return [String(resp.status),
    crypto.createHash("sha256").update(body).digest("hex")];
}
async function checkWatcher(watcher, force) {
  if (typeof watcher === "string") {
    watcher = listWatchers().find(w => w.id === watcher);
    if (!watcher) return null;
    watcher = Object.assign({}, watcher);
  }
  const now = Date.now() / 1000;
  if (!watcher.enabled) return null;
  const effInterval = Number(watcher.current_interval ||
    watcher.interval_seconds || 60);
  if (!force && now - Number(watcher.last_checked || 0) < effInterval) return null;
  let record = null;
  try {
    const [status, digest] = await watcherSnapshot(watcher);
    const changed = !!watcher.last_hash &&
      (digest !== watcher.last_hash || status !== watcher.last_status);
    watcher.last_checked = now;
    watcher.last_hash = digest;
    watcher.last_status = status;
    watcher.last_error = "";
    if (!changed && watcher.adaptive !== false) {
      watcher.quiet_checks = Number(watcher.quiet_checks || 0) + 1;
      const base = Number(watcher.interval_seconds || 60);
      const maxI = Number(watcher.max_interval_seconds || 3600);
      watcher.current_interval = Math.min(maxI,
        Math.round(base * Math.pow(1.5, watcher.quiet_checks)));
    }
    if (changed) {
      watcher.quiet_checks = 0;
      watcher.current_interval = Number(watcher.interval_seconds || 60);
      const snapText = watcher.target + " " + status;
      if (!conditionOk(watcher.condition_regex, watcher.condition_script,
            snapText) || deduped(watcher, digest, now)) {
        const data0 = loadAutomationData();
        for (const item of data0.watchers || []) {
          if (item.id === watcher.id) Object.assign(item, watcher);
        }
        saveJson(AUTOMATION_FILE, data0);
        return null;
      }
      watcher.last_fired_hash = digest; watcher.last_fired_at = now;
      const payload = { watcher: watcher.name, target: watcher.target,
        status, changed_at: now };
      const result = await runAction(watcher.action_type || "notify",
        watcher.action || "", payload, "watcher-" + watcher.id,
        watcher.alert_channel || watcher.alert || "");
      record = { job_id: watcher.id, ts: now, ok: result.ok,
        detail: String(result.detail || "").slice(0, 500),
        kind: "watcher", name: watcher.name || "" };
    }
  } catch (e) {
    watcher.last_checked = now;
    watcher.last_error = e.message || String(e);
    record = { job_id: watcher.id, ts: now, ok: false,
      detail: e.message || String(e), kind: "watcher",
      name: watcher.name || "" };
    await alertFailure("watcher 检查失败：" + watcher.name,
      e.message || String(e), watcher.alert_channel || watcher.alert || "");
  }
  const data = loadAutomationData();
  for (const item of data.watchers || []) {
    if (item.id === watcher.id) Object.assign(item, watcher);
  }
  if (record) {
    data.runs = data.runs || [];
    data.runs.push(record);
    data.runs = data.runs.slice(-500);
  }
  saveJson(AUTOMATION_FILE, data);
  return record;
}
async function triggerHooks(event, payload) {
  const data = loadJson(HOOKS_FILE, { hooks: [] });
  const records = [];
  for (const hook of (data && data.hooks) || []) {
    if (hook.event !== event) continue;
    let action = String(hook.action || ""), actionType;
    if (action.startsWith("command:")) {
      actionType = "command"; action = action.slice(8).trim();
    } else if (action.startsWith("message:")) {
      actionType = "message"; action = action.slice(8).trim();
    } else actionType = hook.action_type || "message";
    const result = await runAction(actionType, action, payload,
      "hook-" + hook.id, hook.alert_channel || hook.alert || "");
    records.push({ id: hook.id, ok: result.ok, detail: result.detail });
  }
  return records;
}
async function handleWebhook(name, body, headers) {
  body = body && typeof body === "object" && !Array.isArray(body)
    ? body : { body };
  const lowerHeaders = {};
  for (const [k, v] of Object.entries(headers || {})) {
    lowerHeaders[String(k).toLowerCase()] = String(v);
  }
  const data = loadJson(WEBHOOKS_FILE, { webhooks: [], events: [] });
  const hook = ((data && data.webhooks) || []).find(h => h.name === name);
  if (!hook) return [404, { ok: false, error: "unknown webhook" }];
  const token = hook.token || "";
  const supplied = lowerHeaders["x-ola-token"] || String(body.token || "");
  if (token && supplied !== token) {
    return [403, { ok: false, error: "webhook token 不对" }];
  }
  data.events = data.events || [];
  data.events.push({ name, body, ts: Date.now() / 1000 });
  data.events = data.events.slice(-500);
  saveJson(WEBHOOKS_FILE, data);
  const result = await runAction(hook.action_type || "notify",
    hook.action || "收到 webhook {{json}}", body, "webhook-" + name,
    hook.alert_channel || hook.alert || "");
  return [result.ok ? 200 : 500,
    { ok: result.ok, webhook: name, detail: result.detail }];
}
async function automationTick(now) {
  now = now || Date.now() / 1000;
  const when = new Date(now * 1000);
  const records = [];
  const data = loadCronData();
  const dueJobs = [];
  for (const job of data.jobs || []) {
    if (!job.enabled) continue;
    let due = false;
    try { due = cronDue(job, now, when); }
    catch (e) {
      job.last_error = e.message;
      await alertFailure("cron 表达式有问题：" + (job.text || ""),
        e.message, job.alert_channel || job.alert || "");
      continue;
    }
    if (due) {
      const pad = n => String(n).padStart(2, "0");
      job.last_run = now;
      job.last_run_day = when.getFullYear() + "-" +
        pad(when.getMonth() + 1) + "-" + pad(when.getDate());
      job.last_run_minute = job.last_run_day + " " + pad(when.getHours()) +
        ":" + pad(when.getMinutes());
      dueJobs.push(Object.assign({}, job));
    }
  }
  for (const job of data.jobs || []) {
    if (job.enabled && (job.trigger_type === "stream" || job.stream)) {
      const rec = await checkStreamJob(job);
      if (rec) records.push(rec);
    }
  }
  saveJson(CRON_FILE, data);
  for (const job of dueJobs) records.push(await runCronJob(job));
  for (const watcher of listWatchers()) {
    const record = await checkWatcher(Object.assign({}, watcher));
    if (record) records.push(record);
  }
  return records;
}

function automationAction(body) {
  const action = String((body && body.action) || "");
  const ident = String((body && body.id) || "");
  try {
    if (action.startsWith("cron-")) {
      const data = loadCronData();
      data.jobs = data.jobs || [];
      if (action === "cron-create") {
        const text = String(body.text || "").trim();
        if (!text) return { ok: false, error: "任务内容不能为空" };
        const expr = String(body.expr || "").trim() || null;
        if (expr) parseCronExpression(expr);
        const every = body.every_minutes ? Number(body.every_minutes) : null;
        const at = String(body.at || "").trim() || null;
        if (!expr && !every && !at)
          return { ok: false, error: "要填 cron 表达式、间隔分钟或每天时间" };
        const message = String(body.message || "").trim() || null;
        const job = { id: crypto.randomBytes(4).toString("hex"), text,
          expr, expression: expr, every_minutes: every, at, message,
          action_type: message ? "message" : "notify",
          action: message || text, enabled: true,
          created_at: Date.now() / 1000, last_run: null };
        data.jobs.push(job); saveJson(CRON_FILE, data);
        return { ok: true, job, message: "定时任务已添加" };
      }
      const job = data.jobs.find(j => String(j.id) === ident);
      if (!job) return { ok: false, error: "没找到这个定时任务" };
      if (action === "cron-toggle") {
        job.enabled = body.enabled != null ? !!body.enabled : !job.enabled;
        saveJson(CRON_FILE, data);
        return { ok: true, job, message: job.enabled ? "已开启" : "已关闭" };
      }
      if (action === "cron-delete") {
        data.jobs = data.jobs.filter(j => String(j.id) !== ident);
        saveJson(CRON_FILE, data);
        return { ok: true, message: "定时任务已删除" };
      }
    }
    if (action === "watcher-delete") {
      const ok = removeWatcher(ident);
      return { ok: !!ok, message: ok ? "监听已删除" : "没找到这个监听" };
    }
    if (action.startsWith("reminder-")) {
      let reminders = loadJson(REMINDERS_FILE, []);
      if (!Array.isArray(reminders)) reminders = [];
      if (action === "reminder-create") {
        const text = String(body.text || "").trim();
        const due = Number(body.due_at || 0);
        if (!text || !due) return { ok: false, error: "提醒内容和时间都要填" };
        const item = { id: crypto.randomBytes(4).toString("hex"), text,
          due_at: due, fired: false, created_at: Date.now() / 1000 };
        reminders.push(item); saveJson(REMINDERS_FILE, reminders);
        return { ok: true, reminder: item, message: "提醒已添加" };
      }
      if (action === "reminder-delete") {
        const before = reminders.length;
        reminders = reminders.filter(r => String(r.id) !== ident);
        saveJson(REMINDERS_FILE, reminders);
        return { ok: reminders.length !== before,
          message: reminders.length !== before ? "提醒已删除" : "没找到这个提醒" };
      }
    }
    return { ok: false, error: "未知自动任务动作" };
  } catch (e) { return { ok: false, error: e.message || String(e) }; }
}
function automationSummary() {
  const cron = loadCronData();
  const automation = loadAutomationData();
  const webhooks = loadJson(WEBHOOKS_FILE, { webhooks: [], events: [] });
  const hooks = loadJson(HOOKS_FILE, { hooks: [] });
  return {
    cron: cron.jobs || [],
    watchers: automation.watchers || [],
    webhooks: ((webhooks && webhooks.webhooks) || []).map(h => {
      const copy = Object.assign({}, h);
      delete copy.token;
      return copy;
    }),
    hooks: (hooks && hooks.hooks) || [],
    dead_letters: (automation.dead_letters || []).slice(-50).reverse(),
    runs: ((cron.runs || []).concat(automation.runs || []))
      .slice(-50).reverse(),
  };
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
// ---------- 电脑操控：文件全盘（与 Python tools/files.py 一致） ----------
const PATH_ALIASES = {
  "桌面": "Desktop", desktop: "Desktop",
  "文档": "Documents", documents: "Documents", "我的文档": "Documents",
  "下载": "Downloads", downloads: "Downloads",
  "图片": "Pictures", pictures: "Pictures",
  "音乐": "Music", music: "Music",
  "视频": "Videos", videos: "Videos", movies: "Movies",
  "主页": "", "主目录": "", home: "", "~": "", workspace: null,
};
const PROTECTED_WRITE = [
  /^[a-z]:\/windows(\/|$)/, /^[a-z]:\/program files( \(x86\))?(\/|$)/,
  /^[a-z]:\/programdata(\/|$)/, /^[a-z]:\/system volume information(\/|$)/,
  /^\/(etc|usr|bin|sbin|boot|sys|proc|dev|system|library)(\/|$)/,
  /^\/applications(\/|$)/,
];
function protectedReason(p, write) {
  const text = String(p).replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
  if (write && PROTECTED_WRITE.some(r => r.test(text))) {
    return "已拦截：" + p + " 是系统目录，往里面写/删东西可能弄坏电脑，" +
      "我不能动它。换个位置（比如桌面或文档）我就帮你弄。";
  }
  const parts = text.split("/").filter(Boolean);
  if (parts.some(seg => [".ssh", ".aws", ".gnupg"].includes(seg))) {
    if (write) return "已拦截：" + p + " 里放着你的密钥，我不能改动或删除里面的东西。";
    if (["id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"]
        .includes(path.basename(text))) {
      return "已拦截：这是私钥文件，出于安全我不能读取它。";
    }
  }
  try {
    if (path.resolve(p) === path.resolve(path.join(APP_HOME, "config.json"))) {
      return "已拦截：config.json 里存着你的 API Key，不能用文件工具读写。" +
        "改配置请用设置页或 olaagent config。";
    }
  } catch (_) {}
  return "";
}
function isWithin(p, root) {
  const rp = path.resolve(p), rr = path.resolve(root);
  return rp === rr || rp.startsWith(rr + path.sep);
}
function resolvePath(raw, write, cfg) {
  cfg = cfg || loadConfig();
  const mode = fileAccessMode(cfg);
  let text = raw === null || raw === undefined ? "" : String(raw).trim();
  if (!text) text = ".";
  text = text.replace(/%([^%]+)%/g, (m, k) => process.env[k] || m)
             .replace(/\$HOME\b/g, USER_HOME);
  const slashed = text.replace(/\\/g, "/");
  let candidate = null, explicitOutside = false;
  const slashIdx = slashed.indexOf("/");
  const first = slashIdx >= 0 ? slashed.slice(0, slashIdx) : slashed;
  const rest = slashIdx >= 0 ? slashed.slice(slashIdx + 1) : "";
  const aliasKey = first.toLowerCase();
  if (slashed === "~" || slashed.startsWith("~/")) {
    candidate = slashed.length > 1 ? path.join(USER_HOME, slashed.slice(2)) : USER_HOME;
    explicitOutside = true;
  } else if (aliasKey in PATH_ALIASES && (rest || slashed.toLowerCase() in PATH_ALIASES)) {
    const target = PATH_ALIASES[aliasKey];
    if (target === null) {
      candidate = rest ? path.join(WORKSPACE, rest) : WORKSPACE;
    } else {
      const base = target ? path.join(USER_HOME, target) : USER_HOME;
      candidate = rest ? path.join(base, rest) : base;
      explicitOutside = true;
    }
  } else if (/^[a-zA-Z]:\//.test(slashed) || slashed.startsWith("//")) {
    if (process.platform !== "win32") {
      const reason = protectedReason(slashed, write);
      if (reason) return [null, reason];
      return [null, "这是 Windows 路径（" + slashed + "），当前电脑不是 Windows，" +
        "没法操作它。给我这台电脑上的路径就行。"];
    }
    candidate = slashed;
    explicitOutside = true;
  } else if (path.isAbsolute(slashed)) {
    candidate = slashed;
    explicitOutside = true;
  } else {
    candidate = path.join(WORKSPACE, slashed);
  }
  const resolved = path.resolve(candidate);
  if (!explicitOutside) {
    if (!isWithin(resolved, WORKSPACE)) {
      return [null, "已拦截：相对路径只能在 workspace 里，" +
        "想操作桌面等位置请写「桌面/名字」或完整路径。"];
    }
  } else if (mode === "sandbox" && !isWithin(resolved, WORKSPACE)) {
    return [null, "已拦截：当前文件权限是「只在 workspace 里」，不能访问 " +
      resolved + "。想让我操作桌面等位置，在仪表盘「电脑」页把权限改成" +
      "「我的用户目录」，或运行 olaagent config set file_access=home。"];
  } else if (mode === "home" && !isWithin(resolved, USER_HOME) &&
             !isWithin(resolved, WORKSPACE)) {
    return [null, "已拦截：当前文件权限是「我的用户目录」，" + resolved +
      " 在你的用户目录之外。确实要操作全盘，在仪表盘「电脑」页把权限改成" +
      "「全盘」，或运行 olaagent config set file_access=full。"];
  }
  const reason = protectedReason(resolved, write);
  if (reason) return [null, reason];
  return [resolved, ""];
}
function sandboxPath(rel) {
  const [p] = resolvePath(rel, false, { file_access: "sandbox" });
  return p;
}
const BLOCKED = "已拦截：这个路径在智能体的 workspace 文件夹之外，出于安全不能访问。";
function fmtSize(n) {
  for (const unit of ["字节", "KB", "MB", "GB"]) {
    if (n < 1024 || unit === "GB") {
      return (unit === "字节" ? n : Math.round(n * 10) / 10) + " " + unit;
    }
    n = n / 1024;
  }
}
function toolListFiles(args, cfg) {
  const [p, err] = resolvePath(args.path === undefined ? "." : args.path, false, cfg);
  if (!p) return err;
  if (!fs.existsSync(p)) return "文件夹不存在：" + p;
  const st = fs.statSync(p);
  if (st.isFile()) return "这是一个文件：" + p + "（" + fmtSize(st.size) + "）";
  let children;
  try {
    children = fs.readdirSync(p).map(name => {
      const full = path.join(p, name);
      let isDir = false, size = 0;
      try { const s = fs.statSync(full); isDir = s.isDirectory(); size = s.size; } catch (_) {}
      return { name, isDir, size };
    }).sort((a, b) => (a.isDir === b.isDir
      ? a.name.toLowerCase().localeCompare(b.name.toLowerCase())
      : a.isDir ? -1 : 1));
  } catch (_) { return "没有权限打开这个文件夹：" + p; }
  const items = children.slice(0, 200).map(c =>
    "- [" + (c.isDir ? "文件夹" : "文件") + "] " + c.name +
    (c.isDir ? "" : "，" + fmtSize(c.size)));
  return p + " 里有 " + children.length + " 项：\n" +
    (items.length ? items.join("\n") : "（空文件夹）");
}
function toolReadFile(args, cfg) {
  const [p, err] = resolvePath(args.path || "", false, cfg);
  if (!p) return err;
  if (!fs.existsSync(p) || !fs.statSync(p).isFile()) return "文件不存在：" + p;
  return fs.readFileSync(p).slice(0, 200000).toString("utf8");
}
function toolWriteFile(args, cfg) {
  const [p, err] = resolvePath(args.path || "", true, cfg);
  if (!p) return err;
  const content = String(args.content === undefined ? "" : args.content);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, content, "utf8");
  logComputerAction("write_file", "写入文件 " + p);
  return "已写入文件 " + p + "（" + content.length + " 个字符）";
}
function toolMakeFolder(args, cfg) {
  const [p, err] = resolvePath(args.path || "", true, cfg);
  if (!p) return err;
  if (fs.existsSync(p)) {
    return fs.statSync(p).isDirectory()
      ? "文件夹已经在了：" + p
      : "这个位置已经有一个同名文件，不能建文件夹：" + p;
  }
  fs.mkdirSync(p, { recursive: true });
  logComputerAction("make_folder", "新建文件夹 " + p);
  return "已建好文件夹：" + p;
}
function destPath(args, cfg) {
  return resolvePath(args.dest || args.destination || args.to || "", true, cfg);
}
function toolMoveFile(args, cfg) {
  const [src, err] = resolvePath(args.path || "", true, cfg);
  if (!src) return err;
  let [dest, derr] = destPath(args, cfg);
  if (!dest) return derr;
  if (!fs.existsSync(src)) return "要移动的东西不存在：" + src;
  if (fs.existsSync(dest) && fs.statSync(dest).isDirectory()) {
    dest = path.join(dest, path.basename(src));
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  try { fs.renameSync(src, dest); }
  catch (_) { fs.cpSync(src, dest, { recursive: true }); fs.rmSync(src, { recursive: true, force: true }); }
  logComputerAction("move_file", "移动 " + src + " → " + dest);
  return "已移动：" + src + " → " + dest;
}
function toolCopyFile(args, cfg) {
  const [src, err] = resolvePath(args.path || "", false, cfg);
  if (!src) return err;
  let [dest, derr] = destPath(args, cfg);
  if (!dest) return derr;
  if (!fs.existsSync(src)) return "要复制的东西不存在：" + src;
  if (fs.existsSync(dest) && fs.statSync(dest).isDirectory()) {
    dest = path.join(dest, path.basename(src));
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.cpSync(src, dest, { recursive: true });
  logComputerAction("copy_file", "复制 " + src + " → " + dest);
  return "已复制：" + src + " → " + dest;
}
function sendToRecycleBin(p) {
  const { execFileSync } = require("child_process");
  try {
    if (process.platform === "win32") {
      const kind = fs.statSync(p).isDirectory() ? "Directory" : "File";
      execFileSync("powershell", ["-NoProfile", "-Command",
        "Add-Type -AssemblyName Microsoft.VisualBasic; " +
        "[Microsoft.VisualBasic.FileIO.FileSystem]::Delete" + kind +
        "('" + p.replace(/'/g, "''") + "','OnlyErrorDialogs','SendToRecycleBin')"],
        { timeout: 30000 });
      return true;
    }
    if (process.platform === "darwin") {
      execFileSync("osascript", ["-e",
        'tell application "Finder" to delete POSIX file "' +
        p.replace(/"/g, '\\"') + '"'], { timeout: 30000 });
      return true;
    }
    for (const cmd of [["gio", "trash", p], ["trash-put", p]]) {
      try { execFileSync(cmd[0], cmd.slice(1), { timeout: 30000 }); return true; }
      catch (_) {}
    }
    const trash = path.join(USER_HOME, ".local", "share", "Trash", "files");
    fs.mkdirSync(trash, { recursive: true });
    let dest = path.join(trash, path.basename(p));
    if (fs.existsSync(dest)) {
      dest = path.join(trash, path.basename(p) + "-" + Math.floor(Date.now() / 1000));
    }
    fs.renameSync(p, dest);
    return true;
  } catch (_) { return false; }
}
function toolDeleteFile(args, cfg) {
  const [p, err] = resolvePath(args.path || "", true, cfg);
  if (!p) return err;
  if (!fs.existsSync(p)) return "要删除的东西不存在：" + p;
  if (args.permanent) {
    fs.rmSync(p, { recursive: true, force: true });
    logComputerAction("delete_file", "永久删除 " + p);
    return "已永久删除：" + p + "（主人已确认，找不回来了）";
  }
  if (sendToRecycleBin(p)) {
    logComputerAction("delete_file", "删除到回收站 " + p);
    return "已把 " + p + " 放进回收站，后悔了还能在回收站里恢复。";
  }
  return "没能放进回收站，所以我没有删除 " + p +
    "。你可以让我永久删除（我会先请你确认），或自己手动删。";
}
function toolSearchFiles(args, cfg) {
  const [root, err] = resolvePath(args.path || "主页", false, cfg);
  if (!root) return err;
  const keyword = String(args.keyword || args.query || "").trim();
  const contentKw = String(args.content || "").trim();
  if (!keyword && !contentKw) {
    return "没说要搜什么。给 keyword（文件名关键词）或 content（文件内容关键词）。";
  }
  if (!fs.existsSync(root)) return "搜索范围不存在：" + root;
  const hits = [];
  let scanned = 0;
  const skip = new Set([".git", "node_modules", "__pycache__", "AppData"]);
  const walk = dir => {
    if (hits.length >= 50 || scanned > 20000) return;
    let entries = [];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (_) { return; }
    for (const e of entries) {
      if (hits.length >= 50 || scanned > 20000) return;
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (!skip.has(e.name)) walk(full); continue; }
      scanned++;
      if (keyword && !e.name.toLowerCase().includes(keyword.toLowerCase())) continue;
      if (contentKw) {
        try {
          if (fs.statSync(full).size > 2000000) continue;
          const text = fs.readFileSync(full, "utf8");
          if (!text.toLowerCase().includes(contentKw.toLowerCase())) continue;
        } catch (_) { continue; }
      }
      hits.push(full);
    }
  };
  walk(root);
  logComputerAction("search_files",
    "在 " + root + " 搜「" + (keyword || contentKw) + "」找到 " + hits.length + " 个");
  if (!hits.length) {
    return "在 " + root + " 里没搜到符合「" + (keyword || contentKw) +
      "」的文件（扫了 " + scanned + " 个文件）。";
  }
  return "找到 " + hits.length + " 个：\n" + hits.map(h => "- " + h).join("\n");
}
function toolOpenFile(args, cfg) {
  const [p, err] = resolvePath(args.path || "", false, cfg);
  if (!p) return err;
  if (!fs.existsSync(p)) {
    return "要打开的东西不存在：" + p + "，不会去桌面上瞎找图标。";
  }
  const paused = pausedMessage();
  if (paused) return paused;
  takeoverStep("按路径直达打开：" + p);
  try {
    const isDir = fs.statSync(p).isDirectory();
    let command;
    if (process.platform === "win32" && isDir) command = ["explorer.exe", p];
    else if (process.platform === "win32") command = ["cmd", "/c", "start", "", p];
    else if (process.platform === "darwin") command = ["open", p];
    else command = ["xdg-open", p];
    const proc = spawn(command[0], command.slice(1),
      { detached: true, stdio: "ignore" });
    proc.on("error", () => {});
    proc.unref();
  } catch (e) {
    return "打开失败：" + p + "（" + e.message +
      "）。可能是没有图形界面，或没装能打开它的程序。";
  }
  logComputerAction("open_file", "打开 " + p);
  return "已按路径直达打开：" + p;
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
async function toolFetchUrl(args, cfg) {
  cfg = cfg || loadConfig();
  const url = String(args.url || "").trim();
  if (!/^https?:\/\//.test(url)) return "只支持 http/https 网址。";
  if (!egressAllowed(url, cfg)) return egressError(url);
  const maxChars = Math.max(500, Math.min(50000,
    parseInt(args.max_chars, 10) || 8000));
  try {
    const resp = await httpRequest("GET", url, { "User-Agent": "OlaAgent/1.0" }, null, 15000);
    let text = resp.body.slice(0, 500000).toString("utf8");
    const head = text.slice(0, 5000).toLowerCase();
    if (head.includes("<html") || head.includes("<body")) text = htmlToText(text);
    return text ? text.slice(0, maxChars) : "（网页没有可读文本）";
  } catch (e) { return "抓取网页失败：" + e.message; }
}
function _htmlUnescape(t) {
  return String(t || "").replace(/&amp;/g, "&").replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'")
    .replace(/&nbsp;/g, " ");
}
function parseDuckduckgoHtml(html, limit) {
  limit = limit || 8;
  const results = [];
  const text = String(html || "");
  const linkRe = /<a[^>]+class="[^"]*(?:result__a|result-link)[^"]*"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi;
  const snipRe = /class="[^"]*(?:result__snippet|result-snippet)[^"]*"[^>]*>([\s\S]*?)<\/(?:a|td|div)>/gi;
  const snippets = [];
  let sm;
  while ((sm = snipRe.exec(text)) !== null) {
    snippets.push(_htmlUnescape(sm[1].replace(/<[^>]+>/g, "")).trim());
  }
  let m, i = 0;
  while ((m = linkRe.exec(text)) !== null && results.length < limit) {
    let url = _htmlUnescape(m[1]);
    const uddg = url.match(/[?&]uddg=([^&]+)/);
    if (uddg) { try { url = decodeURIComponent(uddg[1]); } catch (_) {} }
    if (url.startsWith("//")) url = "https:" + url;
    const title = _htmlUnescape(m[2].replace(/<[^>]+>/g, "")).trim();
    if (title && /^https?:/.test(url)) {
      results.push({ title, url, snippet: snippets[i] || "" });
    }
    i++;
  }
  return results;
}
async function webSearch(query, limit, cfg) {
  cfg = cfg || loadConfig();
  query = String(query || "").trim();
  limit = Math.max(1, Math.min(20, parseInt(limit, 10) || 8));
  if (!query) return { ok: false, error: "搜索词不能为空", results: [] };
  const provider = String(cfg.search_provider || "duckduckgo").toLowerCase();
  try {
    if (provider === "duckduckgo" || provider === "ddg" || provider === "free") {
      const url = "https://lite.duckduckgo.com/lite/?q=" +
        encodeURIComponent(query);
      if (!egressAllowed(url, cfg)) return { ok: false, error: egressError(url), results: [] };
      const resp = await httpRequest("GET", url,
        { "User-Agent": "Mozilla/5.0 olaagent" }, null, 20000);
      const results = parseDuckduckgoHtml(resp.body.toString("utf8"), limit);
      return { ok: results.length > 0, provider, results,
        error: results.length ? "" : "免费搜索没返回结果，换个词或配 Brave/Tavily Key" };
    }
    const key = cfg.search_api_key || "";
    if (!key) return { ok: false, provider, results: [],
      error: provider + " 搜索需要 API Key：config set search_api_key=<Key>，或 search_provider 改 duckduckgo 用免费源" };
    if (provider === "brave") {
      const url = "https://api.search.brave.com/res/v1/web/search?q=" +
        encodeURIComponent(query) + "&count=" + limit;
      if (!egressAllowed(url, cfg)) return { ok: false, error: egressError(url), results: [] };
      const data = await getJson(url, { "X-Subscription-Token": key,
        Accept: "application/json" }, 20000);
      const results = (((data.web || {}).results) || []).map(r => ({
        title: r.title || "", url: r.url || "", snippet: r.description || "" }));
      return { ok: true, provider, results };
    }
    if (provider === "tavily") {
      const url = "https://api.tavily.com/search";
      if (!egressAllowed(url, cfg)) return { ok: false, error: egressError(url), results: [] };
      const data = await postJson(url, { api_key: key, query,
        max_results: limit });
      const results = (data.results || []).map(r => ({
        title: r.title || "", url: r.url || "", snippet: r.content || "" }));
      return { ok: true, provider, results };
    }
    if (provider === "serpapi") {
      const url = "https://serpapi.com/search.json?engine=google&q=" +
        encodeURIComponent(query) + "&num=" + limit + "&api_key=" +
        encodeURIComponent(key);
      if (!egressAllowed(url, cfg)) return { ok: false, error: egressError(url), results: [] };
      const data = await getJson(url, null, 20000);
      const results = (data.organic_results || []).map(r => ({
        title: r.title || "", url: r.link || "", snippet: r.snippet || "" }));
      return { ok: true, provider, results };
    }
    if (provider === "custom") {
      const base = String(cfg.search_base_url || "").replace(/\/+$/, "");
      if (!base) return { ok: false, provider, results: [],
        error: "自定义搜索要先配 search_base_url" };
      const url = base + "?q=" + encodeURIComponent(query);
      if (!egressAllowed(url, cfg)) return { ok: false, error: egressError(url), results: [] };
      const data = await getJson(url, { Authorization: "Bearer " + key }, 20000);
      const raw = data.results || data.items || [];
      const results = raw.slice(0, limit).map(r => ({
        title: r.title || "", url: r.url || r.link || "",
        snippet: r.snippet || r.description || r.content || "" }));
      return { ok: true, provider, results };
    }
    return { ok: false, provider, results: [],
      error: "不认识的搜索源：" + provider + "（可选 duckduckgo/brave/tavily/serpapi/custom）" };
  } catch (e) {
    return { ok: false, provider, results: [], error: "搜索失败：" + e.message };
  }
}
async function toolWebSearch(args, cfg) {
  const out = await webSearch(args.query || "", args.limit, cfg);
  if (!out.results.length) return out.error || "没搜到结果。";
  return out.results.map((r, i) => (i + 1) + ". " + r.title + "\n   " +
    r.url + (r.snippet ? "\n   " + r.snippet.slice(0, 200) : "")).join("\n");
}
// ---------- 媒体生成（图像 / TTS / 语音消息） ----------
function _mediaBase(cfg, specific) {
  return String(cfg[specific] || cfg.base_url || "https://api.openai.com/v1")
    .replace(/\/+$/, "");
}
function _mediaKey(cfg, specific) { return cfg[specific] || cfg.api_key || ""; }
async function _postJsonRaw(url, payload, headers, timeoutMs) {
  const body = Buffer.from(JSON.stringify(payload), "utf8");
  const resp = await httpRequest("POST", url, Object.assign(
    { "Content-Type": "application/json", "Content-Length": body.length },
    headers || {}), body, timeoutMs || 120000);
  return resp;
}
async function toolGenerateImage(args, cfg) {
  cfg = cfg || loadConfig();
  const prompt = String(args.prompt || "").trim();
  if (!prompt) return "图像描述不能为空。";
  const key = _mediaKey(cfg, "image_api_key");
  if (!key) return "还没配图像生成的 Key：在设置里填 image_api_key（或先配好主 API Key），模型 image_model 默认 dall-e-3。";
  const base = _mediaBase(cfg, "image_base_url");
  const url = base + "/images/generations";
  if (!egressAllowed(url, cfg)) return egressError(url);
  try {
    const resp = await _postJsonRaw(url, {
      model: args.model || cfg.image_model || "dall-e-3", prompt,
      size: args.size || cfg.image_size || "1024x1024", n: 1,
      response_format: "b64_json" },
      { Authorization: "Bearer " + key });
    const data = JSON.parse(resp.body.toString("utf8") || "{}");
    const item = (data.data || [])[0] || {};
    const dir = path.join(WORKSPACE, "images");
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, "image-" + Date.now() + ".png");
    if (item.b64_json) fs.writeFileSync(file, Buffer.from(item.b64_json, "base64"));
    else if (item.url) {
      const dl = await httpRequest("GET", item.url, {}, null, 60000);
      fs.writeFileSync(file, dl.body);
    } else return "图像接口没返回图片：" + JSON.stringify(data).slice(0, 300);
    logComputerAction("generate_image", "生成图片 " + file);
    return "已生成图片：" + file;
  } catch (e) { return "图像生成失败：" + e.message; }
}
async function toolTextToSpeech(args, cfg) {
  cfg = cfg || loadConfig();
  const text = String(args.text || "").trim();
  if (!text) return "要朗读的文字不能为空。";
  if ((cfg.tts_provider || "browser") === "browser" && !cfg.tts_api_key) {
    return "当前是浏览器朗读模式，在仪表盘聊天里点朗读即可；要生成语音文件请配 tts_api_key（OpenAI 兼容 /audio/speech）。";
  }
  const key = _mediaKey(cfg, "tts_api_key");
  if (!key) return "还没配 TTS Key：在设置里填 tts_api_key。";
  const url = _mediaBase(cfg, "tts_base_url") + "/audio/speech";
  if (!egressAllowed(url, cfg)) return egressError(url);
  try {
    const resp = await _postJsonRaw(url, {
      model: args.model || cfg.tts_model || "tts-1",
      voice: args.voice || cfg.tts_voice || "alloy", input: text },
      { Authorization: "Bearer " + key });
    if (resp.status < 200 || resp.status >= 300) {
      return "TTS 接口返回 " + resp.status + "：" +
        resp.body.toString("utf8").slice(0, 200);
    }
    const dir = path.join(WORKSPACE, "audio");
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, "voice-" + Date.now() + ".mp3");
    fs.writeFileSync(file, resp.body);
    return "已生成语音：" + file;
  } catch (e) { return "语音合成失败：" + e.message; }
}
async function toolSendVoiceMessage(args, cfg) {
  cfg = cfg || loadConfig();
  let file = String(args.path || args.file || "");
  if (!file || !fs.existsSync(file)) {
    const made = await toolTextToSpeech(args, cfg);
    const m = made.match(/已生成语音：(.+)$/);
    if (!m) return made;
    file = m[1].trim();
  }
  const channel = String(args.channel || "").toLowerCase();
  try {
    if (channel === "telegram" || (!channel && cfg.telegram_bot_token)) {
      const chatId = args.chat_id || (cfg.telegram_allowed_chats || [])[0];
      if (!chatId) return "Telegram 语音要给 chat_id（或先配对白名单）。";
      await telegramSendVoice(cfg, chatId, file, args.caption || "");
      return "语音已发到 Telegram：" + file;
    }
    if (cfg.feishu_app_id && args.chat_id) {
      await feishuSendFile(cfg, args.chat_id, file);
      return "语音文件已发到飞书：" + file;
    }
    return "语音已生成在 " + file + "；发到通道需配 Telegram（chat_id）或飞书机器人（chat_id）。";
  } catch (e) { return "发语音失败：" + e.message; }
}
// ---------- docx/xlsx（零依赖 zip+XML） ----------
const _CRC_TABLE = (() => {
  const table = [];
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table.push(c >>> 0);
  }
  return table;
})();
function _crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = _CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function zipWrite(file, entries) {
  const locals = [], centrals = [];
  let offset = 0;
  for (const [name, content] of entries) {
    const data = Buffer.isBuffer(content) ? content : Buffer.from(content, "utf8");
    const compressed = zlib.deflateRawSync(data);
    const nameBuf = Buffer.from(name, "utf8");
    const crc = _crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6); local.writeUInt16LE(8, 8);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(compressed.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    locals.push(local, nameBuf, compressed);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6); central.writeUInt16LE(0x0800, 8);
    central.writeUInt16LE(8, 10); central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(compressed.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, nameBuf);
    offset += local.length + nameBuf.length + compressed.length;
  }
  const centralBuf = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8); end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralBuf.length, 12); end.writeUInt32LE(offset, 16);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, Buffer.concat(locals.concat([centralBuf, end])));
}
function zipRead(file) {
  const buf = fs.readFileSync(file);
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("不是有效的 docx/xlsx（zip 结构不对）");
  const count = buf.readUInt16LE(eocd + 10);
  let pos = buf.readUInt32LE(eocd + 16);
  const out = {};
  for (let n = 0; n < count; n++) {
    if (buf.readUInt32LE(pos) !== 0x02014b50) break;
    const method = buf.readUInt16LE(pos + 10);
    const compSize = buf.readUInt32LE(pos + 20);
    const nameLen = buf.readUInt16LE(pos + 28);
    const extraLen = buf.readUInt16LE(pos + 30);
    const commentLen = buf.readUInt16LE(pos + 32);
    const localOff = buf.readUInt32LE(pos + 42);
    const name = buf.slice(pos + 46, pos + 46 + nameLen).toString("utf8");
    const lNameLen = buf.readUInt16LE(localOff + 26);
    const lExtraLen = buf.readUInt16LE(localOff + 28);
    const dataStart = localOff + 30 + lNameLen + lExtraLen;
    const comp = buf.slice(dataStart, dataStart + compSize);
    out[name] = method === 8 ? zlib.inflateRawSync(comp) : comp;
    pos += 46 + nameLen + extraLen + commentLen;
  }
  return out;
}
function _xmlEscape(t) {
  return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function readDocx(file) {
  const entries = zipRead(file);
  const xml = (entries["word/document.xml"] || Buffer.alloc(0)).toString("utf8");
  const paras = [];
  for (const pm of xml.matchAll(/<w:p[\s>][\s\S]*?<\/w:p>/g)) {
    const texts = [];
    for (const tm of pm[0].matchAll(/<w:t[^>]*>([\s\S]*?)<\/w:t>/g)) {
      texts.push(_htmlUnescape(tm[1]));
    }
    paras.push(texts.join(""));
  }
  return paras.join("\n");
}
function writeDocx(file, text) {
  const paras = String(text || "").split("\n").map(line =>
    "<w:p><w:r><w:t xml:space=\"preserve\">" + _xmlEscape(line) +
    "</w:t></w:r></w:p>").join("");
  zipWrite(file, [
    ["[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'],
    ["_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'],
    ["word/document.xml", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
      "<w:body>" + paras + "</w:body></w:document>"],
  ]);
  return file;
}
function _colLetters(idx) {
  let out = "";
  idx += 1;
  while (idx > 0) { const r = (idx - 1) % 26; out = String.fromCharCode(65 + r) + out; idx = Math.floor((idx - 1) / 26); }
  return out;
}
function _colIndex(letters) {
  let n = 0;
  for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n - 1;
}
function writeXlsx(file, rows) {
  rows = Array.isArray(rows) ? rows : [];
  const sheetRows = rows.map((row, ri) => {
    const cells = (Array.isArray(row) ? row : [row]).map((v, ci) => {
      const ref = _colLetters(ci) + (ri + 1);
      if (typeof v === "number" && isFinite(v)) {
        return '<c r="' + ref + '"><v>' + v + "</v></c>";
      }
      return '<c r="' + ref + '" t="inlineStr"><is><t>' +
        _xmlEscape(v === null || v === undefined ? "" : v) + "</t></is></c>";
    }).join("");
    return '<row r="' + (ri + 1) + '">' + cells + "</row>";
  }).join("");
  zipWrite(file, [
    ["[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'],
    ["_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'],
    ["xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' +
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
      '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'],
    ["xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'],
    ["xl/worksheets/sheet1.xml", '<?xml version="1.0" encoding="UTF-8"?>' +
      '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
      "<sheetData>" + sheetRows + "</sheetData></worksheet>"],
  ]);
  return file;
}
function readXlsx(file) {
  const entries = zipRead(file);
  const shared = [];
  const ssXml = (entries["xl/sharedStrings.xml"] || Buffer.alloc(0)).toString("utf8");
  for (const sim of ssXml.matchAll(/<si>([\s\S]*?)<\/si>/g)) {
    const texts = [];
    for (const tm of sim[1].matchAll(/<t[^>]*>([\s\S]*?)<\/t>/g)) texts.push(_htmlUnescape(tm[1]));
    shared.push(texts.join(""));
  }
  const xml = (entries["xl/worksheets/sheet1.xml"] || Buffer.alloc(0)).toString("utf8");
  const rows = [];
  for (const rm of xml.matchAll(/<row[^>]*>([\s\S]*?)<\/row>/g)) {
    const row = [];
    for (const cm of rm[1].matchAll(/<c\s+([^>]*)>([\s\S]*?)<\/c>/g)) {
      const attrs = cm[1], inner = cm[2];
      const refM = attrs.match(/r="([A-Z]+)\d+"/);
      const idx = refM ? _colIndex(refM[1]) : row.length;
      while (row.length < idx) row.push("");
      let value = "";
      const isM = inner.match(/<is>[\s\S]*?<t[^>]*>([\s\S]*?)<\/t>/);
      const vM = inner.match(/<v>([\s\S]*?)<\/v>/);
      if (isM) value = _htmlUnescape(isM[1]);
      else if (vM) {
        value = /t="s"/.test(attrs) ? (shared[parseInt(vM[1], 10)] || "")
          : (isNaN(Number(vM[1])) ? _htmlUnescape(vM[1]) : Number(vM[1]));
      }
      row[idx] = value;
    }
    rows.push(row);
  }
  return { Sheet1: rows };
}
function toolReadDocument(args, cfg) {
  const [p, err] = resolvePath(args.path || "", false, cfg);
  if (!p) return err;
  if (!fs.existsSync(p)) return "文件不存在：" + p;
  try {
    if (/\.docx$/i.test(p)) return readDocx(p) || "（空文档）";
    if (/\.xlsx$/i.test(p)) {
      const data = readXlsx(p);
      return Object.entries(data).map(([name, rows]) => "[" + name + "]\n" +
        rows.map(r => r.join("\t")).join("\n")).join("\n");
    }
    return "只支持 .docx / .xlsx，文本文件用 read_file。";
  } catch (e) { return "读取文档失败：" + e.message; }
}
function toolWriteDocument(args, cfg) {
  const [p, err] = resolvePath(args.path || "", true, cfg);
  if (!p) return err;
  try {
    if (/\.docx$/i.test(p)) { writeDocx(p, args.text || args.content || ""); }
    else if (/\.xlsx$/i.test(p)) {
      let rows = args.rows;
      if (!Array.isArray(rows) && typeof args.text === "string") {
        rows = args.text.split("\n").map(l => l.split(/\t|,/));
      }
      writeXlsx(p, rows || []);
    } else return "只支持写 .docx / .xlsx。";
    logComputerAction("write_document", "写入文档 " + p);
    return "已写入文档：" + p;
  } catch (e) { return "写入文档失败：" + e.message; }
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

// ---------- 电脑操控：命令 / 进程 / 桌面 / 自我更新（与 Python 版一致） ----------
const BACKGROUND_PROCS = new Map();
function killProcessTree(proc) {
  const pid = proc && typeof proc === "object" ? proc.pid : proc;
  if (!pid || pid <= 1 || pid === process.pid) return false;
  try {
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], { timeout: 10000 });
    } else {
      try { process.kill(-pid, "SIGTERM"); } catch (_) {
        try { process.kill(pid, "SIGTERM"); } catch (_) {}
      }
      setTimeout(() => {
        try { process.kill(-pid, "SIGKILL"); } catch (_) {
          try { process.kill(pid, "SIGKILL"); } catch (_) {}
        }
      }, 1500).unref();
    }
  } catch (_) { return false; }
  return true;
}
function toolRunCommand(args, cfg) {
  return new Promise(resolve => {
    const command = String(args.command || "").trim();
    if (!command) { resolve("命令是空的。"); return; }
    let cwd = WORKSPACE;
    if (args.cwd) {
      const [p, err] = resolvePath(args.cwd, false, cfg);
      if (!p) { resolve(err); return; }
      if (!fs.existsSync(p) || !fs.statSync(p).isDirectory()) {
        resolve("工作目录不存在：" + p); return;
      }
      cwd = p;
    }
    let timeout = parseFloat(args.timeout || 60);
    if (isNaN(timeout)) timeout = 60;
    timeout = Math.max(1, Math.min(timeout, 600));
    const { spawn } = require("child_process");
    if (args.background) {
      try {
        const proc = spawn(command, { shell: true, cwd, detached: true,
          stdio: "ignore" });
        proc.unref();
        BACKGROUND_PROCS.set(proc.pid,
          { command, started_at: Date.now() / 1000, proc });
        logComputerAction("run_command",
          "后台运行命令：" + command.slice(0, 120) + "（pid " + proc.pid + "）");
        resolve("已在后台启动（进程号 pid " + proc.pid + "）：" + command +
          "\n用 list_processes 看它还在不在，kill_process 可以结束它。");
      } catch (e) { resolve("后台启动失败：" + e.message); }
      return;
    }
    // 前台命令 spawn + 轮询取消：主人点停止立刻杀进程树
    const proc = spawn(command, { shell: true, cwd,
      detached: process.platform !== "win32" });
    if (cfg && cfg._register_proc) { try { cfg._register_proc(proc); } catch (_) {} }
    let stdout = "", stderr = "", settled = false;
    const finish = (text) => {
      if (settled) return; settled = true;
      clearInterval(poll);
      if (cfg && cfg._unregister_proc) { try { cfg._unregister_proc(proc); } catch (_) {} }
      resolve(text);
    };
    proc.stdout.on("data", d => { if (stdout.length < 4194304) stdout += d; });
    proc.stderr.on("data", d => { if (stderr.length < 4194304) stderr += d; });
    const deadline = Date.now() + timeout * 1000;
    const poll = setInterval(() => {
      if (cfg && cfg._should_cancel && cfg._should_cancel()) {
        killProcessTree(proc);
        logComputerAction("run_command", "主人停止，命令已终止：" + command.slice(0, 160), false);
        finish("主人点了停止，这条命令已被终止，没有继续执行。");
      } else if (Date.now() >= deadline) {
        killProcessTree(proc);
        logComputerAction("run_command", "运行命令超时：" + command.slice(0, 160), false);
        finish("命令超时（超过 " + timeout + " 秒）已停止。需要跑更久就把 " +
          "timeout 设大（上限 600 秒），或用 background=true 后台运行。");
      }
    }, 150);
    proc.on("error", e => finish("命令执行失败：" + e.message));
    proc.on("close", code => {
      if (cfg && cfg._should_cancel && cfg._should_cancel()) {
        finish("主人点了停止，这条命令已被终止，没有继续执行。");
        return;
      }
      let result = (stdout +
        (stderr.trim() ? "\n[错误输出]\n" + stderr : "")).trim();
      if (code) result += "\n[退出码 " + code + "]";
      logComputerAction("run_command", "运行命令：" + command.slice(0, 160), !code);
      finish((result || "（命令执行完了，没有输出）").slice(0, 8000));
    });
  });
}
function toolListProcesses(args) {
  const keyword = String(args.keyword || "").trim().toLowerCase();
  const lines = [];
  for (const [pid, info] of BACKGROUND_PROCS) {
    const running = info.proc.exitCode === null && !info.proc.killed;
    lines.push("- [我后台启动的] pid " + pid + " " +
      (running ? "运行中" : "已结束") + "：" + info.command.slice(0, 120));
  }
  const { execFileSync } = require("child_process");
  try {
    let parsed = [];
    if (process.platform === "win32") {
      const out = execFileSync("tasklist", ["/fo", "csv", "/nh"],
        { timeout: 20000 }).toString("utf8");
      for (const row of out.split("\n")) {
        const parts = row.split('","').map(c => c.replace(/^"|"$/g, "").trim());
        if (parts.length >= 2) parsed.push([parts[0], parts[1]]);
      }
    } else {
      const out = execFileSync("ps", ["-eo", "pid,comm"],
        { timeout: 20000 }).toString("utf8");
      for (const row of out.split("\n").slice(1)) {
        const m = row.trim().match(/^(\d+)\s+(.+)$/);
        if (m) parsed.push([m[2], m[1]]);
      }
    }
    let shown = 0;
    for (const [name, pid] of parsed) {
      if (keyword && !name.toLowerCase().includes(keyword)) continue;
      lines.push("- pid " + pid + " " + name);
      if (++shown >= 80) { lines.push("…（还有更多，用 keyword 缩小范围）"); break; }
    }
  } catch (e) {
    lines.push("（系统进程列表读取失败：" + e.message + "）");
  }
  return lines.length ? lines.join("\n") : "没有找到进程。";
}
function toolKillProcess(args) {
  const pid = parseInt(args.pid, 10);
  if (isNaN(pid)) return "没说要结束哪个进程（给 pid 数字，先用 list_processes 查）。";
  if (pid <= 1 || pid === process.pid) {
    return "已拦截：不能结束系统关键进程或我自己（pid " + pid + "）。";
  }
  const info = BACKGROUND_PROCS.get(pid);
  BACKGROUND_PROCS.delete(pid);
  try {
    if (info && info.proc.exitCode === null) info.proc.kill();
    else process.kill(pid, "SIGTERM");
  } catch (e) {
    if (e.code === "ESRCH") return "进程 " + pid + " 已经不在了。";
    if (e.code === "EPERM") return "没有权限结束进程 " + pid + "（可能是系统进程）。";
    return "结束进程失败：" + e.message;
  }
  logComputerAction("kill_process", "结束进程 pid " + pid);
  return "已结束进程 pid " + pid + "。";
}

const IS_WIN = process.platform === "win32";
const IS_MAC = process.platform === "darwin";
function hasDisplay() {
  return IS_WIN || IS_MAC || !!(process.env.DISPLAY || process.env.WAYLAND_DISPLAY);
}
function noGui(what) {
  return "现在没有可用的图形桌面，" + what + "做不了。常见原因：在服务器/远程" +
    "无桌面环境里运行，或还没登录桌面。请在你自己的电脑桌面上运行 olaagent，" +
    "或先用文件/命令工具完成同样的事。";
}
function runSync(cmd, argv, timeout) {
  const { execFileSync } = require("child_process");
  try {
    const out = execFileSync(cmd, argv, { timeout: timeout || 30000 });
    return [0, out.toString("utf8").trim(), ""];
  } catch (e) {
    return [e.status || 1,
      (e.stdout || "").toString("utf8").trim(),
      (e.stderr || "").toString("utf8").trim() || e.message];
  }
}
function powershell(script, timeout) {
  return runSync("powershell",
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], timeout);
}
function whichSync(name) {
  const [rc] = runSync(IS_WIN ? "where" : "which", [name], 5000);
  return rc === 0;
}
// ---------- 可靠电脑接管（与 Python core/takeover.py + tools/desktop.py 一致） ----------
// 原则：能用路径/程序名直达就不点图标；必须点击时才走视觉定位，
// 并把当前步骤、鼠标位置和目标同步到仪表盘/客户端，用户可随时暂停。
const TAKEOVER_FILE = path.join(DATA_DIR, "takeover.json");
const APP_ALIASES = {
  "记事本": "notepad", "计算器": "calc", "画图": "mspaint",
  "文件资源管理器": "explorer", "资源管理器": "explorer",
  "微信": "WeChat", "飞书": "Feishu", "钉钉": "DingTalk",
};
function defaultTakeoverState() {
  return { active: false, paused: false, step: "空闲", mouse: null,
    target: null, screenshot: "", last_result: "", updated_at: 0 };
}
function takeoverState() {
  const data = loadJson(TAKEOVER_FILE, {});
  const state = defaultTakeoverState();
  if (data && typeof data === "object" && !Array.isArray(data)) {
    for (const k of Object.keys(state)) {
      if (k in data) state[k] = data[k];
    }
  }
  return state;
}
function updateTakeover(changes) {
  const state = takeoverState();
  Object.assign(state, changes || {});
  state.updated_at = Date.now() / 1000;
  try { saveJson(TAKEOVER_FILE, state); } catch (_) {}
  return state;
}
function setTakeoverStep(step, activeOrOpts, mouse, target, screenshot,
                         lastResult) {
  const opts = (activeOrOpts && typeof activeOrOpts === "object")
    ? activeOrOpts : { active: activeOrOpts, mouse, target, screenshot,
        last_result: lastResult };
  const changes = { step: String(step).slice(0, 300),
    active: opts.active === undefined ? true : !!opts.active };
  if (opts.mouse !== undefined && opts.mouse !== null) changes.mouse = opts.mouse;
  if (opts.target !== undefined && opts.target !== null) {
    changes.target = opts.target;
  }
  if (opts.screenshot !== undefined && opts.screenshot !== null) {
    changes.screenshot = String(opts.screenshot);
  }
  const lr = opts.last_result !== undefined ? opts.last_result : opts.lastResult;
  if (lr !== undefined && lr !== null) {
    changes.last_result = String(lr).slice(0, 500);
  }
  return updateTakeover(changes);
}
function pauseTakeover() {
  return updateTakeover({ paused: true, active: false,
    step: "已暂停，用户已接管回来" });
}
function resumeTakeover() {
  return updateTakeover({ paused: false, active: true,
    step: "已恢复接管，等待下一步" });
}
function stopTakeover() {
  return updateTakeover({ paused: false, active: false, step: "已停止接管",
    target: null });
}
function pausedMessage() {
  try {
    if (takeoverState().paused) {
      return "电脑接管已暂停（用户已接管回来），我先停手。" +
        "在仪表盘/客户端「电脑」页点「恢复接管」后我再继续。";
    }
  } catch (_) {}
  return "";
}
function takeoverStep(step, opts) {
  try { return setTakeoverStep(step, opts); } catch (_) { return null; }
}
function mapScreenshotPoint(x, y, shotWidth, shotHeight, screenWidth,
                            screenHeight, originX, originY,
                            coordinateSpace, dpiScale) {
  if (x && typeof x === "object") {
    const o = x;
    y = o.y; shotWidth = o.shotWidth ?? o.shot_width ?? o.width;
    shotHeight = o.shotHeight ?? o.shot_height ?? o.height;
    screenWidth = o.screenWidth ?? o.screen_width;
    screenHeight = o.screenHeight ?? o.screen_height;
    originX = o.originX ?? o.origin_x; originY = o.originY ?? o.origin_y;
    coordinateSpace = o.coordinateSpace ?? o.coordinate_space;
    dpiScale = o.dpiScale ?? o.dpi_scale; x = o.x;
  }
  const nx = parseFloat(x), ny = parseFloat(y);
  const sw = parseFloat(shotWidth), sh = parseFloat(shotHeight);
  const tw = parseFloat(screenWidth), th = parseFloat(screenHeight);
  const scale = parseFloat(dpiScale || 1.0);
  if ([nx, ny, sw, sh, tw, th, scale].some(v => isNaN(v))) {
    throw new Error("坐标或屏幕尺寸不是数字");
  }
  if (Math.min(sw, sh, tw, th, scale) <= 0) {
    throw new Error("截图/屏幕尺寸必须大于 0");
  }
  const space = String(coordinateSpace || "pixel").toLowerCase();
  let rx, ry;
  if (["normalized", "ratio", "fraction"].includes(space)) {
    rx = nx; ry = ny;
  } else if (["per_mille", "permille", "1000"].includes(space)) {
    rx = nx / 1000.0; ry = ny / 1000.0;
  } else {
    rx = nx / sw; ry = ny / sh;
  }
  if (!(rx >= -0.05 && rx <= 1.05 && ry >= -0.05 && ry <= 1.05)) {
    throw new Error("定位坐标超出截图范围");
  }
  rx = Math.min(1.0, Math.max(0.0, rx));
  ry = Math.min(1.0, Math.max(0.0, ry));
  return {
    x: Math.round(parseFloat(originX || 0) + rx * tw / scale),
    y: Math.round(parseFloat(originY || 0) + ry * th / scale),
    ratio_x: rx, ratio_y: ry,
  };
}
function parseVisionJson(text) {
  if (text && typeof text === "object" && !Array.isArray(text)) return text;
  let raw = String(text || "").trim();
  raw = raw.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");
  const candidates = [raw];
  const m = raw.match(/\{[\s\S]*\}/);
  if (m) candidates.push(m[0]);
  for (const candidate of candidates) {
    try {
      const data = JSON.parse(candidate);
      if (data && typeof data === "object" && !Array.isArray(data)) return data;
    } catch (_) {}
  }
  return null;
}
function normalizeOpenPlatform(platform) {
  const p = String(platform || "").trim().toLowerCase();
  if (["win", "win32", "windows"].includes(p)) return "win";
  if (["mac", "darwin", "macos", "osx"].includes(p)) return "mac";
  if (p) return "linux";
  return IS_WIN ? "win" : IS_MAC ? "mac" : "linux";
}
function directOpenPlan(target, cfg, platform, exists, isDir) {
  // 纯函数：生成「直达打开」计划。exists/isDir 可注入供跨平台测试。
  if (cfg && typeof cfg === "object" &&
      (cfg.platform !== undefined || cfg.exists !== undefined ||
       cfg.isDir !== undefined || cfg.is_dir !== undefined || cfg.cfg)) {
    if (platform === undefined) platform = cfg.platform;
    if (exists === undefined) exists = cfg.exists;
    if (isDir === undefined) isDir = cfg.isDir !== undefined ? cfg.isDir : cfg.is_dir;
    cfg = cfg.cfg || cfg;
  }
  const raw = String(target || "").trim().replace(/^"+|"+$/g, "").trim();
  if (!raw) {
    return { ok: false,
      error: "没说要打开什么（给文件夹/文件路径、程序名或网址）。" };
  }
  const plat = normalizeOpenPlatform(platform);
  if (/^https?:\/\//i.test(raw)) {
    const command = plat === "win" ? ["cmd", "/c", "start", "", raw]
      : plat === "mac" ? ["open", raw] : ["xdg-open", raw];
    return { ok: true, kind: "url", method: "default_browser", command,
      path: raw, window_title: "",
      description: "用默认浏览器直达打开网址 " + raw };
  }
  const firstSeg = raw.split(/[\\/]/)[0];
  const looksPath = raw.includes("/") || raw.includes("\\") ||
    raw.startsWith("~") ||
    ["桌面", "文档", "下载", "图片", "音乐", "视频", "主页",
     "Desktop", "Documents", "Downloads", "Pictures",
     "Music", "Videos", "workspace"].includes(firstSeg);
  let resolved = null, pathError = "";
  if (/^[a-zA-Z]:[\\/]/.test(raw) || raw.startsWith("\\\\")) {
    // Windows 绝对路径：计划生成不依赖当前宿主系统（真机上就是本机路径）。
    resolved = raw;
  } else {
    try {
      const [candidate, err] = resolvePath(raw, false, cfg || undefined);
      if (candidate) resolved = candidate;
      pathError = err || "";
    } catch (e) { pathError = e.message; }
  }
  const existsFn = typeof exists === "function" ? exists
    : exists !== undefined ? () => !!exists : p => fs.existsSync(p);
  const isDirFn = typeof isDir === "function" ? isDir
    : isDir !== undefined ? () => !!isDir
    : p => { try { return fs.statSync(p).isDirectory(); } catch (_) {
        return false; } };
  let pathExists = false, pathIsDir = false;
  if (resolved) {
    try { pathExists = !!existsFn(resolved); } catch (_) {}
    try { pathIsDir = !!isDirFn(resolved); } catch (_) {}
  }
  if (resolved && (pathExists || looksPath)) {
    if (looksPath && !pathExists) {
      return { ok: false, kind: "path", path: String(resolved),
        error: "要打开的位置不存在：" + resolved +
          "。先确认名字/路径，我不会去桌面上瞎找图标。" };
    }
    const kind = pathIsDir ? "folder" : "file";
    const p = String(resolved);
    let command, method;
    if (plat === "win") {
      command = kind === "folder" ? ["explorer.exe", p]
        : ["cmd", "/c", "start", "", p];
      method = kind === "folder" ? "explorer_path" : "default_program";
    } else if (plat === "mac") {
      command = ["open", p]; method = "open_path";
    } else {
      command = ["xdg-open", p]; method = "xdg_open_path";
    }
    const base = p.split(/[\\/]/).filter(Boolean).pop() || p;
    return { ok: true, kind, method, command, path: p, window_title: base,
      description: "按路径直达打开" + (kind === "folder" ? "文件夹" : "文件") +
        "：" + p };
  }
  if (looksPath && pathError) {
    return { ok: false, kind: "path", error: pathError };
  }
  let app = APP_ALIASES[raw] || raw;
  if (raw === "浏览器") app = plat === "win" ? "msedge" : "xdg-open";
  if (raw === "终端") {
    app = plat === "win" ? "cmd" : plat === "mac" ? "Terminal"
      : "x-terminal-emulator";
  }
  let command, method;
  if (plat === "win") {
    command = ["cmd", "/c", "start", "", app]; method = "start_program";
  } else if (plat === "mac") {
    command = ["open", "-a", app]; method = "open_app";
  } else {
    command = [app]; method = "exec_program";
  }
  return { ok: true, kind: "app", method, command, path: app,
    window_title: raw,
    description: "按程序名直达启动：" + app + "（不点桌面图标）" };
}
function sleepSync(ms) {
  const n = Math.max(0, Math.round(ms || 0));
  if (!n) return;
  try {
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, n);
  } catch (_) {
    const end = Date.now() + n;
    while (Date.now() < end) { /* 同步等待兜底 */ }
  }
}
function xdotool(argv) {
  if (!whichSync("xdotool")) return null;
  return runSync("xdotool", argv);
}
function pngDimensions(file) {
  try {
    const fd = fs.openSync(file, "r");
    const head = Buffer.alloc(24);
    const read = fs.readSync(fd, head, 0, 24, 0);
    fs.closeSync(fd);
    if (read >= 24 &&
        head.slice(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47,
          0x0d, 0x0a, 0x1a, 0x0a])) &&
        head.slice(12, 16).toString("ascii") === "IHDR") {
      return [head.readUInt32BE(16), head.readUInt32BE(20)];
    }
  } catch (_) {}
  return [0, 0];
}
function screenGeometry() {
  try {
    if (IS_WIN) {
      const script =
        "Add-Type -AssemblyName System.Windows.Forms; " +
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; " +
        "$dpi=96; try { Add-Type @'\n" +
        "using System; using System.Runtime.InteropServices;\n" +
        "public class Dpi { [DllImport(\"user32.dll\")] " +
        "public static extern uint GetDpiForSystem(); }\n'@; " +
        "$dpi=[Dpi]::GetDpiForSystem() } catch {}; " +
        "Write-Output \"$($b.X),$($b.Y),$($b.Width),$($b.Height),$dpi\"";
      const [rc, out] = powershell(script);
      const parts = out.split(",").map(v => parseFloat(v));
      if (rc === 0 && parts.length === 5 && parts.every(v => !isNaN(v))) {
        return { origin_x: Math.trunc(parts[0]),
          origin_y: Math.trunc(parts[1]), width: Math.trunc(parts[2]),
          height: Math.trunc(parts[3]), dpi: parts[4],
          dpi_scale: parts[4] / 96.0 };
      }
    } else if (IS_MAC) {
      const [rc, out] = runSync("osascript", ["-e",
        'tell application "Finder" to get bounds of window of desktop']);
      const nums = (out.match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
      if (rc === 0 && nums.length >= 4) {
        return { origin_x: Math.trunc(nums[0]),
          origin_y: Math.trunc(nums[1]),
          width: Math.trunc(nums[2] - nums[0]),
          height: Math.trunc(nums[3] - nums[1]), dpi: 72, dpi_scale: 1.0 };
      }
    } else {
      const r = xdotool(["getdisplaygeometry"]);
      if (r && r[0] === 0) {
        const [w, h] = r[1].split(/\s+/).slice(0, 2).map(v => parseInt(v, 10));
        if (w && h) {
          return { origin_x: 0, origin_y: 0, width: w, height: h,
            dpi: 96, dpi_scale: 1.0 };
        }
      }
    }
  } catch (_) {}
  return {};
}
function downscalePng(file, maxWidth) {
  const [width] = pngDimensions(file);
  if (!width || width <= maxWidth) return file;
  try {
    if (IS_WIN) {
      const esc = String(file).replace(/'/g, "''");
      const script =
        "Add-Type -AssemblyName System.Drawing; " +
        "$img=[System.Drawing.Image]::FromFile('" + esc + "'); " +
        "$h=[int]($img.Height*" + maxWidth + "/$img.Width); " +
        "$bmp=New-Object System.Drawing.Bitmap " + maxWidth + ",$h; " +
        "$g=[System.Drawing.Graphics]::FromImage($bmp); " +
        "$g.DrawImage($img,0,0," + maxWidth + ",$h); $img.Dispose(); " +
        "$bmp.Save('" + esc + "',[System.Drawing.Imaging.ImageFormat]::Png); " +
        "$g.Dispose(); $bmp.Dispose()";
      powershell(script);
    } else if (IS_MAC && whichSync("sips")) {
      runSync("sips", ["--resampleWidth", String(maxWidth), String(file)]);
    } else if (whichSync("convert")) {
      runSync("convert", [String(file), "-resize", maxWidth + "x",
        String(file)]);
    }
  } catch (_) {}
  return file;
}
function captureScreen(maxWidth, live) {
  if (maxWidth && typeof maxWidth === "object") {
    live = maxWidth.live;
    maxWidth = maxWidth.maxWidth ?? maxWidth.max_width ?? 0;
  }
  maxWidth = parseInt(maxWidth, 10) || 0;
  if (!hasDisplay()) return { error: noGui("截图") };
  const shots = path.join(WORKSPACE, "screenshots");
  fs.mkdirSync(shots, { recursive: true });
  const now = new Date();
  const pad = n => String(n).padStart(2, "0");
  const stamp = now.getFullYear() + pad(now.getMonth() + 1) +
    pad(now.getDate()) + "-" + pad(now.getHours()) + pad(now.getMinutes()) +
    pad(now.getSeconds()) + "-" + (Date.now() % 1000);
  const dest = path.join(shots, live ? "screen-live.png"
    : "screen-" + stamp + ".png");
  try {
    if (IS_WIN) {
      const script =
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; " +
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; " +
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; " +
        "$g=[System.Drawing.Graphics]::FromImage($bmp); " +
        "$g.CopyFromScreen($b.X,$b.Y,0,0,$bmp.Size); " +
        "$bmp.Save('" + dest.replace(/'/g, "''") +
        "',[System.Drawing.Imaging.ImageFormat]::Png); " +
        "$g.Dispose(); $bmp.Dispose()";
      const [rc, out, err] = powershell(script);
      if (rc !== 0 || !fs.existsSync(dest)) {
        return { error: "截图失败：" + (err || out || "PowerShell 没返回") };
      }
    } else if (IS_MAC) {
      const [rc, out, err] = runSync("screencapture", ["-x", dest]);
      if (rc !== 0 || !fs.existsSync(dest)) {
        return { error: "截图失败：" + (err || out) +
          "（可能要在系统设置里给终端开屏幕录制权限）" };
      }
    } else {
      let done = false;
      for (const cmd of [["scrot", dest],
                         ["import", "-window", "root", dest],
                         ["gnome-screenshot", "-f", dest]]) {
        if (whichSync(cmd[0])) {
          const [rc] = runSync(cmd[0], cmd.slice(1));
          done = rc === 0 && fs.existsSync(dest);
          if (done) break;
        }
      }
      if (!done) {
        return { error: "截图失败：这台 Linux 没装截图工具。" +
          "装一个就行：sudo apt install scrot" };
      }
    }
  } catch (e) { return { error: "截图失败：" + e.message }; }
  if (maxWidth) downscalePng(dest, maxWidth);
  const [width, height] = pngDimensions(dest);
  let screen = screenGeometry();
  if ((!screen || !screen.width) && width) {
    screen = { origin_x: 0, origin_y: 0, width, height,
      dpi: 96, dpi_scale: 1.0 };
  }
  try {
    saveJson(path.join(DATA_DIR, "last_screenshot.json"),
      { path: dest, ts: Date.now() / 1000, width, height, screen });
  } catch (_) {}
  takeoverStep("已截图 " + width + "x" + height, { screenshot: dest });
  return { path: dest, width, height, screen };
}
function toolScreenshotScreen() {
  const result = captureScreen();
  if (result.error) return result.error;
  logComputerAction("screenshot_screen",
    "全屏截图 " + path.basename(result.path));
  return "已截图（" + result.width + "x" + result.height + "），保存在 " +
    result.path + "。仪表盘「电脑」页能实时预览。";
}
function winMouseScript(actions) {
  // actions: [{x,y,flag,delayMs}] 用 user32 P/Invoke 一次完成
  const lines = actions.map(a =>
    (a.x !== null && a.x !== undefined
      ? "[W]::SetCursorPos(" + Math.round(a.x) + "," + Math.round(a.y) + "); "
      : "") +
    (a.flag ? "[W]::mouse_event(" + a.flag + ",0,0,0,0); " : "") +
    (a.delayMs ? "Start-Sleep -Milliseconds " + Math.round(a.delayMs) + "; "
      : "")).join("");
  return "Add-Type @'\nusing System; using System.Runtime.InteropServices;\n" +
    "public class W { [DllImport(\"user32.dll\")] public static extern bool " +
    "SetCursorPos(int x,int y); [DllImport(\"user32.dll\")] public static " +
    "extern void mouse_event(uint f,uint dx,uint dy,uint d,IntPtr e); }\n'@; " +
    lines;
}
const MOUSE_FLAGS = { left_down: 0x0002, left_up: 0x0004, right_down: 0x0008,
  right_up: 0x0010, middle_down: 0x0020, middle_up: 0x0040 };
function mousePosition() {
  try {
    if (IS_WIN) {
      const [rc, out] = powershell(
        "Add-Type -AssemblyName System.Windows.Forms; " +
        "$p=[System.Windows.Forms.Cursor]::Position; " +
        "Write-Output \"$($p.X),$($p.Y)\"");
      const nums = (out.match(/-?\d+/g) || []).map(Number);
      if (rc === 0 && nums.length >= 2) return { x: nums[0], y: nums[1] };
    } else if (IS_MAC) {
      const [rc, out] = runSync("osascript", ["-e",
        'tell application "System Events" to get position of mouse']);
      const nums = (out.match(/-?\d+/g) || []).map(Number);
      if (rc === 0 && nums.length >= 2) return { x: nums[0], y: nums[1] };
    } else {
      const r = xdotool(["getmouselocation", "--shell"]);
      if (r && r[0] === 0) {
        const vals = {};
        for (const m of r[1].matchAll(/([XY])=(-?\d+)/g)) vals[m[1]] = +m[2];
        if ("X" in vals && "Y" in vals) return { x: vals.X, y: vals.Y };
      }
    }
  } catch (_) {}
  return null;
}
let _mouseCache = { ts: 0, pos: null };
function mousePositionCached() {
  if (Date.now() - _mouseCache.ts < 800) return _mouseCache.pos;
  const pos = mousePosition();
  _mouseCache = { ts: Date.now(), pos };
  return pos;
}
function rawMouseMove(x, y) {
  x = Math.round(x); y = Math.round(y);
  if (IS_WIN) {
    const [rc, out, err] = powershell(winMouseScript([{ x, y, flag: 0 }]));
    return rc === 0 ? "" : "移动鼠标失败：" + (err || out);
  }
  if (IS_MAC) {
    const [rc, out, err] = runSync("osascript", ["-e",
      'tell application "System Events" to set position of mouse to {' +
      x + ", " + y + "}"]);
    return rc === 0 ? ""
      : "移动鼠标失败：" + (err || out) + "（macOS 可能需要辅助功能权限）";
  }
  const r = xdotool(["mousemove", String(x), String(y)]);
  if (!r) return "移动鼠标失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。";
  return r[0] === 0 ? "" : "移动鼠标失败：" + (r[2] || r[1]);
}
function smoothMouseMove(x, y, duration, label) {
  if (x && typeof x === "object") {
    label = x.label; duration = x.duration; y = x.y; x = x.x;
  }
  x = Math.round(parseFloat(x)); y = Math.round(parseFloat(y));
  duration = parseFloat(duration) || 0.45;
  label = String(label || "");
  const start = mousePosition() || { x, y };
  const steps = Math.max(8, Math.min(40, Math.trunc(duration / 0.016)));
  const points = [];
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const ease = t * t * (3 - 2 * t);
    points.push({ x: Math.round(start.x + (x - start.x) * ease),
      y: Math.round(start.y + (y - start.y) * ease) });
  }
  const stepText = "鼠标平滑移动到 (" + x + ", " + y + ")" +
    (label ? "：" + label : "");
  const target = label ? { x, y, label } : undefined;
  if (IS_WIN) {
    // 一次 PowerShell 脚本内分步 SetCursorPos，避免多次起进程。
    takeoverStep(stepText, { mouse: start, target });
    const delayMs = Math.max(8, Math.round(duration * 1000 / steps));
    const actions = points.map((p, i) => ({
      x: p.x, y: p.y, flag: 0,
      delayMs: i < points.length - 1 ? delayMs : 0 }));
    const [rc, out, err] = powershell(winMouseScript(actions));
    if (rc !== 0) return "移动鼠标失败：" + (err || out);
    takeoverStep(stepText, { mouse: { x, y }, target });
    return "";
  }
  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    const err = rawMouseMove(p.x, p.y);
    if (err) return err;
    if (i === points.length - 1 || (i + 1) % 6 === 0) {
      takeoverStep("鼠标平滑移动到 (" + p.x + ", " + p.y + ")" +
        (label ? "：" + label : ""), { mouse: p, target });
    }
    if (i < points.length - 1) {
      sleepSync(Math.max(8, duration * 1000 / steps));
    }
  }
  return "";
}
function toolMouseMove(args) {
  const { x, y } = args;
  if (x === undefined || x === null || y === undefined || y === null) {
    return "没说鼠标移到哪（给 x、y 坐标）。";
  }
  const paused = pausedMessage();
  if (paused) return paused;
  if (!hasDisplay()) return noGui("移动鼠标");
  try {
    let err;
    if (args.smooth === false) {
      err = rawMouseMove(x, y);
      if (!err) {
        takeoverStep("鼠标移到 (" + Math.round(x) + ", " + Math.round(y) + ")",
          { mouse: { x: Math.round(x), y: Math.round(y) },
            target: args.label ? { x: Math.round(x), y: Math.round(y),
              label: String(args.label) } : undefined });
      }
    } else {
      err = smoothMouseMove(x, y, args.duration ?? 0.45,
        String(args.label || ""));
    }
    if (err) return err;
  } catch (e) { return "移动鼠标失败：" + e.message; }
  logComputerAction("mouse_move", "鼠标移到 (" + x + ", " + y + ")");
  return "鼠标已移到 (" + x + ", " + y + ")。";
}
function clickAtCurrent(button, clicks) {
  try {
    if (IS_WIN) {
      const actions = [];
      for (let i = 0; i < clicks; i++) {
        actions.push({ flag: MOUSE_FLAGS[button + "_down"], delayMs: 50 });
        actions.push({ flag: MOUSE_FLAGS[button + "_up"], delayMs: 80 });
      }
      const [rc, out, err] = powershell(winMouseScript(actions));
      if (rc !== 0) return "点击失败：" + (err || out);
      return "";
    }
    if (IS_MAC) {
      const pos = mousePosition();
      if (!pos) return "macOS 点击需要先给 x、y 坐标定位。";
      for (let i = 0; i < clicks; i++) {
        const [rc, out, err] = runSync("osascript", ["-e",
          'tell application "System Events" to click at {' +
          pos.x + ", " + pos.y + "}"]);
        if (rc !== 0) {
          return "点击失败：" + (err || out) +
            "（macOS 可能需要辅助功能权限）";
        }
      }
      return "";
    }
    const btn = { left: "1", middle: "2", right: "3" }[button];
    const r = xdotool(["click", "--repeat", String(clicks), btn]);
    if (!r) return "点击失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。";
    if (r[0] !== 0) return "点击失败：" + (r[2] || r[1]);
    return "";
  } catch (e) { return "点击失败：" + e.message; }
}
function toolMouseClick(args) {
  let { x, y } = args;
  let button = String(args.button || "left").toLowerCase();
  if (!["left", "right", "middle"].includes(button)) button = "left";
  const clicks = args.double ? 2 : 1;
  const paused = pausedMessage();
  if (paused) return paused;
  if (!hasDisplay()) return noGui("点击鼠标");
  const label = String(args.label || "");
  if (x !== undefined && x !== null && y !== undefined && y !== null) {
    const err = smoothMouseMove(x, y, args.duration ?? 0.45, label);
    if (err) return err;
    takeoverStep("悬停确认目标 (" + Math.round(x) + ", " + Math.round(y) + ")" +
      (label ? "：" + label : ""),
      { mouse: { x: Math.round(x), y: Math.round(y) },
        target: { x: Math.round(x), y: Math.round(y), label } });
    sleepSync((parseFloat(args.hover_seconds ?? 0.25) || 0) * 1000);
  }
  const clickErr = clickAtCurrent(button, clicks);
  if (clickErr) return clickErr;
  const pos = mousePosition() ||
    (x !== undefined && x !== null
      ? { x: Math.round(x), y: Math.round(y) } : null);
  const where = pos ? "(" + pos.x + ", " + pos.y + ")" : "当前位置";
  const btnName = { left: "左", right: "右", middle: "中" }[button];
  if (pos) {
    takeoverStep("已在" + where + btnName + "键" +
      (clicks === 2 ? "双" : "") + "点击" + (label ? "：" + label : ""),
      { mouse: pos,
        target: { x: pos.x, y: pos.y, label } });
  }
  logComputerAction("mouse_click",
    btnName + "键" + (clicks === 2 ? "双" : "") + "点击 " + where);
  return "已在" + where + btnName + "键" + (clicks === 2 ? "双" : "") + "点击。";
}
function toolMouseDrag(args) {
  const x1 = parseInt(args.from_x, 10), y1 = parseInt(args.from_y, 10);
  const x2 = parseInt(args.to_x, 10), y2 = parseInt(args.to_y, 10);
  if ([x1, y1, x2, y2].some(isNaN)) {
    return "拖拽要给 from_x/from_y（起点）和 to_x/to_y（终点）。";
  }
  const paused = pausedMessage();
  if (paused) return paused;
  if (!hasDisplay()) return noGui("拖拽鼠标");
  takeoverStep("拖拽 (" + x1 + "," + y1 + ")→(" + x2 + "," + y2 + ")",
    { mouse: { x: x1, y: y1 }, target: { x: x2, y: y2, label: "拖拽终点" } });
  try {
    if (IS_WIN) {
      const actions = [{ x: x1, y: y1, flag: MOUSE_FLAGS.left_down }];
      for (let i = 1; i <= 20; i++) {
        actions.push({ x: x1 + (x2 - x1) * i / 20,
          y: y1 + (y2 - y1) * i / 20, flag: 0, delayMs: 20 });
      }
      actions.push({ x: x2, y: y2, flag: MOUSE_FLAGS.left_up });
      const [rc, out, err] = powershell(winMouseScript(actions));
      if (rc !== 0) return "拖拽失败：" + (err || out);
    } else if (IS_MAC) {
      return "macOS 上拖拽要用辅助功能 API，当前版本还做不了。" +
        "可以改用键盘快捷键或让我打开程序后用浏览器自动化。";
    } else {
      const r = xdotool(["mousemove", String(x1), String(y1), "mousedown", "1",
        "mousemove", "--sync", String(x2), String(y2), "mouseup", "1"]);
      if (!r) return "拖拽失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。";
      if (r[0] !== 0) return "拖拽失败：" + (r[2] || r[1]);
    }
  } catch (e) { return "拖拽失败：" + e.message; }
  takeoverStep("已拖拽到 (" + x2 + ", " + y2 + ")",
    { mouse: { x: x2, y: y2 }, target: { x: x2, y: y2, label: "拖拽终点" } });
  logComputerAction("mouse_drag",
    "拖拽 (" + x1 + "," + y1 + ")→(" + x2 + "," + y2 + ")");
  return "已拖拽：(" + x1 + ", " + y1 + ") → (" + x2 + ", " + y2 + ")。";
}
function sendKeysEscape(text) {
  let out = "";
  for (const ch of text) {
    if ("+^%~(){}[]".includes(ch)) out += "{" + ch + "}";
    else if (ch === "\n") out += "{ENTER}";
    else if (ch === "\t") out += "{TAB}";
    else out += ch;
  }
  return out;
}
function toolKeyboardType(args) {
  const text = String(args.text || "");
  if (!text) return "没说要打什么字。";
  const paused = pausedMessage();
  if (paused) return paused;
  if (!hasDisplay()) return noGui("键盘输入");
  takeoverStep("键盘输入 " + text.length + " 个字");
  try {
    if (IS_WIN) {
      const [rc, out, err] = powershell(
        "Add-Type -AssemblyName System.Windows.Forms; " +
        "[System.Windows.Forms.SendKeys]::SendWait('" +
        sendKeysEscape(text).replace(/'/g, "''") + "')");
      if (rc !== 0) return "打字失败：" + (err || out);
    } else if (IS_MAC) {
      const [rc, out, err] = runSync("osascript", ["-e",
        'tell application "System Events" to keystroke "' +
        text.replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"']);
      if (rc !== 0) {
        return "打字失败：" + (err || out) + "（macOS 可能需要辅助功能权限）";
      }
    } else {
      const r = xdotool(["type", "--delay", "20", "--", text]);
      if (!r) return "打字失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。";
      if (r[0] !== 0) return "打字失败：" + (r[2] || r[1]);
    }
  } catch (e) { return "打字失败：" + e.message; }
  logComputerAction("keyboard_type", "键盘输入 " + text.length + " 个字");
  return "已输入 " + text.length + " 个字。";
}
const HOTKEY_WIN = { ctrl: "^", control: "^", alt: "%", shift: "+",
  enter: "{ENTER}", esc: "{ESC}", tab: "{TAB}", space: " ",
  backspace: "{BS}", delete: "{DEL}", home: "{HOME}", end: "{END}",
  up: "{UP}", down: "{DOWN}", left: "{LEFT}", right: "{RIGHT}",
  f1: "{F1}", f2: "{F2}", f3: "{F3}", f4: "{F4}", f5: "{F5}", f6: "{F6}",
  f7: "{F7}", f8: "{F8}", f9: "{F9}", f10: "{F10}", f11: "{F11}",
  f12: "{F12}" };
const WIN_KEY_NAMES = ["win", "windows", "meta", "super", "cmd", "lwin"];
function toolKeyboardHotkey(args) {
  let keys = args.keys;
  if (typeof keys === "string") {
    keys = keys.replace(/\+/g, " ").split(/\s+/).filter(Boolean);
  }
  if (!keys || !keys.length) {
    return "没说按什么快捷键（如 keys=[\"ctrl\",\"s\"]）。";
  }
  keys = keys.map(k => String(k).toLowerCase());
  const paused = pausedMessage();
  if (paused) return paused;
  if (!hasDisplay()) return noGui("按快捷键");
  takeoverStep("按快捷键 " + keys.join("+"));
  try {
    if (IS_WIN && keys.some(k => WIN_KEY_NAMES.includes(k))) {
      // Win+E / Win+R 等必须用 keybd_event 真按 Win 键（VK_LWIN 0x5B），
      // SendKeys 的 ^{ESC} 不是 Win 键，不能冒充。
      const vk = { win: 0x5B, windows: 0x5B, meta: 0x5B, super: 0x5B,
        cmd: 0x5B, lwin: 0x5B, ctrl: 0x11, control: 0x11, alt: 0x12,
        shift: 0x10, enter: 0x0D, esc: 0x1B, tab: 0x09, space: 0x20,
        backspace: 0x08, delete: 0x2E, home: 0x24, end: 0x23, up: 0x26,
        down: 0x28, left: 0x25, right: 0x27 };
      const codes = [];
      for (const k of keys) {
        if (k in vk) codes.push(vk[k]);
        else if (k.length === 1) codes.push(k.toUpperCase().charCodeAt(0));
        else if (/^f\d+$/.test(k)) codes.push(0x70 + parseInt(k.slice(1), 10) - 1);
        else return "快捷键失败：不认识的键 " + k;
      }
      const lines = codes.map(c =>
        "[K]::keybd_event(" + c + ",0,0,0); Start-Sleep -Milliseconds 30; ")
        .join("") + codes.slice().reverse().map(c =>
        "[K]::keybd_event(" + c + ",0,2,0); ").join("");
      const script = "Add-Type @'\nusing System; " +
        "using System.Runtime.InteropServices;\n" +
        "public class K { [DllImport(\"user32.dll\")] public static extern " +
        "void keybd_event(byte b, byte s, uint f, IntPtr e); }\n'@; " + lines;
      const [rc, out, err] = powershell(script);
      if (rc !== 0) return "快捷键失败：" + (err || out);
    } else if (IS_WIN) {
      const seq = keys.map(k => HOTKEY_WIN[k] || k).join("");
      const [rc, out, err] = powershell(
        "Add-Type -AssemblyName System.Windows.Forms; " +
        "[System.Windows.Forms.SendKeys]::SendWait('" +
        seq.replace(/'/g, "''") + "')");
      if (rc !== 0) return "快捷键失败：" + (err || out);
    } else if (IS_MAC) {
      const mods = { cmd: "command down", command: "command down",
        win: "command down", windows: "command down", meta: "command down",
        super: "command down", ctrl: "control down", control: "control down",
        alt: "option down", option: "option down", shift: "shift down" };
      const keyCodes = { enter: 36, return: 36, esc: 53, escape: 53,
        tab: 48, space: 49, backspace: 51, delete: 117, left: 123,
        right: 124, down: 125, up: 126, home: 115, end: 119,
        f1: 122, f2: 120, f3: 99, f4: 118, f5: 96, f6: 97, f7: 98,
        f8: 100, f9: 101, f10: 109, f11: 103, f12: 111 };
      const main = keys.filter(k => !mods[k]);
      const using = keys.filter(k => mods[k]).map(k => mods[k]).join(", ");
      const key = main[main.length - 1] || "";
      const action = key in keyCodes ? "key code " + keyCodes[key]
        : 'keystroke "' + key.replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"';
      const [rc, out, err] = runSync("osascript", ["-e",
        'tell application "System Events" to ' + action +
        (using ? " using {" + using + "}" : "")]);
      if (rc !== 0) {
        return "快捷键失败：" + (err || out) + "（macOS 可能需要辅助功能权限）";
      }
    } else {
      const keyMap = { ctrl: "ctrl", control: "ctrl", win: "super",
        windows: "super", meta: "super", cmd: "super", esc: "Escape",
        enter: "Return", tab: "Tab", space: "space",
        backspace: "BackSpace", delete: "Delete", home: "Home",
        end: "End", up: "Up", down: "Down", left: "Left", right: "Right" };
      const combo = keys.map(k => keyMap[k] ||
        (/^f\d+$/.test(k) ? k.toUpperCase() : k)).join("+");
      const r = xdotool(["key", combo]);
      if (!r) return "快捷键失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。";
      if (r[0] !== 0) return "快捷键失败：" + (r[2] || r[1]);
    }
  } catch (e) { return "快捷键失败：" + e.message; }
  logComputerAction("keyboard_hotkey", "快捷键 " + keys.join("+"));
  return "已按下快捷键：" + keys.join("+") + "。";
}
function listWindowsData() {
  try {
    if (IS_WIN) {
      const [rc, out, err] = powershell(
        "Get-Process | Where-Object {$_.MainWindowTitle} | " +
        "ForEach-Object { \"$($_.Id)`t$($_.ProcessName)`t$($_.MainWindowTitle)\" }");
      if (rc !== 0) return [[], "列窗口失败：" + (err || out)];
      const rows = [];
      for (const row of out.split("\n")) {
        if (!row.includes("\t")) continue;
        const [pid, process, ...title] = row.split("\t");
        rows.push({ pid, process, title: title.join("\t") });
      }
      return [rows, ""];
    }
    if (IS_MAC) {
      const [rc, out, err] = runSync("osascript", ["-e",
        "tell application \"System Events\" to get name of every process " +
        "whose visible is true"]);
      if (rc !== 0) return [[], "列窗口失败：" + err];
      return [out.split(",").map(n => n.trim()).filter(Boolean)
        .map(n => ({ pid: "", process: n, title: n })), ""];
    }
    const r = xdotool(["search", "--onlyvisible", "--name", ".",
      "getwindowname", "%@"]);
    if (!r) return [[], "列窗口需要 xdotool（sudo apt install xdotool）。"];
    return [r[1].split("\n").filter(n => n.trim())
      .map(n => ({ pid: "", process: "", title: n })), ""];
  } catch (e) { return [[], "列窗口失败：" + e.message]; }
}
function waitForWindow(title, timeout, poll, lister, sleep) {
  if (title && typeof title === "object") {
    const o = title;
    timeout = o.timeout; poll = o.poll; lister = o.lister; sleep = o.sleep;
    title = o.title || o.name;
  } else if (timeout && typeof timeout === "object") {
    const o = timeout;
    poll = o.poll; lister = o.lister; sleep = o.sleep; timeout = o.timeout;
  }
  const needle = String(title || "").trim().toLowerCase();
  if (!needle) return null;
  const list = lister || (() => listWindowsData()[0]);
  const doSleep = sleep || (s => sleepSync(s * 1000));
  const waitSec = Math.max(0, parseFloat(timeout ?? 10) || 0);
  const pollSec = parseFloat(poll ?? 0.4) || 0.4;
  const deadline = Date.now() + waitSec * 1000;
  while (true) {
    for (const row of list() || []) {
      if (String(row.title || "").toLowerCase().includes(needle) ||
          String(row.process || "").toLowerCase().includes(needle)) {
        return row;
      }
    }
    if (Date.now() >= deadline) return null;
    doSleep(Math.min(pollSec,
      Math.max(0.01, (deadline - Date.now()) / 1000)));
  }
}
function toolWaitWindow(args) {
  const title = String(args.title || args.name || "").trim();
  if (!title) return "没说等哪个窗口（给 title 标题关键词）。";
  const timeout = parseFloat(args.timeout ?? 10);
  takeoverStep("等待窗口出现：" + title + "（最多 " + timeout + " 秒）");
  const row = waitForWindow(title, timeout);
  if (row) {
    takeoverStep("窗口已出现：" + row.title, { last_result: row.title });
    return "窗口已出现：" + row.title +
      (row.process ? "（进程 " + row.process + "）" : "") + "。";
  }
  return "等了 " + timeout + " 秒没等到标题含「" + title + "」的窗口。" +
    "先 list_windows 看看，或检查程序是不是还在加载。";
}
function executeOpenPlan(plan) {
  const command = plan.command;
  if (command[0] === "explorer.exe" || plan.method === "exec_program") {
    if (plan.method === "exec_program" &&
        !command[0].includes("/") && !whichSync(command[0])) {
      return [127, "", "not found: " + command[0]];
    }
    try {
      const proc = spawn(command[0], command.slice(1),
        { detached: true, stdio: "ignore" });
      proc.on("error", () => {});
      proc.unref();
      return [0, "", ""];
    } catch (e) { return [1, "", e.message]; }
  }
  return runSync(command[0], command.slice(1), 20000);
}
function toolOpenTarget(args, cfg) {
  const target = String(args.target || args.path || args.app ||
    args.name || "").trim();
  const paused = pausedMessage();
  if (paused) return paused;
  const plan = directOpenPlan(target, cfg);
  if (!plan.ok) return plan.error || "打开失败。";
  takeoverStep(plan.description);
  let rc, out, err;
  try {
    [rc, out, err] = executeOpenPlan(plan);
  } catch (e) { return "打开失败：" + e.message; }
  if (rc !== 0) {
    if (plan.kind === "app") {
      return "没找到程序「" + target + "」。给我它的完整路径" +
        "（如 C:\\Program Files\\...\\app.exe）我就能直达打开。";
    }
    return "打开失败：" + (err || out || plan.description);
  }
  let note = "";
  const title = String(args.window_title || plan.window_title || "");
  if (args.wait_window !== false && title && hasDisplay()) {
    const timeout = parseFloat(args.timeout ?? 8);
    takeoverStep("已直达打开，等待窗口：" + title);
    const row = waitForWindow(title, timeout);
    if (row) {
      note = "窗口已出现：" + row.title + "。";
      takeoverStep(note, { last_result: note });
    } else {
      note = "已发出直达打开命令，但 " + timeout +
        " 秒内没等到标题含「" + title + "」的窗口，" +
        "可能还在加载；先 list_windows 确认，不要乱点。";
    }
  }
  logComputerAction("open_target", plan.description);
  return "已" + plan.description + "。" + note;
}
function toolOpenApp(args, cfg) {
  const app = String(args.app || args.name || "").trim();
  if (!app) {
    return "没说要打开什么程序（如 app=\"记事本\" 或 app=\"notepad\"）。";
  }
  return toolOpenTarget(Object.assign({}, args, { target: app }), cfg);
}
function toolListWindows() {
  const [rows, err] = listWindowsData();
  if (err) return err;
  takeoverStep("列出当前窗口（" + rows.length + " 个）",
    { active: takeoverState().active });
  const lines = rows.map(r => r.pid
    ? "- pid " + r.pid + " [" + r.process + "] " + r.title
    : "- " + r.title);
  return "现在打开的窗口：\n" +
    (lines.length ? lines.join("\n") : "（没有可见窗口）");
}
function toolFocusWindow(args) {
  const title = String(args.title || args.name || "").trim();
  if (!title) return "没说要切到哪个窗口（给 title 关键词，先 list_windows 看）。";
  const paused = pausedMessage();
  if (paused) return paused;
  takeoverStep("聚焦窗口：" + title);
  try {
    if (IS_WIN) {
      const script = "$p = Get-Process | Where-Object " +
        "{$_.MainWindowTitle -like '*" + title.replace(/'/g, "''") +
        "*'} | Select-Object -First 1; " +
        "if (-not $p) { exit 2 }; " +
        "Add-Type @'\nusing System; using System.Runtime.InteropServices;\n" +
        "public class W { [DllImport(\"user32.dll\")] public static extern " +
        "bool SetForegroundWindow(IntPtr h); " +
        "[DllImport(\"user32.dll\")] public static extern bool " +
        "ShowWindow(IntPtr h,int n); }\n'@; " +
        "[W]::ShowWindow($p.MainWindowHandle,9) | Out-Null; " +
        "[W]::SetForegroundWindow($p.MainWindowHandle) | Out-Null; " +
        "Write-Output $p.MainWindowTitle";
      const [rc, out, err] = powershell(script);
      if (rc === 2) {
        return "没找到标题含「" + title + "」的窗口。先 list_windows 看看有哪些。";
      }
      if (rc !== 0) return "切换窗口失败：" + (err || out);
      logComputerAction("focus_window", "切到窗口 " + out);
      takeoverStep("已聚焦窗口：" + out, { last_result: out });
      return "已切到窗口：" + out + "。";
    }
    if (IS_MAC) {
      const [rc, out, err] = runSync("osascript", ["-e",
        'tell application "' + title.replace(/"/g, '\\"') + '" to activate']);
      if (rc !== 0) return "切换窗口失败：" + (err || out);
      logComputerAction("focus_window", "切到 " + title);
      takeoverStep("已聚焦窗口：" + title, { last_result: title });
      return "已切到：" + title + "。";
    }
    const r = xdotool(["search", "--name", title, "windowactivate"]);
    if (!r) return "切换窗口需要 xdotool（sudo apt install xdotool）。";
    if (r[0] !== 0) return "没找到标题含「" + title + "」的窗口。";
    logComputerAction("focus_window", "切到窗口 " + title);
    takeoverStep("已聚焦窗口：" + title, { last_result: title });
    return "已切到窗口：" + title + "。";
  } catch (e) { return "切换窗口失败：" + e.message; }
}
async function visionJson(cfg, prompt, imagePath) {
  cfg = cfg || {};
  let useCfg = cfg;
  if (!modelSupportsVision(cfg.model)) {
    let fallback = null;
    try {
      fallback = fallbackConfigs(cfg)
        .find(c => modelSupportsVision(c.model)) || null;
    } catch (_) {}
    if (!fallback) {
      throw new Error("当前模型 " + cfg.model +
        " 不支持看图，视觉定位用不了。换多模态模型" +
        "（qwen-vl / glm-4v / gpt-4o 等）或把备用模型配成多模态；" +
        "能直达打开的东西我仍会用路径/程序名打开，不靠点击。");
    }
    useCfg = fallback;
  }
  const imageUrl = "data:image/png;base64," +
    fs.readFileSync(imagePath).toString("base64");
  // noTools：定位器只输出 JSON，不带工具定义，避免模型回工具调用造成递归。
  const message = await callLLM(useCfg, [
    { role: "system", content: "你是屏幕元素定位器，只输出 JSON，不要解释。" },
    { role: "user", content: [
      { type: "text", text: prompt },
      { type: "image_url", image_url: { url: imageUrl } },
    ] },
  ], { noTools: true });
  let content = message && message.content;
  if (Array.isArray(content)) {
    content = content.map(part =>
      typeof part === "string" ? part : (part && part.text) || "").join("");
  }
  const parsed = parseVisionJson(content || "");
  if (parsed === null) {
    throw new Error("视觉模型没返回可解析的 JSON 坐标：" +
      String(content || "").slice(0, 200));
  }
  return parsed;
}
async function visualClickImpl(opts, expectedArg, cfgArg) {
  // 可注入 mock 的视觉点击核心：capture/locate/verify/mover/clicker/sleep。
  // Node 版 callLLM 是异步的，所以本函数返回 Promise<string>；
  // 注入的 mock 可以是同步函数，也可以返回 Promise。
  let o = {};
  if (typeof opts === "string") {
    o = { target: opts, expected: expectedArg, cfg: cfgArg };
  } else if (opts && typeof opts === "object") {
    o = opts;
  }
  const target = String(o.target || o.label || "").trim();
  if (!target) return "没说要点什么（给 target 元素描述，如「保存按钮」）。";
  const expected = String(o.expected || "");
  const cfg = o.cfg || null;
  const button = String(o.button || "left").toLowerCase();
  const dbl = !!o.double;
  const attempts = Math.max(1,
    Math.min(3, parseInt(o.maxAttempts ?? o.max_attempts ?? 3, 10) || 3));
  const capture = o.capture || (() => captureScreen(1600, false));
  const sleep = o.sleep ||
    (s => new Promise(resolve => setTimeout(resolve, s * 1000)));
  const locate = async shot => {
    if (o.locate) return o.locate(shot, target);
    return visionJson(cfg,
      "截图尺寸 " + shot.width + "x" + shot.height + "。定位「" + target +
      "」的中心点。只输出 JSON：" +
      "{\"found\":true,\"x\":像素x,\"y\":像素y," +
      "\"coordinate_space\":\"pixel\",\"confidence\":0到1," +
      "\"label\":\"你看到的元素\"}。找不到输出 {\"found\":false}。",
      shot.path);
  };
  const verify = async shot => {
    if (o.verify) {
      const v = await o.verify(shot, expected || target);
      return typeof v === "boolean" ? { ok: v, reason: "" } : v;
    }
    if (!expected) return { ok: true, reason: "未给预期结果，点后截图已留存" };
    return visionJson(cfg,
      "这是点击后的截图。判断是否达到预期：「" + expected + "」。只输出 JSON：" +
      "{\"ok\":true或false,\"reason\":\"简短原因\"}。",
      shot.path);
  };
  const move = async (x, y) => {
    if (o.mover) return o.mover(x, y, target);
    return smoothMouseMove(x, y, 0.45, target);
  };
  const click = async (x, y) => {
    if (o.clicker) return o.clicker(x, y, button, dbl);
    return toolMouseClick({ x, y, button, double: dbl, label: target,
      hover_seconds: 0.3 }, cfg);
  };
  if (!o.locate && cfg && !modelSupportsVision(cfg.model)) {
    let hasVisionFallback = false;
    try {
      hasVisionFallback = fallbackConfigs(cfg)
        .some(c => modelSupportsVision(c.model));
    } catch (_) {}
    if (!hasVisionFallback) {
      return "视觉定位失败：当前模型 " + cfg.model +
        " 不支持看图，视觉定位用不了。换多模态模型" +
        "（qwen-vl / glm-4v / gpt-4o 等）或把备用模型配成多模态；" +
        "能直达打开的东西我仍会用路径/程序名打开，不靠点击。";
    }
  }
  let lastReason = "";
  for (let attempt = 1; attempt <= attempts; attempt++) {
    const paused = pausedMessage();
    if (paused) return paused;
    takeoverStep("视觉定位第 " + attempt + "/" + attempts +
      " 次：截图找「" + target + "」");
    const shot = await capture();
    if (!shot || shot.error) return (shot && shot.error) || "截图失败。";
    let found;
    try {
      found = await locate(shot);
    } catch (e) { return "视觉定位失败：" + e.message; }
    if (!found || found.found === false) {
      lastReason = "截图里没找到「" + target + "」";
      takeoverStep(lastReason, { screenshot: shot.path });
      continue;
    }
    const screen = shot.screen || {};
    let point;
    try {
      point = mapScreenshotPoint(found.x, found.y, shot.width, shot.height,
        screen.width || shot.width, screen.height || shot.height,
        screen.origin_x || 0, screen.origin_y || 0,
        found.coordinate_space || "pixel");
    } catch (e) {
      lastReason = "定位坐标换算失败：" + e.message;
      continue;
    }
    const label = String(found.label || target);
    takeoverStep("已定位「" + label + "」到 (" + point.x + ", " + point.y +
      ")，平滑移动并悬停确认",
      { target: { x: point.x, y: point.y, label }, screenshot: shot.path });
    const moveErr = await move(point.x, point.y);
    if (moveErr) return String(moveErr);
    await sleep(0.3); // 悬停高亮确认，不盲点
    const result = await click(point.x, point.y);
    if (typeof result === "string" &&
        (result.includes("失败") || result.includes("暂停"))) {
      return result;
    }
    await sleep(0.6); // 等界面响应/加载
    const after = await capture();
    if (!after || after.error) {
      return "已点击「" + label + "」(" + point.x + ", " + point.y +
        ")，但点后截图验证失败：" + ((after && after.error) || "截图失败");
    }
    let verdict;
    try {
      verdict = await verify(after);
    } catch (e) {
      return "已点击「" + label + "」(" + point.x + ", " + point.y +
        ")，但验证模型出错：" + e.message;
    }
    if (verdict && verdict.ok) {
      const msg = "已视觉定位并点击「" + label + "」(" + point.x + ", " +
        point.y + ")，第 " + attempt + " 次尝试后截图验证通过：" +
        (verdict.reason || "达到预期");
      takeoverStep(msg, { mouse: { x: point.x, y: point.y },
        target: { x: point.x, y: point.y, label },
        screenshot: after.path, last_result: msg });
      logComputerAction("visual_click", msg);
      return msg;
    }
    lastReason = String((verdict && verdict.reason) || "点后没达到预期");
    takeoverStep("第 " + attempt + " 次点击未达预期：" + lastReason +
      "，重新截图定位纠正", { screenshot: after.path });
  }
  const msg = "视觉点击「" + target + "」试了 " + attempts +
    " 次仍没达到预期：" + lastReason + "。" +
    "我已停手汇报，没有继续乱点；请确认目标是否在当前窗口，" +
    "或让我改用路径直达/快捷键。";
  takeoverStep(msg, { active: false, last_result: msg });
  logComputerAction("visual_click", msg, false);
  return msg;
}
function toolVisualClick(args, cfg) {
  return visualClickImpl({
    target: args.target || args.label || "",
    expected: args.expected || "", cfg,
    button: String(args.button || "left").toLowerCase(),
    double: !!args.double, maxAttempts: args.max_attempts ?? 3,
  });
}
function toolTakeoverStatus() {
  const state = takeoverState();
  const pos = mousePositionCached();
  if (pos) state.mouse = pos;
  return JSON.stringify(state);
}
function toolClipboardGet() {
  try {
    let text = "";
    if (IS_WIN) {
      const [rc, out, err] = powershell("Get-Clipboard -Raw");
      if (rc !== 0) return "读剪贴板失败：" + (err || out);
      text = out;
    } else if (IS_MAC) {
      text = runSync("pbpaste", [])[1];
    } else {
      let done = false;
      for (const cmd of [["xclip", "-selection", "clipboard", "-o"],
                         ["xsel", "--clipboard", "--output"], ["wl-paste"]]) {
        if (whichSync(cmd[0])) { text = runSync(cmd[0], cmd.slice(1))[1]; done = true; break; }
      }
      if (!done) return "读剪贴板需要 xclip（sudo apt install xclip）。";
    }
    logComputerAction("clipboard_get", "读取剪贴板（" + text.length + " 字）");
    return text ? text.slice(0, 8000) : "（剪贴板是空的）";
  } catch (e) { return "读剪贴板失败：" + e.message; }
}
function toolClipboardSet(args) {
  const text = String(args.text || "");
  const { execFileSync } = require("child_process");
  try {
    if (IS_WIN) {
      const [rc, out, err] = powershell(
        "Set-Clipboard -Value '" + text.replace(/'/g, "''") + "'");
      if (rc !== 0) return "写剪贴板失败：" + (err || out);
    } else if (IS_MAC) {
      execFileSync("pbcopy", { input: Buffer.from(text, "utf8"), timeout: 15000 });
    } else {
      let done = false;
      for (const cmd of [["xclip", "-selection", "clipboard"],
                         ["xsel", "--clipboard", "--input"], ["wl-copy"]]) {
        if (whichSync(cmd[0])) {
          execFileSync(cmd[0], cmd.slice(1),
            { input: Buffer.from(text, "utf8"), timeout: 15000 });
          done = true; break;
        }
      }
      if (!done) return "写剪贴板需要 xclip（sudo apt install xclip）。";
    }
  } catch (e) { return "写剪贴板失败：" + e.message; }
  logComputerAction("clipboard_set", "写入剪贴板（" + text.length + " 字）");
  return "已把 " + text.length + " 个字放进剪贴板，你按 Ctrl+V 就能粘贴。";
}
function fmtBytes(n) {
  for (const unit of ["B", "KB", "MB", "GB", "TB"]) {
    if (n < 1024 || unit === "TB") return Math.round(n * 10) / 10 + " " + unit;
    n = n / 1024;
  }
}
function toolSystemInfo() {
  const os = require("os");
  const lines = [
    "系统：" + os.type() + " " + os.release() + "（" + os.arch() + "）",
    "电脑名：" + os.hostname(),
    "CPU 核心：" + os.cpus().length,
    "CPU=" + ((os.cpus()[0] || {}).model || "未知"),
    "内存总=" + fmtBytes(os.totalmem()),
    "内存空闲=" + fmtBytes(os.freemem()),
  ];
  try {
    if (IS_WIN) {
      const [rc, out] = powershell(
        "$bat=Get-CimInstance Win32_Battery | Select-Object -First 1; " +
        "if($bat){\"电池=$($bat.EstimatedChargeRemaining)%\"}");
      if (rc === 0 && out) lines.push(out);
    } else if (IS_MAC) {
      const [, out] = runSync("pmset", ["-g", "batt"]);
      const row = out.split("\n").find(r => r.includes("%"));
      if (row) lines.push("电池：" + row.trim());
    } else {
      const base = "/sys/class/power_supply";
      if (fs.existsSync(base)) {
        for (const name of fs.readdirSync(base)) {
          const cap = path.join(base, name, "capacity");
          if (name.startsWith("BAT") && fs.existsSync(cap)) {
            lines.push("电池=" + fs.readFileSync(cap, "utf8").trim() + "%");
            break;
          }
        }
      }
    }
  } catch (_) {}
  try {
    if (fs.statfsSync) {
      const st = fs.statfsSync(USER_HOME);
      lines.push("主硬盘：共 " + fmtBytes(st.blocks * st.bsize) +
        "，空闲 " + fmtBytes(st.bavail * st.bsize));
    }
  } catch (_) {}
  logComputerAction("system_info", "查看系统信息");
  return lines.join("\n");
}
function toolSetVolume(args) {
  const level = Math.max(0, Math.min(100, parseInt(args.level, 10)));
  if (isNaN(level)) return "没说音量调到多少（level 给 0-100）。";
  try {
    if (IS_WIN) {
      const [rc, out, err] = powershell(
        "$w=New-Object -ComObject WScript.Shell; " +
        "1..50 | ForEach-Object { $w.SendKeys([char]174) }; " +
        "$steps=[math]::Round(" + level + "/2); " +
        "if($steps -gt 0){ 1..$steps | ForEach-Object { $w.SendKeys([char]175) } }");
      if (rc !== 0) return "调音量失败：" + (err || out);
    } else if (IS_MAC) {
      const [rc, out, err] = runSync("osascript",
        ["-e", "set volume output volume " + level]);
      if (rc !== 0) return "调音量失败：" + err;
    } else {
      let done = false;
      for (const cmd of [["pactl", "set-sink-volume", "@DEFAULT_SINK@", level + "%"],
                         ["amixer", "set", "Master", level + "%"]]) {
        if (whichSync(cmd[0])) {
          done = runSync(cmd[0], cmd.slice(1))[0] === 0;
          if (done) break;
        }
      }
      if (!done) return "调音量失败：没找到 pactl/amixer。";
    }
  } catch (e) { return "调音量失败：" + e.message; }
  logComputerAction("set_volume", "音量调到 " + level);
  return "音量已调到约 " + level + "。";
}
function toolSetBrightness(args) {
  const level = Math.max(0, Math.min(100, parseInt(args.level, 10)));
  if (isNaN(level)) return "没说亮度调到多少（level 给 0-100）。";
  try {
    if (IS_WIN) {
      const [rc, out, err] = powershell(
        "(Get-WmiObject -Namespace root/WMI -Class " +
        "WmiMonitorBrightnessMethods).WmiSetBrightness(1," + level + ")");
      if (rc !== 0) {
        return "调亮度失败：" + (err || out) +
          "（台式机外接显示器通常调不了，笔记本内置屏才行）";
      }
    } else if (IS_MAC) {
      return "macOS 调亮度需要额外工具，当前版本做不了。" +
        "你按键盘上的亮度键调，或者让我用快捷键试试。";
    } else if (whichSync("brightnessctl")) {
      const [rc, out, err] = runSync("brightnessctl", ["set", level + "%"]);
      if (rc !== 0) return "调亮度失败：" + err;
    } else {
      return "调亮度需要 brightnessctl（sudo apt install brightnessctl）。";
    }
  } catch (e) { return "调亮度失败：" + e.message; }
  logComputerAction("set_brightness", "亮度调到 " + level);
  return "亮度已调到 " + level + "。";
}
async function toolCheckUpdate() {
  const result = await checkUpdate();
  if (result.error) {
    return "我现在是 v" + VERSION + "。查最新版没查成：" + result.error;
  }
  if (result.has_update) {
    return "有新版本！我现在是 v" + VERSION + "，最新是 v" + result.latest + "。" +
      (result.notes ? "\n更新说明：\n" + result.notes : "") +
      "\n你说一声「更新吧」，我就自己更新（配置和记忆都会保留），更新完重启生效。";
  }
  return "我现在是 v" + VERSION + "，已经是最新版了（刚去 GitHub 仓库查过）。";
}
async function toolSelfUpdate() {
  const result = await checkUpdate();
  if (result.error) return "更新前检查失败：" + result.error;
  if (!result.has_update) return "我已经是最新版 v" + VERSION + "，不用更新。";
  let backupNote = "";
  try { backupNote = "已先备份你的数据到 " + backupBeforeUpgrade() + "。"; }
  catch (_) {}
  const [ok, message] = await applyUpdate(false);
  logComputerAction("self_update",
    "自我更新到 v" + result.latest + "：" + message, ok);
  if (ok) {
    return "已从 v" + VERSION + " 更新到 v" + result.latest + "。" +
      backupNote + message +
      "\n请重启我让新版生效：在终端运行 olaagent gateway restart，或关掉窗口重新打开。";
  }
  return "更新没成功：" + message + backupNote;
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
      case "list_files": return toolListFiles(args, cfg);
      case "read_file": return toolReadFile(args, cfg);
      case "write_file": return toolWriteFile(args, cfg);
      case "make_folder": return toolMakeFolder(args, cfg);
      case "move_file": return toolMoveFile(args, cfg);
      case "copy_file": return toolCopyFile(args, cfg);
      case "delete_file": return toolDeleteFile(args, cfg);
      case "search_files": return toolSearchFiles(args, cfg);
      case "open_file": return toolOpenFile(args, cfg);
      case "list_processes": return toolListProcesses(args);
      case "kill_process": return toolKillProcess(args);
      case "screenshot_screen": return toolScreenshotScreen();
      case "mouse_move": return toolMouseMove(args);
      case "mouse_click": return toolMouseClick(args);
      case "mouse_drag": return toolMouseDrag(args);
      case "keyboard_type": return toolKeyboardType(args);
      case "keyboard_hotkey": return toolKeyboardHotkey(args);
      case "open_target": return toolOpenTarget(args, cfg);
      case "open_app": return toolOpenApp(args, cfg);
      case "visual_click": return await toolVisualClick(args, cfg);
      case "list_windows": return toolListWindows();
      case "focus_window": return toolFocusWindow(args);
      case "wait_window": return toolWaitWindow(args);
      case "takeover_status": return toolTakeoverStatus();
      case "clipboard_get": return toolClipboardGet();
      case "clipboard_set": return toolClipboardSet(args);
      case "system_info": return toolSystemInfo();
      case "set_volume": return toolSetVolume(args);
      case "set_brightness": return toolSetBrightness(args);
      case "check_update": return await toolCheckUpdate();
      case "self_update": return await toolSelfUpdate();
      case "remember": return toolRemember(args);
      case "search_memory": {
        const hits = searchMemory(args.query || "",
          parseInt(args.limit, 10) || 8);
        if (!hits.length) return "记忆里没搜到相关内容。";
        return hits.map(h => "[" + h.source + "/" + h.title + "] " +
          h.text).join("\n");
      }
      case "spawn_subagent": {
        const task = spawnSubagent(args.task || "",
          { title: args.title || "", agent_id: args.agent_id || "main",
            visibility: args.visibility, model: args.model,
            provider: args.provider, thinking: args.thinking });
        return "子代理已在后台开工：" + task.title + "（" + task.id +
          "）。用 list_subagents 看进度，不要干等，先继续手头的事。";
      }
      case "list_subagents": {
        const tasks = listSubagents(parseInt(args.limit, 10) || 10);
        if (!tasks.length) return "还没有子代理任务。";
        return tasks.map(t => t.id + " " + t.status + " " +
          (t.progress || 0) + "% " +
          String(t.result || t.error || t.title).slice(0, 160)).join("\n");
      }
      case "create_goal": {
        const goal = createGoal(args.title || "", args.notes || "");
        return "目标已记下：" + goal.title + "（" + goal.id + "）";
      }
      case "list_goals": {
        const goals = listGoals();
        if (!goals.length) return "还没有目标。";
        return goals.map(g => g.id + " [" + g.status + " " +
          (g.progress || 0) + "%] " + g.title).join("\n");
      }
      case "update_goal": {
        const goal = updateGoal(args.id || "",
          { status: args.status, progress: args.progress,
            notes: args.notes });
        return goal ? "目标已更新：" + goal.title + " " + goal.progress + "%"
          : "没找到这个目标。";
      }
      case "collect_subagents": {
        const out = await collectSubagents(args.task_ids,
          !!args.wait, parseInt(args.timeout, 10) || 60);
        return out.summary;
      }
      case "search_sessions": {
        const hits = searchSessions(args.query || "",
          parseInt(args.limit, 10) || 20);
        if (!hits.length) return "历史会话里没搜到相关内容。";
        return hits.map(h => "[" + h.title + "] " +
          h.snippets.join(" / ")).join("\n");
      }
      case "fetch_url": return await toolFetchUrl(args, cfg);
      case "web_fetch": return await toolFetchUrl(args, cfg);
      case "web_search": return await toolWebSearch(args, cfg);
      case "generate_image": return await toolGenerateImage(args, cfg);
      case "text_to_speech": return await toolTextToSpeech(args, cfg);
      case "send_voice_message": return await toolSendVoiceMessage(args, cfg);
      case "read_document": return toolReadDocument(args, cfg);
      case "write_document": return toolWriteDocument(args, cfg);
      case "get_current_time": return toolGetCurrentTime();
      case "create_reminder": return toolCreateReminder(args);
      case "list_reminders": return toolListReminders();
      case "run_command": return await toolRunCommand(args, cfg);
      case "configure_channel": {
        const channel = String(args.channel || "");
        const values = args.values || {};
        if (!values || typeof values !== "object" || Array.isArray(values)) {
          return "参数错误：values 必须是对象，如 " +
            "{\"feishu_app_id\": \"cli_xxx\", \"feishu_app_secret\": \"...\"}。请按这个格式重试。";
        }
        const result = await configureChannel(channel, values, { cfg });
        if (!result.ok) {
          try {
            recordLesson("配置" + channel + "通道时填错被拦下：" +
              result.errors.join("；").slice(0, 160) +
              "。下次填通道先逐字段核对格式，用 configure_channel 工具，不要自己写 config。");
          } catch (_) {}
        }
        return result.message;
      }
      case "channel_status": {
        const rows = await channelDoctor(cfg, !!args.test);
        return rows.map(([cid, ok, note]) =>
          (ok ? "[好] " : "[注意] ") + cid + "：" + note).join("\n");
      }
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

function validateToolArgs(name, args, cfg) {
  if (!args || typeof args !== "object" || Array.isArray(args)) {
    return "参数错误：" + name + " 的参数必须是 JSON 对象，如 " +
      "{\"path\": \"桌面/奥拉\"}。请按工具定义改好参数重试，不要原样重试。";
  }
  let schema = null;
  const fullCfg = Object.assign({}, cfg);
  delete fullCfg._tool_names; delete fullCfg._include_dynamic_tools;
  for (const tool of toolDefinitions(fullCfg)) {
    if (tool.function && tool.function.name === name) {
      schema = tool.function.parameters || {};
      break;
    }
  }
  if (!schema) return "";
  const props = schema.properties || {};
  const errors = [];
  for (const required of schema.required || []) {
    if (args[required] === undefined || args[required] === null ||
        args[required] === "") {
      errors.push("缺少必填参数 " + required + "（" +
        ((props[required] || {}).type || "string") + "）");
    }
  }
  const typeOk = { string: v => typeof v === "string",
    number: v => typeof v === "number",
    boolean: v => typeof v === "boolean",
    object: v => v && typeof v === "object" && !Array.isArray(v),
    array: v => Array.isArray(v) };
  for (const [key, value] of Object.entries(args)) {
    const expected = (props[key] || {}).type;
    if (expected && typeOk[expected] && value !== null &&
        value !== undefined && !typeOk[expected](value)) {
      errors.push("参数 " + key + " 类型不对：应为 " + expected +
        "，收到 " + typeof value);
    }
  }
  if (!errors.length) return "";
  const example = {};
  for (const k of schema.required || []) {
    example[k] = "<" + ((props[k] || {}).type || "string") + ">";
  }
  return "参数错误，没有执行 " + name + "：" + errors.join("；") +
    "。正确格式示例：" + JSON.stringify(example) +
    "。请改好参数后重试，不要原样重试，也不要编造已完成。";
}
function toolDefinitions(cfg) {
  const fn = (name, desc, props, required) => ({
    type: "function",
    function: { name, description: desc,
      parameters: { type: "object", properties: props, required } },
  });
  const tools = [
    fn("list_files", "列出文件夹内容。path 可用相对路径（workspace 里）、别名（桌面/文档/下载/主页）或绝对路径",
      { path: { type: "string", description: "默认 .（workspace）" } }, []),
    fn("read_file", "读取文件（相对/别名/绝对路径都行）", { path: { type: "string" } }, ["path"]),
    fn("write_file", "把内容写入文件（全盘任意位置含桌面，自动建文件夹；path 可用桌面/名字.txt 等别名或绝对路径）",
      { path: { type: "string" }, content: { type: "string" } }, ["path", "content"]),
    fn("make_folder", "新建文件夹（全盘任意位置，含桌面）。主人说在桌面新建文件夹就直接调这个，path=桌面/名字，如 path=桌面/奥拉；不要口头拒绝",
      { path: { type: "string" } }, ["path"]),
    fn("move_file", "移动/重命名文件或文件夹",
      { path: { type: "string" }, dest: { type: "string" } }, ["path", "dest"]),
    fn("copy_file", "复制文件或文件夹",
      { path: { type: "string" }, dest: { type: "string" } }, ["path", "dest"]),
    fn("delete_file", "删除文件/文件夹（默认进回收站可恢复；permanent=true 永久删除需主人确认）",
      { path: { type: "string" }, permanent: { type: "boolean" } }, ["path"]),
    fn("search_files", "在文件夹里按文件名或内容搜文件（默认搜整个用户目录）",
      { keyword: { type: "string" }, content: { type: "string" },
        path: { type: "string" } }, []),
    fn("open_file", "按路径直达打开文件或文件夹（文件夹用资源管理器，文件用默认程序；不要去桌面找图标点）", { path: { type: "string" } }, ["path"]),
    fn("open_target", "可靠接管首选：按路径/程序名/网址直达打开文件夹、文件、程序或网页，并等待窗口出现。打开桌面文件夹用 target=桌面/名字，打开记事本用 target=记事本；能直达绝不点击图标",
      { target: { type: "string" }, window_title: { type: "string" },
        wait_window: { type: "boolean" }, timeout: { type: "number" } },
      ["target"]),
    fn("remember", "把重要信息记进长期记忆", { content: { type: "string" } }, ["content"]),
    fn("search_memory", "语义混合搜索长期记忆/每日笔记/会话/经验/教训（TF-IDF+同义词+向量）",
      { query: { type: "string" }, limit: { type: "number" } }, ["query"]),
    fn("spawn_subagent", "派一个子代理在后台并行处理独立子任务，自己继续主线；可指定可见/隐藏、模型与 thinking",
      { task: { type: "string" }, title: { type: "string" },
        agent_id: { type: "string" },
        visibility: { type: "string", description: "visible/hidden" },
        model: { type: "string" }, provider: { type: "string" },
        thinking: { type: "string" } }, ["task"]),
    fn("collect_subagents", "汇总子代理结果（可等待全部完成）",
      { task_ids: { type: "array", items: { type: "string" } },
        wait: { type: "boolean" }, timeout: { type: "number" } }, []),
    fn("search_sessions", "跨会话搜索历史对话（标题+全部消息，含归档）",
      { query: { type: "string" }, limit: { type: "number" } }, ["query"]),
    fn("list_subagents", "查看子代理任务进度与结果",
      { limit: { type: "number" } }, []),
    fn("create_goal", "记下一个要跟踪的目标",
      { title: { type: "string" }, notes: { type: "string" } }, ["title"]),
    fn("list_goals", "查看目标列表与进度", {}, []),
    fn("update_goal", "更新目标状态/进度/备注",
      { id: { type: "string" }, status: { type: "string" },
        progress: { type: "number" }, notes: { type: "string" } }, ["id"]),
    fn("fetch_url", "抓取一个网页并转成文本（同 web_fetch）",
      { url: { type: "string" }, max_chars: { type: "number" } }, ["url"]),
    fn("web_search", "联网搜索（DuckDuckGo 免费源或 Brave/Tavily/SerpApi）",
      { query: { type: "string" }, limit: { type: "number" } }, ["query"]),
    fn("web_fetch", "抓取网页正文转文本",
      { url: { type: "string" }, max_chars: { type: "number" } }, ["url"]),
    fn("generate_image", "生成图片并保存到 workspace/images（需图像 Key）",
      { prompt: { type: "string" }, size: { type: "string" },
        model: { type: "string" } }, ["prompt"]),
    fn("text_to_speech", "把文字合成语音文件（需 TTS Key；浏览器模式用界面朗读）",
      { text: { type: "string" }, voice: { type: "string" } }, ["text"]),
    fn("send_voice_message", "合成并发送语音消息到 Telegram/飞书",
      { text: { type: "string" }, channel: { type: "string" },
        chat_id: { type: "string" } }, ["text"]),
    fn("read_document", "读取 .docx/.xlsx 文档内容",
      { path: { type: "string" } }, ["path"]),
    fn("write_document", "写入 .docx（text）或 .xlsx（rows 二维数组）",
      { path: { type: "string" }, text: { type: "string" },
        rows: { type: "array", items: { type: "array" } } }, ["path"]),
    fn("get_current_time", "获取当前日期时间", {}, []),
    fn("create_reminder", "创建提醒，到点在界面通知你",
      { text: { type: "string" },
        delay_minutes: { type: "number", description: "几分钟后提醒" },
        at: { type: "string", description: "HH:MM 或 ISO 日期时间" } }, ["text"]),
    fn("list_reminders", "查看还没到点的提醒", {}, []),
    fn("run_command", "在主人的电脑上运行任意命令（普通命令直接执行，危险命令系统会先请主人确认）",
      { command: { type: "string" }, cwd: { type: "string" },
        timeout: { type: "number" }, background: { type: "boolean" } }, ["command"]),
    fn("list_processes", "查看电脑上正在运行的进程", { keyword: { type: "string" } }, []),
    fn("kill_process", "结束某个进程（先 list_processes 查 pid）",
      { pid: { type: "number" } }, ["pid"]),
    fn("screenshot_screen", "截取整个屏幕，保存在 workspace/screenshots", {}, []),
    fn("mouse_move", "平滑移动鼠标到屏幕坐标 (x, y)（仪表盘同步位置）",
      { x: { type: "number" }, y: { type: "number" },
        smooth: { type: "boolean" } }, ["x", "y"]),
    fn("visual_click", "必须点击时才用：先截图，用多模态模型定位目标元素，平滑移动+悬停确认后点击，点后截图验证，没达预期自动重新定位重试最多3次。能用 open_target/快捷键直达时不要用它",
      { target: { type: "string", description: "元素描述，如 保存按钮" },
        expected: { type: "string", description: "点后预期结果，用于截图验证" },
        button: { type: "string" }, double: { type: "boolean" },
        max_attempts: { type: "number" } }, ["target"]),
    fn("mouse_click", "鼠标点击（可给坐标，不给点当前位置；button left/right/middle，double 双击）",
      { x: { type: "number" }, y: { type: "number" },
        button: { type: "string" }, double: { type: "boolean" } }, []),
    fn("mouse_drag", "鼠标拖拽",
      { from_x: { type: "number" }, from_y: { type: "number" },
        to_x: { type: "number" }, to_y: { type: "number" } },
      ["from_x", "from_y", "to_x", "to_y"]),
    fn("keyboard_type", "用键盘输入文字（打到当前焦点窗口）",
      { text: { type: "string" } }, ["text"]),
    fn("keyboard_hotkey", "按快捷键（优先于鼠标）：keys=[\"win\",\"e\"] 资源管理器、[\"ctrl\",\"l\"] 地址栏输入路径、[\"ctrl\",\"s\"] 保存、[\"alt\",\"tab\"] 切窗口",
      { keys: { type: "array", items: { type: "string" } } }, ["keys"]),
    fn("open_app", "打开电脑上的程序，如 记事本/微信/飞书/浏览器 或完整路径",
      { app: { type: "string" } }, ["app"]),
    fn("list_windows", "列出当前打开的窗口", {}, []),
    fn("focus_window", "按标题聚焦/切换窗口（title 给标题关键词）",
      { title: { type: "string" } }, ["title"]),
    fn("wait_window", "等待某个窗口出现再操作（打开程序后先等加载，不要盲点）",
      { title: { type: "string" }, timeout: { type: "number" } }, ["title"]),
    fn("takeover_status", "查看电脑接管状态：当前步骤、鼠标位置、目标、是否暂停", {}, []),
    fn("clipboard_get", "读取剪贴板内容", {}, []),
    fn("clipboard_set", "把文字放进剪贴板", { text: { type: "string" } }, ["text"]),
    fn("system_info", "查看电脑信息：系统/CPU/内存/磁盘/电池", {}, []),
    fn("set_volume", "调系统音量 0-100", { level: { type: "number" } }, ["level"]),
    fn("set_brightness", "调屏幕亮度 0-100", { level: { type: "number" } }, ["level"]),
    fn("check_update", "去 GitHub 仓库查 olaagent 最新版本并和当前版本对比", {}, []),
    fn("self_update", "把自己更新到最新版（保留配置和记忆，更新后提示重启）", {}, []),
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
  tools.push(fn("configure_channel",
    "结构化配置通道（飞书/Telegram/Discord/企微/钉钉等）：字段格式校验+" +
    "真验证（换token/发测试消息）+失败回滚不覆盖旧配置。主人让你填/改通道" +
    "凭证时必须用这个工具，禁止自己写 config.json 或用命令改凭证。" +
    "channel 可选 feishu_bot/feishu_webhook/telegram/discord/wecom/" +
    "dingtalk/whatsapp/wechat；values 是字段对象，飞书机器人如 " +
    "{\"feishu_app_id\": \"cli_xxx\", \"feishu_app_secret\": \"...\"}，" +
    "App ID 必须 cli_ 开头。填之前逐字段和主人核对，工具返回掩码确认。",
    { channel: { type: "string" }, values: { type: "object" } },
    ["channel", "values"]));
  tools.push(fn("channel_status",
    "查看各通道配置状态（test=true 真发测试验证）。主人问通道通没通、" +
    "配置完要自检时用这个，不要凭感觉说通了。",
    { test: { type: "boolean" } }, []));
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
  const pluginNames = new Set();
  try {
    const existing = new Set(tools.map(t => t.function.name));
    for (const t of pluginToolDefinitions(cfg)) {
      pluginNames.add(t.function.name);
      if (!existing.has(t.function.name)) tools.push(t);
    }
  } catch (_) {}
  let result = tools.filter(t =>
    toolPolicyFor(t.function.name, cfg && cfg._agent_id) !== "deny");
  // 意图路由子集：简单问答 []（不带工具定义直答），行动任务只带相关工具
  if (cfg && Array.isArray(cfg._tool_names)) {
    const allow = new Set(cfg._tool_names);
    result = result.filter(t => allow.has(t.function.name) ||
      (cfg._include_dynamic_tools &&
        (t.function.name.startsWith("mcp__") ||
         pluginNames.has(t.function.name))));
  }
  return result;
}

// ---------- 大脑调用 ----------
class LLMError extends Error {}
class LLMCancelled extends LLMError {}
function checkCancel(cfg) {
  const fn = cfg && cfg._should_cancel;
  if (typeof fn === "function" && fn()) throw new LLMCancelled("已停止");
}
function providerProtocol(cfg) {
  const prov = PROVIDERS.find(p => p.id === (cfg.provider || "deepseek"));
  return prov ? (prov.protocol || "openai") : "openai";
}
function thinkingLevel(cfg) {
  const v = String((cfg && cfg.thinking) || "auto").toLowerCase();
  return ["off", "low", "medium", "high", "auto"].includes(v) ? v : "auto";
}
function thinkingParams(cfg) {
  const level = thinkingLevel(cfg);
  return {
    off: { temperature: 0.7, max_tokens: 4096, effort: "" },
    low: { temperature: 0.5, max_tokens: 4096, effort: "low" },
    medium: { temperature: 0.7, max_tokens: 8192, effort: "medium" },
    high: { temperature: 0.7, max_tokens: 16384, effort: "high" },
    auto: { temperature: 0.3, max_tokens: 8192, effort: "medium" },
  }[level];
}
function effectiveConfig(agentId, modelOverride, providerOverride, thinkingOverride) {
  const cfg = loadConfig();
  const agent = agentConfig(agentId || "main");
  if (agent.provider) {
    cfg.provider = agent.provider;
    const prov = PROVIDERS.find(x => x.id === agent.provider);
    if (prov && prov.base_url) cfg.base_url = prov.base_url;
  }
  if (agent.model) cfg.model = agent.model;
  if (agent.thinking) cfg.thinking = agent.thinking;
  if (providerOverride) {
    cfg.provider = providerOverride;
    const prov = PROVIDERS.find(x => x.id === providerOverride);
    if (prov && prov.base_url) cfg.base_url = prov.base_url;
  }
  if (modelOverride) cfg.model = modelOverride;
  if (thinkingOverride) cfg.thinking = thinkingOverride;
  cfg._agent_id = agentId || "main";
  return cfg;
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
    resp = await httpRequest("POST", url, allHeaders, payload, MODEL_TIMEOUT_MS);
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
async function callOpenAI(cfg, messages, opts) {
  const base = (cfg.base_url || "https://api.deepseek.com").replace(/\/+$/, "");
  const url = base.endsWith("/chat/completions") ? base : base + "/chat/completions";
  const headers = {};
  const key = apiKeyFor(cfg);
  if (key) headers.Authorization = "Bearer " + key;
  const tp = thinkingParams(cfg);
  const payload = { model: cfg.model || "deepseek-chat", messages,
    temperature: tp.temperature, max_tokens: tp.max_tokens };
  if (tp.effort) payload.reasoning_effort = tp.effort;
  if (!(opts && opts.noTools)) {
    const defs = toolDefinitions(cfg);
    if (defs.length) {
      payload.tools = defs;
      payload.tool_choice = "auto";
    }
  }
  const data = await postBrainJson(url, payload, headers);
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
function buildAnthropicPayload(cfg, messages, opts) {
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
  const tpA = thinkingParams(cfg);
  const payload = { model: cfg.model || "claude-sonnet-4-5",
    max_tokens: tpA.max_tokens, messages: converted,
    temperature: tpA.temperature };
  if (thinkingLevel(cfg) === "medium" || thinkingLevel(cfg) === "high") {
    payload.thinking = { type: "enabled",
      budget_tokens: thinkingLevel(cfg) === "high" ? 10240 : 4096 };
    payload.temperature = 1.0;
    payload.max_tokens = Math.max(payload.max_tokens,
      payload.thinking.budget_tokens + 4096);
  }
  const anthropicDefs = (opts && opts.noTools) ? [] : toolDefinitions(cfg);
  if (anthropicDefs.length) {
    payload.tools = anthropicDefs.map(tool => {
      const func = tool.function || {};
      return { name: func.name || "", description: func.description || "",
        input_schema: func.parameters || { type: "object", properties: {} } };
    });
  }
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
async function callAnthropic(cfg, messages, opts) {
  let base = (cfg.base_url || "https://api.anthropic.com").replace(/\/+$/, "");
  if (base.endsWith("/v1")) base = base.slice(0, -3);
  const data = await postBrainJson(base + "/v1/messages",
    buildAnthropicPayload(cfg, messages, opts),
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
function buildGeminiPayload(cfg, messages, opts) {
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
  const declarations = ((opts && opts.noTools) ? []
    : toolDefinitions(cfg)).map(tool => {
    const func = tool.function || {};
    return { name: func.name || "", description: func.description || "",
      parameters: geminiSchema(func.parameters) };
  });
  const tpG = thinkingParams(cfg);
  const payload = { contents, generationConfig: {
    temperature: tpG.temperature, maxOutputTokens: tpG.max_tokens } };
  if (declarations.length) {
    payload.tools = [{ functionDeclarations: declarations }];
  }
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
async function callGemini(cfg, messages, opts) {
  let base = (cfg.base_url ||
    "https://generativelanguage.googleapis.com/v1beta").replace(/\/+$/, "");
  if (base.endsWith("/openai")) base = base.slice(0, -7);
  const model = cfg.model || "gemini-2.5-flash";
  const data = await postBrainJson(
    base + "/models/" + model + ":generateContent",
    buildGeminiPayload(cfg, messages, opts),
    { "x-goog-api-key": apiKeyFor(cfg) });
  const usage = data.usageMetadata || {};
  try { recordUsage(cfg, { prompt_tokens: usage.promptTokenCount || 0,
    completion_tokens: usage.candidatesTokenCount || 0 }); } catch (_) {}
  if (!data.candidates) throw new LLMError(
    "大脑返回的内容看不懂：" + JSON.stringify(data).slice(0, 500));
  return parseGeminiResponse(data);
}
async function callLLMOnce(cfg, messages, opts) {
  const protocol = providerProtocol(cfg);
  if (protocol === "anthropic") return callAnthropic(cfg, messages, opts);
  if (protocol === "gemini") return callGemini(cfg, messages, opts);
  if (protocol === "cloud") {
    const prov = providerById(cfg.provider || "");
    throw new LLMError((prov.label || cfg.provider) +
      " 需要云厂商的签名/OAuth 凭证，原生直连还没内置。" +
      "解决办法：改用它的 OpenAI 兼容网关（如 OpenRouter），" +
      "或在 setup 里选「OpenAI 兼容自定义」填兼容端点。");
  }
  return callOpenAI(cfg, messages, opts);
}
function modelsData() {
  return loadJson(path.join(DATA_DIR, "models.json"), { fallbacks: [], aliases: {} });
}
function resolveModelName(name) {
  const aliases = modelsData().aliases || {};
  return aliases[name] || name;
}
function normalizeFallback(raw) {
  if (raw && typeof raw === "object") {
    if (raw.provider && raw.model) return raw.provider + ":" + raw.model;
    return String(raw.model || "");
  }
  return String(raw || "").trim();
}
function loadFallbacks() {
  const data = modelsData();
  return (data.fallbacks || []).map(normalizeFallback).filter(Boolean);
}
function fallbackConfigs(cfg) {
  const out = [];
  for (const raw of modelsData().fallbacks || []) {
    const alt = Object.assign({}, cfg);
    if (raw && typeof raw === "object") {
      if (!raw.model) continue;
      if (raw.provider) alt.provider = raw.provider;
      if (raw.base_url) alt.base_url = raw.base_url;
      else if (raw.provider) {
        const prov = PROVIDERS.find(p => p.id === raw.provider);
        if (prov && prov.base_url) alt.base_url = prov.base_url;
      }
      if (raw.api_key) alt.api_key = decryptSecret(raw.api_key);
      else if (raw.provider) {
        const prov = PROVIDERS.find(p => p.id === raw.provider);
        const envKey = prov ? providerEnvKey(prov) : "";
        if (envKey) alt.api_key = envKey;
      }
      alt.model = resolveModelName(raw.model);
      out.push(alt);
      continue;
    }
    const item = String(raw || "").trim();
    if (!item) continue;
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
async function callLLM(cfg, messages, opts) {
  const primary = Object.assign({}, cfg, { model: resolveModelName(cfg.model || "") });
  if (!primary.api_key) primary.api_key = apiKeyFor(primary);
  const chain = [primary].concat(fallbackConfigs(cfg)).slice(0, MODEL_MAX_ATTEMPTS);
  let lastError = null;
  for (const attempt of chain) {
    checkCancel(attempt);
    try { return await callLLMOnce(attempt, messages, opts); }
    catch (e) {
      if (e instanceof LLMCancelled) throw e;
      lastError = e;
    }
  }
  if (chain.length > 1) throw new LLMError("主模型和 " + (chain.length - 1) +
    " 个备用模型都失败了。最后的错误：" + (lastError && lastError.message));
  throw lastError;
}
// ---------- 真流式（与 Python core/brain.py 一致） ----------
function httpStreamLines(urlStr, headers, bodyBuf, onLine, timeoutMs) {
  return new Promise((resolve, reject) => {
    let u;
    try { u = new URL(urlStr); } catch (e) { reject(e); return; }
    const lib = u.protocol === "https:" ? https : http;
    const req = lib.request({
      method: "POST", hostname: u.hostname,
      port: u.port || (u.protocol === "https:" ? 443 : 80),
      path: u.pathname + u.search, headers: headers || {},
    }, res => {
      const chunks = [];
      let buffer = "";
      res.setEncoding("utf8");
      res.on("data", chunk => {
        if (res.statusCode < 200 || res.statusCode >= 300) {
          chunks.push(chunk);
          return;
        }
        buffer += chunk;
        let idx;
        while ((idx = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, idx).replace(/\r$/, "");
          buffer = buffer.slice(idx + 1);
          try { onLine(line); } catch (e) { req.destroy(e); return; }
        }
      });
      res.on("end", () => {
        if (res.statusCode < 200 || res.statusCode >= 300) {
          const text = chunks.join("");
          reject(new LLMError(friendlyHttp(res.statusCode) +
            (text ? "（原始信息：" + text.slice(0, 200) + "）" : "")));
          return;
        }
        if (buffer.trim()) {
          try { onLine(buffer.replace(/\r$/, "")); }
          catch (e) { reject(e); return; }
        }
        resolve();
      });
      res.on("error", reject);
    });
    req.setTimeout(timeoutMs || MODEL_STREAM_IDLE_MS,
      () => req.destroy(new LLMError("模型超过 " +
        Math.round((timeoutMs || MODEL_STREAM_IDLE_MS) / 1000) +
        " 秒没新数据，像是卡住了，已停止等待。点发送重试，或换个模型。")));
    req.on("error", e => {
      if (e instanceof LLMError) reject(e);
      else reject(new LLMError(friendlyNetwork(e.message)));
    });
    if (bodyBuf) req.write(bodyBuf);
    req.end();
  });
}
async function iterSseJson(url, payloadObj, headers, onData, shouldCancel) {
  const payload = Buffer.from(JSON.stringify(payloadObj), "utf8");
  const allHeaders = Object.assign({}, headers, {
    "Content-Type": "application/json", "Accept": "text/event-stream",
    "Content-Length": payload.length });
  let done = false;
  await httpStreamLines(url, allHeaders, payload, rawLine => {
    if (typeof shouldCancel === "function" && shouldCancel()) {
      throw new LLMCancelled("已停止");
    }
    if (done) return;
    let line = String(rawLine || "").trim();
    if (!line || line.startsWith(":") || line.startsWith("event:")) return;
    if (line.startsWith("data:")) line = line.slice(5).trim();
    if (line === "[DONE]") { done = true; return; }
    let data;
    try { data = JSON.parse(line); } catch (_) { return; }
    onData(data);
  }, MODEL_STREAM_IDLE_MS);
}
function createOpenAIStreamParser(onDelta) {
  const state = { contentParts: [], toolCalls: new Map(), usage: null,
    sawChunk: false, finalMessage: null };
  return {
    state,
    push(data) {
      state.sawChunk = true;
      if (data.usage) state.usage = data.usage;
      const choices = data.choices || [];
      if (!choices.length) return;
      const choice = choices[0] || {};
      if (choice.message && !choice.delta) {
        const msg = choice.message;
        if (msg.content) onDelta(msg.content);
        state.finalMessage = msg;
        return;
      }
      const delta = choice.delta || choice.message || {};
      const think = delta.reasoning_content || delta.reasoning || "";
      if (think) onDelta(think, "reasoning");
      const text = delta.content || "";
      if (text) { state.contentParts.push(text); onDelta(text); }
      for (const tc of delta.tool_calls || []) {
        const idx = tc.index === undefined ? state.toolCalls.size : tc.index;
        let current = state.toolCalls.get(idx);
        if (!current) {
          current = { id: tc.id || "call_" + idx, type: "function",
            function: { name: "", arguments: "" } };
          state.toolCalls.set(idx, current);
        }
        if (tc.id) current.id = tc.id;
        const func = tc.function || {};
        if (func.name) current.function.name += func.name;
        if (func.arguments) current.function.arguments += func.arguments;
      }
    },
    finish() {
      if (!state.sawChunk) throw new LLMError("大脑流式接口没有返回内容。");
      if (state.finalMessage) return state.finalMessage;
      const message = { role: "assistant",
        content: state.contentParts.join("") };
      if (state.toolCalls.size) {
        message.tool_calls = Array.from(state.toolCalls.keys())
          .sort((a, b) => a - b).map(k => state.toolCalls.get(k));
      }
      return message;
    },
  };
}
function createAnthropicStreamParser(onDelta) {
  const state = { contentParts: [], blocks: new Map(), usage: {},
    sawChunk: false };
  return {
    state,
    push(data) {
      state.sawChunk = true;
      const kind = data.type;
      if (kind === "message_start") {
        Object.assign(state.usage, (data.message || {}).usage || {});
      } else if (kind === "content_block_start") {
        const block = data.content_block || {};
        const idx = data.index === undefined ? state.blocks.size : data.index;
        state.blocks.set(idx, { type: block.type, id: block.id,
          name: block.name || "", text: block.text || "", arguments: "" });
        if (block.type === "text" && block.text) {
          state.contentParts.push(block.text);
          onDelta(block.text);
        }
      } else if (kind === "content_block_delta") {
        const idx = data.index === undefined ? 0 : data.index;
        let block = state.blocks.get(idx);
        if (!block) {
          block = { type: "text", text: "", arguments: "" };
          state.blocks.set(idx, block);
        }
        const delta = data.delta || {};
        if (delta.type === "text_delta" && delta.text) {
          block.text = (block.text || "") + delta.text;
          state.contentParts.push(delta.text);
          onDelta(delta.text);
        } else if (delta.type === "thinking_delta" && delta.thinking) {
          onDelta(delta.thinking, "reasoning");
        } else if (delta.type === "input_json_delta") {
          block.arguments = (block.arguments || "") +
            String(delta.partial_json || "");
        }
      } else if (kind === "message_delta") {
        Object.assign(state.usage, data.usage || {});
      } else if (kind === "error") {
        throw new LLMError("大脑流式接口出错：" +
          JSON.stringify(data.error || data).slice(0, 300));
      }
    },
    finish() {
      if (!state.sawChunk) throw new LLMError("大脑流式接口没有返回内容。");
      const message = { role: "assistant",
        content: state.contentParts.join("") };
      const toolCalls = [];
      for (const idx of Array.from(state.blocks.keys()).sort((a, b) => a - b)) {
        const block = state.blocks.get(idx);
        if (block.type === "tool_use") {
          toolCalls.push({ id: block.id || "call_" + idx, type: "function",
            function: { name: block.name || "",
              arguments: block.arguments || "{}" } });
        }
      }
      if (toolCalls.length) message.tool_calls = toolCalls;
      return message;
    },
  };
}
function createGeminiStreamParser(onDelta) {
  const state = { contentParts: [], toolCalls: [], usage: {},
    sawChunk: false };
  return {
    state,
    push(data) {
      state.sawChunk = true;
      if (data.usageMetadata) state.usage = data.usageMetadata;
      const candidates = data.candidates || [];
      const parts = candidates.length
        ? ((candidates[0].content || {}).parts || []) : [];
      for (const part of parts) {
        if (part.text && part.thought) { onDelta(part.text, "reasoning"); }
        else if (part.text) { state.contentParts.push(part.text); onDelta(part.text); }
        else if (part.functionCall) {
          state.toolCalls.push({
            id: "call_" + state.toolCalls.length, type: "function",
            function: { name: part.functionCall.name || "",
              arguments: JSON.stringify(part.functionCall.args || {}) } });
        }
      }
    },
    finish() {
      if (!state.sawChunk) throw new LLMError("大脑流式接口没有返回内容。");
      const message = { role: "assistant",
        content: state.contentParts.join("") };
      if (state.toolCalls.length) message.tool_calls = state.toolCalls;
      return message;
    },
  };
}
function parseOpenAIStreamChunks(chunks, onDelta) {
  const parser = createOpenAIStreamParser(onDelta || (() => {}));
  for (const c of chunks || []) parser.push(c);
  return parser.finish();
}
function parseAnthropicStreamChunks(chunks, onDelta) {
  const parser = createAnthropicStreamParser(onDelta || (() => {}));
  for (const c of chunks || []) parser.push(c);
  return parser.finish();
}
function parseGeminiStreamChunks(chunks, onDelta) {
  const parser = createGeminiStreamParser(onDelta || (() => {}));
  for (const c of chunks || []) parser.push(c);
  return parser.finish();
}
async function callOpenAIStream(cfg, messages, onDelta) {
  const base = (cfg.base_url || "https://api.deepseek.com")
    .replace(/\/+$/, "");
  const url = base.endsWith("/chat/completions")
    ? base : base + "/chat/completions";
  const headers = {};
  const key = apiKeyFor(cfg);
  if (key) headers.Authorization = "Bearer " + key;
  const parser = createOpenAIStreamParser(onDelta);
  const tpS = thinkingParams(cfg);
  const streamDefs = toolDefinitions(cfg);
  const streamPayload = {
    model: cfg.model || "deepseek-chat", messages,
    temperature: tpS.temperature, max_tokens: tpS.max_tokens,
    stream: true, stream_options: { include_usage: true },
  };
  if (streamDefs.length) {
    streamPayload.tools = streamDefs;
    streamPayload.tool_choice = "auto";
  }
  if (tpS.effort) streamPayload.reasoning_effort = tpS.effort;
  await iterSseJson(url, streamPayload, headers, data => parser.push(data), cfg._should_cancel);
  const message = parser.finish();
  try { recordUsage(cfg, parser.state.usage); } catch (_) {}
  return message;
}
async function callAnthropicStream(cfg, messages, onDelta) {
  let base = (cfg.base_url || "https://api.anthropic.com")
    .replace(/\/+$/, "");
  if (base.endsWith("/v1")) base = base.slice(0, -3);
  const payload = buildAnthropicPayload(cfg, messages);
  payload.stream = true;
  const parser = createAnthropicStreamParser(onDelta);
  await iterSseJson(base + "/v1/messages", payload,
    { "x-api-key": apiKeyFor(cfg), "anthropic-version": "2023-06-01" },
    data => parser.push(data), cfg._should_cancel);
  const message = parser.finish();
  try {
    recordUsage(cfg, {
      prompt_tokens: parser.state.usage.input_tokens || 0,
      completion_tokens: parser.state.usage.output_tokens || 0 });
  } catch (_) {}
  return message;
}
async function callGeminiStream(cfg, messages, onDelta) {
  let base = (cfg.base_url ||
    "https://generativelanguage.googleapis.com/v1beta").replace(/\/+$/, "");
  if (base.endsWith("/openai")) base = base.slice(0, -7);
  const model = cfg.model || "gemini-2.5-flash";
  const parser = createGeminiStreamParser(onDelta);
  await iterSseJson(
    base + "/models/" + model + ":streamGenerateContent?alt=sse",
    buildGeminiPayload(cfg, messages),
    { "x-goog-api-key": apiKeyFor(cfg) }, data => parser.push(data),
    cfg._should_cancel);
  const message = parser.finish();
  try {
    recordUsage(cfg, {
      prompt_tokens: parser.state.usage.promptTokenCount || 0,
      completion_tokens: parser.state.usage.candidatesTokenCount || 0 });
  } catch (_) {}
  return message;
}
async function callLLMOnceStream(cfg, messages, onDelta) {
  const protocol = providerProtocol(cfg);
  if (protocol === "anthropic") return callAnthropicStream(cfg, messages, onDelta);
  if (protocol === "gemini") return callGeminiStream(cfg, messages, onDelta);
  if (protocol === "cloud") {
    const message = await callLLMOnce(cfg, messages);
    if (message.content) onDelta(message.content);
    return message;
  }
  return callOpenAIStream(cfg, messages, onDelta);
}
async function callLLMStream(cfg, messages, onDelta) {
  onDelta = onDelta || (() => {});
  const primary = Object.assign({}, cfg,
    { model: resolveModelName(cfg.model || "") });
  if (!primary.api_key) primary.api_key = apiKeyFor(primary);
  const chain = [primary].concat(fallbackConfigs(cfg)).slice(0, MODEL_MAX_ATTEMPTS);
  let lastError = null;
  for (const attempt of chain) {
    let emitted = false;
    const emit = text => {
      if (text) { emitted = true; onDelta(text); }
    };
    checkCancel(attempt);
    try { return await callLLMOnceStream(attempt, messages, emit); }
    catch (e) {
      if (e instanceof LLMCancelled) throw e;
      lastError = e;
      if (emitted) throw e;
    }
  }
  if (chain.length > 1) {
    throw new LLMError("主模型和 " + (chain.length - 1) +
      " 个备用模型都失败了。最后的错误：" +
      (lastError && lastError.message));
  }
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
const PENDING_META = new Map();
const RUNNING = new Map(); // session_id -> {cancelled} 停止按钮
function cancelChat(sessionId) {
  sessionId = String(sessionId || "");
  let hit = false;
  let runs = [];
  const run = RUNNING.get(sessionId);
  if (run) runs = [run];
  else if (RUNNING.size) runs = Array.from(RUNNING.values());
  const procs = [];
  for (const r of runs) {
    r.cancelled = true; hit = true;
    for (const proc of (r.procs || [])) procs.push(proc);
  }
  for (const [approvalId, state] of [...PENDING.entries()]) {
    if (!runs.length || state.session_id === sessionId ||
        runs.includes(RUNNING.get(state.session_id))) {
      PENDING.delete(approvalId);
      PENDING_META.delete(approvalId);
      hit = true;
    }
  }
  for (const proc of procs) killProcessTree(proc);
  return hit;
}
function cancelAllChats() { return cancelChat(""); }
let _httpServer = null;
function setHttpServer(server) {
  _httpServer = server;
  try {
    fs.mkdirSync(DATA_DIR, { recursive: true });
    fs.writeFileSync(path.join(DATA_DIR, "gateway.pid"), String(process.pid));
  } catch (_) {}
}
function stopAllWork() {
  try { cancelAllChats(); } catch (_) {}
  try {
    for (const t of listSubagents(50)) {
      if (["queued", "running", "cancelling"].includes(t.status)) cancelSubagent(t.id);
    }
  } catch (_) {}
}
function scheduleShutdown() {
  if (!_httpServer && process.env.OLA_ALLOW_SHUTDOWN !== "1") return false;
  setTimeout(() => { stopAllWork(); process.exit(0); }, 600);
  return true;
}
function scheduleRestart() {
  if (!_httpServer) return false;
  const server = _httpServer;
  setTimeout(() => {
    stopAllWork();
    try { server.close(); } catch (_) {}
    process.env.OLA_NO_BROWSER = "1";
    const argv = process.argv.slice(1);
    if (argv.length < 2) argv.push("start");
    try {
      const child = spawn(process.execPath, argv,
        { detached: true, stdio: "ignore", env: process.env });
      child.unref();
    } catch (_) {}
    setTimeout(() => process.exit(0), 300);
  }, 600);
  return true;
}
function chatRunning(sessionId) { return RUNNING.has(String(sessionId || "")); }
function pendingQuestions() {
  return Array.from(PENDING_META.values())
    .sort((a, b) => a.created_at - b.created_at);
}
function describeAction(name, args) {
  if (name === "run_command") return String(args.command || "");
  if (name.startsWith("browser_")) {
    return "浏览器操作 " + name + " " + (args.selector || args.text || "");
  }
  const labels = {
    delete_file: "永久删除 " + (args.path || ""),
    kill_process: "结束进程 pid " + (args.pid || ""),
    mouse_click: "鼠标点击 (" + (args.x ?? "当前") + ", " + (args.y ?? "") + ")",
    mouse_drag: "鼠标拖拽",
    keyboard_type: "键盘输入：" + String(args.text || "").slice(0, 60),
    keyboard_hotkey: "快捷键 " + (args.keys || []).join("+"),
    open_app: "打开程序 " + (args.app || ""),
    open_target: "直达打开 " + (args.target || args.path || args.app || ""),
    visual_click: "视觉定位点击 " + (args.target || args.label || ""),
    wait_window: "等待窗口 " + (args.title || ""),
    takeover_status: "查看接管状态",
    focus_window: "切换到窗口 " + (args.title || ""),
    clipboard_set: "写入剪贴板",
    set_volume: "音量调到 " + (args.level ?? ""),
    set_brightness: "亮度调到 " + (args.level ?? ""),
    self_update: "把自己更新到最新版（保留配置和记忆）",
    send_feishu: "发消息到飞书群：" + String(args.text || "").slice(0, 60),
    send_channel: "发消息到 " + (args.channel || "") + "：" +
      String(args.text || "").slice(0, 60),
    spawn_subagent: "派子代理后台处理：" + String(args.task || "").slice(0, 80),
  };
  return labels[name] || name;
}
function emitEvent(state, event) {
  if (state && state.on_event) {
    try { state.on_event(event); } catch (e) {
      if (e instanceof SubagentCancelled) throw e;
    }
  }
}
function emitProgress(state, phase, label, tool) {
  if (!state.on_event) return;
  const started = (state._run && state._run.started_at) || Date.now() / 1000;
  const plan = state.plan || [];
  const [maxSteps, budget] = budgetLimits(state);
  emitEvent(state, {
    type: "progress", phase, label, tool: tool || "",
    session_id: state.session_id || "",
    step: state.step || 0, max_steps: maxSteps,
    budget_ms: Math.round(budget * 1000),
    tools_done: (state.tool_events || []).length,
    elapsed_ms: Math.round((Date.now() / 1000 - started) * 1000),
    plan: plan.map(i => Object.assign({}, i)),
    plan_done: plan.filter(i => ["done", "failed"].includes(i.status)).length,
    plan_total: plan.length,
  });
}
function planAddTools(state, toolCalls) {
  if (!state.plan) state.plan = [];
  const items = [];
  for (const tc of toolCalls) {
    const func = tc.function || {};
    const name = func.name || "";
    let args = {};
    try { args = JSON.parse(func.arguments || "{}"); } catch (_) {}
    let label = describeAction(name, args);
    if (label === name) {
      let target = "";
      for (const key of ["path", "app", "title", "channel", "query", "url", "name"]) {
        if (args[key]) { target = String(args[key]).slice(0, 40); break; }
      }
      label = name + (target ? "：" + target : "");
    }
    const item = { text: label, tool: name, status: "pending" };
    state.plan.push(item);
    items.push(item);
  }
  return items;
}
function finalize(state, reply) {
  if (RUNNING.get(state.session_id) === state._run) {
    RUNNING.delete(state.session_id);
  }
  saveSessionMessage(state.session_id, "assistant", reply,
    state.agent_id, state.channel);
  try {
    const task = state.task_text || "";
    const tools = (state.tool_events || []).map(e => e.tool).filter(Boolean);
    if (task && (tools.length || task.length >= 8)) {
      recordExperience(task, reply, tools,
        !String(reply).startsWith("我已经连续做了") &&
          !String(reply).startsWith("先暂停汇报"));
    }
  } catch (_) {}
  const cancelled = String(reply).startsWith("已停止");
  for (const item of state.plan || []) {
    if (item.status === "active") item.status = cancelled ? "failed" : "done";
    else if (item.status === "pending" && !cancelled) item.status = "done";
  }
  emitProgress(state, cancelled ? "cancelled" : "done",
    cancelled ? "已停止" : "完成");
  const result = { status: "done", session_id: state.session_id, reply,
    tool_events: state.tool_events };
  emitEvent(state, Object.assign({ type: "done" }, result));
  return result;
}
function stateCancelled(state) {
  return !!(state._run && state._run.cancelled);
}

// ---------- 工具循环治理 ----------
const EXPLORE_CMD_RE = /(^|[;&|]\s*)(dir|ls|find|findstr|grep|cat|type|more|tree|get-childitem|get-content|select-string|get-item|test-path)\b/i;
const CONFIG_HINT_RE = /config\.json|olaagent|appdata|\.olaagent/i;
const CHANNEL_TASK_RE = /飞书|feishu|lark|telegram|discord|钉钉|dingtalk|企业微信|企微|wecom|whatsapp|微信|通道|channel/i;
function isExploration(name, args) {
  args = args || {};
  if (name === "run_command") {
    const cmd = String(args.command || "");
    return EXPLORE_CMD_RE.test(cmd) || CONFIG_HINT_RE.test(cmd);
  }
  if (name === "list_files" || name === "search_files") return true;
  if (name === "read_file") return CONFIG_HINT_RE.test(String(args.path || ""));
  return false;
}
function budgetLimits(state) {
  const cfg = state.cfg || {};
  return [Math.max(1, parseInt(cfg.task_max_steps || MAX_STEPS, 10) || MAX_STEPS),
    Math.max(1, parseFloat(cfg.task_budget_seconds || TASK_BUDGET_SECONDS) || TASK_BUDGET_SECONDS)];
}
function elapsedSeconds(state) {
  const started = (state._run && state._run.started_at) || Date.now() / 1000;
  return Math.max(0, Date.now() / 1000 - started);
}
function budgetExceeded(state) {
  const [maxSteps, budget] = budgetLimits(state);
  if ((state.step || 0) >= maxSteps) return "步数";
  if (elapsedSeconds(state) > budget) return "时长";
  return "";
}
function finalizeBudgetPause(state, reason) {
  const [maxSteps, budget] = budgetLimits(state);
  const tools = (state.tool_events || []).map(e => e.tool).filter(Boolean);
  const reply = "先暂停汇报一下：这个任务已用 " + (state.step || 0) +
    " 步（预算 " + maxSteps + " 步）、" + Math.floor(elapsedSeconds(state)) +
    " 秒（预算 " + Math.floor(budget) + " 秒），" + reason +
    "到上限了，我先停在这里不无限绕。进展：共调用工具 " + tools.length +
    " 次（" + (tools.slice(-6).join("、") || "无") + "），最后一步是 " +
    (tools[tools.length - 1] || "还没开始调用工具") +
    "。你回复「继续」我就接着干，或告诉我换个做法；回复「停止」就结束。" +
    toolResultsDigest(state);
  emitProgress(state, "budget_paused", "已达任务预算，暂停汇报");
  return finalize(state, reply);
}
// run_command 纯探索硬拦截（全任务生效，不只通道任务）：dir/ls/cat/
// find/grep 翻文件一律改用专用工具；与真实命令拼在一起的（如
// cd x && npm test）不拦。碰 config.json 的命令也硬拦（专用工具/设置页）。
const EXPLORE_SEGMENT_RE = /^\s*(dir|ls|tree|cat|type|more|find|findstr|grep|head|tail|get-childitem|get-content|select-string|get-item|test-path)\b/i;
function runCommandExploreBlock(command) {
  const cmd = String(command || "");
  if (/config\.json/i.test(cmd)) {
    return "【效率治理】禁止用 run_command 读写 config.json（里面有" +
      "加密凭证）。通道用 channel_status/configure_channel，其他设置" +
      "引导主人去设置页。请立刻改用专用工具。";
  }
  const segments = cmd.split(/&&|\|\||[;|&\n]/)
    .map(s => s.trim()).filter(Boolean)
    .filter(s => !/^(cd|chdir|set-location|pushd|popd|echo|cls|clear)\b/i.test(s));
  if (!segments.length) return "";
  const inner = segments.map(s => {
    const m = s.match(/powershell(?:\.exe)?\s+(?:-\w+\s+)*-command\s+["']?(.+)$/i);
    return m ? m[1] : s;
  });
  if (!inner.every(s => EXPLORE_SEGMENT_RE.test(s))) return "";
  const first = inner[0].toLowerCase();
  const alt = /^(cat|type|more|head|tail|get-content)/.test(first)
    ? "read_file" : /^(find|findstr|grep|select-string)/.test(first)
    ? "search_files" : "list_files";
  return "【效率治理】禁止用 run_command 探索文件（dir/ls/cat/find/" +
    "grep 等），系统已硬拦截、没有执行。请改用专用工具 " + alt +
    "（路径可用桌面/文档/下载别名或绝对路径），直接干活不要绕圈。";
}
const READONLY_TOOLS = new Set([
  "list_files", "read_file", "search_files", "read_document",
  "list_processes", "list_windows", "takeover_status", "clipboard_get",
  "system_info", "check_update", "channel_status", "search_memory",
  "search_sessions", "list_subagents", "list_goals", "list_reminders",
  "get_current_time", "fetch_url", "web_fetch", "web_search",
  "screenshot_screen",
]);
function toolResultFailed(result) {
  const head = String(result || "").slice(0, 90);
  return /(执行出错|失败|不存在|已拦截|参数错误|未知工具|未知浏览器工具|格式不对|没通过|没有保存|超时|被工具策略拒绝|出网已被)/.test(head);
}
// 工具结果回填精简：长结果截断保头尾，别把上下文撑爆拖慢下一轮
function truncateToolResult(name, result) {
  const cap = ["read_file", "read_document", "fetch_url", "web_fetch"]
    .includes(name) ? 8000 : 5000;
  return capText(String(result === undefined || result === null
    ? "" : result), cap);
}
// 记录一次工具结果：失败计数（换路拦截依据）+ 结果留档（最终汇报拼装）
function recordToolOutcome(state, name, result) {
  const text = truncateToolResult(name, result);
  if (!state.tool_failures) state.tool_failures = {};
  if (toolResultFailed(text)) {
    state.tool_failures[name] = (state.tool_failures[name] || 0) + 1;
  } else {
    state.tool_failures[name] = 0;
  }
  noteToolOutcome(state, name, text);
  return text;
}
function noteToolOutcome(state, name, text) {
  if (!state.tool_results) state.tool_results = [];
  state.tool_results.push({ tool: name,
    text: capText(String(text || ""), 600) });
  if (state.tool_results.length > 12) {
    state.tool_results = state.tool_results.slice(-12);
  }
}
function toolResultsDigest(state) {
  const rows = (state.tool_results || []).slice(-6);
  if (!rows.length) return "";
  return "\n已执行的工具结果：\n" + rows.map(r =>
    "- " + r.tool + "：" + String(r.text).replace(/\s+/g, " ")
      .slice(0, 300)).join("\n");
}
// 最终回复保障：工具跑完后模型无输出/报错，用工具真实结果拼装汇报，
// 绝不静默完成、也不编造成功。
function composeToolReport(state, reason) {
  const rows = (state.tool_results || []).slice(-8);
  if (!rows.length) return "";
  return "我已经实际执行了下面这些（工具真实结果）：" +
    toolResultsDigest(state) +
    "\n（模型最后" + (reason || "没有给出总结") +
    "，以上是已完成/已查到的内容；需要我接着做就回复「继续」，或告诉我下一步。）";
}
function governanceBlock(state, name, args) {
  args = args || {};
  // 工具失败快速换路：同工具已失败 2 次，第三次硬拦截并提示换方法
  const failures = (state.tool_failures || {})[name] || 0;
  if (failures >= 2) {
    return "【效率治理】工具 " + name + " 已连续失败 " + failures +
      " 次，第三次调用已拦截、没有执行。不要再原样重试：换一个工具、" +
      "换参数/路径，或直接向主人说明卡在哪、需要什么信息。";
  }
  const explore = isExploration(name, args);
  if (explore && CHANNEL_TASK_RE.test(state.task_text || "")) {
    return "【效率治理】这是通道配置任务，禁止用 " + name +
      " 翻文件/找 config。先调 channel_status 看状态，再用 configure_channel " +
      "填凭证（飞书 channel=feishu_bot）。请立刻改用这两个专用工具。";
  }
  if (name === "run_command") {
    const block = runCommandExploreBlock(args.command);
    if (block) return block;
  }
  if (name === "read_file" && /config\.json/i.test(String(args.path || ""))) {
    return "【效率治理】config.json 里有加密凭证，不能用文件工具读。" +
      "通道状态用 channel_status，改通道用 configure_channel。";
  }
  if (explore && (state.explore_streak || 0) >= EXPLORE_LIMIT) {
    return "【效率治理】你已连续探索 " + state.explore_streak +
      " 次，停下不要再绕。改用专用工具直接干，或向主人汇报卡在哪。";
  }
  const sig = name + ":" + JSON.stringify(args || {});
  if (((state.tool_signatures || {})[sig] || 0) >= 3) {
    return "【效率治理】工具 " + name + " 已用相同参数调用 3 次，不要原样重试。";
  }
  return "";
}
function governanceRecord(state, name, args) {
  state.explore_streak = isExploration(name, args) ? (state.explore_streak || 0) + 1 : 0;
  if (!state.tool_signatures) state.tool_signatures = {};
  const sig = name + ":" + JSON.stringify(args || {});
  state.tool_signatures[sig] = (state.tool_signatures[sig] || 0) + 1;
}
// 收集连续的独立只读工具调用并行执行（保序回填）；遇到写操作/确认/
// 参数错误/治理拦截就断开，回到逐个处理路径。
function collectReadonlyBatch(state, calls, startIdx, cfg) {
  const batch = [];
  let exploreStreak = state.explore_streak || 0;
  for (let j = startIdx; j < calls.length; j++) {
    const tc = calls[j];
    const name = (tc.function || {}).name || "";
    if (!READONLY_TOOLS.has(name)) break;
    let args = null;
    try { args = JSON.parse((tc.function || {}).arguments || "{}"); }
    catch (_) {}
    if (validateToolArgs(name, args, cfg)) break;
    if (toolDecision(name, args, cfg, state.agent_id) !== "allow") break;
    if (governanceBlock(state, name, args)) break;
    if (isExploration(name, args)) {
      if (exploreStreak >= EXPLORE_LIMIT) break;
      exploreStreak += 1;
    } else exploreStreak = 0;
    const planItems = state._plan_items || [];
    batch.push({ tc, idx: j, name, args,
      planItem: j < planItems.length ? planItems[j] : null });
  }
  return batch;
}
function finishToolCall(state, item, rawResult) {
  const result = recordToolOutcome(state, item.name, rawResult);
  if (item.planItem) {
    item.planItem.status = toolResultFailed(result) ? "failed" : "done";
  }
  emitProgress(state, "tool", "工具 " + item.name + " 已完成", item.name);
  state.tool_events.push({ tool: item.name, summary: result.slice(0, 200) });
  emitEvent(state, { type: "tool", tool: item.name,
    summary: result.slice(0, 200) });
  state.messages.push({ role: "tool",
    tool_call_id: item.tc.id || ("call_" + item.idx), content: result });
}
async function runLoop(state) {
  const cfg = state.cfg || effectiveConfig(state.agent_id);
  state.cfg = cfg;
  if (!state.tool_events) state.tool_events = [];
  if (!state.tool_results) state.tool_results = [];
  if (!state.tool_failures) state.tool_failures = {};
  cfg._should_cancel = () => stateCancelled(state);
  if (!state._run) state._run = { cancelled: false, started_at: Date.now() / 1000 };
  if (!state._run.procs) state._run.procs = new Set();
  cfg._register_proc = proc => state._run.procs.add(proc);
  cfg._unregister_proc = proc => state._run.procs.delete(proc);
  while (true) {
    if (stateCancelled(state)) {
      return finalize(state, "已停止。需要我继续就再说一声。");
    }
    if (state.pending_calls !== null && state.pending_calls !== undefined) {
      const calls = state.pending_calls;
      let idx = state.pending_index;
      while (idx < calls.length) {
        // 独立只读工具并行（Promise.all 保序），写操作仍逐个串行
        const batch = collectReadonlyBatch(state, calls, idx, cfg);
        if (batch.length >= 2) {
          if (budgetExceeded(state)) {
            return finalizeBudgetPause(state, budgetExceeded(state));
          }
          for (const item of batch) {
            governanceRecord(state, item.name, item.args);
            if (item.planItem) item.planItem.status = "active";
          }
          emitProgress(state, "tool", "并行调用 " + batch.length +
            " 个只读工具：" + batch.map(i => i.name).join("、"));
          const results = await Promise.all(batch.map(item =>
            executeTool(item.name, item.args, cfg)
              .catch(e => "工具 " + item.name + " 执行出错：" + e.message)));
          if (stateCancelled(state)) {
            return finalize(state, "已停止。需要我继续就再说一声。");
          }
          batch.forEach((item, i) => finishToolCall(state, item, results[i]));
          idx += batch.length;
          continue;
        }
        const tc = calls[idx];
        const func = tc.function || {};
        const name = func.name || "";
        let args = null;
        try { args = JSON.parse(func.arguments || "{}"); } catch (_) {}
        const planItems = state._plan_items || [];
        const planItem = idx < planItems.length ? planItems[idx] : null;
        const item = { tc, idx, name, args, planItem };
        // 治理拦截先于参数校验：同工具失败 2 次后第三次直接换路
        const block = governanceBlock(state, name, args || {});
        if (block) {
          state.governance_blocks = (state.governance_blocks || 0) + 1;
          if (planItem) planItem.status = "failed";
          emitProgress(state, "tool", "效率治理：拦下绕远路的 " + name, name);
          state.tool_events.push({ tool: name, summary: "效率治理拦下，未执行" });
          emitEvent(state, { type: "tool", tool: name, summary: "效率治理拦下，未执行" });
          noteToolOutcome(state, name, block);
          state.messages.push({ role: "tool",
            tool_call_id: tc.id || ("call_" + idx), content: block });
          idx += 1;
          if (state.governance_blocks >= 3) {
            state.pending_calls = null; state.pending_index = 0;
            return finalizeBudgetPause(state, "反复绕远路");
          }
          continue;
        }
        const argError = validateToolArgs(name, args, cfg);
        if (argError) {
          if (planItem) planItem.status = "failed";
          emitProgress(state, "tool",
            "工具 " + name + " 参数不对，让大脑改后重试", name);
          state.tool_events.push({ tool: name, summary: "参数错误，已让大脑改后重试" });
          emitEvent(state, { type: "tool", tool: name,
            summary: "参数错误，已让大脑改后重试" });
          recordToolOutcome(state, name, argError);
          state.messages.push({ role: "tool",
            tool_call_id: tc.id || ("call_" + idx), content: argError });
          idx += 1;
          continue;
        }
        const decision = toolDecision(name, args, cfg, state.agent_id);
        if (decision === "deny") {
          if (planItem) planItem.status = "failed";
          emitProgress(state, "tool", "工具 " + name + " 被策略拒绝", name);
          const result = "这个操作被工具策略拒绝（approvals tools）。请不要重试，换个办法或向你说明。";
          state.tool_events.push({ tool: name, summary: "策略拒绝执行" });
          emitEvent(state, { type: "tool", tool: name,
            summary: "策略拒绝执行" });
          noteToolOutcome(state, name, result);
          state.messages.push({ role: "tool", tool_call_id: tc.id || ("call_" + idx), content: result });
          idx += 1;
          continue;
        }
        if (decision === "confirm") {
          const approvalId = crypto.randomBytes(16).toString("hex");
          state.pending_index = idx;
          PENDING.set(approvalId, state);
          PENDING_META.set(approvalId, {
            approval_id: approvalId, tool: name,
            summary: describeAction(name, args),
            args_text: JSON.stringify(args).slice(0, 500),
            agent_id: state.agent_id || "main",
            session_id: state.session_id,
            created_at: Date.now() / 1000 });
          const approval = {
            status: "pending_approval", session_id: state.session_id,
            approval_id: approvalId, command: describeAction(name, args),
            tool_events: state.tool_events,
          };
          if (planItem) planItem.status = "active";
          emitProgress(state, "approval",
            "等待你确认：" + describeAction(name, args), name);
          emitEvent(state, Object.assign({ type: "approval" }, approval));
          return approval;
        }
        if (stateCancelled(state)) {
          return finalize(state, "已停止。需要我继续就再说一声。");
        }
        const overBudget = budgetExceeded(state);
        if (overBudget) return finalizeBudgetPause(state, overBudget);
        governanceRecord(state, name, args);
        if (planItem) planItem.status = "active";
        emitProgress(state, "tool", "调用工具 " + name, name);
        const result = await executeTool(name, args, cfg);
        if (stateCancelled(state)) {
          return finalize(state, "已停止。需要我继续就再说一声。");
        }
        finishToolCall(state, item, result);
        idx += 1;
      }
      state.pending_calls = null;
      state.pending_index = 0;
      continue;
    }
    const over = budgetExceeded(state);
    if (over) return finalizeBudgetPause(state, over);
    state.step += 1;
    emitProgress(state, "waiting_model",
      "思考中，等待模型回复（第 " + state.step + " 步）");
    let message;
    try {
      let streaming = false;
      message = state.on_event
        ? await callLLMStream(cfg, state.messages, (text, kind) => {
            if (kind === "reasoning") {
              emitEvent(state, { type: "reasoning", text });
              return;
            }
            if (!streaming) {
              streaming = true;
              emitProgress(state, "organizing", "整理回复中");
            }
            emitEvent(state, { type: "delta", text });
          })
        : await callLLM(cfg, state.messages);
    } catch (e) {
      if (e instanceof SubagentCancelled) throw e;
      if (e instanceof LLMCancelled) {
        return finalize(state, "已停止。需要我继续就再说一声。");
      }
      // 最终回复保障：工具已跑完但模型报错，用工具结果拼装汇报
      const report = composeToolReport(state, "出错了（" + e.message + "）");
      return finalize(state, report || e.message);
    }
    const toolCalls = message.tool_calls || [];
    const content = message.content || "";
    if (!toolCalls.length) {
      if (String(content).trim()) return finalize(state, content);
      // 工具后模型无输出：拼装工具结果汇报，不静默完成
      const report = composeToolReport(state, "没有给出总结");
      return finalize(state, report ||
        "（大脑没有返回内容，再试一次吧）");
    }
    state.messages.push({ role: "assistant", content, tool_calls: toolCalls });
    state._plan_items = planAddTools(state, toolCalls);
    emitProgress(state, "thinking",
      "已定计划 " + toolCalls.length + " 项，开始执行");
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
async function startChat(sessionId, userText, image, options) {
  if (image && typeof image === "object") { options = image; image = null; }
  options = options || {};
  const onEvent = options.onEvent || options.on_event || null;
  const agentId = options.agent_id || "main";
  const channel = options.channel || "web";
  const cfg = effectiveConfig(agentId,
    options.model_override || options.model,
    options.provider_override || options.provider,
    options.thinking_override || options.thinking);
  if (!sessionId) sessionId = crypto.randomBytes(6).toString("hex");
  const history = sessionHistory(sessionId, 60);
  const slash = String(userText || "").trim().toLowerCase();
  if (slash === "/stop" || slash === "/cancel") {
    const hit = cancelChat(sessionId);
    const reply = hit ? "已停止当前任务。可以发新消息了。"
      : "现在没有正在运行的任务，不用停。可以直接发新消息。";
    saveSessionMessage(sessionId, "user", userText, agentId, channel);
    saveSessionMessage(sessionId, "assistant", reply, agentId, channel);
    return { status: "done", session_id: sessionId, reply, tool_events: [] };
  }
  if (slash === "/restart" || slash === "/reboot") {
    saveSessionMessage(sessionId, "user", userText, agentId, channel);
    let reply = "正在重启 ola 服务，几秒后刷新页面就能继续。" +
      "如果没回来，在终端运行 olaagent gateway start。";
    if (!scheduleRestart()) reply = "重启没能自动完成。请在终端运行 olaagent restart 手动重启服务。";
    saveSessionMessage(sessionId, "assistant", reply, agentId, channel);
    return { status: "done", session_id: sessionId, reply, tool_events: [] };
  }
  saveSessionMessage(sessionId, "user", userText, agentId, channel);
  try {
    if (userText && detectCorrection(userText)) recordLesson(userText);
  } catch (_) {}
  const prov = providerById(cfg.provider || "deepseek");
  if (prov.need_key && !cfg.api_key) {
    const reply = "我还没接上大脑呢。请在终端运行 olaagent setup 按提示填好 Key，" +
      "或者点右上角「设置」粘贴保存，然后再跟我说话。Key 只存在你这台电脑上，不会发给任何人。";
    saveSessionMessage(sessionId, "assistant", reply, agentId, channel);
    return { status: "need_setup", session_id: sessionId, reply, tool_events: [] };
  }
  if (image && !modelSupportsVision(cfg.model)) {
    const reply = "你发了图片，但当前模型 " + cfg.model + " 不支持看图。" +
      "换一个多模态模型（比如 qwen-vl、glm-4v、gpt-4o）再发，" +
      "或者把图片里的文字打出来发我。";
    saveSessionMessage(sessionId, "assistant", reply, agentId, channel);
    return { status: "done", session_id: sessionId, reply, tool_events: [] };
  }
  const userMsg = image
    ? { role: "user", content: [
        { type: "text", text: userText || "看看这张图片" },
        { type: "image_url", image_url: { url: image } }] }
    : { role: "user", content: userText };
  // 意图路由：简单问答不带工具直答，行动任务只带相关工具子集
  const route = classifyIntent(userText || "", history);
  if (thinkingLevel(cfg) === "high") route.deep = true;
  const fastRouted = routeFastModel(cfg, route, {
    explicitModel: !!(options.model_override || options.model),
    image: !!image,
  });
  cfg._tool_names = route.tools;
  cfg._include_dynamic_tools = route.includeDynamic;
  let systemPrompt = buildSystemPrompt(cfg, userText || "", route);
  if (route.kind === "action") {
    try {
      const exp = relevantExperienceText(userText || "");
      if (exp) systemPrompt += "\n\n" + capText(exp, 1500);
      const relLessons = relevantLessonsText(userText || "");
      if (relLessons) systemPrompt += "\n\n" + capText(relLessons, 1200);
    } catch (_) {}
  }
  const messages = [{ role: "system", content: systemPrompt }]
    .concat(historyMessages(history)).concat([userMsg]);
  const run = { cancelled: false, started_at: Date.now() / 1000, procs: new Set() };
  RUNNING.set(sessionId, run);
  const initialState = {
    _run: run, plan: [], route,
    task_text: userText || "",
    session_id: sessionId, messages, tool_events: [], step: 0,
    tool_results: [], tool_failures: {},
    pending_calls: null, pending_index: 0,
    on_event: onEvent, agent_id: agentId, channel, cfg,
  };
  emitProgress(initialState, "thinking", fastRouted
    ? "思考中（已切快速模型 " + fastRouted.to + " 提速）" : "思考中");
  // 通用意图直达：状态先查好注入，模型不用探索绕圈
  const prefetched = await prefetchIntentState(route, userText || "", cfg);
  if (stateCancelled(initialState)) {
    return finalize(initialState, "已停止。需要我继续就再说一声。");
  }
  if (prefetched.length) {
    messages[0].content += prefetchInjection(prefetched);
    for (const item of prefetched) {
      initialState.tool_events.push({ tool: item.tool,
        summary: "系统预查：" + item.result.slice(0, 160) });
      noteToolOutcome(initialState, item.tool, item.result);
      emitEvent(initialState, { type: "tool", tool: item.tool,
        summary: "系统预查 " + item.label + " 完成" });
    }
    emitProgress(initialState, "tool",
      "已预先查好：" + prefetched.map(i => i.label).join("、"));
  }
  return runLoop(initialState);
}
async function resolveApproval(approvalId, approved, onEvent, scope) {
  if (onEvent && typeof onEvent === "object") {
    scope = scope || onEvent.scope;
    onEvent = onEvent.onEvent || onEvent.on_event || null;
  }
  scope = scope === "always" ? "always" : "once";
  const state = PENDING.get(approvalId);
  PENDING.delete(approvalId);
  PENDING_META.delete(approvalId);
  if (!state) return { status: "error", reply: "这个确认已经过期了，请重新发一遍你的要求。", tool_events: [] };
  if (onEvent) state.on_event = onEvent;
  const cfg = state.cfg || effectiveConfig(state.agent_id);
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
  const planItems = state._plan_items || [];
  const planItem = idx < planItems.length ? planItems[idx] : null;
  if (approved) {
    governanceRecord(state, toolName, args);
    if (planItem) planItem.status = "active";
    emitProgress(state, "tool", "调用工具 " + toolName, toolName);
    if (scope === "always" && toolName === "run_command" && args.command) {
      grantExecApproval(String(args.command), "always");
    }
    result = recordToolOutcome(state, toolName,
      await executeTool(toolName, args, cfg));
    if (planItem) {
      planItem.status = toolResultFailed(result) ? "failed" : "done";
    }
    emitProgress(state, "tool", "工具 " + toolName + " 已完成", toolName);
    state.tool_events.push({ tool: toolName, summary: result.slice(0, 200) });
    emitEvent(state, { type: "tool", tool: toolName,
      summary: result.slice(0, 200) });
  } else {
    if (planItem) planItem.status = "failed";
    emitProgress(state, "tool", "你已拒绝执行 " + toolName, toolName);
    result = "你拒绝了这个操作，没有执行。请不要重试同一操作，换个办法或向你说明。";
    noteToolOutcome(state, toolName, result);
    state.tool_events.push({ tool: toolName, summary: "你已拒绝执行" });
  }
  state.messages.push({ role: "tool", tool_call_id: tc.id || ("call_" + idx), content: result });
  state.pending_index = idx + 1;
  return runLoop(state);
}

// ---------- 定时提醒后台 ----------
let _automationTickRunning = false;
function cronTick() {
  if (_automationTickRunning) return;
  _automationTickRunning = true;
  automationTick().catch(() => {})
    .finally(() => { _automationTickRunning = false; });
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
  if (cfg.channels.includes("telegram")) {
    const token = await askSecret(
      "  Telegram Bot Token（输入时不显示，回车保留已有/跳过）：");
    if (token) cfg.telegram_bot_token = token;
    console.log("  说明：服务启动后长轮询收发；陌生人先配对，白名单见 docs/channels.md。");
  }
  if (cfg.channels.includes("discord")) {
    const token = await askSecret(
      "  Discord Bot Token（输入时不显示，回车保留已有/跳过）：");
    if (token) cfg.discord_bot_token = token;
    const hook = await ask(
      "  Discord webhook 地址（回车保留已有/跳过；只发送可用）：");
    if (hook) cfg.discord_webhook = hook;
    console.log("  说明：Bot 接收需在开发者后台开启 Message Content Intent。");
  }
  if (cfg.channels.includes("wecom")) {
    const hook = await ask(
      "  企业微信群 webhook 地址（回车保留已有/跳过）：");
    if (hook) cfg.wecom_webhook = hook;
  }
  if (cfg.channels.includes("dingtalk")) {
    const hook = await ask(
      "  钉钉群 webhook 地址（回车保留已有/跳过）：");
    if (hook) cfg.dingtalk_webhook = hook;
    const secret = await askSecret(
      "  钉钉加签密钥（输入时不显示，回车保留已有/跳过）：");
    if (secret) cfg.dingtalk_secret = secret;
  }
  if (cfg.channels.includes("whatsapp") || cfg.channels.includes("wechat")) {
    console.log("  说明：WhatsApp 需 Business 账号与模板审核，个人微信无官方机器人接口；" +
      "日常双向聊天建议飞书/企业微信/Telegram。");
  }
  console.log("  已选通道：" + cfg.channels.map(channelLabel).join("、"));

  const vcDef = VERSION_CHANNELS.findIndex(v => v.id === (cfg.version_channel || "stable")) + 1;
  const vc = VERSION_CHANNELS[await choose("\n第 5 步：选版本通道",
    VERSION_CHANNELS.map(v => v.label), vcDef || 1)];
  cfg.version_channel = vc.id;

  const name = await ask("\n第 6 步：智能体的名字（回车就叫 " + (cfg.name || "ola") + "）：");
  if (name) cfg.name = name.slice(0, 40);

  console.log("\n它能操作你的电脑：建文件夹、整理文件、运行命令、点鼠标打字。");
  console.log("  危险操作（格式化/关机/删系统等）永远会先问你，所有操作都有记录可查。");
  const fDef = FREEDOM_MODES.findIndex(f => f.id === freedomMode(cfg)) + 1;
  const fmode = FREEDOM_MODES[await choose("\n第 7 步：选自由度",
    FREEDOM_MODES.map(f => f.label), fDef || 1)];
  applyFreedom(cfg, fmode.id);

  const fallbackRaw = await ask(
    "\n第 8 步：备用模型（可跳过；填 模型名 或 服务商id:模型名，如 deepseek:deepseek-chat）：");
  let fallbackLabel = "未设置（可之后在设置页补）";
  if (fallbackRaw) {
    let fProvider, fModel;
    if (fallbackRaw.includes(":")) {
      const idx = fallbackRaw.indexOf(":");
      fProvider = fallbackRaw.slice(0, idx).trim();
      fModel = fallbackRaw.slice(idx + 1).trim();
    } else { fProvider = cfg.provider; fModel = fallbackRaw; }
    const fProv = providerById(fProvider);
    const data = modelsData();
    data.fallbacks = [fProv.id + ":" + fModel];
    saveData("models.json", data);
    fallbackLabel = fProv.label + " · " + fModel;
    if (fProv.id !== cfg.provider) {
      console.log("  提醒：备用服务商与主服务商不同，它的 Key 需在设置页或 models 命令里补。");
    }
  } else {
    const existing = loadFallbacks();
    if (existing.length) fallbackLabel = existing[0];
  }

  const voiceIdx = await choose("\n第 9 步：选语音方式", [
    "浏览器自带朗读与语音输入（推荐，零配置）",
    "配置 Whisper 兼容语音识别服务（STT）",
    "先不用语音",
  ], 1);
  if (voiceIdx === 0) cfg.tts_provider = "browser";
  else if (voiceIdx === 1) {
    cfg.tts_provider = "browser";
    const sttBase = await ask(
      "  STT 接口地址（如 https://api.openai.com/v1，回车跳过）：");
    if (sttBase) cfg.stt_base_url = sttBase.replace(/\/+$/, "");
    const sttKey = await askSecret("  STT API Key（回车保留已有/跳过）：");
    if (sttKey) cfg.stt_api_key = sttKey;
    const sttModel = await ask("  STT 模型名（回车用 whisper-1）：");
    cfg.stt_model = sttModel || cfg.stt_model || "whisper-1";
  } else cfg.tts_provider = "off";

  const themeIdx = await choose("\n第 10 步：选客户端主题",
    ["浅色（推荐）", "深色", "跟随系统"], 1);
  cfg.theme = ["light", "dark", "system"][themeIdx];
  cfg.theme_migrated = true;
  const hotkey = await ask("  桌面全局快捷键（回车用 " +
    (cfg.desktop_hotkey || "Alt+Space") + "）：");
  if (hotkey) cfg.desktop_hotkey = hotkey;
  const autostart = (await ask(
    "  开机自动启动桌面客户端吗？(y/N)：")).toLowerCase();
  cfg.desktop_autostart = autostart === "y" || autostart === "yes";

  const heavyIdx = await choose("\n第 11 步：选配置预设", [
    "重型版（推荐）：装常用技能插件、联网搜索、thinking 自动，装完即重型可用",
    "轻量版：只装基础，之后自己加",
  ], 1);
  let heavyLabel = "轻量版";
  if (heavyIdx === 0) {
    cfg.heavy_preset = true;
    if (!cfg.thinking || cfg.thinking === "auto") cfg.thinking = "auto";
    if (!cfg.search_provider) cfg.search_provider = "duckduckgo";
    heavyLabel = "重型版";
    saveConfig(cfg);
    const wantSkills = ["daily-briefing", "english-coach", "file-organizer",
      "web-research", "writing-assistant", "code-assistant"];
    const wantPlugins = ["calculator", "notes", "todo", "weather",
      "calendar", "rss-reader", "web-title"];
    let installedCount = 0;
    for (const name of wantSkills) {
      try {
        const entry = findRegistryEntry("skills", name);
        if (entry) { await installSkillEntry(entry); installedCount++; }
      } catch (_) {}
    }
    for (const name of wantPlugins) {
      try {
        const entry = findRegistryEntry("plugins", name);
        if (entry) { await installPluginEntry(entry); installedCount++; }
      } catch (_) {}
    }
    console.log("  重型预设已装常用技能插件 " + installedCount + " 个。");
    if (!fallbackRaw && !loadFallbacks().length) {
      console.log("  提醒：还没配备用模型，之后在设置页补一个更稳。");
    }
    if ((cfg.channels || []).length <= 2) {
      console.log("  提醒：通道目前只有网页/终端，想在飞书/Telegram 里用可运行 olaagent channels add。");
    }
  } else cfg.heavy_preset = false;

  saveConfig(cfg);
  console.log("\n" + "=".repeat(52));
  console.log("  配置好了！摘要：");
  console.log("    名字：" + cfg.name);
  console.log("    大脑：" + prov.label + " · 模型 " + cfg.model);
  console.log("    通道：" + cfg.channels.map(channelLabel).join("、"));
  console.log("    版本通道：" + vc.label.split("（")[0] + "（当前版本 v" + VERSION + "）");
  console.log("    自由度：" + fmode.label.split("：")[0] +
    "（文件权限 " + cfg.file_access + "，确认策略 " + cfg.command_confirm + "）");
  console.log("    备用模型：" + fallbackLabel);
  console.log("    语音：" + (cfg.tts_provider || "browser") +
    (cfg.stt_base_url ? " + STT " + cfg.stt_base_url : ""));
  console.log("    凭证：已用本机密钥派生加密保存，界面只显示掩码");
  console.log("    预设：" + heavyLabel + "，搜索 " +
    (cfg.search_provider || "duckduckgo") + "，thinking " +
    (cfg.thinking || "auto"));
  console.log("    客户端：主题 " + (cfg.theme || "dark") + "，快捷键 " +
    (cfg.desktop_hotkey || "Alt+Space") + "，开机自启 " +
    (cfg.desktop_autostart ? "开" : "关"));
  console.log("    标志：白底黑图，小女孩面对笔记本电脑");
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
      extra = cfg.discord_bot_token ? "，Bot Token 已填，Gateway 长连接接收"
        : cfg.discord_webhook ? "，webhook 已填可发消息"
        : "，还没填 Bot Token/webhook（channels add discord）";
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
      extra = ch.id === "whatsapp"
        ? "，需 Business 账号与模板审核；替代：飞书/企业微信/Telegram"
        : "，个人微信无官方机器人接口；替代：飞书/企业微信/Telegram";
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
  "learning", "freedom", "file_access", "command_confirm",
  "theme", "language", "desktop_hotkey", "desktop_autostart", "close_to_tray",
  "telegram_require_mention", "thinking", "search_provider",
  "search_api_key", "search_base_url", "image_base_url", "image_api_key",
  "image_model", "image_size", "tts_base_url", "tts_api_key", "tts_model",
  "tts_voice", "egress_mode", "egress_allowlist", "heavy_preset"];
const SECRET_KEYS = new Set(SECRET_CONFIG_KEYS);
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
  console.log("  freedom         = " + (cfg.freedom || "high") + "（high 高自由 / medium / low）");
  console.log("  file_access     = " + (cfg.file_access || "full") +
    "（full 全盘 / home 用户目录 / sandbox 仅 workspace）");
  console.log("  command_confirm = " + (cfg.command_confirm || "dangerous") +
    "（dangerous 危险才问 / always 每次问 / never 不问）");
  console.log("  theme           = " + (cfg.theme || "dark"));
  console.log("  desktop_hotkey  = " + (cfg.desktop_hotkey || "Alt+Space"));
  console.log("  desktop_autostart = " + !!cfg.desktop_autostart);
  console.log("  close_to_tray   = " + (cfg.close_to_tray !== false));
  console.log("  telegram_require_mention = " + !!cfg.telegram_require_mention);
  console.log("  thinking        = " + (cfg.thinking || "auto") +
    "（off/low/medium/high/auto）");
  console.log("  search_provider = " + (cfg.search_provider || "duckduckgo"));
  console.log("  image_model     = " + (cfg.image_model || "dall-e-3"));
  console.log("  tts_model       = " + (cfg.tts_model || "tts-1") +
    "，voice=" + (cfg.tts_voice || "alloy"));
  console.log("  egress_mode     = " + (cfg.egress_mode || "off") +
    "，allowlist=" + ((cfg.egress_allowlist || []).join(",") || "（空）"));
  console.log("  heavy_preset    = " + !!cfg.heavy_preset);
  console.log("  凭证存储        = 本机密钥派生加密，界面掩码显示");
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
      const key = pair.slice(0, i).trim(); let value = pair.slice(i + 1).trim();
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
      if (key === "freedom" && !["high", "medium", "low"].includes(value)) {
        console.log("自由度只能选：high（高，推荐）/ medium（中）/ low（低）"); return 1;
      }
      if (key === "file_access" && !["sandbox", "home", "full"].includes(value)) {
        console.log("文件权限只能选：full（全盘）/ home（用户目录）/ sandbox（仅 workspace）");
        return 1;
      }
      if (key === "command_confirm" &&
          !["always", "dangerous", "never"].includes(value)) {
        console.log("确认策略只能选：dangerous（危险才问）/ always（每次问）/ never（不问）");
        return 1;
      }
      if (key === "thinking" &&
          !["off", "low", "medium", "high", "auto"].includes(value)) {
        console.log("thinking 只能选：off/low/medium/high/auto"); return 1;
      }
      if (key === "search_provider" &&
          !["duckduckgo", "brave", "tavily", "serpapi", "custom"].includes(value)) {
        console.log("search_provider 只能选：duckduckgo/brave/tavily/serpapi/custom");
        return 1;
      }
      if (key === "egress_mode" && !["off", "allowlist"].includes(value)) {
        console.log("egress_mode 只能选：off/allowlist"); return 1;
      }
      if (key === "theme" && !["light", "dark", "system"].includes(value)) {
        console.log("主题只能选：light（浅色）/ dark（深色）/ system（跟随系统）");
        return 1;
      }
      if (key === "freedom") {
        applyFreedom(cfg, value);
        console.log("  已同步：file_access=" + cfg.file_access +
          "，command_confirm=" + cfg.command_confirm);
      } else if (key === "egress_allowlist") {
        cfg[key] = value.split(/[,，]/).map(x => x.trim()).filter(Boolean);
        value = cfg[key].join(",");
      } else if (["learning", "desktop_autostart", "close_to_tray",
          "telegram_require_mention", "heavy_preset"].includes(key)) {
        cfg[key] = !["off", "false", "0", "no", "关"]
          .includes(value.trim().toLowerCase());
        value = cfg[key] ? "on" : "off";
      } else {
        cfg[key] = value;
        if (key === "file_access" || key === "command_confirm")
          cfg.freedom_migrated = true;
        if (key === "theme") cfg.theme_migrated = true;
      }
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
function computerStatus(cfg) {
  const shot = loadJson(path.join(DATA_DIR, "last_screenshot.json"), {});
  let takeover = {};
  try {
    takeover = takeoverState();
    const pos = mousePositionCached();
    if (pos) takeover.mouse = pos;
  } catch (_) {}
  return {
    freedom: freedomMode(cfg), file_access: fileAccessMode(cfg),
    command_confirm: commandConfirmMode(cfg),
    user_home: USER_HOME, workspace: WORKSPACE,
    actions: recentComputerActions(50),
    last_screenshot: shot && typeof shot === "object" ? shot : {},
    takeover,
  };
}
function updateStatus() {
  const cacheFile = path.join(DATA_DIR, "update_check.json");
  let cache = loadJson(cacheFile, {});
  if (!cache || typeof cache !== "object") cache = {};
  const fresh = Date.now() / 1000 - (cache.checked_at || 0) < 6 * 3600;
  if (!fresh) {
    checkUpdate().then(result => {
      result.checked_at = Date.now() / 1000;
      saveJson(cacheFile, result);
    }).catch(() => {});
  }
  return {
    current: VERSION, latest: cache.latest || "",
    has_update: !!cache.has_update, notes: cache.notes || "",
    error: cache.error || "", checked_at: cache.checked_at || 0,
    repo: "https://github.com/aolizhangguan-boop/olaagent",
  };
}
let _statusCache = { at: 0, data: null };
function buildStatus(lite) {
  // lite：高频轮询只回浏览器/心跳；全量缓存 3 秒（与 Python 版一致）
  if (lite) {
    const cfg = loadConfig();
    return { ok: true, lite: true, name: cfg.name, version: VERSION,
      runtime: "node",
      browser: loadJson(path.join(DATA_DIR, "browser_state.json"),
        { running: false, step: "空闲", url: "" }),
      heartbeat: heartbeatStatus() };
  }
  if (_statusCache.data && Date.now() - _statusCache.at < 3000)
    return structuredClone(_statusCache.data);
  const cfg = loadConfig();
  const prov = providerById(cfg.provider || "deepseek");
  const memoryText = readTextFile("memory.md");
  const memoryCount = memoryText.split("\n").filter(l => l.trim().startsWith("- ")).length;
  const abilities = abilityNames();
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
  const result = {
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
    computer: computerStatus(cfg),
    update: updateStatus(),
    tasks: tasksStatus(),
    automation: automationStatus(),
    security: securityStatus(cfg),
  };
  _statusCache = { at: Date.now(), data: structuredClone(result) };
  return result;
}
function tasksStatus() {
  try { return tasksSummary(); }
  catch (e) {
    return { ok: false, subagents: [], goals: [], agents: [],
      error: e.message };
  }
}
function automationStatus() {
  try { return automationSummary(); }
  catch (e) {
    return { cron: [], watchers: [], webhooks: [], hooks: [], runs: [],
      error: e.message };
  }
}
function securityStatus(cfg) {
  try { return securityAudit(cfg); }
  catch (e) { return { ok: false, checks: [], error: e.message }; }
}
// 真实模型检测：问服务商自己有什么模型（与 Python 版同逻辑）
function cleanApiKey(key) { return String(key || "").replace(/\s+/g, ""); }
async function fetchLiveModels(providerId, baseUrl, apiKey, refresh) {
  const prov = providerById(providerId);
  const base = String(baseUrl || prov.base_url || "").trim().replace(/\/+$/, "");
  const key = cleanApiKey(apiKey);
  const result = { ok: false, provider: prov.id,
    provider_label: prov.label || prov.id, models: [...(prov.models || [])],
    source: "preset", key_invalid: false, error: "" };
  if (prov.need_key && !key) {
    result.error = "还没填 " + (prov.label || prov.id) + " 的 API Key，填好后我去问它真实有什么模型。";
    return result;
  }
  if (!base) { result.error = "接口地址是空的，填好接口地址再检测模型。"; return result; }
  const cacheFile = path.join(DATA_DIR, "models-cache.json");
  const ck = crypto.createHash("sha256").update(prov.id + "|" + base + "|" +
    crypto.createHash("sha256").update(key).digest("hex").slice(0, 12))
    .digest("hex").slice(0, 24);
  let cache = loadJson(cacheFile, {});
  if (!cache || typeof cache !== "object") cache = {};
  if (!refresh && cache[ck] && cache[ck].models &&
      Date.now() / 1000 - (cache[ck].at || 0) < 6 * 3600) {
    result.ok = true; result.models = [...cache[ck].models]; result.source = "cache";
    return result;
  }
  const protocol = prov.protocol || "openai";
  let url, headers = { "User-Agent": "olaagent/1.0", Accept: "application/json" };
  if (protocol === "ollama") {
    url = (base.endsWith("/v1") ? base.slice(0, -3) : base) + "/api/tags";
  } else if (protocol === "anthropic") {
    url = base + (base.endsWith("/v1") ? "/models" : "/v1/models");
    headers["x-api-key"] = key; headers["anthropic-version"] = "2023-06-01";
  } else if (protocol === "gemini") {
    url = base + "/models?key=" + key;
  } else {
    url = base + (base.endsWith("/v1") ? "/models" : "/v1/models");
    if (key) headers.Authorization = "Bearer " + key;
  }
  let data;
  try {
    const resp = await fetch(url, { headers,
      signal: AbortSignal.timeout(12000) });
    if (resp.status === 401 || resp.status === 403) {
      result.key_invalid = true;
      result.error = (prov.label || prov.id) + " 说这个 Key 无效（HTTP " +
        resp.status + "）。请重新复制一遍 Key 粘贴，注意不要带空格、不要漏字符，确认是这个服务商的 Key。";
      return result;
    }
    if (!resp.ok) {
      result.error = "检测模型失败（HTTP " + resp.status + "），先用预置清单。";
      return result;
    }
    data = await resp.json();
  } catch (e) {
    result.error = "连不上 " + (prov.label || prov.id) + " 检测模型（" +
      (e.message || e) + "），先用预置清单。";
    return result;
  }
  let models = [];
  if (protocol === "ollama") {
    models = (data.models || []).map(x => x.name || x.model).filter(Boolean);
  } else if (protocol === "gemini") {
    models = (data.models || [])
      .filter(x => !(x.supportedGenerationMethods || []).length ||
        x.supportedGenerationMethods.includes("generateContent"))
      .map(x => String(x.name || "").replace(/^models\//, "")).filter(Boolean);
  } else {
    models = (data.data || []).map(x => x.id || String(x)).filter(Boolean);
  }
  if (!models.length) {
    result.error = (prov.label || prov.id) + " 没返回模型列表，先用预置清单。";
    return result;
  }
  const def = prov.default_model || "";
  if (models.includes(def)) { models = models.filter(m => m !== def); models.unshift(def); }
  cache[ck] = { provider: prov.id, models, at: Math.floor(Date.now() / 1000) };
  try { saveJson(cacheFile, cache); } catch (_) {}
  result.ok = true; result.models = models; result.source = "live"; result.error = "";
  return result;
}
async function validateApiKey(providerId, baseUrl, apiKey) {
  const prov = providerById(providerId);
  if (!prov.need_key) return ["ok", ""];
  if (!cleanApiKey(apiKey)) {
    return ["invalid", "API Key 是空的，请粘贴 " + (prov.label || prov.id) + " 的 Key（不要带空格）。"];
  }
  const got = await fetchLiveModels(providerId, baseUrl, apiKey, true);
  if (got.key_invalid) return ["invalid", got.error];
  if (got.ok) return ["ok", "Key 验证通过，检测到 " + got.models.length + " 个模型。"];
  return ["unknown", got.error];
}
function modelsPayload(cfg) {
  cfg = cfg || loadConfig();
  const prov = providerById(cfg.provider);
  return {
    ok: true,
    current: {
      provider: prov.id, provider_label: prov.label,
      model: cfg.model || "", base_url: cfg.base_url || "",
      has_key: !!cfg.api_key, api_key_masked: maskSecret(cfg.api_key || ""),
      need_key: !!prov.need_key,
    },
    providers: PROVIDERS.map(item => ({
      id: item.id, label: item.label, group: item.group || "",
      base_url: item.base_url || "", need_key: !!item.need_key,
      models: item.models || [], default_model: item.default_model || "",
    })),
    fallbacks: loadFallbacks(),
  };
}
async function selfUpdate() {
  const result = await checkUpdate();
  if (result.error) return { ok: false, message: "", error: result.error };
  if (!result.has_update) {
    return { ok: true, message: "已是最新版 v" + VERSION, error: "" };
  }
  try { backupBeforeUpgrade(); } catch (_) {}
  const [ok, message] = await applyUpdate(false);
  return { ok, message: ok ? "已更新到 v" + result.latest + "。" + message
    : message, error: ok ? "" : message };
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
    "还没填 Discord webhook 或 Bot Token；Bot Token 可长连接接收，webhook 可发送"],
  ["wecom", "企业微信", [["wecom_webhook"], ["wecom_corp_id", "wecom_corp_secret"]],
    "还没填企业微信群 webhook，填了 ola 就能往群里发消息"],
  ["dingtalk", "钉钉", [["dingtalk_webhook"], ["dingtalk_app_key", "dingtalk_app_secret"]],
    "还没填钉钉群 webhook，填了 ola 就能往群里发消息"],
  ["whatsapp", "WhatsApp", [["whatsapp_token"]],
    "WhatsApp 需 Business 账号、号码与模板审核；替代方案：飞书/企业微信/Telegram"],
  ["wechat", "微信", [["wechat_app_id", "wechat_app_secret"]],
    "个人微信无官方机器人接口；替代方案：飞书/企业微信/Telegram"],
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
  const installedSkills = new Set(abilityNames());
  const installedPlugins = new Set();
  for (const e of pluginsRegistryData().plugins || []) {
    if (e.id) installedPlugins.add(e.id);
    if (e.name) installedPlugins.add(e.name);
  }
  const items = (kind, installed) => searchRegistry(kind, query || "").map(e => ({
    id: e.id || "", name: e.name || "", description: e.description || "",
    version: e.version || "", author: e.author || "", tags: e.tags || [],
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

function marketUninstall(kind, itemId) {
  const kindMap = { skill: "skill", skills: "skill", plugin: "plugin", plugins: "plugin" };
  kind = kindMap[String(kind || "").trim().toLowerCase()];
  itemId = String(itemId || "").trim();
  if (!kind || !itemId) return { ok: false, error: "要卸的是技能还是插件没说清（kind/id）。" };
  const entry = findRegistryEntry(kind + "s", itemId);
  if (!entry) {
    return { ok: false, kind, id: itemId,
      error: "市场里没找到这个" + (kind === "skill" ? "技能" : "插件") + "：" + itemId };
  }
  const name = entry.name || entry.id || itemId;
  try {
    const removed = kind === "skill" ? uninstallSkillEntry(entry)
                                     : uninstallPluginEntry(entry);
    return { ok: true, kind, id: entry.id || itemId, name, installed: false,
      message: removed ? ("「" + name + "」卸载好了。")
                       : ("「" + name + "」本来就没装。") };
  } catch (e) {
    return { ok: false, kind, id: entry.id || itemId, name,
      error: "卸载失败：" + e.message };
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
// ---------- 即时通讯通道（与 Python channels/im.py 一致） ----------
const PLUGIN_CHANNELS = {
  whatsapp: { label: "WhatsApp", config_key: "whatsapp_token",
    status: "预留：需 WhatsApp Business 账号、号码与模板审核；" +
      "替代方案先用飞书/企业微信/Telegram" },
  wechat: { label: "微信", config_key: "wechat_app_secret",
    status: "预留：个人微信无官方机器人接口，需公众号/企业微信" +
      "资质与审核；替代方案先用企业微信/飞书" },
};
const WEBHOOK_CHANNELS = {
  feishu_webhook: { label: "飞书群", config_key: "feishu_webhook" },
  discord: { label: "Discord", config_key: "discord_webhook" },
  wecom: { label: "企业微信群", config_key: "wecom_webhook" },
  dingtalk: { label: "钉钉群", config_key: "dingtalk_webhook" },
};
const CHANNEL_STATE_FILE = path.join(DATA_DIR, "channel_state.json");
let _feishuTokenCache = { value: "", expires_at: 0 };
async function requestJson(method, url, payload, headers, timeoutMs) {
  let body = null;
  const allHeaders = Object.assign({}, headers || {});
  if (payload !== null && payload !== undefined) {
    body = Buffer.from(JSON.stringify(payload), "utf8");
    allHeaders["Content-Type"] = "application/json";
    allHeaders["Content-Length"] = body.length;
  }
  const resp = await httpRequest(method, url, allHeaders, body,
    timeoutMs || 30000);
  const text = resp.body.toString("utf8");
  return text ? JSON.parse(text) : {};
}
async function postJson(url, payload, headers) {
  return requestJson("POST", url, payload, headers, 30000);
}
async function getJson(url, headers, timeoutMs) {
  return requestJson("GET", url, null, headers, timeoutMs || 35000);
}
async function postMultipart(url, fields, files, headers, timeoutMs) {
  const boundary = "----olaagent" + crypto.randomBytes(16).toString("hex");
  const chunks = [];
  for (const [name, value] of Object.entries(fields || {})) {
    chunks.push(Buffer.from("--" + boundary + "\r\n" +
      'Content-Disposition: form-data; name="' + name + '"\r\n\r\n' +
      value + "\r\n", "utf8"));
  }
  for (const [name, file] of Object.entries(files || {})) {
    const [filename, content, contentType] = file;
    chunks.push(Buffer.from("--" + boundary + "\r\n" +
      'Content-Disposition: form-data; name="' + name + '"; filename="' +
      filename + '"\r\nContent-Type: ' + contentType + "\r\n\r\n", "utf8"));
    chunks.push(content);
    chunks.push(Buffer.from("\r\n"));
  }
  chunks.push(Buffer.from("--" + boundary + "--\r\n"));
  const body = Buffer.concat(chunks);
  const resp = await httpRequest("POST", url, Object.assign({
    "Content-Type": "multipart/form-data; boundary=" + boundary,
    "Content-Length": body.length }, headers || {}), body, timeoutMs || 60000);
  const text = resp.body.toString("utf8");
  return text ? JSON.parse(text) : {};
}
function mimeGuess(filename) {
  const ext = path.extname(String(filename)).toLowerCase();
  return { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".pdf": "application/pdf",
    ".txt": "text/plain", ".md": "text/markdown" }[ext] ||
    "application/octet-stream";
}
function channelState() {
  const data = loadJson(CHANNEL_STATE_FILE, {});
  return data && typeof data === "object" && !Array.isArray(data) ? data : {};
}
function seenEvent(key) {
  if (!key) return false;
  const state = channelState();
  const seen = state.seen_events || [];
  if (seen.includes(key)) return true;
  seen.push(key);
  state.seen_events = seen.slice(-1000);
  saveJson(CHANNEL_STATE_FILE, state);
  return false;
}
function deadLetter(channel, detail) {
  const file = path.join(DATA_DIR, "dead_letters.json");
  const data = loadJson(file, { items: [] });
  data.items = data.items || [];
  data.items.push({ channel, detail: String(detail).slice(0, 500),
    ts: Date.now() / 1000 });
  data.items = data.items.slice(-200);
  saveJson(file, data);
}
async function runAgentChannel(sessionId, text, channel, externalId) {
  const [agentId, routedText] = routeAgent(channel, externalId || "", text);
  let result = await startChat(sessionId, routedText, null,
    { agent_id: agentId, channel });
  while (result.status === "pending_approval") {
    result = await resolveApproval(result.approval_id, false);
  }
  return result;
}

// ---------- 飞书 ----------
function feishuApiBase() {
  return process.env.OLA_FEISHU_API || "https://open.feishu.cn";
}
async function feishuTenantToken(cfg, force) {
  if (!force && _feishuTokenCache.value &&
      _feishuTokenCache.expires_at > Date.now() / 1000 + 60) {
    return _feishuTokenCache.value;
  }
  const data = await postJson(
    feishuApiBase() + "/open-apis/auth/v3/tenant_access_token/internal",
    { app_id: cfg.feishu_app_id || "",
      app_secret: cfg.feishu_app_secret || "" });
  const token = data.tenant_access_token || "";
  _feishuTokenCache = { value: token,
    expires_at: Date.now() / 1000 + parseInt(data.expire, 10 || 3600) };
  if (!parseInt(data.expire, 10)) {
    _feishuTokenCache.expires_at = Date.now() / 1000 + 3600;
  }
  return token;
}
async function feishuHeaders(cfg) {
  return { Authorization: "Bearer " + await feishuTenantToken(cfg) };
}
async function feishuSendMessage(cfg, receiveId, msgType, content, opts) {
  opts = opts || {};
  const payload = { msg_type: msgType,
    content: JSON.stringify(content) };
  let url;
  if (opts.reply_to) {
    payload.reply_in_thread = !!opts.reply_in_thread;
    url = feishuApiBase() + "/open-apis/im/v1/messages/" +
      encodeURIComponent(String(opts.reply_to)) + "/reply";
  } else {
    payload.receive_id = receiveId;
    url = feishuApiBase() + "/open-apis/im/v1/messages?receive_id_type=" +
      (opts.receive_id_type || "chat_id");
  }
  return postJson(url, payload, await feishuHeaders(cfg));
}
function feishuCard(text, buttons, title) {
  const elements = [{ tag: "div",
    text: { tag: "lark_md", content: String(text) } }];
  const flat = [];
  for (const b of buttons || []) {
    if (Array.isArray(b)) flat.push(...b);
    else flat.push(b);
  }
  if (flat.length) {
    const actions = flat.map(button => {
      if (typeof button === "string") {
        button = { text: button, value: button };
      }
      let value = button.value;
      if (value && typeof value === "object") {
        value = value.ola_action || value.action || "";
      }
      return { tag: "button",
        text: { tag: "plain_text",
          content: String(button.text || "按钮") },
        type: button.type || "default",
        value: { ola_action: String(value || "") } };
    });
    elements.push({ tag: "action", actions });
  }
  return { config: { wide_screen_mode: true },
    header: { title: { tag: "plain_text", content: title || "olaagent" },
      template: "blue" },
    elements };
}
async function feishuSendCard(cfg, chatId, text, buttons, replyTo) {
  return feishuSendMessage(cfg, chatId, "interactive",
    feishuCard(text, buttons), { reply_to: replyTo || "" });
}
async function feishuUploadImage(cfg, filePath) {
  const data = await postMultipart(
    feishuApiBase() + "/open-apis/im/v1/images",
    { image_type: "message" },
    { image: [path.basename(filePath), fs.readFileSync(filePath),
      mimeGuess(filePath) === "application/octet-stream"
        ? "image/png" : mimeGuess(filePath)] },
    await feishuHeaders(cfg));
  return (data.data || {}).image_key || "";
}
async function feishuUploadFile(cfg, filePath) {
  const data = await postMultipart(
    feishuApiBase() + "/open-apis/im/v1/files",
    { file_type: "stream", file_name: path.basename(filePath) },
    { file: [path.basename(filePath), fs.readFileSync(filePath),
      mimeGuess(filePath)] },
    await feishuHeaders(cfg));
  return (data.data || {}).file_key || "";
}
async function feishuSendImage(cfg, chatId, filePath, replyTo) {
  const imageKey = await feishuUploadImage(cfg, filePath);
  if (!imageKey) throw new Error("飞书图片上传失败：没拿到 image_key");
  return feishuSendMessage(cfg, chatId, "image", { image_key: imageKey },
    { reply_to: replyTo || "" });
}
async function feishuSendFile(cfg, chatId, filePath, replyTo) {
  const fileKey = await feishuUploadFile(cfg, filePath);
  if (!fileKey) throw new Error("飞书文件上传失败：没拿到 file_key");
  return feishuSendMessage(cfg, chatId, "file", { file_key: fileKey },
    { reply_to: replyTo || "" });
}
async function feishuPinMessage(cfg, messageId) {
  return postJson(feishuApiBase() + "/open-apis/im/v1/pins",
    { message_id: String(messageId) }, await feishuHeaders(cfg));
}
async function feishuUnpinMessage(cfg, messageId) {
  return requestJson("DELETE", feishuApiBase() + "/open-apis/im/v1/pins/" +
    encodeURIComponent(String(messageId)), null, await feishuHeaders(cfg));
}
async function feishuAddReaction(cfg, messageId, emojiType) {
  return postJson(feishuApiBase() + "/open-apis/im/v1/messages/" +
    encodeURIComponent(String(messageId)) + "/reactions",
    { reaction_type: { emoji_type: String(emojiType || "THUMBSUP") } },
    await feishuHeaders(cfg));
}
async function feishuRemoveReaction(cfg, messageId, reactionId) {
  return requestJson("DELETE", feishuApiBase() + "/open-apis/im/v1/messages/" +
    encodeURIComponent(String(messageId)) + "/reactions/" +
    encodeURIComponent(String(reactionId)), null, await feishuHeaders(cfg));
}
async function feishuListChatMembers(cfg, chatId, pageSize, pageToken) {
  let url = feishuApiBase() + "/open-apis/im/v1/chats/" +
    encodeURIComponent(String(chatId)) + "/members?page_size=" +
    (pageSize || 50);
  if (pageToken) url += "&page_token=" + encodeURIComponent(pageToken);
  return getJson(url, await feishuHeaders(cfg));
}
async function feishuGetChat(cfg, chatId) {
  return getJson(feishuApiBase() + "/open-apis/im/v1/chats/" +
    encodeURIComponent(String(chatId)), await feishuHeaders(cfg));
}
async function feishuReply(cfg, chatId, text, replyTo, replyInThread) {
  if (cfg.feishu_app_id && cfg.feishu_app_secret && chatId) {
    return feishuSendMessage(cfg, chatId, "text", { text },
      { reply_to: replyTo || "", reply_in_thread: !!replyInThread });
  }
  if (cfg.feishu_webhook) {
    return postJson(cfg.feishu_webhook,
      { msg_type: "text", content: { text } });
  }
  return { code: -1, msg: "飞书未配置回复通道" };
}
function feishuDecryptEvent(encryptKey, encrypted) {
  const raw = Buffer.from(String(encrypted), "base64");
  if (raw.length < 32 || (raw.length - 16) % 16) {
    throw new Error("飞书加密事件长度不对");
  }
  const iv = raw.slice(0, 16), ciphertext = raw.slice(16);
  const key = crypto.createHash("sha256")
    .update(String(encryptKey), "utf8").digest();
  try {
    const decipher = crypto.createDecipheriv("aes-256-cbc", key, iv);
    const plain = Buffer.concat([decipher.update(ciphertext),
      decipher.final()]);
    return JSON.parse(plain.toString("utf8"));
  } catch (_) {
    throw new Error("飞书加密事件解密失败：Encrypt Key 可能不对");
  }
}
function feishuExtractText(message) {
  let content = {};
  try { content = JSON.parse(message.content || "{}"); } catch (_) {}
  const msgType = message.message_type || "text";
  let text = "";
  if (msgType === "text") text = String(content.text || "");
  else if (msgType === "post") {
    const lines = [];
    const post = content.zh_cn || content.en_us || {};
    if (post.title) lines.push(String(post.title));
    for (const paragraph of post.content || []) {
      lines.push((paragraph || [])
        .map(item => String((item && item.text) || "")).join(""));
    }
    text = lines.join("\n");
  } else if (msgType === "image") {
    text = "用户在飞书发了一张图片，image_key=" + (content.image_key || "") +
      "。请说明已收到；如需看图请让用户在仪表盘发图。";
  } else if (["file", "audio", "media"].includes(msgType)) {
    text = "用户在飞书发了" + msgType + "文件，file_key=" +
      (content.file_key || "") + "，文件名=" + (content.file_name || "") + "。";
  } else text = String(content.text || "");
  for (const mention of message.mentions || []) {
    if (mention.key) text = text.split(mention.key).join("");
  }
  return [text.trim(), content];
}
async function handleFeishuEvent(body) {
  const cfg = loadConfig();
  body = body || {};
  if (body.encrypt) {
    const encryptKey = cfg.feishu_encrypt_key || "";
    if (!encryptKey) {
      return [400, { error: "收到加密事件，但还没配 feishu_encrypt_key" }];
    }
    try { body = feishuDecryptEvent(encryptKey, body.encrypt); }
    catch (e) { return [400, { error: e.message }]; }
  }
  if (body.type === "url_verification") {
    const token = cfg.feishu_verification_token || "";
    if (token && body.token !== token) {
      return [403, { error: "verification token 不对" }];
    }
    return [200, { challenge: body.challenge || "" }];
  }
  const header = body.header || {};
  const token = cfg.feishu_verification_token || "";
  if (token && header.token && header.token !== token) {
    return [403, { error: "verification token 不对" }];
  }
  const eventType = header.event_type || body.type || "";
  const event = body.event || {};
  const eventId = header.event_id || event.event_id || "";
  if (eventId && seenEvent("feishu:" + eventId)) {
    return [200, { ok: true, duplicate: true }];
  }
  if (["card.action.trigger", "card.action.trigger_v1"]
        .includes(eventType) || (event.action && event.context)) {
    const action = event.action || {};
    const value = action.value || {};
    const command = String(value.ola_action || value.action ||
      action.tag || "").trim();
    const chatId = (event.context || {}).open_chat_id ||
      event.open_chat_id || "";
    if (!command) return [200, { ok: true, ignored: "empty card action" }];
    const result = await runAgentChannel(
      "feishu-" + (chatId || "card"), command, "feishu_bot", chatId);
    const reply = result.reply || "";
    let sent = {};
    if (chatId) {
      try { sent = await feishuReply(cfg, chatId, reply); }
      catch (e) { deadLetter("feishu_bot", e.message); sent = { code: -1, msg: e.message }; }
    }
    return [200, { ok: true, reply, sent,
      toast: { type: "success", content: "已处理" } }];
  }
  if (eventType !== "im.message.receive_v1") {
    return [200, { ok: true, ignored: eventType }];
  }
  const message = event.message || {};
  const chatId = message.chat_id || "";
  const messageId = message.message_id || "";
  if (messageId && seenEvent("feishu-msg:" + messageId)) {
    return [200, { ok: true, duplicate: true }];
  }
  const allowed = (cfg.feishu_allowed_chats || []).map(String);
  if (allowed.length && !allowed.includes(String(chatId))) {
    return [200, { ok: true, ignored: "chat not allowed" }];
  }
  const mentions = message.mentions || [];
  if (message.chat_type === "group" && !allowed.length && !mentions.length) {
    return [200, { ok: true, ignored: "group message without mention" }];
  }
  const [text] = feishuExtractText(message);
  if (!text) return [200, { ok: true, ignored: "empty text" }];
  const threadId = message.thread_id || message.root_id || "";
  const sessionId = "feishu-" + (threadId || chatId || "dm");
  const result = await runAgentChannel(sessionId, text, "feishu_bot", chatId);
  const reply = result.reply || "";
  let sent;
  try {
    sent = await feishuReply(cfg, chatId, reply, messageId, !!threadId);
  } catch (e) {
    deadLetter("feishu_bot", e.message);
    sent = { code: -1, msg: e.message };
  }
  return [200, { ok: true, reply, sent }];
}

// ---------- Telegram ----------
function telegramApiBase(cfg) {
  return process.env.OLA_TELEGRAM_API ||
    "https://api.telegram.org/bot" + (cfg.telegram_bot_token || "");
}
async function telegramCall(cfg, method, payload, timeoutMs) {
  return requestJson("POST", telegramApiBase(cfg) + "/" + method,
    payload || {}, null, timeoutMs || 35000);
}
async function telegramSend(cfg, chatId, text, opts) {
  opts = opts || {};
  text = String(text || "");
  const chunks = [];
  for (let i = 0; i < Math.max(1, text.length); i += 4000) {
    chunks.push(text.slice(i, i + 4000));
  }
  let last = {};
  for (let i = 0; i < chunks.length; i++) {
    const payload = { chat_id: chatId, text: chunks[i] };
    if (opts.parse_mode) payload.parse_mode = opts.parse_mode;
    if (opts.reply_to && i === 0) {
      payload.reply_parameters = { message_id: opts.reply_to };
    }
    if (opts.buttons && i === chunks.length - 1) {
      payload.reply_markup = { inline_keyboard: opts.buttons };
    }
    last = await telegramCall(cfg, "sendMessage", payload);
  }
  return last;
}
async function telegramSendPhoto(cfg, chatId, photo, caption) {
  if (typeof photo === "string" && fs.existsSync(photo)) {
    return postMultipart(telegramApiBase(cfg) + "/sendPhoto",
      { chat_id: String(chatId), caption: caption || "" },
      { photo: [path.basename(photo), fs.readFileSync(photo),
        mimeGuess(photo) === "application/octet-stream"
          ? "image/png" : mimeGuess(photo)] });
  }
  return telegramCall(cfg, "sendPhoto",
    { chat_id: chatId, photo: String(photo), caption: caption || "" });
}
async function telegramSendDocument(cfg, chatId, document, caption) {
  if (typeof document === "string" && fs.existsSync(document)) {
    return postMultipart(telegramApiBase(cfg) + "/sendDocument",
      { chat_id: String(chatId), caption: caption || "" },
      { document: [path.basename(document), fs.readFileSync(document),
        mimeGuess(document)] });
  }
  return telegramCall(cfg, "sendDocument",
    { chat_id: chatId, document: String(document), caption: caption || "" });
}
async function telegramAnswerCallback(cfg, callbackId, text) {
  return telegramCall(cfg, "answerCallbackQuery",
    { callback_query_id: callbackId, text: text || "" });
}
async function telegramSendVoice(cfg, chatId, voice, caption) {
  if (typeof voice === "string" && fs.existsSync(voice)) {
    return postMultipart(telegramApiBase(cfg) + "/sendVoice",
      { chat_id: String(chatId), caption: caption || "" },
      { voice: [path.basename(voice), fs.readFileSync(voice),
        mimeGuess(voice) === "application/octet-stream"
          ? "audio/mpeg" : mimeGuess(voice)] });
  }
  return telegramCall(cfg, "sendVoice",
    { chat_id: chatId, voice: String(voice), caption: caption || "" });
}
async function telegramSendAnimation(cfg, chatId, animation, caption) {
  if (typeof animation === "string" && fs.existsSync(animation)) {
    return postMultipart(telegramApiBase(cfg) + "/sendAnimation",
      { chat_id: String(chatId), caption: caption || "" },
      { animation: [path.basename(animation), fs.readFileSync(animation),
        mimeGuess(animation)] });
  }
  return telegramCall(cfg, "sendAnimation",
    { chat_id: chatId, animation: String(animation), caption: caption || "" });
}
async function telegramPinMessage(cfg, chatId, messageId) {
  return telegramCall(cfg, "pinChatMessage",
    { chat_id: chatId, message_id: messageId });
}
async function telegramEditMessageText(cfg, chatId, messageId, text, buttons) {
  const payload = { chat_id: chatId, message_id: messageId,
    text: String(text || "") };
  if (buttons) payload.reply_markup = { inline_keyboard: buttons };
  return telegramCall(cfg, "editMessageText", payload);
}
function telegramPairingCode(chatId) {
  const file = path.join(DATA_DIR, "telegram_pairing.json");
  const data = loadJson(file, { pending: {} });
  data.pending = data.pending || {};
  for (const [code, cid] of Object.entries(data.pending)) {
    if (String(cid) === String(chatId)) return code;
  }
  const code = String(Math.floor(Math.random() * 1000000)).padStart(6, "0");
  data.pending[code] = chatId;
  saveJson(file, data);
  return code;
}
function telegramPairApprove(code) {
  const file = path.join(DATA_DIR, "telegram_pairing.json");
  const data = loadJson(file, { pending: {} });
  const pending = data.pending || {};
  if (!(code in pending)) {
    return [false, "没有这个配对码：" + code +
      "（让对方在 Telegram 里发 /start 重新获取）"];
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
  return [true, "配对成功：Telegram 会话 " + chatId +
    " 已加入白名单，现在可以聊天了。"];
}
function telegramAllowed(cfg, chatId) {
  const allowed = (cfg.telegram_allowed_chats || []).map(String);
  return !allowed.length || allowed.includes(String(chatId));
}
async function telegramHandleText(cfg, chatId, text, messageId) {
  text = String(text || "").trim();
  if (text.startsWith("/start") || text.startsWith("/help")) {
    if (telegramAllowed(cfg, chatId) &&
        (cfg.telegram_allowed_chats || []).length) {
      await telegramSend(cfg, chatId,
        "你好，我是 " + (cfg.name || "ola") +
        "。直接发消息就能让我干活；/new 开新对话，/status 看状态，/goals 看目标。",
        { buttons: [[{ text: "看状态", callback_data: "ola:/status" },
          { text: "看目标", callback_data: "ola:/goals" }]] });
    } else if (!(cfg.telegram_allowed_chats || []).length) {
      await telegramSend(cfg, chatId,
        "你好，我是 " + (cfg.name || "ola") + "。直接发消息就能让我干活。");
    } else {
      const code = telegramPairingCode(chatId);
      await telegramSend(cfg, chatId,
        "你好！为安全起见需要先配对：把配对码告诉主人，" +
        "让主人在电脑上运行 olaagent channels pair telegram " + code + "。");
    }
    return true;
  }
  if (!telegramAllowed(cfg, chatId)) {
    const code = telegramPairingCode(chatId);
    await telegramSend(cfg, chatId,
      "还没配对，不能使用。配对码 " + code +
      "，请主人运行 olaagent channels pair telegram " + code + "。");
    return true;
  }
  if (text.startsWith("/new")) {
    const sess = createSession("新对话", null, "main", "telegram");
    await telegramSend(cfg, chatId,
      "新对话已开（" + sess.id + "），直接说事吧。");
    return true;
  }
  if (text.startsWith("/status")) {
    await telegramSend(cfg, chatId, "olaagent v" + VERSION + " · " +
      (cfg.name || "ola") + " · 模型 " + (cfg.model || ""));
    return true;
  }
  if (text.startsWith("/goals")) {
    const goals = listGoals();
    await telegramSend(cfg, chatId, goals.length
      ? goals.map(g => "[" + g.status + " " + (g.progress || 0) + "%] " +
          g.title).join("\n")
      : "还没有目标。");
    return true;
  }
  try {
    await telegramCall(cfg, "sendChatAction",
      { chat_id: chatId, action: "typing" }, 10000);
  } catch (_) {}
  const result = await runAgentChannel(
    "telegram-" + chatId, text, "telegram", chatId);
  await telegramSend(cfg, chatId, result.reply || "",
    { reply_to: messageId || null });
  return true;
}
async function telegramPollOnce(cfg, timeout) {
  cfg = cfg || loadConfig();
  if (!cfg.telegram_bot_token) return 0;
  timeout = timeout || 0;
  const stateFile = path.join(DATA_DIR, "telegram_state.json");
  const state = loadJson(stateFile, { offset: 0 });
  const url = telegramApiBase(cfg) + "/getUpdates?offset=" +
    (state.offset || 0) + "&timeout=" + timeout + "&allowed_updates=" +
    encodeURIComponent(JSON.stringify(
      ["message", "edited_message", "callback_query"]));
  const data = await getJson(url, null, (timeout + 10) * 1000);
  let handled = 0;
  for (const update of data.result || []) {
    state.offset = Math.max(state.offset || 0, (update.update_id || 0) + 1);
    const callback = update.callback_query || null;
    if (callback) {
      const chatId = ((callback.message || {}).chat || {}).id;
      const dataText = String(callback.data || "");
      try { await telegramAnswerCallback(cfg, callback.id || "", "收到"); }
      catch (_) {}
      if (chatId !== undefined && chatId !== null &&
          dataText.startsWith("ola:")) {
        await telegramHandleText(cfg, chatId, dataText.slice(4));
        handled++;
      }
      continue;
    }
    const message = update.message || update.edited_message || {};
    const chat = message.chat || {};
    const chatId = chat.id;
    if (chatId === undefined || chatId === null) continue;
    let text = String(message.text || message.caption || "").trim();
    if (message.photo) text = (text + "\n（用户发了一张 Telegram 图片）").trim();
    if (message.document) {
      text = (text + "\n（用户发了文件：" +
        ((message.document || {}).file_name || "") + "）").trim();
    }
    if (!text) continue;
    if (cfg.telegram_require_mention &&
        ["group", "supergroup"].includes(chat.type) &&
        !text.includes("@") && !message.reply_to_message) continue;
    await telegramHandleText(cfg, chatId, text, message.message_id);
    handled++;
  }
  saveJson(stateFile, state);
  return handled;
}
let _telegramWorkerStarted = false;
function startTelegramWorker() {
  if (_telegramWorkerStarted) return;
  _telegramWorkerStarted = true;
  (async () => {
    while (true) {
      try {
        const cfg = loadConfig();
        if (cfg.telegram_bot_token &&
            (cfg.channels || []).includes("telegram")) {
          await telegramPollOnce(cfg, 25);
        } else await new Promise(r => setTimeout(r, 10000));
      } catch (_) {
        await new Promise(r => setTimeout(r, 5000));
      }
    }
  })();
}

// ---------- Discord Gateway（手写 WebSocket，零依赖） ----------
function discordApiBase() {
  return process.env.OLA_DISCORD_API || "https://discord.com/api/v10";
}
function discordHeaders(cfg) {
  return { Authorization: "Bot " + String(cfg.discord_bot_token || ""),
    "User-Agent": "olaagent (https://github.com/aolizhangguan-boop/olaagent)" };
}
async function discordSend(cfg, channelId, text, replyTo) {
  const payload = { content: String(text || "").slice(0, 2000) };
  if (replyTo) payload.message_reference = { message_id: String(replyTo) };
  return postJson(discordApiBase() + "/channels/" + channelId + "/messages",
    payload, discordHeaders(cfg));
}
async function discordAddReaction(cfg, channelId, messageId, emoji) {
  return requestJson("PUT", discordApiBase() + "/channels/" + channelId +
    "/messages/" + messageId + "/reactions/" +
    encodeURIComponent(String(emoji)) + "/@me", null, discordHeaders(cfg));
}
async function discordPinMessage(cfg, channelId, messageId) {
  return requestJson("PUT", discordApiBase() + "/channels/" + channelId +
    "/pins/" + messageId, null, discordHeaders(cfg));
}
async function discordListChannelMessages(cfg, channelId, limit) {
  return getJson(discordApiBase() + "/channels/" + channelId +
    "/messages?limit=" + (limit || 50), discordHeaders(cfg));
}
function discordIdentifyPayload(cfg) {
  return { op: 2, d: {
    token: cfg.discord_bot_token || "",
    intents: 1 | (1 << 9) | (1 << 12) | (1 << 15),
    properties: { os: process.platform, browser: "olaagent",
      device: "olaagent" },
  } };
}
async function handleDiscordMessage(cfg, message, send) {
  const author = message.author || {};
  if (author.bot) return false;
  const channelId = String(message.channel_id || "");
  const userId = String(author.id || "");
  const allowedChannels = (cfg.discord_allowed_channels || []).map(String);
  const allowedUsers = (cfg.discord_allowed_users || []).map(String);
  if (allowedChannels.length && !allowedChannels.includes(channelId)) {
    return false;
  }
  if (allowedUsers.length && !allowedUsers.includes(userId)) return false;
  let content = String(message.content || "").trim();
  const attachments = message.attachments || [];
  if (attachments.length) {
    content = (content + "\n（附件：" + attachments.map(a =>
      String(a.filename || a.url || "")).join("、") + "）").trim();
  }
  if (!content) return false;
  if (message.guild_id && !allowedChannels.length) {
    const mentions = message.mentions || [];
    const state = channelState();
    const botId = String(cfg.discord_bot_user_id ||
      ((state.discord || {}).user_id) || "");
    const mentioned = botId
      ? mentions.some(m => String(m.id) === botId)
      : mentions.length > 0;
    if (!mentioned) return false;
  }
  for (const mention of message.mentions || []) {
    content = content.split("<@" + mention.id + ">").join("");
    content = content.split("<@!" + mention.id + ">").join("");
  }
  const result = await runAgentChannel(
    "discord-" + channelId, content.trim(), "discord", channelId);
  const reply = result.reply || "";
  const sender = send || (text => discordSend(cfg, channelId, text,
    message.id));
  for (let i = 0; i < Math.max(1, reply.length); i += 1900) {
    await sender(reply.slice(i, i + 1900));
  }
  return true;
}
function wsEncodeFrame(payload, opcode) {
  const data = Buffer.isBuffer(payload) ? payload
    : Buffer.from(typeof payload === "string" ? payload
      : JSON.stringify(payload), "utf8");
  const mask = crypto.randomBytes(4);
  let header;
  if (data.length < 126) {
    header = Buffer.alloc(2);
    header[1] = 0x80 | data.length;
  } else if (data.length <= 0xffff) {
    header = Buffer.alloc(4);
    header[1] = 0x80 | 126;
    header.writeUInt16BE(data.length, 2);
  } else {
    header = Buffer.alloc(10);
    header[1] = 0x80 | 127;
    header.writeBigUInt64BE(BigInt(data.length), 2);
  }
  header[0] = 0x80 | (opcode === undefined ? 1 : opcode);
  const masked = Buffer.alloc(data.length);
  for (let i = 0; i < data.length; i++) masked[i] = data[i] ^ mask[i % 4];
  return Buffer.concat([header, mask, masked]);
}
function createWsFrameParser(onMessage, onPing, onClose) {
  let buffer = Buffer.alloc(0);
  let fragments = [];
  return {
    push(chunk) {
      buffer = Buffer.concat([buffer, chunk]);
      while (true) {
        if (buffer.length < 2) return;
        const first = buffer[0], second = buffer[1];
        const fin = !!(first & 0x80), opcode = first & 0x0f;
        const masked = !!(second & 0x80);
        let length = second & 0x7f, offset = 2;
        if (length === 126) {
          if (buffer.length < offset + 2) return;
          length = buffer.readUInt16BE(offset); offset += 2;
        } else if (length === 127) {
          if (buffer.length < offset + 8) return;
          length = Number(buffer.readBigUInt64BE(offset)); offset += 8;
        }
        let mask = null;
        if (masked) {
          if (buffer.length < offset + 4) return;
          mask = buffer.slice(offset, offset + 4); offset += 4;
        }
        if (buffer.length < offset + length) return;
        let data = Buffer.from(buffer.slice(offset, offset + length));
        buffer = buffer.slice(offset + length);
        if (mask) {
          for (let i = 0; i < data.length; i++) data[i] ^= mask[i % 4];
        }
        if (opcode === 8) { if (onClose) onClose(data); continue; }
        if (opcode === 9) { if (onPing) onPing(data); continue; }
        if (opcode === 10) continue;
        fragments.push(data);
        if (fin) {
          const full = Buffer.concat(fragments);
          fragments = [];
          if (onMessage) onMessage(full.toString("utf8"));
        }
      }
    },
  };
}
function wsConnect(urlStr) {
  return new Promise((resolve, reject) => {
    let u;
    try { u = new URL(urlStr); } catch (e) { reject(e); return; }
    const isTls = u.protocol === "wss:" || u.protocol === "https:";
    const port = u.port ? parseInt(u.port, 10) : (isTls ? 443 : 80);
    const socket = isTls
      ? tls.connect(port, u.hostname, { servername: u.hostname })
      : net.connect(port, u.hostname);
    const handlers = { message: [], close: [], error: [] };
    const client = {
      socket,
      on(event, fn) { handlers[event].push(fn); return client; },
      send(payload) { socket.write(wsEncodeFrame(payload, 1)); },
      close() { try { socket.destroy(); } catch (_) {} },
    };
    const parser = createWsFrameParser(
      text => handlers.message.forEach(fn => fn(text)),
      data => { try { socket.write(wsEncodeFrame(data, 10)); } catch (_) {} },
      () => handlers.close.forEach(fn => fn()));
    let handshake = Buffer.alloc(0), upgraded = false;
    const timer = setTimeout(() => {
      socket.destroy();
      reject(new Error("Discord Gateway 握手超时"));
    }, 20000);
    socket.on(isTls ? "secureConnect" : "connect", () => {
      const key = crypto.randomBytes(16).toString("base64");
      const reqPath = (u.pathname || "/") + u.search;
      socket.write("GET " + reqPath + " HTTP/1.1\r\n" +
        "Host: " + u.host + "\r\nUpgrade: websocket\r\n" +
        "Connection: Upgrade\r\nSec-WebSocket-Key: " + key + "\r\n" +
        "Sec-WebSocket-Version: 13\r\nUser-Agent: olaagent\r\n\r\n");
    });
    socket.on("data", chunk => {
      if (upgraded) { parser.push(chunk); return; }
      handshake = Buffer.concat([handshake, chunk]);
      const idx = handshake.indexOf("\r\n\r\n");
      if (idx < 0) return;
      const head = handshake.slice(0, idx).toString("utf8");
      if (!head.split("\r\n")[0].includes(" 101")) {
        clearTimeout(timer);
        socket.destroy();
        reject(new Error("Discord Gateway 握手被拒：" + head.slice(0, 200)));
        return;
      }
      upgraded = true;
      clearTimeout(timer);
      resolve(client);
      const rest = handshake.slice(idx + 4);
      if (rest.length) parser.push(rest);
    });
    socket.on("error", e => {
      if (!upgraded) { clearTimeout(timer); reject(e); }
      handlers.error.forEach(fn => fn(e));
    });
    socket.on("close", () => handlers.close.forEach(fn => fn()));
  });
}
let _discordWorkerStarted = false;
async function discordGatewayWorker() {
  let backoff = 2, sessionId = "", sequence = null, resumeUrl = "";
  while (true) {
    const cfg = loadConfig();
    if (!cfg.discord_bot_token ||
        !(cfg.channels || []).includes("discord")) {
      await new Promise(r => setTimeout(r, 10000));
      continue;
    }
    let client = null, heartbeatTimer = null;
    try {
      let gatewayUrl;
      if (resumeUrl && sessionId) gatewayUrl = resumeUrl;
      else {
        const info = await getJson(discordApiBase() + "/gateway/bot",
          discordHeaders(cfg), 20000);
        gatewayUrl = info.url || "wss://gateway.discord.gg";
      }
      if (!gatewayUrl.includes("?")) gatewayUrl += "/?v=10&encoding=json";
      client = await wsConnect(gatewayUrl);
      let acked = true;
      const closed = new Promise((resolve, reject) => {
        client.on("close", () => reject(
          new Error("Discord Gateway 连接断开")));
        client.on("error", reject);
        client.on("message", raw => {
          let packet;
          try { packet = JSON.parse(raw); } catch (_) { return; }
          const op = packet.op, data = packet.d;
          if (packet.s !== null && packet.s !== undefined) {
            sequence = packet.s;
          }
          try {
            if (op === 10) {
              const interval = parseInt(
                (data || {}).heartbeat_interval, 10) || 41250;
              const beat = () => {
                if (!acked) {
                  client.close();
                  return;
                }
                acked = false;
                client.send({ op: 1, d: sequence });
              };
              heartbeatTimer = setInterval(beat, interval);
              if (heartbeatTimer.unref) heartbeatTimer.unref();
              if (sessionId && sequence !== null) {
                client.send({ op: 6, d: {
                  token: cfg.discord_bot_token || "",
                  session_id: sessionId, seq: sequence } });
              } else client.send(discordIdentifyPayload(cfg));
            } else if (op === 11) acked = true;
            else if (op === 1) client.send({ op: 1, d: sequence });
            else if (op === 7) {
              client.close();
              reject(new Error("Discord 要求重连"));
            } else if (op === 9) {
              if (!data) { sessionId = ""; sequence = null; resumeUrl = ""; }
              client.close();
              reject(new Error("Discord 会话失效，重新 Identify"));
            } else if (op === 0) {
              if (packet.t === "READY") {
                sessionId = (data || {}).session_id || "";
                resumeUrl = (data || {}).resume_gateway_url || "";
                const user = (data || {}).user || {};
                backoff = 2;
                const state = channelState();
                state.discord = { connected: true,
                  user: user.username || "",
                  user_id: user.id ? String(user.id) : "",
                  ts: Date.now() / 1000 };
                saveJson(CHANNEL_STATE_FILE, state);
              } else if (packet.t === "MESSAGE_CREATE") {
                handleDiscordMessage(loadConfig(), data)
                  .catch(e => deadLetter("discord_gateway", e.message));
              }
            }
          } catch (e) { reject(e); }
        });
      });
      await closed;
    } catch (e) {
      deadLetter("discord_gateway", e.message || String(e));
      await new Promise(r => setTimeout(r, backoff * 1000));
      backoff = Math.min(60, backoff * 2);
    } finally {
      if (heartbeatTimer) clearInterval(heartbeatTimer);
      if (client) client.close();
    }
  }
}
function startDiscordWorker() {
  if (_discordWorkerStarted) return;
  _discordWorkerStarted = true;
  discordGatewayWorker().catch(() => {});
}
function startChannelWorkers() {
  startTelegramWorker();
  startDiscordWorker();
}
function discordGatewayNote() {
  return "Discord Bot Gateway 已实现：填 Bot Token 并开启 discord 通道后，" +
    "服务会长连接接收消息（需在开发者后台开启 Message Content Intent）；" +
    "webhook 发送也可用。";
}

// ---------- webhook 发送 ----------
async function webhookSend(channel, cfg, text) {
  if (channel === "feishu_webhook") {
    return postJson(cfg.feishu_webhook,
      { msg_type: "text", content: { text } });
  }
  if (channel === "discord") {
    return postJson(cfg.discord_webhook,
      { content: String(text).slice(0, 2000) });
  }
  if (channel === "wecom") {
    return postJson(cfg.wecom_webhook,
      { msgtype: "text", text: { content: text } });
  }
  if (channel === "dingtalk") {
    let url = cfg.dingtalk_webhook;
    const secret = cfg.dingtalk_secret || "";
    if (secret) {
      const ts = String(Date.now());
      const sign = encodeURIComponent(crypto.createHmac("sha256", secret)
        .update(ts + "\n" + secret).digest("base64"));
      url += (url.includes("?") ? "&" : "?") + "timestamp=" + ts +
        "&sign=" + sign;
    }
    return postJson(url, { msgtype: "text", text: { content: text } });
  }
  throw new Error("不是 webhook 通道：" + channel);
}
function channelCapabilities() {
  return {
    web: ["聊天", "仪表盘", "设置", "提醒通知"],
    terminal: ["聊天", "命令确认"],
    feishu_webhook: ["往飞书群发消息"],
    feishu_bot: ["事件回调接收（明文/加密）", "话题回复", "卡片按钮回调",
      "图片/文件上传发送", "pin/unpin", "reaction", "群成员/群信息查询",
      "应用 API 回复"],
    telegram: ["Bot API 长轮询接收", "按钮回调", "图片/文件/语音/动画",
      "pin/编辑消息", "配对白名单", "长消息分段",
      "命令 /start /help /new /status /goals"],
    discord: ["Bot Gateway 长连接接收", "REST 回复/reaction/pin/历史",
      "频道/用户白名单", "webhook 往频道发消息"],
    wecom: ["webhook 往企业微信群发消息"],
    dingtalk: ["webhook 往钉钉群发消息（支持加签）"],
    whatsapp: [PLUGIN_CHANNELS.whatsapp.status],
    wechat: [PLUGIN_CHANNELS.wechat.status],
  };
}
async function channelDoctor(cfg, sendTest) {
  cfg = cfg || loadConfig();
  const enabled = cfg.channels || [];
  const rows = [];
  const add = (cid, ok, note) => rows.push([cid, ok, note]);
  try {
    const raw = loadJson(CONFIG_FILE, {});
    const misplaced = [];
    if (raw && typeof raw === "object") {
      for (const k of Object.keys(raw)) {
        if (CHANNEL_ALIASES[k] && raw[k] && typeof raw[k] === "object")
          misplaced.push(k);
      }
      for (const cid of raw.channels || []) {
        if (CHANNEL_ALIASES[cid]) misplaced.push(String(cid));
      }
    }
    if (LAST_CHANNEL_MIGRATION.length) {
      add("channel_alias", true, LAST_CHANNEL_MIGRATION[0] +
        "；以后填通道用 configure_channel 工具或 channels add 向导");
    } else if (misplaced.length) {
      add("channel_alias", true,
        "检测到通道名写错（" + [...new Set(misplaced)].join("、") +
        "），已自动归一到正式通道名并迁移凭证；以后填通道用 " +
        "configure_channel 工具或 channels add 向导");
    }
  } catch (_) {}
  add("web", true, "网页窗口/仪表盘本地可用（olaagent dashboard）");
  add("terminal", true, "终端聊天本地可用（olaagent chat）");
  for (const [cid, info] of Object.entries(WEBHOOK_CHANNELS)) {
    const url = cfg[info.config_key] || "";
    if (cid === "discord" && cfg.discord_bot_token) {
      if (sendTest) {
        try {
          const me = await getJson(discordApiBase() + "/users/@me",
            discordHeaders(cfg), 15000);
          add(cid, !!me.id, "Discord Bot @" + (me.username || "") +
            " 凭证有效，Gateway 接收已启用");
        } catch (e) { add(cid, false, friendlyChannel("Discord", e.message)); }
      } else {
        add(cid, true, "Discord Bot Token 已填，Gateway 长连接接收；" +
          "记得开启 Message Content Intent");
      }
      continue;
    }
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
        const token = await feishuTenantToken(cfg, true);
        add("feishu_bot", !!token,
          token ? "飞书机器人凭证有效，已拿到访问令牌"
            : "飞书机器人凭证不对：检查 App ID/Secret，见 docs/channels.md");
      } catch (e) { add("feishu_bot", false, friendlyChannel("飞书机器人", e.message)); }
    } else {
      add("feishu_bot", true,
        "飞书双向原生已启用：事件回调接收、话题回复、卡片按钮、" +
        "图片/文件发送；回调需公网可达或内网穿透");
    }
  } else {
    add("feishu_bot", !enabled.includes("feishu_bot"),
      "飞书机器人还没填 App ID/Secret（olaagent channels add feishu_bot）");
  }
  if (cfg.telegram_bot_token) {
    if (sendTest) {
      try {
        const data = await getJson(telegramApiBase(cfg) + "/getMe", null, 15000);
        add("telegram", !!data.ok, "Telegram 机器人 @" +
          ((data.result || {}).username || "") + " 凭证有效，长轮询收发中");
      } catch (e) { add("telegram", false, friendlyChannel("Telegram", e.message)); }
    } else {
      const allowed = cfg.telegram_allowed_chats || [];
      add("telegram", true,
        "Telegram 长轮询收发、按钮回调、图片/文件已启用；白名单 " +
        (allowed.length ? "已配 " + allowed.length + " 个会话"
          : "未设置（任何人可聊，建议配对）"));
    }
  } else {
    add("telegram", !enabled.includes("telegram"),
      "Telegram 还没填 Bot Token（olaagent channels add telegram）");
  }
  for (const [cid, info] of Object.entries(PLUGIN_CHANNELS)) {
    add(cid, true, info.status);
  }
  return rows;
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
  startChannelWorkers();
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
      // 291KB 单文件：gzip + ETag（与 Python 版一致）
      const raw = Buffer.from(htmlPage, "utf8");
      const etag = '"' + crypto.createHash("sha256").update(raw)
        .digest("hex").slice(0, 16) + '"';
      if (req.headers["if-none-match"] === etag) {
        res.writeHead(304, { ETag: etag, "Cache-Control": "no-cache" });
        res.end(); return;
      }
      const headers = { "Content-Type": "text/html; charset=utf-8",
        ETag: etag, "Cache-Control": "no-cache" };
      let body = raw;
      if ((req.headers["accept-encoding"] || "").includes("gzip")) {
        body = zlib.gzipSync(raw, { level: 6 });
        headers["Content-Encoding"] = "gzip";
        headers.Vary = "Accept-Encoding";
      }
      headers["Content-Length"] = body.length;
      res.writeHead(200, headers);
      res.end(body);
    } else if (req.method === "GET" && p === "/api/health") {
      sendJson(res, { ok: true, name: loadConfig().name });
    } else if (req.method === "GET" && p === "/api/status") {
      const lite = ["1", "true"].includes(parsed.searchParams.get("lite"));
      sendJson(res, buildStatus(lite));
    } else if (req.method === "GET" && p === "/api/settings") {
      sendJson(res, publicSettings(loadConfig()));
    } else if (req.method === "GET" && p === "/api/sessions") {
      const q = parsed.searchParams.get("q") || "";
      sendJson(res, { ok: true,
        sessions: listSessions(q, null, null,
          parsed.searchParams.get("group"),
          parsed.searchParams.get("archived")),
        groups: sessionGroups(),
        search_hits: q ? searchSessions(q) : [] });
    } else if (req.method === "GET" && p === "/api/models") {
      sendJson(res, modelsPayload());
    } else if (req.method === "GET" && p === "/api/tasks") {
      const summary = tasksStatus();
      summary.automations = automationStatus();
      summary.board = boardSummary();
      summary.questions = pendingQuestions();
      summary.tasks = summary;
      summary.ok = true;
      sendJson(res, summary);
    } else if (req.method === "GET" && p === "/api/memory/search") {
      sendJson(res, { ok: true,
        results: searchMemory(parsed.searchParams.get("q") || "") });
    } else if (req.method === "GET" && p === "/api/session") {
      const sess = loadSessions()[parsed.searchParams.get("id") || ""];
      const messages = sess ? (sess.messages || []) : [];
      const total = messages.length;
      let limit = parseInt(parsed.searchParams.get("limit") || "60", 10);
      if (!Number.isFinite(limit)) limit = 60;
      limit = Math.max(1, Math.min(200, limit));
      let before = parseInt(parsed.searchParams.get("before") || String(total), 10);
      if (!Number.isFinite(before)) before = total;
      before = Math.max(0, Math.min(total, before));
      const start = Math.max(0, before - limit);
      sendJson(res, { messages: messages.slice(start, before),
        total, start, has_more: start > 0 });
    } else if (req.method === "GET" && p === "/api/notifications") {
      sendJson(res, { notifications: loadJson(NOTIFICATIONS_FILE, []) });
    } else if (req.method === "GET" && p === "/api/usage") {
      sendJson(res, usageSummary());
    } else if (req.method === "GET" && p === "/api/learning") {
      sendJson(res, learningStatus());
    } else if (req.method === "GET" && p === "/api/computer") {
      sendJson(res, { ok: true, computer: computerStatus(loadConfig()),
        update: updateStatus(), version: VERSION });
    } else if (req.method === "GET" && p === "/api/computer/screenshot") {
      const refresh = parsed.searchParams.get("refresh");
      if (refresh === "1" || refresh === "true") {
        const shot0 = loadJson(path.join(DATA_DIR, "last_screenshot.json"), {});
        const lastTs = (shot0 && typeof shot0 === "object")
          ? parseFloat(shot0.ts || 0) : 0;
        if (Date.now() / 1000 - lastTs > 1.0) {
          try { captureScreen(1280, true); } catch (_) {}
        }
      }
      const shot = loadJson(path.join(DATA_DIR, "last_screenshot.json"), {});
      const shotObj = (shot && typeof shot === "object") ? shot : {};
      const shotPath = String(shotObj.path || "");
      let dataUrl = "";
      try {
        if (shotPath && fs.existsSync(shotPath) &&
            path.resolve(shotPath).startsWith(path.resolve(WORKSPACE))) {
          dataUrl = "data:image/png;base64," +
            fs.readFileSync(shotPath).toString("base64");
        }
      } catch (_) {}
      let takeover = {};
      try {
        takeover = takeoverState();
        const pos = mousePositionCached();
        if (pos) takeover.mouse = pos;
      } catch (_) {}
      sendJson(res, { ok: !!dataUrl, data_url: dataUrl, path: shotPath,
        takeover, width: shotObj.width || 0, height: shotObj.height || 0,
        screen: shotObj.screen || {} });
    } else if (req.method === "GET" && p === "/api/market") {
      try { sendJson(res, marketCatalog(parsed.searchParams.get("q") || "")); }
      catch (e) { sendJson(res, { ok: false, error: e.message, skills: [], plugins: [] }); }
    } else if (req.method === "GET" && p === "/api/reminders") {
      sendJson(res, { reminders: loadJson(REMINDERS_FILE, []) });
    } else if (req.method === "GET" && p === "/api/automation") {
      const payload = automationSummary();
      payload.ok = !payload.error;
      payload.reminders = loadJson(REMINDERS_FILE, []);
      sendJson(res, payload);
    } else if (req.method === "POST" && p === "/api/automation/action") {
      readBody(body => sendJson(res, automationAction(body)));
    } else if (req.method === "POST" && p === "/api/models/live") {
      readBody(async body => {
        const c = loadConfig();
        const pid = body.provider || c.provider;
        const key = cleanApiKey(body.api_key) ||
          (pid === c.provider ? (c.api_key || "") : "");
        sendJson(res, await fetchLiveModels(pid, body.base_url || "", key,
          !!body.refresh));
      });
    } else if (req.method === "POST" && p === "/api/settings") {
      readBody(async body => {
        const c = loadConfig();
        for (const [channel, fields] of Object.entries(CHANNEL_FIELDS)) {
          const values = {};
          for (const [key] of fields) if (body[key]) values[key] = body[key];
          if (Object.keys(values).length) {
            const [errors] = validateChannelFields(channel, values, c);
            const formatErrors = errors.filter(e => !e.includes("还没填"));
            if (formatErrors.length) {
              sendJson(res, { ok: false,
                error: "通道凭证格式不对，没有保存：" + formatErrors.join("；") });
              return;
            }
          }
        }
        if (body.name) c.name = String(body.name).slice(0, 40);
        if (body.model) c.model = String(body.model).trim();
        if (body.base_url) c.base_url = String(body.base_url).trim();
        const explicitClear = [];
        let keyWarning = "";
        if (body.api_key) {
          const newKey = cleanApiKey(body.api_key);
          const [status, note] = await validateApiKey(
            body.provider || c.provider, body.base_url || c.base_url || "",
            newKey);
          if (status === "invalid") {
            sendJson(res, { ok: false, key_invalid: true,
              error: note + "没有保存，请重填。" });
            return;
          }
          if (status === "unknown") keyWarning = note;
          c.api_key = newKey;
        }
        if (body.clear_key) { c.api_key = ""; explicitClear.push("api_key"); }
        if (body.feishu_webhook) c.feishu_webhook = String(body.feishu_webhook).trim();
        if (body.clear_feishu) { c.feishu_webhook = ""; explicitClear.push("feishu_webhook"); }
        if (PROVIDERS.some(x => x.id === body.provider)) c.provider = body.provider;
        if (body.channel) c.channel = normalizeChannelId(body.channel);
        if (Array.isArray(body.channels)) {
          const picked = normalizeChannels(body.channels)
            .filter(x => CHANNELS.some(y => y.id === x));
          if (picked.length) c.channels = picked;
        }
        if (VERSION_CHANNELS.some(x => x.id === body.version_channel)) {
          c.version_channel = body.version_channel;
        }
        if (body.feishu_app_id) c.feishu_app_id = String(body.feishu_app_id).trim();
        if (body.feishu_app_secret) {
          c.feishu_app_secret = String(body.feishu_app_secret).trim();
        }
        if (["high", "medium", "low"].includes(body.freedom)) {
          applyFreedom(c, body.freedom);
        }
        if (["sandbox", "home", "full"].includes(body.file_access)) {
          c.file_access = body.file_access; c.freedom_migrated = true;
        }
        if (["always", "dangerous", "never"].includes(body.command_confirm)) {
          c.command_confirm = body.command_confirm;
        }
        if (["light", "dark", "system"].includes(body.theme)) {
          c.theme = body.theme; c.theme_migrated = true;
        }
        for (const key of ["tts_provider", "stt_base_url", "stt_model",
            "language", "desktop_hotkey", "telegram_bot_token",
            "discord_bot_token", "discord_webhook", "wecom_webhook",
            "dingtalk_webhook", "dingtalk_secret",
            "feishu_verification_token", "feishu_encrypt_key",
            "whatsapp_token", "wechat_app_id", "wechat_app_secret",
            "thinking", "search_provider", "search_api_key",
            "search_base_url", "image_base_url", "image_api_key",
            "image_model", "image_size", "tts_base_url", "tts_api_key",
            "tts_model", "tts_voice", "egress_mode"]) {
          if (body[key]) c[key] = String(body[key]).trim();
        }
        if (Array.isArray(body.egress_allowlist)) {
          c.egress_allowlist = body.egress_allowlist.map(String);
        } else if (typeof body.egress_allowlist === "string") {
          c.egress_allowlist = body.egress_allowlist.split(/[,，]/)
            .map(x => x.trim()).filter(Boolean);
        }
        if (typeof body.heavy_preset === "boolean") {
          c.heavy_preset = body.heavy_preset;
        }
        if (typeof body.fast_model_routing === "boolean") {
          c.fast_model_routing = body.fast_model_routing;
        }
        if (typeof body.fast_model === "string") {
          c.fast_model = body.fast_model.trim();
        }
        if (body.stt_api_key) c.stt_api_key = String(body.stt_api_key).trim();
        if (typeof body.desktop_autostart === "boolean") {
          c.desktop_autostart = body.desktop_autostart;
        }
        if (typeof body.close_to_tray === "boolean") {
          c.close_to_tray = body.close_to_tray;
        }
        if (typeof body.telegram_require_mention === "boolean") {
          c.telegram_require_mention = body.telegram_require_mention;
        }
        if (body.fallback_model !== undefined &&
            body.fallback_model !== null) {
          const fallback = String(body.fallback_model || "").trim();
          const data = modelsData();
          if (fallback) {
            let entry = fallback;
            if (!fallback.includes(":")) {
              entry = (c.provider || "deepseek") + ":" + fallback;
            }
            data.fallbacks = [entry];
          } else data.fallbacks = [];
          saveData("models.json", data);
        }
        saveConfig(c, explicitClear);
        const payload = publicSettings(c);
        if (keyWarning) payload.warning = keyWarning;
        sendJson(res, payload);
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
    } else if (req.method === "POST" && p === "/api/computer") {
      readBody(body => {
        const c = loadConfig();
        const action = String(body.action || "");
        if (["pause", "resume", "stop"].includes(action)) {
          const state = { pause: pauseTakeover, resume: resumeTakeover,
            stop: stopTakeover }[action]();
          sendJson(res, { ok: true, computer: computerStatus(c),
            takeover: state, message: state.step || "" });
          return;
        }
        if (["high", "medium", "low"].includes(body.freedom)) applyFreedom(c, body.freedom);
        if (["sandbox", "home", "full"].includes(body.file_access)) { c.file_access = body.file_access; c.freedom_migrated = true; }
        if (["always", "dangerous", "never"].includes(body.command_confirm)) {
          c.command_confirm = body.command_confirm;
        }
        saveConfig(c);
        sendJson(res, { ok: true, computer: computerStatus(c),
          message: "电脑操控权限已更新：自由度 " + c.freedom +
            "，文件权限 " + c.file_access + "，确认策略 " + c.command_confirm });
      });
    } else if (req.method === "POST" && p === "/api/update/check") {
      readBody(async () => {
        const result = await checkUpdate();
        result.checked_at = Date.now() / 1000;
        saveJson(path.join(DATA_DIR, "update_check.json"), result);
        sendJson(res, { ok: true, update: updateStatus() });
      });
    } else if (req.method === "POST" && p === "/api/market/install") {
      readBody(async body => {
        sendJson(res, await marketInstall(body.kind, body.id));
      });
    } else if (req.method === "POST" && p === "/api/market/uninstall") {
      readBody(body => {
        sendJson(res, marketUninstall(body.kind, body.id));
      });
    } else if (req.method === "POST" && p === "/api/sessions/action") {
      readBody(body => {
        const action = String(body.action || "");
        const sid = String(body.id || "");
        if (action === "create") {
          const sess = createSession(String(body.title || "新对话"),
            null, null, null, String(body.group || ""));
          sendJson(res, { ok: true, session: {
            id: sess.id, title: sess.title,
            created_at: sess.created_at, updated_at: sess.updated_at,
            count: 0, preview: "", group: sess.group || "",
            archived: false, pinned: false },
            sessions: listSessions(), groups: sessionGroups() });
        } else if (action === "rename") {
          const sess = renameSession(sid, String(body.title || ""));
          sendJson(res, { ok: !!sess,
            message: sess ? "已重命名" : "没找到这个对话",
            sessions: listSessions() });
        } else if (action === "delete") {
          const ok = !!deleteSession(sid);
          sendJson(res, { ok,
            message: ok ? "已删除" : "没找到这个对话",
            sessions: listSessions(), groups: sessionGroups() });
        } else if (["group", "archive", "unarchive", "pin", "unpin"]
            .includes(action)) {
          let sess = null;
          if (action === "group") sess = setSessionGroup(sid, body.group || "");
          else if (action === "archive") sess = archiveSession(sid, true);
          else if (action === "unarchive") sess = archiveSession(sid, false);
          else if (action === "pin") sess = pinSession(sid, true);
          else sess = pinSession(sid, false);
          sendJson(res, { ok: !!sess,
            message: sess ? "已更新" : "没找到这个对话",
            sessions: listSessions(), groups: sessionGroups() });
        } else {
          sendJson(res, { ok: false, error: "未知会话动作" }, 400);
        }
      });
    } else if (req.method === "POST" && p === "/api/tasks/action") {
      readBody(async body => {
        const action = String(body.action || "");
        let result;
        try {
          if (action === "spawn") {
            const item = spawnSubagent(
              String(body.task || body.message || ""),
              { title: String(body.title || ""),
                agent_id: String(body.agent_id || "main"),
                goal_id: String(body.goal_id || ""),
                visibility: body.visibility, model: body.model,
                provider: body.provider, thinking: body.thinking });
            result = { ok: true, subagent: item,
              message: "子代理已在后台开始干活" };
          } else if (action === "collect") {
            const out = await collectSubagents(body.task_ids || body.ids,
              !!body.wait, parseInt(body.timeout, 10) || 60);
            result = { ok: true, collect: out, message: out.summary };
          } else if (action === "cancel") {
            const item = cancelSubagent(String(body.id || ""));
            result = { ok: !!item, subagent: item,
              message: item ? "已请求取消" : "没找到子代理" };
          } else if (action === "goal-create") {
            const item = createGoal(String(body.title || ""),
              String(body.note || body.notes || ""));
            result = { ok: true, goal: item, message: "目标已创建" };
          } else if (action === "goal-update") {
            const item = updateGoal(String(body.id || ""), {
              title: body.title, status: body.status,
              progress: body.progress,
              notes: body.note !== undefined ? body.note : body.notes });
            result = { ok: !!item, goal: item,
              message: item ? "目标已更新" : "没找到目标" };
          } else if (action === "goal-delete") {
            const ok = deleteGoal(String(body.id || ""));
            result = { ok, message: ok ? "目标已删除" : "没找到目标" };
          } else result = { ok: false, error: "未知任务动作" };
        } catch (e) { result = { ok: false, error: e.message }; }
        const summary = tasksStatus();
        result.subagents = summary.subagents || [];
        result.goals = summary.goals || [];
        result.board = boardSummary();
        result.questions = pendingQuestions();
        result.tasks = summary;
        result.automations = automationStatus();
        sendJson(res, result, result.ok ? 200 : 400);
      });
    } else if (req.method === "POST" && p === "/api/chat/cancel") {
      readBody(body => {
        const cancelled = cancelChat(String(body.session_id || ""));
        let subCancelled = 0;
        for (const task of listSubagents(50)) {
          if (["queued", "running", "cancelling"].includes(task.status)) {
            cancelSubagent(task.id);
            subCancelled += 1;
          }
        }
        sendJson(res, { ok: true, cancelled,
          subagents_cancelled: subCancelled,
          message: (cancelled || subCancelled) ? "已停止"
            : "没有正在运行的对话" });
      });
    } else if (req.method === "POST" &&
        (p === "/api/agent/shutdown" || p === "/api/agent/restart")) {
      readBody(() => {
        if (p.endsWith("shutdown")) {
          const ok = scheduleShutdown();
          sendJson(res, { ok, action: "shutdown",
            message: ok ? "Agent 正在关闭。重新开启：终端运行 olaagent gateway start，或双击「启动」。"
              : "关闭失败：服务不在运行状态。" });
        } else {
          const ok = scheduleRestart();
          sendJson(res, { ok, action: "restart",
            message: ok ? "Agent 正在重启，几秒后自动回来。"
              : "重启失败：请在终端运行 olaagent restart。" });
        }
      });
    } else if (req.method === "POST" &&
        (p === "/api/chat/stream" || p === "/api/approve/stream")) {
      readBody(async body => {
        res.writeHead(200, {
          "Content-Type": "application/x-ndjson; charset=utf-8",
          "Cache-Control": "no-cache" });
        let emittedDone = false, emittedApproval = false;
        const emit = event => {
          if (event.type === "done") emittedDone = true;
          if (event.type === "approval") emittedApproval = true;
          try { res.write(JSON.stringify(event) + "\n"); } catch (_) {}
        };
        try {
          let result;
          if (p === "/api/chat/stream") {
            const message = String(body.message || "").trim();
            const image = String(body.image || "").trim() || null;
            if (!message && !image) {
              emit({ type: "error", reply: "你还没说话呢。" });
              res.end();
              return;
            }
            result = await startChat(String(body.session_id || ""),
              message, image, { onEvent: emit });
          } else {
            result = await resolveApproval(
              String(body.approval_id || ""), !!body.approved, emit,
              body.scope);
          }
          if (result.status === "pending_approval") {
            if (!emittedApproval) {
              emit({ type: "approval",
                approval_id: result.approval_id || "",
                command: result.command || "",
                session_id: result.session_id || "",
                tool_events: result.tool_events || [] });
            }
          } else if (result.status === "error") {
            emit({ type: "error", reply: result.reply || "",
              session_id: result.session_id || "" });
          } else if (!emittedDone) {
            emit({ type: "done", status: result.status || "ok",
              session_id: result.session_id || "",
              reply: result.reply || "",
              tool_events: result.tool_events || [] });
          }
        } catch (e) {
          emit({ type: "error", reply: "流式对话失败：" + e.message });
        }
        res.end();
      });
    } else if (req.method === "POST" && p === "/api/update/apply") {
      readBody(async () => {
        const result = await selfUpdate();
        sendJson(res, { ok: !!result.ok, message: result.message || "",
          error: result.error || "", update: updateStatus() });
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
        sendJson(res, await resolveApproval(
          String(body.approval_id || ""), !!body.approved, null, body.scope));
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
      readBody(async body => {
        const name = decodeURIComponent(p.slice("/hooks/".length));
        const [status, payload] = await handleWebhook(name, body, req.headers);
        sendJson(res, payload, status);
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
  setHttpServer(server);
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
  "start", "stop", "restart", "status", "health", "logs", "system", "triage", "channels",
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
      if (SECRET_CONFIG_KEYS.has(key)) {
        value = maskSecret(String(value || "")) || "（未填）";
      }
      console.log(typeof value === "string" ? value : JSON.stringify(value));
      return 0;
    }
    return cmdConfig([]);
  }
  if (sub === "unset") {
    if (!rest.length) { console.log("用法：olaagent config unset <键>"); return 1; }
    if (!(rest[0] in DEFAULT_CONFIG)) { console.log("没有这个配置键：" + rest[0]); return 1; }
    cfg[rest[0]] = JSON.parse(JSON.stringify(DEFAULT_CONFIG[rest[0]]));
    saveConfig(cfg);
    const shown = SECRET_CONFIG_KEYS.has(rest[0])
      ? maskSecret(String(cfg[rest[0]] || "")) : cfg[rest[0]];
    console.log("已恢复默认：" + rest[0] + " = " + JSON.stringify(shown));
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
    const typeName = v => Array.isArray(v) ? "list"
      : v === null ? "NoneType"
      : typeof v === "string" ? "str"
      : typeof v === "boolean" ? "bool"
      : typeof v === "number" ? "int" : "dict";
    for (const [k, v] of Object.entries(DEFAULT_CONFIG)) {
      schema[k] = { type: typeName(v),
        default: SECRET_CONFIG_KEYS.has(k) ? "" : v };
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
const RAW_MIRRORS = [
  "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main",
  "https://gh-proxy.com/https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main",
  "https://cdn.jsdelivr.net/gh/aolizhangguan-boop/olaagent@main",
];
const ZIP_MIRRORS = [
  "https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main",
  "https://gh-proxy.com/https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main",
  "https://gh-proxy.com/https://github.com/aolizhangguan-boop/olaagent/archive/refs/heads/main.zip",
];
const MANUAL_UPDATE_HINT = "手动更新办法：PowerShell 运行 " +
  "irm https://gh-proxy.com/https://raw.githubusercontent.com/" +
  "aolizhangguan-boop/olaagent/main/install.ps1 | iex" +
  "（国内镜像一行安装，配置/记忆保留）。";
function sourceLabel(url) {
  if (url.includes("gh-proxy")) return "国内镜像 gh-proxy";
  if (url.includes("jsdelivr")) return "国内镜像 jsDelivr";
  return "GitHub 官方";
}
async function fetchMirrored(pathname, onProgress, attempts) {
  const bases = process.env.OLA_UPDATE_RAW
    ? [process.env.OLA_UPDATE_RAW.replace(/\/+$/, "")] : RAW_MIRRORS;
  let lastError = null;
  for (const base of bases) {
    for (let attempt = 1; attempt <= (attempts || 2); attempt++) {
      if (onProgress) onProgress("正在连接" + sourceLabel(base) +
        "检查版本（第 " + attempt + " 次）…");
      try {
        const resp = await httpRequest("GET", base + pathname,
          { "User-Agent": "olaagent-updater" }, null, 8000);
        if (resp.status < 200 || resp.status >= 300) throw new Error("HTTP " + resp.status);
        return [resp.body.toString("utf8"), base];
      } catch (e) {
        lastError = e;
        if (onProgress) onProgress(sourceLabel(base) + "没连上（" +
          e.message + "），换下一个源…");
      }
    }
  }
  throw lastError || new Error("更新源全部不可用");
}
async function checkUpdate(onProgress) {
  const result = { current: VERSION, latest: "", has_update: false, notes: "", error: "" };
  if (onProgress) onProgress("正在检查新版本（当前 v" + VERSION + "）…");
  try {
    const [text, base] = await fetchMirrored("/olaagent/VERSION", onProgress);
    result.latest = text.trim();
    result.source = sourceLabel(base);
  } catch (e) {
    result.error = friendlyNetwork(e.message,
      "更新服务器（GitHub 与国内镜像都试了）") + " " + MANUAL_UPDATE_HINT;
    return result;
  }
  result.has_update = versionGt(parseVersion(result.latest), parseVersion(VERSION));
  if (result.has_update) {
    try {
      const [changelog] = await fetchMirrored("/olaagent/CHANGELOG.md", null, 1);
      const lines = changelog.split("\n");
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
async function applyUpdate(dryRun, onProgress) {
  const urls = process.env.OLA_UPDATE_ZIP
    ? [process.env.OLA_UPDATE_ZIP] : ZIP_MIRRORS;
  let blob = null, lastError = null;
  const deadline = Date.now() + 240000;
  for (const url of urls) {
    for (let attempt = 1; attempt <= 2 && !blob; attempt++) {
      if (Date.now() > deadline) break;
      if (onProgress) onProgress("正在从" + sourceLabel(url) +
        "下载更新包（第 " + attempt + " 次）…");
      try {
        const resp = await httpRequest("GET", url,
          { "User-Agent": "olaagent-updater" }, null, 30000);
        if (resp.status < 200 || resp.status >= 300) throw new Error("HTTP " + resp.status);
        blob = resp.body;
        if (onProgress) onProgress("下载完成：" +
          (blob.length / 1048576).toFixed(1) + " MB（" + sourceLabel(url) +
          "），正在解压校验…");
      } catch (e) {
        lastError = e;
        if (onProgress) onProgress(sourceLabel(url) + "下载失败（" +
          e.message + "），换下一个源…");
      }
    }
    if (blob) break;
  }
  if (!blob) {
    return [false, friendlyNetwork(lastError && lastError.message,
      "更新服务器（GitHub 与国内镜像都试了）") + " " + MANUAL_UPDATE_HINT, {}];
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
  if (onProgress) onProgress("正在安装：共 " + update.length + " 个程序文件…");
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
    console.log("更新源：GitHub 仓库 aolizhangguan-boop/olaagent（不通自动切国内镜像）");
    const info = await checkUpdate(m => console.log(m));
    if (info.error) { console.log(info.error); return 1; }
    console.log("最新版本：v" + info.latest +
      (info.has_update ? "（有新版，运行 olaagent update 一键更新）" : "（已是最新）"));
    return 0;
  }
  console.log("正在检查更新…");
  const info = await checkUpdate(m => console.log(m));
  if (info.error) { console.log(info.error); return 1; }
  console.log("当前 v" + info.current + "，最新 v" + info.latest + "。");
  if (!info.has_update) { console.log("已经是最新版，不用更新。"); return 0; }
  if (info.notes) console.log("新版说明：\n" + info.notes);
  if (opts["dry-run"]) {
    const [ok, msg, detail] = await applyUpdate(true, m => console.log(m));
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
  const [ok, msg] = await applyUpdate(false, m => console.log(m));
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
  saveConfig(Object.assign({}, DEFAULT_CONFIG), [...SECRET_CONFIG_KEYS]);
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
  discord: ["Discord（Bot Gateway + webhook）",
    "Discord 开发者后台建应用拿 Bot Token 并开启 Message Content Intent；只发送也可用频道 webhook。"],
  wecom: ["企业微信群机器人",
    "企业微信群 → 群设置 → 群机器人 → 添加，复制 webhook 地址。"],
  dingtalk: ["钉钉群机器人",
    "钉钉群 → 群设置 → 智能群助手 → 添加机器人（自定义），复制 webhook，安全设置选加签时把密钥也填上。"],
  whatsapp: ["WhatsApp（预留）",
    "需 WhatsApp Business 账号、号码与模板审核；替代方案先用飞书/企业微信/Telegram。"],
  wechat: ["微信（预留）",
    "个人微信无官方机器人接口，需公众号/企业微信资质与审核；替代方案先用企业微信/飞书。"],
};
async function channelWizard(cfg, channel) {
  channel = channel ? normalizeChannelId(channel) : channel;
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
      ["feishu_verification_token", "Verification Token（没设可回车跳过）", true],
      ["feishu_encrypt_key", "Encrypt Key（加密事件才需要，可回车跳过）", true]],
    telegram: [["telegram_bot_token", "粘贴 Bot Token", true]],
    discord: [["discord_bot_token", "粘贴 Discord Bot Token（Gateway 接收）", true],
      ["discord_webhook", "粘贴 Discord Webhook URL（只发送可用，可回车跳过）", true]],
    wecom: [["wecom_webhook", "粘贴企业微信群 webhook 地址", true]],
    dingtalk: [["dingtalk_webhook", "粘贴钉钉群 webhook 地址", true],
      ["dingtalk_secret", "加签密钥（没开加签可回车跳过）", true]],
    whatsapp: [["whatsapp_token", "粘贴 WhatsApp token", true]],
    wechat: [["wechat_app_id", "App ID", false],
      ["wechat_app_secret", "App Secret", true]],
  }[channel] || [];
  const values = {};
  for (const [key, label, secret] of fields) {
    const hint = cfg[key] ? "（回车保留已有）" : "（回车跳过）";
    const value = secret ? await askSecret("  " + label + hint + "：")
      : await ask("  " + label + hint + "：");
    if (value) values[key] = value;
  }
  const [errors, merged] = validateChannelFields(channel, values, cfg);
  console.log("\n将保存（凭证只显示掩码，请逐字段核对）：");
  for (const line of maskedChannelSummary(channel, merged)) {
    console.log("  " + line);
  }
  if (errors.length) {
    console.log("格式不对，没有保存，旧配置没动：");
    for (const err of errors) console.log("  - " + err);
    return 1;
  }
  const confirm = (await ask("确认无误并真验证后保存吗？(Y/n)：")).toLowerCase();
  if (confirm === "n" || confirm === "no") {
    console.log("已取消，没有保存。");
    return 0;
  }
  let result = await configureChannel(channel, values, { cfg });
  console.log(result.message);
  if (result.ok) return 0;
  const yn = (await ask(
    "验证没通过。仍要保存吗（旧配置会被覆盖）？(y/N)：")).toLowerCase();
  if (yn === "y" || yn === "yes") {
    result = await configureChannel(channel, values, { cfg, verify: false });
    console.log(result.message);
    return result.ok ? 0 : 1;
  }
  console.log("没有保存，旧配置保留原样。改好再运行 channels add " +
    channel + " --wizard");
  return 1;
}
async function cmdChannelsFull(args) {
  if (!args.length) return cmdChannels();
  const sub = args[0], rest = args.slice(1);
  const cfg = loadConfig();
  if (sub === "list" || sub === "status") return cmdChannels();
  if (sub === "add") {
    if (!rest.length) return channelWizard(cfg);
    rest[0] = normalizeChannelId(rest[0]);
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
    rest[0] = normalizeChannelId(rest[0]);
    cfg.channels = cfg.channels.filter(c => c !== rest[0]);
    if (!cfg.channels.length) cfg.channels = ["web"];
    if (cfg.channel === rest[0]) cfg.channel = cfg.channels[0];
    saveConfig(cfg);
    console.log("通道已关闭：" + channelLabel(rest[0]));
    return 0;
  }
  if (sub === "login") {
    const channel = normalizeChannelId(rest[0] || "feishu_bot");
    if (CHANNEL_FIELDS[channel]) {
      const rc = await channelWizard(cfg, channel);
      if (rc === 0 && channel === "feishu_bot") {
        console.log("事件订阅地址：/channels/feishu/event（需公网可达或内网穿透）。");
      }
      if (rc === 0 && channel === "discord") {
        console.log("记得在开发者后台开启 Message Content Intent。");
      }
      return rc;
    }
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
    if (channel === "discord") {
      const token = await askSecret(
        "Discord Bot Token（不显示，回车保留已有/跳过）：");
      if (token) cfg.discord_bot_token = token;
      const hook = await ask(
        "Discord webhook 地址（回车保留已有/跳过；只发送可用）：");
      if (hook) cfg.discord_webhook = hook;
      if (!cfg.channels.includes("discord")) cfg.channels.push("discord");
      saveConfig(cfg);
      console.log("Discord 凭证已加密存本机。Bot Token 已填时服务会用 " +
        "Gateway 长连接接收消息（记得开启 Message Content Intent）；" +
        "webhook 可往频道发消息。");
      return 0;
    }
    if (channel === "wecom") {
      const hook = await ask(
        "企业微信群 webhook 地址（回车保留已有/跳过）：");
      if (hook) cfg.wecom_webhook = hook;
      if (!cfg.channels.includes("wecom")) cfg.channels.push("wecom");
      saveConfig(cfg);
      console.log("企业微信 webhook 已加密存本机，能往群里发消息。");
      return 0;
    }
    if (channel === "dingtalk") {
      const hook = await ask(
        "钉钉群 webhook 地址（回车保留已有/跳过）：");
      if (hook) cfg.dingtalk_webhook = hook;
      const secret = await askSecret(
        "钉钉加签密钥（不显示，没开加签回车跳过）：");
      if (secret) cfg.dingtalk_secret = secret;
      if (!cfg.channels.includes("dingtalk")) cfg.channels.push("dingtalk");
      saveConfig(cfg);
      console.log("钉钉 webhook 已加密存本机，能往群里发消息（支持加签）。");
      return 0;
    }
    if (channel === "feishu_webhook") {
      const hook = await ask(
        "飞书群 webhook 地址（回车保留已有/跳过）：");
      if (hook) cfg.feishu_webhook = hook;
      if (!cfg.channels.includes("feishu_webhook")) {
        cfg.channels.push("feishu_webhook");
      }
      saveConfig(cfg);
      console.log("飞书群 webhook 已加密存本机，能往群里发消息。");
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
    const channel = normalizeChannelId(rest[0] || "feishu_bot");
    if (channel === "feishu_bot") { cfg.feishu_app_id = ""; cfg.feishu_app_secret = ""; }
    else if (channel === "feishu_webhook") cfg.feishu_webhook = "";
    else if (channel === "telegram") cfg.telegram_bot_token = "";
    else if (channel === "discord") {
      cfg.discord_bot_token = ""; cfg.discord_webhook = "";
    }
    else if (WEBHOOK_CHANNELS[channel]) {
      cfg[WEBHOOK_CHANNELS[channel].config_key] = "";
      if (channel === "dingtalk") cfg.dingtalk_secret = "";
    }
    else if (PLUGIN_CHANNELS[channel]) cfg[PLUGIN_CHANNELS[channel].config_key] = "";
    saveConfig(cfg, [...SECRET_CONFIG_KEYS]);
    console.log("已清除 " + channelLabel(channel) + " 的凭证。");
    return 0;
  }
  if (sub === "logs") return cmdLogs(rest);
  if (sub === "capabilities") {
    const caps = channelCapabilities();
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
    console.log("备用模型：" + (loadFallbacks().join("、") || "（无）"));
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
      data.fallbacks = (data.fallbacks || [])
        .filter(x => normalizeFallback(x) !== rest[1]);
      saveData("models.json", data);
      console.log("备用模型已移除：" + rest[1]);
    } else {
      console.log("备用模型：" + (loadFallbacks().join("、") || "（无）"));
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
async function cmdAgents(args) {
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
      JSON.stringify(encryptedConfigCopy(cfg), null, 2), "utf8");
    try { fs.chmodSync(path.join(home, "config.json"), 0o600); } catch (_) {}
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
    if (rest.length < 2) { console.log("用法：olaagent agents " + sub + " <智能体id> <绑定>，如 telegram:12345 或 feishu_bot"); return 1; }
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
  if (sub === "route") {
    if (rest.length < 2) {
      console.log("用法：olaagent agents route <通道> <外部id> [消息]");
      console.log("绑定格式：telegram:12345、feishu_bot、discord:频道id；消息也可 @智能体名 开头临时路由");
      return 1;
    }
    const [agentId, routed] = routeAgent(rest[0], rest[1],
      rest.slice(2).join(" "));
    console.log("路由到智能体：" + agentId + "；消息：" + routed);
    return 0;
  }
  if (sub === "set-model") {
    if (rest.length < 2) {
      console.log("用法：olaagent agents set-model <智能体id> <模型> [--provider 服务商] [--thinking 档位]");
      return 1;
    }
    const [pos, opts] = parseOpts(rest.slice(1));
    const agent = saveAgentConfig(rest[0], {
      model: pos[0] || "", provider: opts.provider || undefined,
      thinking: opts.thinking || undefined });
    console.log("智能体模型已设置：" + agent.id + " -> " +
      (agent.provider ? agent.provider + ":" : "") + agent.model +
      (agent.thinking ? "（thinking " + agent.thinking + "）" : ""));
    return 0;
  }
  if (sub === "collect") {
    const [pos, opts] = parseOpts(rest);
    const out = await collectSubagents(pos.length ? pos : null,
      !!opts.wait, parseInt(opts.timeout, 10) || 60);
    console.log(out.summary);
    return 0;
  }
  if (sub === "spawn") {
    const [pos, opts] = parseOpts(rest);
    const task = pos.join(" ").trim();
    if (!task) { console.log("用法：olaagent agents spawn <任务> [--hidden] [--model 模型] [--thinking 档位] [--agent id]"); return 1; }
    const item = spawnSubagent(task, {
      visibility: opts.hidden ? "hidden" : (opts.visibility || "visible"),
      model: opts.model || "", provider: opts.provider || "",
      thinking: opts.thinking || "", agent_id: opts.agent || "main" });
    console.log("子代理已后台开始：" + item.title + "（" + item.id + "）");
    console.log("看进度：olaagent agents tasks；取消：olaagent agents cancel " + item.id);
    return 0;
  }
  if (sub === "tasks") {
    const items = listSubagents();
    if (!items.length) {
      console.log("还没有子代理任务。派一个：olaagent agents spawn <任务>");
    }
    for (const item of items) {
      console.log("  " + item.id + " [" + item.status + " " +
        (item.progress || 0) + "%] " + item.title);
      if (item.result) {
        console.log("    结果：" + String(item.result).slice(0, 200));
      }
      if (item.error) console.log("    错误：" + item.error);
    }
    return 0;
  }
  if (sub === "cancel") {
    if (!rest.length) {
      console.log("用法：olaagent agents cancel <子代理id>"); return 1;
    }
    const item = cancelSubagent(rest[0]);
    console.log(item ? "已请求取消：" + rest[0]
      : "没找到子代理：" + rest[0]);
    return item ? 0 : 1;
  }
  if (sub === "goals") {
    const action = rest[0] || "list";
    if (action === "add") {
      const title = rest.slice(1).join(" ").trim();
      if (!title) {
        console.log("用法：olaagent agents goals add <目标>"); return 1;
      }
      const goal = createGoal(title);
      console.log("目标已创建：" + goal.title + "（" + goal.id + "）");
      return 0;
    }
    if (action === "update" && rest.length >= 3) {
      const goal = updateGoal(rest[1], { progress: parseFloat(rest[2]) });
      console.log(goal ? "目标进度已更新" : "没找到目标");
      return goal ? 0 : 1;
    }
    if (["done", "delete", "rm"].includes(action) && rest.length >= 2) {
      if (action === "done") {
        const goal = updateGoal(rest[1], { status: "done", progress: 100 });
        console.log(goal ? "目标已完成" : "没找到目标");
        return goal ? 0 : 1;
      }
      const ok = deleteGoal(rest[1]);
      console.log(ok ? "目标已删除" : "没找到目标");
      return ok ? 0 : 1;
    }
    const goals = listGoals();
    if (!goals.length) {
      console.log("还没有目标。添加：olaagent agents goals add <目标>");
    }
    for (const goal of goals) {
      console.log("  " + goal.id + " [" + goal.status + " " +
        (goal.progress || 0) + "%] " + goal.title);
    }
    return 0;
  }
  console.log("agents 用法：olaagent agents list|add|delete|bind|unbind|bindings|set-identity|set-model|route|spawn|collect|tasks|cancel|goals");
  return 1;
}
function cmdMemory(args) {
  const sub = args[0] || "status", rest = args.slice(1);
  const text = readTextFile("memory.md");
  const lines = text.split("\n").filter(l => l.trim().startsWith("- "));
  if (sub === "status") {
    console.log("长期记忆：" + lines.length + " 条（memory.md）");
    console.log("本事：" + loadAbilityTexts().length + " 个");
    console.log("每日笔记：" + listDailyNotes().length +
      " 天（memory/YYYY-MM-DD.md）");
    return 0;
  }
  if (sub === "search") {
    const keyword = rest.join(" ").trim();
    if (!keyword) { console.log("用法：olaagent memory search <关键词>"); return 1; }
    const results = searchMemory(keyword);
    for (const item of results) {
      console.log("  [" + item.source + " " + item.score.toFixed(2) + "] " +
        item.text.slice(0, 160));
    }
    if (!results.length) console.log("记忆里没找到：" + keyword);
    return 0;
  }
  if (sub === "index") {
    const index = buildMemoryIndex();
    console.log("记忆索引已重建：" + index.documents.length +
      " 条（长期/每日/会话/经验/教训/本事分层）");
    for (const item of index.documents.slice(0, 30)) {
      console.log("  [" + item.source + "] " + item.text.slice(0, 100));
    }
    return 0;
  }
  if (sub === "daily") {
    if (rest[0] === "add") {
      const note = rest.slice(1).join(" ").trim();
      if (!note) {
        console.log("用法：olaagent memory daily add <内容>"); return 1;
      }
      console.log("已写入每日笔记：" + appendDailyNote(note));
      return 0;
    }
    const notes = listDailyNotes();
    if (!notes.length) {
      console.log("还没有每日笔记。添加：olaagent memory daily add <内容>");
    }
    for (const note of notes) {
      console.log("  " + note.date + "（" + note.chars + " 字符，" +
        note.lines + " 条）");
    }
    return 0;
  }
  if (sub === "organize") {
    const result = organizeMemory();
    const layers = result.layers || {};
    console.log("记忆分层整理完成：长期 " + (layers.long_term || 0) +
      "、主人资料 " + (layers.owner || 0) +
      "、每日笔记 " + (layers.daily || 0) +
      "、会话 " + (layers.session || 0) +
      "、经验 " + (layers.experience || 0) +
      "、教训 " + (layers.lesson || 0) +
      "、本事 " + (layers.ability || 0) +
      "；索引 " + result.documents + " 条");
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
    fs.writeFileSync(path.join(APP_HOME, "memory.md"),
      "# 长期记忆\n\n这里记重要的事情。\n", "utf8");
    console.log("长期记忆已清空，备份在：" + backup);
    return 0;
  }
  console.log("memory 用法：olaagent memory status|search|index|daily|organize|forget|reset");
  return 1;
}
function cmdSessions(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const sessions = loadSessions();
  const items = Object.values(sessions).sort((a, b) =>
    (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0));
  if (sub === "list") {
    if (!items.length) console.log("还没有对话。");
    for (const s of items) {
      console.log("  " + s.id + "  " + (s.title || "新对话") + "（" +
        (s.messages || []).length + " 条）");
    }
    return 0;
  }
  if (sub === "create") {
    const sess = createSession(rest.join(" ").trim() || "新对话");
    console.log("新对话已创建：" + sess.title + "（" + sess.id + "）");
    return 0;
  }
  if (sub === "search") {
    const query = rest.join(" ").trim();
    const found = searchSessions(query);
    if (!found.length) console.log("没找到含「" + query + "」的对话。");
    for (const item of found) {
      console.log("  " + item.id + "  " + item.title + "（命中 " +
        item.matches + " 处）" +
        (item.snippets[0] ? " - " + item.snippets[0].slice(0, 80) : ""));
    }
    return 0;
  }
  if (sub === "group") {
    if (!rest.length) { console.log("用法：olaagent sessions group <id> [分组名]"); return 1; }
    const sess = setSessionGroup(rest[0], rest.slice(1).join(" "));
    console.log(sess ? "已移动到分组：" + (sess.group || "未分组")
      : "没找到对话：" + rest[0]);
    return sess ? 0 : 1;
  }
  if (sub === "groups") {
    for (const g of sessionGroups()) {
      console.log("  " + (g.name || "未分组") + "：" + g.count + " 个对话");
    }
    return 0;
  }
  if (["pin", "unpin", "unarchive"].includes(sub)) {
    if (!rest.length) { console.log("用法：olaagent sessions " + sub + " <id>"); return 1; }
    const sess = sub === "pin" ? pinSession(rest[0], true)
      : sub === "unpin" ? pinSession(rest[0], false)
      : archiveSession(rest[0], false);
    console.log(sess ? "已更新：" + sess.title : "没找到对话：" + rest[0]);
    return sess ? 0 : 1;
  }
  if (sub === "rename") {
    if (rest.length < 2) {
      console.log("用法：olaagent sessions rename <id> <新标题>"); return 1;
    }
    const sess = renameSession(rest[0], rest.slice(1).join(" "));
    console.log(sess ? "已重命名：" + sess.title : "没找到对话：" + rest[0]);
    return sess ? 0 : 1;
  }
  if (["delete", "remove", "rm"].includes(sub)) {
    if (!rest.length) {
      console.log("用法：olaagent sessions delete <id>"); return 1;
    }
    const ok = !!deleteSession(rest[0]);
    console.log(ok ? "对话已删除：" + rest[0] : "没找到对话：" + rest[0]);
    return ok ? 0 : 1;
  }
  if (sub === "show") {
    const sess = sessions[rest[0] || ""];
    if (!sess) { console.log("没找到对话：" + (rest[0] || "")); return 1; }
    console.log((sess.title || "新对话") + "（" + rest[0] + "，" +
      (sess.messages || []).length + " 条）");
    for (const msg of sess.messages || []) {
      console.log(msg.role + "：" + msg.content);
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
  if (sub === "archive" && rest.length && sessions[rest[0]]) {
    const sess = archiveSession(rest[0], true);
    console.log("对话已归档：" + sess.title + "（sessions unarchive " +
      rest[0] + " 可恢复）");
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
  console.log("sessions 用法：olaagent sessions list|create|search|rename|delete|show|group|groups|pin|unpin|archive|unarchive|tail|export|cleanup");
  return 1;
}

// ----- 自动化 -----
function cronData() { return loadCronData(); }
async function cmdCron(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = cronData();
  data.jobs = data.jobs || [];
  const jobs = data.jobs;
  if (sub === "add") {
    const [pos, opts] = parseOpts(rest);
    const text = String(opts.text || pos.join(" ")).trim() || "定时提醒";
    const expr = opts.expr ? String(opts.expr)
      : opts.expression ? String(opts.expression) : null;
    if (expr) {
      try { parseCronExpression(expr); }
      catch (e) { console.log("cron 表达式不对：" + e.message); return 1; }
    }
    const actionType = String(opts["action-type"] ||
      (opts.command ? "command" : opts.message ? "message" : "notify"));
    const action = String(opts.action || opts.command || opts.message ||
      text || "定时提醒");
    const job = {
      id: crypto.randomBytes(4).toString("hex"),
      text,
      every_minutes: opts.every ? parseFloat(opts.every) : null,
      at: opts.at ? String(opts.at) : null,
      command: opts.command ? String(opts.command)
        : actionType === "command" ? action : null,
      message: opts.message ? String(opts.message)
        : actionType === "message" ? action : null,
      expression: expr, expr,
      timezone: opts.tz ? String(opts.tz)
        : opts.timezone ? String(opts.timezone) : "",
      every_seconds: opts["every-seconds"]
        ? parseFloat(opts["every-seconds"]) : null,
      trigger_type: opts.trigger ? String(opts.trigger)
        : opts.stream ? "stream" : (expr ? "cron" : opts.at ? "at" : "every"),
      stream: opts.stream ? String(opts.stream) : "",
      stream_type: opts["stream-type"] ? String(opts["stream-type"]) : "file",
      condition_regex: opts.condition ? String(opts.condition) : "",
      condition_script: opts["condition-script"]
        ? String(opts["condition-script"]) : "",
      dedupe_window_seconds: opts.dedupe ? parseFloat(opts.dedupe) : 0,
      interval_seconds: opts.interval ? parseFloat(opts.interval) : 60,
      action_type: actionType, action,
      alert_channel: opts.alert ? String(opts.alert) : "",
      alert: opts.alert ? String(opts.alert) : null,
      enabled: true, created_at: Date.now() / 1000, last_run: null,
    };
    jobs.push(job);
    saveData("cron.json", data);
    console.log("定时任务已添加：" + job.text + "（" + job.id + "）");
    console.log("用法示例：olaagent cron add --every 60 --text 喝水；" +
      "olaagent cron add --expr \"0 9 * * 1-5\" --message \"给我今日简报\" " +
      "--alert feishu_webhook");
    return 0;
  }
  if (sub === "list") {
    if (!jobs.length) {
      console.log("还没有定时任务。添加：olaagent cron add --every 60 --text 喝水");
    }
    for (const j of jobs) {
      const expr = j.expression || j.expr;
      const when = expr ? "cron " + expr
        : j.every_minutes ? "每 " + j.every_minutes + " 分钟"
        : j.at ? "每天 " + j.at : "手动";
      console.log("  " + j.id + "  " + j.text + "（" + when + "，" +
        (j.enabled ? "开启" : "关闭") + "）");
    }
    return 0;
  }
  if (sub === "status") {
    console.log("定时任务：" + jobs.length + " 个，开启 " +
      jobs.filter(j => j.enabled).length + " 个，历史运行 " +
      (data.runs || []).length + " 次；watcher " +
      listWatchers().length + " 个");
    return 0;
  }
  if (sub === "watchers") {
    const action = rest[0] || "list";
    if (action === "add") {
      const [pos, opts] = parseOpts(rest.slice(1));
      const target = String(opts.target || pos.join(" ")).trim();
      if (!target) {
        console.log("用法：olaagent cron watchers add <文件或网址> " +
          "[--type file|url] [--action-type message|command|notify] " +
          "[--action 动作] [--alert 通道] [--interval 秒]");
        return 1;
      }
      const kind = String(opts.type ||
        (target.startsWith("http") ? "url" : "file"));
      try {
        const item = addWatcher(String(opts.name || target), kind, target, {
          action_type: String(opts["action-type"] || "notify"),
          action: String(opts.action || ""),
          alert: String(opts.alert || ""),
          interval: parseFloat(opts.interval || 60),
          condition: opts.condition ? String(opts.condition) : "",
          condition_script: opts["condition-script"]
            ? String(opts["condition-script"]) : "",
          dedupe: opts.dedupe ? parseFloat(opts.dedupe) : 0,
          adaptive: !opts["no-adaptive"],
          max_interval_seconds: opts["max-interval"]
            ? parseFloat(opts["max-interval"]) : 3600,
        });
        console.log("watcher 已添加：" + item.type + " " + item.target +
          "（" + item.id + "，首次只建基线，变化才触发）");
        return 0;
      } catch (e) { console.log(e.message); return 1; }
    }
    if (["remove", "rm"].includes(action) && rest.length > 1) {
      const ok = removeWatcher(rest[1]);
      console.log(ok ? "watcher 已删除" : "没找到 watcher");
      return ok ? 0 : 1;
    }
    if (action === "check" && rest.length > 1) {
      const watcher = listWatchers().find(w => w.id === rest[1]);
      if (!watcher) { console.log("没找到 watcher"); return 1; }
      const result = await checkWatcher(
        Object.assign({}, watcher), true);
      console.log("检查完成：" + JSON.stringify(result));
      return !result || result.ok ? 0 : 1;
    }
    const items = listWatchers();
    if (!items.length) {
      console.log("还没有 watcher。添加：olaagent cron watchers add <文件或网址>");
    }
    for (const item of items) {
      console.log("  " + item.id + " [" + item.type + "] " + item.target +
        "（" + (item.enabled ? "开启" : "关闭") + "）");
    }
    return 0;
  }
  if (["edit", "enable", "disable", "rm", "remove", "run"].includes(sub)) {
    if (!rest.length) {
      console.log("用法：olaagent cron " + sub + " <任务id>"); return 1;
    }
    const job = jobs.find(j => j.id === rest[0]);
    if (!job) { console.log("没有这个定时任务：" + rest[0]); return 1; }
    if (sub === "run") {
      const record = await runCronJob(job);
      const fresh = cronData();
      for (const j of fresh.jobs) {
        if (j.id === job.id) j.last_run = record.ts;
      }
      saveData("cron.json", fresh);
      console.log("已运行：" + job.text + "（" +
        (record.ok ? "成功" : "失败") + "）" + record.detail);
      return record.ok ? 0 : 1;
    }
    if (sub === "rm" || sub === "remove") {
      data.jobs = jobs.filter(j => j.id !== rest[0]);
      console.log("定时任务已删除：" + job.text);
    } else if (sub === "enable") {
      job.enabled = true; console.log("定时任务已开启：" + job.text);
    } else if (sub === "disable") {
      job.enabled = false; console.log("定时任务已关闭：" + job.text);
    } else if (sub === "edit") {
      const [pos, opts] = parseOpts(rest.slice(1));
      if (opts.text) job.text = String(opts.text);
      if (opts.every) job.every_minutes = parseFloat(opts.every);
      if (opts.at) job.at = String(opts.at);
      if (opts.command) job.command = String(opts.command);
      if (opts.message) job.message = String(opts.message);
      if (opts.expr || opts.expression) {
        const expr = String(opts.expr || opts.expression);
        try { parseCronExpression(expr); }
        catch (e) { console.log("cron 表达式不对：" + e.message); return 1; }
        job.expression = expr; job.expr = expr;
      }
      if (opts.alert) {
        job.alert = String(opts.alert);
        job.alert_channel = String(opts.alert);
      }
      if (opts.action) job.action = String(opts.action);
      if (opts["action-type"]) job.action_type = String(opts["action-type"]);
      console.log("定时任务已更新：" + job.text);
    }
    saveData("cron.json", data);
    return 0;
  }
  if (sub === "runs") {
    const runs = data.runs || [];
    if (!runs.length) console.log("还没有运行记录。");
    for (const r of runs.slice(-20)) {
      console.log("  " + fmtTime(r.ts) + "  " +
        (r.ok ? "成功" : "失败") + " " +
        String(r.detail || "").slice(0, 100));
    }
    return 0;
  }
  console.log("cron 用法：olaagent cron add|list|edit|run|runs|enable|disable|rm|status|watchers");
  return 1;
}
async function cmdHooks(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = loadData("hooks.json", { hooks: [] });
  data.hooks = data.hooks || [];
  if (sub === "list") {
    if (!data.hooks.length) {
      console.log("还没有钩子。添加：olaagent hooks add <事件> <命令或一句话>");
    }
    for (const h of data.hooks) {
      console.log("  " + h.id + "  " + h.event + " -> " + h.action);
    }
    return 0;
  }
  if (sub === "add") {
    if (rest.length < 2) {
      console.log("用法：olaagent hooks add <事件> <命令或一句话>"); return 1;
    }
    const hook = { id: crypto.randomBytes(4).toString("hex"),
      event: rest[0], action: rest.slice(1).join(" ") };
    data.hooks.push(hook);
    saveData("hooks.json", data);
    console.log("钩子已添加：" + hook.event + " -> " + hook.action);
    return 0;
  }
  if (sub === "remove" || sub === "rm") {
    if (!rest.length) {
      console.log("用法：olaagent hooks remove <钩子id>"); return 1;
    }
    data.hooks = data.hooks.filter(h => h.id !== rest[0]);
    saveData("hooks.json", data);
    console.log("钩子已删除：" + rest[0]);
    return 0;
  }
  if (sub === "trigger") {
    if (!rest.length) {
      console.log("用法：olaagent hooks trigger <事件> [JSON数据]"); return 1;
    }
    let payload = {};
    if (rest.length > 1) {
      try { payload = JSON.parse(rest.slice(1).join(" ")); }
      catch (_) { payload = { text: rest.slice(1).join(" ") }; }
    }
    const results = await triggerHooks(rest[0], payload);
    console.log("钩子已触发 " + results.length + " 个：" +
      JSON.stringify(results).slice(0, 300));
    return 0;
  }
  console.log("hooks 用法：olaagent hooks list|add|remove|trigger（动作可加 command:/message: 前缀）");
  return 1;
}
function cmdWebhooks(args) {
  const sub = args[0] || "list", rest = args.slice(1);
  const data = loadData("webhooks.json", { webhooks: [], events: [] });
  data.webhooks = data.webhooks || [];
  if (sub === "list") {
    if (!data.webhooks.length) {
      console.log("还没有 webhook。添加：olaagent webhooks add <名字>，" +
        "然后外部 POST 到 " + dashboardUrl() + "/hooks/<名字>");
    }
    for (const h of data.webhooks) {
      console.log("  " + h.name + "  " + dashboardUrl() + "/hooks/" + h.name +
        "（动作 " + (h.action_type || "notify") + "，token " +
        (h.token ? "已设" : "未设") + "）");
    }
    return 0;
  }
  if (sub === "add") {
    if (!rest.length) {
      console.log("用法：olaagent webhooks add <名字> [--token 令牌] " +
        "[--action-type message|command|notify] [--action 动作] [--alert 通道]");
      return 1;
    }
    const [pos, opts] = parseOpts(rest);
    const name = pos[0] || rest[0];
    const entry = { name, created_at: Date.now() / 1000,
      token: String(opts.token || ""),
      action_type: String(opts["action-type"] || "notify"),
      action: String(opts.action || ""),
      alert_channel: String(opts.alert || ""),
      alert: opts.alert ? String(opts.alert) : null };
    const existing = data.webhooks.find(h => h.name === name);
    if (existing) Object.assign(existing, entry);
    else data.webhooks.push(entry);
    saveData("webhooks.json", data);
    console.log("webhook 已添加：POST " + dashboardUrl() + "/hooks/" + name);
    return 0;
  }
  if (sub === "remove" || sub === "rm") {
    if (!rest.length) {
      console.log("用法：olaagent webhooks remove <名字>"); return 1;
    }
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
function uninstallSkillEntry(entry) {
  const name = entry.name || entry.id || "";
  const dest = path.join(ABILITIES_DIR, name + ".md");
  if (fs.existsSync(dest)) { fs.unlinkSync(dest); return true; }
  return false;
}
function uninstallPluginEntry(entry) {
  const pid = entry.id || entry.name || "";
  const data = pluginsRegistryData();
  const before = data.plugins.length;
  data.plugins = data.plugins.filter(p => p.id !== pid && p.name !== entry.name);
  if (data.plugins.length !== before) saveData("plugins.json", data);
  const dest = path.join(WORKSPACE, "plugins", pid);
  let removed = false;
  try {
    if (fs.existsSync(dest) &&
        path.dirname(path.resolve(dest)) ===
          path.resolve(path.join(WORKSPACE, "plugins"))) {
      fs.rmSync(dest, { recursive: true, force: true });
      removed = true;
    }
  } catch (_) {}
  return removed || data.plugins.length !== before;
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
  if (sub === "audit") {
    const out = skillSecurityAudit(true);
    console.log("技能安全审计：扫描 " + out.scanned + " 个文件，标记 " +
      out.flagged + " 个（标记不等于恶意，安装前看清风险）");
    for (const item of out.items.slice(0, 50)) {
      console.log("  [" + item.level + "] " + item.name + "：" +
        item.risks.join("、") + "（" + item.path + "）");
    }
    return out.ok ? 0 : 1;
  }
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
function cmdSecurity(args) {
  const sub = (args && args[0]) || "audit";
  if (!["audit", "status"].includes(sub)) {
    console.log("security 用法：olaagent security audit");
    return 1;
  }
  const audit = securityAudit(loadConfig());
  let bad = 0;
  for (const check of audit.checks) {
    console.log("  " + (check.ok ? "[好]" : "[注意]") + " " + check.label +
      "：" + check.detail);
    if (!check.ok) bad++;
  }
  console.log(bad ? "安全审计发现 " + bad + " 项注意，见上面。"
    : "安全审计通过。");
  return bad ? 1 : 0;
}
function cmdApprovals(args) {
  const sub = args[0] || "get", rest = args.slice(1);
  const policy = loadPolicy();
  if (sub === "get") {
    console.log("命令审批模式：" + policy +
      "（confirm=每次确认 / allowlist=只有白名单能跑 / deny=拒绝）");
    console.log("免确认白名单：" + (loadAllowlist().join("、") || "（空）"));
    const tools = loadToolPolicy();
    console.log("工具策略：" + (Object.keys(tools).length
      ? Object.entries(tools).map(([k, v]) => k + "=" + v).join("、")
      : "（未设置，按自由度走；危险命令仍要确认）"));
    return 0;
  }
  if (sub === "exec") {
    const action = rest[0] || "status";
    if (action === "status" || action === "list") {
      const st = execApprovalsStatus();
      console.log("exec 审批：allow-once " + st.allow_once.length +
        " 条、always " + st.allowlist.length + " 条");
      for (const c of st.allow_once) console.log("  once: " + c);
      for (const c of st.allowlist) console.log("  always: " + c);
      return 0;
    }
    if (["allow-once", "allow-always"].includes(action) && rest.length > 1) {
      const out = grantExecApproval(rest.slice(1).join(" "),
        action === "allow-always" ? "always" : "once");
      console.log(out.ok ? "已预批准（" + out.scope + "）：" + out.command
        : out.error);
      return out.ok ? 0 : 1;
    }
    console.log("approvals exec 用法：olaagent approvals exec allow-once|allow-always <命令> | status");
    return 1;
  }
  if (sub === "tools") {
    let agentId = null;
    const rest2 = [];
    for (let i = 0; i < rest.length; i++) {
      if (rest[i] === "--agent" && rest[i + 1]) { agentId = rest[++i]; }
      else rest2.push(rest[i]);
    }
    const action = rest2[0] || "list";
    const tools = agentId
      ? ((loadAllToolPolicies().agents[agentId] || {}).tools || {})
      : loadToolPolicy();
    if (action === "list") {
      const entries = Object.entries(tools);
      if (!entries.length) {
        console.log("还没有工具策略。设置：olaagent approvals tools set " +
          "<工具名|通配如 browser_*> allow|ask|deny");
      }
      for (const [name, value] of entries) {
        console.log("  " + name + " = " + value);
      }
      return 0;
    }
    if (action === "set" && rest2.length >= 3) {
      const value = rest2[2].trim().toLowerCase();
      if (!TOOL_POLICY_VALUES.includes(value)) {
        console.log("策略只能选 allow / ask / deny"); return 1;
      }
      tools[rest2[1]] = value;
      saveToolPolicy(tools, agentId);
      console.log("工具策略已保存" + (agentId ? "（智能体 " + agentId + "）" : "") +
        "：" + rest2[1] + " = " + value +
        "（deny 工具不会出现在模型工具表；危险命令底线不变）");
      return 0;
    }
    if (["unset", "remove", "rm"].includes(action) && rest2.length >= 2) {
      if (!(rest2[1] in tools)) {
        console.log("没有这个工具策略：" + rest2[1]); return 1;
      }
      delete tools[rest2[1]];
      saveToolPolicy(tools, agentId);
      console.log("工具策略已删除：" + rest2[1]);
      return 0;
    }
    console.log("approvals tools 用法：olaagent approvals tools list|set|unset");
    return 1;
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
  console.log("approvals 用法：olaagent approvals get|allowlist add|remove|tools [--agent id] list|set|unset|exec allow-once|allow-always|status");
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
    const cfg = loadConfig();
    console.log("文件权限：" + fileAccessMode(cfg) +
      "（full 全盘 / home 用户目录 / sandbox 仅 workspace）");
    console.log("  workspace：" + WORKSPACE);
    console.log("  用户目录：" + USER_HOME);
    console.log("  系统关键目录写入在任何模式下都拦截。改权限：olaagent config set freedom=high|medium|low");
    return 0;
  }
  if (sub === "recreate") {
    ensureDirs();
    console.log("沙箱目录已重建：" + WORKSPACE);
    return 0;
  }
  if (sub === "explain") {
    console.log("电脑操控说明：文件工具按 file_access 权限操作（默认全盘，系统目录写入拦截）；" +
      "run_command 普通命令直接执行、危险命令先确认；桌面截图/鼠标/键盘可用；" +
      "所有操作留痕在仪表盘「电脑」页；Key 只存本机 config.json。详见 docs/computer-control.md。");
    return 0;
  }
  console.log("sandbox 用法：olaagent sandbox list|recreate|explain");
  return 1;
}
async function cmdSecrets(args) {
  const sub = args[0] || "status";
  const cfg = loadConfig();
  const status = configSecretStatus();
  const printStatus = () => {
    const fresh = configSecretStatus();
    console.log("密钥审计（只看状态，不显示明文；存储位置 " + CONFIG_FILE + "）：");
    for (const key of Array.from(SECRET_CONFIG_KEYS).sort()) {
      const state = fresh.encrypted.includes(key) ? "已填，已加密"
        : fresh.plaintext.includes(key) ? "已填，明文（待迁移）" : "未填";
      console.log("  " + key + "：" + state);
    }
    console.log(fresh.plaintext.length
      ? "有 " + fresh.plaintext.length +
        " 个明文凭证：olaagent secrets encrypt 一键迁移。"
      : "所有已填凭证都已加密保存。");
  };
  if (sub === "status" || sub === "audit") {
    printStatus();
    return status.ok ? 0 : 1;
  }
  if (sub === "encrypt") {
    saveConfig(cfg);
    console.log("明文凭证已迁移为加密保存（enc:v2，安装密钥派生）。");
    const after = configSecretStatus();
    console.log(after.ok ? "现在所有已填凭证都已加密。"
      : "仍有明文凭证，请检查 config.json 权限。");
    return after.ok ? 0 : 1;
  }
  if (sub === "vault") {
    const action = args[1] || "list";
    if (action === "list") {
      const items = vaultList();
      if (!items.length) console.log("保险箱是空的。存入：olaagent secrets vault set <名字>");
      for (const item of items) {
        console.log("  " + item.name + "  " + item.ref + "  " + item.masked);
      }
      return 0;
    }
    if (action === "set" && args[2]) {
      const value = await askSecret("密钥值（不显示）：");
      if (!value) { console.log("未修改。"); return 1; }
      const out = vaultSet(args[2], value);
      console.log("已存入保险箱：" + out.ref +
        "（config 里填这个引用即可，不落明文）");
      return 0;
    }
    if (["remove", "rm", "delete"].includes(action) && args[2]) {
      const ok = vaultRemove(args[2]);
      console.log(ok ? "已从保险箱删除：" + args[2] : "保险箱里没有：" + args[2]);
      return ok ? 0 : 1;
    }
    console.log("secrets vault 用法：olaagent secrets vault set|list|remove <名字>");
    return 1;
  }
  if (sub === "reload") {
    loadConfig();
    console.log("配置与密钥已重新加载。");
    return 0;
  }
  if (sub === "configure") {
    const key = await askSecret("大脑 API Key（不显示，回车不改）：");
    if (key) {
      cfg.api_key = key;
      saveConfig(cfg);
      console.log("Key 已更新并加密保存。");
    } else console.log("未修改。");
    return 0;
  }
  console.log("secrets 用法：olaagent secrets status|encrypt|audit|configure|reload|vault set|list|remove");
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
    case "stop": return cmdGatewayFull(["stop"]);
    case "restart": return cmdGatewayFull(["restart"]);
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
    case "security": return cmdSecurity(rest);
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
  "  stop 关闭 Agent 服务 / restart 重启 Agent 服务",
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
  "  agents list|add|delete|bind|unbind|bindings|set-identity|route|spawn|tasks|cancel|goals",
  "  memory status|search|index|daily|organize|forget|reset",
  "  sessions list|create|search|rename|delete|show|tail|export|archive|cleanup",
  "  cron|automations add|list|edit|run|runs|enable|disable|rm|status|watchers（--expr cron 表达式）",
  "  hooks list|add|remove|trigger / webhooks list|add|remove",
  "  skills search|install|update|list|info|check|verify|library",
  "  plugins list|search|inspect|install|uninstall|update|enable|disable|doctor|init",
  "  mcp add|list|show|probe|tools|call|login|remove|serve",
  "  security audit / approvals get|allowlist|tools / exec-policy / sandbox / secrets status|encrypt|audit|configure",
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
  APP_HOME, USER_HOME, WORKSPACE, CONFIG_FILE, VERSION, PROVIDERS, CHANNELS,
  VERSION_CHANNELS, DEFAULT_CONFIG, SECRET_CONFIG_KEYS, ENCRYPTED_PREFIX,
  loadConfig, saveConfig, publicSettings, maskSecret, sandboxPath, resolvePath,
  freedomMode, fileAccessMode, commandConfirmMode, toolDecision,
  commandDecision, isDangerousCommand, computerStatus, updateStatus,
  directOpenPlan, mapScreenshotPoint, parseVisionJson, visualClickImpl,
  waitForWindow, takeoverState, pauseTakeover, resumeTakeover, stopTakeover,
  updateTakeover, setTakeoverStep, pausedMessage, captureScreen,
  mousePosition, smoothMouseMove, listWindowsData, modelSupportsVision,
  executeTool, toolDefinitions, startChat, resolveApproval, serve, main,
  buildStatus, buildSystemPrompt,
  machineIdentity, encryptSecret, decryptSecret, isEncryptedSecret, isLegacySecret,
  normalizeChannelId, normalizeChannels, CHANNEL_ALIASES,
  configureChannel, validateChannelFields, maskedChannelSummary,
  modelAdvice, validateToolArgs, cancelChat, cancelAllChats, chatRunning,
  governanceBlock, governanceRecord, isExploration, budgetExceeded,
  classifyIntent, routeFastModel, fastModelFor, trimHistory,
  historyMessages, prefetchIntentState, truncateToolResult,
  toolResultFailed, recordToolOutcome, composeToolReport,
  runCommandExploreBlock, READONLY_TOOLS,
  killProcessTree, scheduleShutdown, scheduleRestart, checkUpdate, applyUpdate,
  relevantLessonsText, LLMCancelled,
  encryptedConfigCopy, configSecretStatus,
  TOOL_POLICY_VALUES, loadToolPolicy, saveToolPolicy, toolPolicyFor,
  securityAudit,
  loadSessions, saveSessions, createSession, renameSession, deleteSession,
  listSessions, saveSessionMessage, sessionHistory,
  tokenizeMemory, collectMemoryDocuments, buildMemoryIndex, searchMemory,
  relevantMemoryText, appendDailyNote, listDailyNotes, organizeMemory,
  spawnSubagent, listSubagents, getSubagent, cancelSubagent, waitSubagent,
  createGoal, listGoals, updateGoal, deleteGoal, listAgents, routeAgent,
  tasksSummary, SubagentCancelled,
  parseCronField, parseCronExpression, cronMatches, nextCronRun,
  renderTemplate, runAction, runCronJob, cronDue, alertFailure,
  addWatcher, listWatchers, removeWatcher, checkWatcher,
  triggerHooks, handleWebhook, automationTick, automationSummary, automationAction,
  normalizeFallback, loadFallbacks, fallbackConfigs,
  callLLM, callLLMStream, callLLMOnceStream, httpStreamLines, iterSseJson,
  createOpenAIStreamParser, createAnthropicStreamParser,
  createGeminiStreamParser, parseOpenAIStreamChunks,
  parseAnthropicStreamChunks, parseGeminiStreamChunks,
  PLUGIN_CHANNELS, WEBHOOK_CHANNELS, channelState, seenEvent, deadLetter,
  runAgentChannel, feishuTenantToken, feishuCard, feishuSendCard,
  feishuSendImage, feishuSendFile, feishuSendMessage, feishuReply,
  feishuDecryptEvent, feishuExtractText, handleFeishuEvent,
  telegramCall, telegramSend, telegramSendPhoto, telegramSendDocument,
  telegramAnswerCallback, telegramPairingCode, telegramPairApprove,
  telegramHandleText, telegramPollOnce,
  discordSend, discordIdentifyPayload, handleDiscordMessage,
  wsEncodeFrame, createWsFrameParser, wsConnect, discordGatewayNote,
  webhookSend, channelCapabilities, channelDoctor, modelsPayload, selfUpdate,
  vaultSet, vaultGet, vaultList, vaultRemove, vaultStatus, isSecretRef,
  resolveSecretRef, egressAllowed, egressError, grantExecApproval,
  consumeExecAllowOnce, execApprovalsStatus, loadAllToolPolicies,
  skillSecurityAudit, setSessionGroup, archiveSession, pinSession,
  sessionGroups, searchSessions, expandSynonyms, embedText, SYNONYM_GROUPS,
  collectSubagents, boardSummary, agentConfig, saveAgentConfig,
  thinkingLevel, thinkingParams, effectiveConfig, pendingQuestions,
  webSearch, parseDuckduckgoHtml, toolWebSearch, toolFetchUrl,
  toolGenerateImage, toolTextToSpeech, toolSendVoiceMessage,
  readDocx, writeDocx, readXlsx, writeXlsx, toolReadDocument,
  toolWriteDocument, zipRead, zipWrite, conditionOk, deduped,
  whenInTimezone, checkStreamJob,
  feishuPinMessage, feishuUnpinMessage, feishuAddReaction,
  feishuRemoveReaction, feishuListChatMembers, feishuGetChat,
  telegramSendVoice, telegramSendAnimation, telegramPinMessage,
  telegramEditMessageText, discordAddReaction, discordPinMessage,
  discordListChannelMessages,
};
