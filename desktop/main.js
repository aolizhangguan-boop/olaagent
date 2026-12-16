// olaagent 桌面端（Electron）：正式产品级客户端外壳。
//
// 做什么：
//   · 单实例；自动找 Python/Node 拉起本地 olaagent 服务，打开仪表盘窗口；
//   · 托盘（打开/新对话/检查更新/设置/开机自启/主题/快捷键说明/浏览器打开/退出）；
//   · 全局快捷键（默认 Alt+Space，可在设置里改，失败有中文日志+提示）；
//   · 开机自启开关、窗口大小/位置/最大化记忆、主题（跟随系统/浅色/深色）；
//   · 关窗默认最小化到托盘（可在设置里关）；
//   · 首次打开若本地服务 /api/settings 显示无 Key，窗口 URL 带 ?setup=1
//     并发 setup-required 事件，页面向导接手；无 Key 不阻塞启动。
//
// 安全：nodeIntegration=false、contextIsolation=true、sandbox=true，
// 页面只能通过 preload.js 的 window.olaDesktop 白名单与主进程通信；
// 外链只允许 http/https，窗口导航只允许本机服务地址。
//
// 更新：走本地服务 /api/update/check 查 GitHub 版本；有新版时可一键调用
// /api/update/apply 更新程序文件（保留配置/记忆，更新后重启生效）。
// 没有接 electron-updater，exe 本体仍需下载安装包覆盖。
//
// 打包：electron-builder 出 NSIS 安装包 + portable（见 package.json）。
// 注意：exe 必须在 Windows 上打包并真机验证（托盘/快捷键/自启/图标），
// 本文件只在开发机做过语法检查，不能代替 Windows 实测。
"use strict";
const {
  app, BrowserWindow, Tray, Menu, dialog, nativeImage, nativeTheme,
  shell, ipcMain, globalShortcut, screen, session,
} = require("electron");
const { spawn, spawnSync } = require("child_process");
const path = require("path");
const fs = require("fs");
const http = require("http");

const PORT = parseInt(process.env.OLA_PORT || "8765", 10);
const BASE_URL = "http://127.0.0.1:" + PORT;
const REPO_URL = "https://github.com/aolizhangguan-boop/olaagent";
const RELEASES_URL = REPO_URL + "/releases";
const START_HIDDEN = process.argv.includes("--hidden");

let mainWindow = null;
let tray = null;
let serverProc = null;
let serverRuntime = ""; // "python" | "node" | "external"（服务本来就在跑）
let quitting = false;
let pageReady = false;
let pendingEvents = [];
let hotkeyRegistered = false;
let registeredHotkey = "";
let saveWindowTimer = null;

// ---------------- 日志（userData/logs/desktop.log，方便用户发来排查） ----------------
function logDir() {
  return path.join(app.getPath("userData"), "logs");
}
function log(level, message) {
  const line = "[" + new Date().toISOString() + "] [" + level + "] " + message;
  if (level === "error") console.error(line);
  else console.log(line);
  try {
    const dir = logDir();
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, "desktop.log");
    try {
      if (fs.statSync(file).size > 1024 * 1024) {
        fs.renameSync(file, file + ".old");
      }
    } catch (_) { /* 文件还不存在 */ }
    fs.appendFileSync(file, line + "\n", "utf8");
  } catch (_) { /* 日志写不进去不影响运行 */ }
}

// ---------------- 桌面设置（userData/desktop-settings.json） ----------------
const DEFAULT_SETTINGS = {
  theme: "dark", // system | light | dark（默认黑客黑）
  themeMigrated: false, // 旧浅色偏好只迁一次切黑客黑
  autostart: false,
  hotkey: "Alt+Space",
  closeToTray: true,
  window: null, // { x, y, width, height, maximized }
  hotkeyWarnedFor: "", // 内部字段：同一快捷键失败只弹一次窗，不天天烦人
};
let settings = Object.assign({}, DEFAULT_SETTINGS);

function settingsFile() {
  return path.join(app.getPath("userData"), "desktop-settings.json");
}
function loadSettings() {
  try {
    const raw = JSON.parse(fs.readFileSync(settingsFile(), "utf8"));
    if (raw && typeof raw === "object") {
      settings = Object.assign({}, DEFAULT_SETTINGS, raw);
      // 主题迁移（只跑一次）：旧桌面浅色/system 压过黑客黑默认，
      // 更新后还是白色。无 themeMigrated 标记切 dark；手动切置标记。
      if (!raw.themeMigrated) {
        settings.theme = "dark"; settings.themeMigrated = true;
        saveSettings();
      }
    }
  } catch (_) { /* 第一次打开，用默认 */ }
  if (!["system", "light", "dark"].includes(settings.theme)) settings.theme = "dark";
  settings.autostart = settings.autostart === true;
  settings.closeToTray = settings.closeToTray !== false;
  if (typeof settings.hotkey !== "string") settings.hotkey = DEFAULT_SETTINGS.hotkey;
  return settings;
}
function saveSettings() {
  try {
    const file = settingsFile();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const tmp = file + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(settings, null, 2) + "\n", "utf8");
    fs.renameSync(tmp, file);
  } catch (e) {
    log("error", "桌面设置保存失败：" + (e && e.message));
  }
}
function publicSettings() {
  return {
    theme: settings.theme,
    autostart: settings.autostart,
    desktop_autostart: settings.autostart,
    hotkey: settings.hotkey,
    desktop_hotkey: settings.hotkey,
    closeToTray: settings.closeToTray,
    close_to_tray: settings.closeToTray,
    hotkeyRegistered,
    version: app.getVersion(),
    platform: process.platform,
    isPackaged: app.isPackaged,
    serverUrl: BASE_URL,
  };
}

// ---------------- 快捷键 ----------------
const MODIFIER_ALIASES = {
  control: "Control", ctrl: "Control",
  commandorcontrol: "CommandOrControl", cmdorctrl: "CommandOrControl",
  command: "Command", cmd: "Command",
  alt: "Alt", option: "Alt",
  shift: "Shift",
  super: "Super", meta: "Super", win: "Super", windows: "Super",
};
const KEY_ALIASES = {
  space: "Space", tab: "Tab", enter: "Enter", return: "Enter",
  escape: "Escape", esc: "Escape", backspace: "Backspace",
  delete: "Delete", del: "Delete", insert: "Insert",
  home: "Home", end: "End", pageup: "PageUp", pagedown: "PageDown",
  up: "Up", down: "Down", left: "Left", right: "Right",
  plus: "Plus", minus: "-", comma: ",", period: ".",
};
// 返回 { ok, accelerator } 或 { ok:false, error }；空字符串表示停用快捷键。
function normalizeHotkey(input) {
  const raw = String(input == null ? "" : input).trim();
  if (!raw || raw.toLowerCase() === "none") return { ok: true, accelerator: "" };
  if (raw.length > 64) return { ok: false, error: "快捷键太长了，请换一个短一点的组合。" };
  const parts = raw.split("+").map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return { ok: false, error: "快捷键不能为空，想停用请填 none。" };
  const modifiers = [];
  let key = "";
  for (const part of parts) {
    const lower = part.toLowerCase();
    if (MODIFIER_ALIASES[lower]) {
      if (!modifiers.includes(MODIFIER_ALIASES[lower])) modifiers.push(MODIFIER_ALIASES[lower]);
    } else if (!key) {
      if (/^f([1-9]|1\d|2[0-4])$/i.test(part)) key = part.toUpperCase();
      else if (/^[a-z0-9]$/i.test(part)) key = part.toUpperCase();
      else if (KEY_ALIASES[lower]) key = KEY_ALIASES[lower];
      else if (/^[`~!@#$%^&*()\-_=;:'",.<>/?[\]\\|]$/.test(part)) key = part;
      else return { ok: false, error: "认不出快捷键里的「" + part + "」，请用 Alt/Ctrl/Shift 加一个字母、数字或空格，例如 Alt+Space。" };
    } else {
      return { ok: false, error: "快捷键只能有一个主键，例如 Alt+Space、Ctrl+Shift+O。" };
    }
  }
  if (!key) return { ok: false, error: "快捷键还缺一个主键，例如 Alt+Space 里的 Space。" };
  if (!modifiers.length && !/^F\d+$/.test(key)) {
    return { ok: false, error: "全局快捷键要带 Alt/Ctrl/Shift，不然打字时会误触，例如 Alt+Space。" };
  }
  return { ok: true, accelerator: modifiers.concat(key).join("+") };
}

function onHotkey() {
  if (!mainWindow) { showWindow(); return; }
  if (mainWindow.isVisible() && mainWindow.isFocused()) mainWindow.hide();
  else showWindow();
}

// 注册 settings.hotkey；失败时中文日志，interactive 时再弹对话框。
// 返回 { ok, error }。注册失败不改 settings（调用方决定是否回退）。
function registerHotkey(accelerator, options) {
  const interactive = !!(options && options.interactive);
  if (registeredHotkey) {
    try { globalShortcut.unregister(registeredHotkey); } catch (_) {}
    registeredHotkey = "";
    hotkeyRegistered = false;
  }
  if (!accelerator) {
    log("info", "全局快捷键已停用。");
    return { ok: true };
  }
  let ok = false;
  try {
    ok = globalShortcut.register(accelerator, onHotkey) &&
      globalShortcut.isRegistered(accelerator);
  } catch (e) {
    log("error", "全局快捷键 " + accelerator + " 注册异常：" + (e && e.message));
  }
  if (ok) {
    registeredHotkey = accelerator;
    hotkeyRegistered = true;
    log("info", "全局快捷键已注册：" + accelerator + "（按一下显示/隐藏 olaagent）。");
    return { ok: true };
  }
  hotkeyRegistered = false;
  const error = "快捷键 " + accelerator + " 没注册上，可能被系统或其他软件占了" +
    "（Windows 上 Alt+Space 本来是系统窗口菜单）。请在设置里换一个，" +
    "例如 Ctrl+Shift+O，或在托盘菜单里点「快捷键说明」。";
  log("error", error);
  if (interactive && settings.hotkeyWarnedFor !== accelerator) {
    settings.hotkeyWarnedFor = accelerator;
    saveSettings();
    dialog.showMessageBox({
      type: "warning",
      title: "olaagent 快捷键",
      message: "快捷键 " + accelerator + " 没注册上",
      detail: error + "\n\n不影响其他功能，托盘图标和窗口照常能用。",
      buttons: ["知道了"],
    }).catch(() => {});
  }
  return { ok: false, error };
}

// ---------------- 开机自启 ----------------
function applyAutostart(enabled) {
  // 返回警告文案或 null。Linux 没有统一的登录项接口，诚实提示。
  if (process.platform !== "win32" && process.platform !== "darwin") {
    if (enabled) {
      log("error", "当前系统不支持桌面端开机自启开关（只支持 Windows/macOS）。");
      return "当前系统不支持开机自启开关（只支持 Windows/macOS），已记住你的选择，换到 Windows 上会自动生效。";
    }
    return null;
  }
  try {
    // portable 版 process.execPath 是临时解压路径，自启要指回 portable exe 本身。
    const exePath = process.env.PORTABLE_EXECUTABLE_FILE || process.execPath;
    const args = app.isPackaged ? ["--hidden"] : [app.getAppPath(), "--hidden"];
    app.setLoginItemSettings({
      openAtLogin: !!enabled,
      openAsHidden: true,
      path: exePath,
      args,
    });
    log("info", "开机自启已" + (enabled ? "开启（登录后最小化到托盘）" : "关闭") + "。");
    return null;
  } catch (e) {
    const msg = "开机自启设置失败：" + (e && e.message) +
      "。可以手动把 olaagent 快捷方式放进 Windows「启动」文件夹。";
    log("error", msg);
    return msg;
  }
}

// ---------------- 主题 ----------------
function applyTheme() {
  nativeTheme.themeSource = settings.theme; // system | light | dark
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.setBackgroundColor(nativeTheme.shouldUseDarkColors ? "#10151d" : "#eaf4ff");
  }
}

// ---------------- 找 olaagent 程序位置 ----------------
// 开发布局：desktop/ 在仓库根，程序在 ../olaagent/agent.py 与 ../node/agent.js
// 打包布局：extraResources 把 olaagent/、node/、skills-library/、plugins/、
//           registry/ 放进 resources/（见 package.json），findApp 认 resources 根。
function findApp() {
  const roots = [
    process.resourcesPath || "",
    path.join(__dirname, ".."),
    __dirname,
    path.join(process.env.LOCALAPPDATA || "", "olaagent"),
    path.join(process.env.HOME || "", ".local", "share", "olaagent"),
  ];
  for (const root of roots) {
    if (!root) continue;
    const py = path.join(root, "olaagent", "agent.py");
    const js = path.join(root, "node", "agent.js");
    if (fs.existsSync(py) || fs.existsSync(js)) {
      return { root, agentPy: py, agentJs: js, appHome: path.join(root, "olaagent") };
    }
    const pyInstalled = path.join(root, "agent.py");
    if (fs.existsSync(pyInstalled)) {
      return { root, agentPy: pyInstalled, agentJs: js, appHome: root };
    }
  }
  return null;
}

// 生态目录（技能库/插件/市场索引）所在根：打包后在 resources/，
// 开发时在仓库根。传给服务 OLA_REPO_ROOT，市场页离线也能读。
function ecosystemRoot(found) {
  const candidates = [found.root, path.dirname(found.root), found.appHome];
  for (const c of candidates) {
    if (["skills-library", "plugins", "registry"].some(
      (d) => fs.existsSync(path.join(c, d)))) return c;
  }
  return "";
}

// 打包版用户数据放 userData/agent-home：Program Files 可能不可写，
// portable 版 resources 是临时目录，配置/Key/记忆放那儿会丢。
// 首次运行把模板播种过去（只补缺失，绝不覆盖用户已改的文件）。
function prepareAgentHome(found) {
  if (!app.isPackaged) return found.appHome;
  const home = path.join(app.getPath("userData"), "agent-home");
  try {
    fs.mkdirSync(home, { recursive: true });
    const seedFiles = ["identity.md", "memory.md", "owner.md"];
    for (const name of seedFiles) {
      const src = path.join(found.appHome, name);
      const dst = path.join(home, name);
      if (fs.existsSync(src) && !fs.existsSync(dst)) fs.copyFileSync(src, dst);
    }
    // 已有终端版配置时一并播种 config.json + 安装密钥，桌面端首开不用
    // 重填模型 Key（密文与 data/.machine-secret 必须成对复制才解得开）。
    const srcConfig = path.join(found.appHome, "config.json");
    const dstConfig = path.join(home, "config.json");
    if (fs.existsSync(srcConfig) && !fs.existsSync(dstConfig)) {
      fs.copyFileSync(srcConfig, dstConfig);
      const srcSecret = path.join(found.appHome, "data", ".machine-secret");
      const dstSecret = path.join(home, "data", ".machine-secret");
      if (fs.existsSync(srcSecret) && !fs.existsSync(dstSecret)) {
        fs.mkdirSync(path.dirname(dstSecret), { recursive: true });
        fs.copyFileSync(srcSecret, dstSecret);
      }
    }
    const srcAbilities = path.join(found.appHome, "abilities");
    const dstAbilities = path.join(home, "abilities");
    if (fs.existsSync(srcAbilities)) {
      fs.mkdirSync(dstAbilities, { recursive: true });
      for (const name of fs.readdirSync(srcAbilities)) {
        if (!name.endsWith(".md")) continue;
        const dst = path.join(dstAbilities, name);
        if (!fs.existsSync(dst)) fs.copyFileSync(path.join(srcAbilities, name), dst);
      }
    }
    // VERSION 每次同步，升级后版本号才准；providers.json 不播种，
    // 服务会自己回退读 resources/olaagent/providers.json，升级自动跟新。
    const srcVersion = path.join(found.appHome, "VERSION");
    if (fs.existsSync(srcVersion)) {
      fs.copyFileSync(srcVersion, path.join(home, "VERSION"));
    }
  } catch (e) {
    log("error", "用户数据目录准备失败（" + home + "）：" + (e && e.message));
  }
  return home;
}

// ---------------- 本地服务 ----------------
function probePython() {
  const candidates = process.platform === "win32"
    ? [["py", ["-3"]], ["python", []], ["python3", []]]
    : [["python3", []], ["python", []]];
  for (const [cmd, pre] of candidates) {
    try {
      const r = spawnSync(cmd, [...pre, "--version"], {
        encoding: "utf8", timeout: 5000, windowsHide: true,
      });
      if (r.error || r.status !== 0) continue;
      const m = (String(r.stdout || "") + String(r.stderr || "")).match(/Python\s+(\d+)\.(\d+)/);
      if (m && (parseInt(m[1], 10) > 3 ||
          (parseInt(m[1], 10) === 3 && parseInt(m[2], 10) >= 8))) {
        return [cmd, pre];
      }
    } catch (_) { /* 继续试 */ }
  }
  return null;
}

function startServer(found) {
  const agentHome = prepareAgentHome(found);
  const env = Object.assign({}, process.env, {
    OLA_NO_BROWSER: "1",
    OLA_PORT: String(PORT),
    OLA_AGENT_HOME: agentHome,
  });
  const eco = ecosystemRoot(found);
  if (eco && !env.OLA_REPO_ROOT) env.OLA_REPO_ROOT = eco;

  // 服务日志落盘，启动失败时用户能把日志发来排查。
  let logStream = null;
  try {
    fs.mkdirSync(logDir(), { recursive: true });
    logStream = fs.createWriteStream(path.join(logDir(), "server.log"), { flags: "a" });
  } catch (_) { /* 忽略 */ }
  const stdio = logStream ? ["ignore", logStream, logStream] : "ignore";

  const forced = String(process.env.OLA_RUNTIME || "").toLowerCase();
  const python = forced === "node" ? null : probePython();
  if (python && fs.existsSync(found.agentPy)) {
    serverProc = spawn(python[0], [...python[1], "-u", found.agentPy, "start"],
      { env, stdio, windowsHide: true });
    serverRuntime = "python";
  } else if (fs.existsSync(found.agentJs)) {
    // Electron 自带 Node：ELECTRON_RUN_AS_NODE 让 electron 二进制当 node 用，
    // 机器上没装 Python/Node 也能跑。
    env.ELECTRON_RUN_AS_NODE = "1";
    serverProc = spawn(process.execPath, [found.agentJs, "start"],
      { env, stdio, windowsHide: true });
    serverRuntime = "node";
  } else {
    return null;
  }
  log("info", "本地服务已拉起（" + serverRuntime + "），地址 " + BASE_URL +
    "，数据目录 " + agentHome);
  serverProc.on("exit", (code, signal) => {
    if (!quitting) {
      log("error", "本地服务退出了（code=" + code + ", signal=" + signal +
        "），日志在 " + path.join(logDir(), "server.log"));
    }
    serverProc = null;
  });
  serverProc.on("error", (e) => {
    log("error", "本地服务进程启动失败：" + (e && e.message));
  });
  return serverRuntime;
}

function killServer() {
  if (!serverProc || serverProc.killed) return;
  const pid = serverProc.pid;
  try {
    if (process.platform === "win32" && pid) {
      // Windows 上 kill 只杀一层，taskkill /t 连子进程一起收。
      spawnSync("taskkill", ["/pid", String(pid), "/t", "/f"],
        { windowsHide: true, timeout: 5000 });
    } else {
      serverProc.kill();
    }
  } catch (_) {
    try { serverProc.kill(); } catch (_) {}
  }
  serverProc = null;
}

// 本地服务 JSON 接口（health/settings/update check 共用）。
function httpJson(method, pathname, body, timeoutMs) {
  return new Promise((resolve) => {
    const data = body ? JSON.stringify(body) : null;
    const req = http.request(BASE_URL + pathname, {
      method,
      timeout: timeoutMs || 5000,
      headers: data
        ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) }
        : {},
    }, (res) => {
      let text = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => { text += chunk; });
      res.on("end", () => {
        let json = null;
        try { json = JSON.parse(text); } catch (_) { /* 非 JSON */ }
        resolve({ status: res.statusCode, json });
      });
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", () => resolve({ status: 0, json: null }));
    if (data) req.write(data);
    req.end();
  });
}

async function waitForServer(timeoutMs) {
  const deadline = Date.now() + (timeoutMs || 15000);
  for (;;) {
    const r = await httpJson("GET", "/api/health", null, 2000);
    if (r.status === 200 && r.json && r.json.ok) return true;
    if (Date.now() > deadline) return false;
    await new Promise((res) => setTimeout(res, 400));
  }
}

// 首次打开无 Key -> 需要页面向导。查不到就当不需要，绝不阻塞启动。
// settings.has_key=false 还不够：Ollama 等本地服务商本来就不要 Key，
// 再看 /api/status 的「API Key」健康检查（它考虑了 need_key），
// 免得免 Key 用户每次打开都被向导拦。
async function fetchNeedsSetup() {
  try {
    const [settingsRes, statusRes] = await Promise.all([
      httpJson("GET", "/api/settings", null, 3000),
      httpJson("GET", "/api/status", null, 3000),
    ]);
    if (!(settingsRes.status === 200 && settingsRes.json &&
          settingsRes.json.has_key === false)) return false;
    const checks = statusRes.json && statusRes.json.health &&
      statusRes.json.health.checks;
    if (Array.isArray(checks)) {
      const keyCheck = checks.find((c) => c && c.label === "API Key");
      if (keyCheck) return keyCheck.ok === false;
    }
    return true;
  } catch (_) {
    return false;
  }
}

// ---------------- 检查更新（本地服务查 GitHub，非自动更新） ----------------
async function checkForUpdates(options) {
  const interactive = !!(options && options.interactive);
  const r = await httpJson("POST", "/api/update/check", {}, 20000);
  const update = r.json && r.json.update ? r.json.update : null;
  let result;
  if (r.status === 200 && update) {
    result = {
      ok: true,
      source: "local-service",
      hasUpdate: !!update.has_update,
      current: update.current || app.getVersion(),
      latest: update.latest || "",
      notes: update.notes || "",
      error: update.error || "",
      checkedAt: update.checked_at || 0,
      repo: REPO_URL,
      downloadUrl: RELEASES_URL,
      update,
      message: update.has_update
        ? "有新版 " + (update.latest || "") + "，可以一键更新程序文件，数据和设置都会保留；exe 本体也可去下载页覆盖安装。"
        : (update.error
          ? "没查成：" + update.error + "。可以稍后再试，或去 GitHub 看最新版。"
          : "已经是最新版（" + (update.current || app.getVersion()) + "）。"),
    };
  } else {
    result = {
      ok: false,
      source: "local-service",
      hasUpdate: false,
      current: app.getVersion(),
      latest: "",
      notes: "",
      error: "本地服务没响应",
      checkedAt: 0,
      repo: REPO_URL,
      downloadUrl: RELEASES_URL,
      update: null,
      message: "检查更新失败：本地服务没响应。可以确认 olaagent 正在运行后重试，或去 GitHub 看最新版。",
    };
  }
  log("info", "检查更新：" + result.message);
  sendDesktopEvent("update-status", result);
  if (interactive) {
    const buttons = result.hasUpdate
      ? ["立即更新", "打开下载页", "知道了"]
      : (!result.ok || result.error ? ["打开下载页", "知道了"] : ["知道了"]);
    const choice = await dialog.showMessageBox({
      type: result.hasUpdate ? "info" : (result.ok && !result.error ? "info" : "warning"),
      title: "olaagent 检查更新",
      message: result.hasUpdate ? "有新版可以更新" : "检查更新",
      detail: result.message +
        (result.notes ? "\n\n更新说明：\n" + result.notes : "") +
        "\n\n说明：一键更新会先备份并保留配置、记忆和数据，更新后重启生效；" +
        "exe 本体如需升级可下载安装包覆盖安装。",
      buttons,
      defaultId: 0,
      cancelId: buttons.length - 1,
    }).catch(() => ({ response: buttons.length - 1 }));
    if (buttons[choice.response] === "打开下载页") openExternalSafe(RELEASES_URL);
    if (buttons[choice.response] === "立即更新") {
      const applied = await httpJson("POST", "/api/update/apply", {}, 120000);
      const ok = applied.status === 200 && applied.json && applied.json.ok;
      await dialog.showMessageBox({
        type: ok ? "info" : "warning",
        title: "olaagent 更新",
        message: ok ? "更新完成，请重启 olaagent" : "更新没成功",
        detail: (applied.json && (applied.json.message || applied.json.error)) ||
          "本地服务没响应，可以稍后再试或下载安装包覆盖安装。",
        buttons: ["知道了"],
      }).catch(() => {});
      result.applied = !!ok;
    }
  }
  return result;
}

// ---------------- 外链与导航安全 ----------------
function openExternalSafe(url) {
  let parsed;
  try {
    parsed = new URL(String(url || ""));
  } catch (_) {
    return { ok: false, error: "链接格式不对，已拦下。" };
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    log("error", "拦下非 http/https 外链：" + parsed.protocol);
    return { ok: false, error: "只允许打开 http/https 链接，已拦下。" };
  }
  shell.openExternal(parsed.toString()).catch((e) => {
    log("error", "打开外链失败：" + (e && e.message));
  });
  return { ok: true };
}

function isLocalUrl(url) {
  try {
    const u = new URL(String(url || ""));
    return u.protocol === "http:" &&
      (u.hostname === "127.0.0.1" || u.hostname === "localhost") &&
      Number(u.port || 80) === PORT;
  } catch (_) {
    return false;
  }
}

function hardenWebContents(contents) {
  contents.setWindowOpenHandler(({ url }) => {
    if (isLocalUrl(url)) return { action: "allow" };
    openExternalSafe(url);
    return { action: "deny" };
  });
  const guardNavigation = (event, url) => {
    if (isLocalUrl(url)) return;
    event.preventDefault();
    log("error", "拦下窗口跳往外部地址：" + url);
    openExternalSafe(url);
  };
  contents.on("will-navigate", guardNavigation);
  contents.on("will-redirect", guardNavigation);
  contents.on("will-attach-webview", (event) => event.preventDefault());
}

// ---------------- 页面事件（preload onDesktopEvent 转发） ----------------
function sendDesktopEvent(type, payload) {
  const event = Object.assign({ type }, payload || {});
  if (!mainWindow || mainWindow.isDestroyed() || !pageReady) {
    pendingEvents.push(event);
    if (pendingEvents.length > 20) pendingEvents.shift();
    return;
  }
  mainWindow.webContents.send("ola-desktop:event", event);
}
function flushPendingEvents() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const queued = pendingEvents;
  pendingEvents = [];
  for (const event of queued) mainWindow.webContents.send("ola-desktop:event", event);
}

// ---------------- 窗口 ----------------
function iconPath() {
  const candidates = [
    path.join(__dirname, "assets", process.platform === "win32" ? "icon.ico" : "icon.png"),
    path.join(process.resourcesPath || "", "assets", "icon.png"),
    path.join(__dirname, "assets", "icon.png"),
  ];
  for (const c of candidates) if (c && fs.existsSync(c)) return c;
  return undefined;
}

// 恢复上次窗口位置；显示器拔了/分辨率变了导致窗口在屏幕外时只恢复大小。
function restoredWindowBounds() {
  const fallback = { width: 1280, height: 840 };
  const saved = settings.window;
  if (!saved || typeof saved !== "object") return fallback;
  const width = Math.max(860, Math.min(4000, Number(saved.width) || fallback.width));
  const height = Math.max(600, Math.min(3000, Number(saved.height) || fallback.height));
  const x = Number(saved.x);
  const y = Number(saved.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return { width, height };
  const onScreen = screen.getAllDisplays().some((d) => {
    const a = d.workArea;
    return x + 80 < a.x + a.width && x + width - 80 > a.x &&
      y >= a.y - 10 && y + 40 < a.y + a.height;
  });
  return onScreen ? { x, y, width, height } : { width, height };
}

function rememberWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const maximized = mainWindow.isMaximized();
  // 最大化时 getBounds 是全屏尺寸，要记的是还原后的大小。
  const bounds = maximized ? mainWindow.getNormalBounds() : mainWindow.getBounds();
  settings.window = {
    x: bounds.x, y: bounds.y,
    width: bounds.width, height: bounds.height,
    maximized,
  };
  saveSettings();
}
function rememberWindowStateSoon() {
  clearTimeout(saveWindowTimer);
  saveWindowTimer = setTimeout(rememberWindowState, 500);
}

function createWindow(options) {
  const opts = options || {};
  const bounds = restoredWindowBounds();
  mainWindow = new BrowserWindow({
    ...bounds,
    minWidth: 860,
    minHeight: 600,
    title: "olaagent",
    icon: iconPath(),
    show: false,
    autoHideMenuBar: false,
    backgroundColor: "#000000", // 黑客黑主题：窗口底色恒黑，不闪白
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
    },
  });
  hardenWebContents(mainWindow.webContents);
  if (settings.window && settings.window.maximized) mainWindow.maximize();

  mainWindow.once("ready-to-show", () => {
    if (!opts.startHidden) mainWindow.show();
    else log("info", "开机自启：窗口已最小化到托盘，点托盘图标或按快捷键打开。");
  });
  mainWindow.webContents.on("did-finish-load", () => {
    pageReady = true;
    flushPendingEvents();
  });
  let loadRetries = 0;
  mainWindow.webContents.on("did-fail-load", (_e, code, desc, _url, isMainFrame) => {
    if (!isMainFrame || code === -3) return; // -3 是主动取消
    log("error", "仪表盘页面加载失败（" + code + " " + desc + "）。");
    if (loadRetries < 3 && !quitting) {
      loadRetries += 1;
      setTimeout(() => {
        if (mainWindow && !mainWindow.isDestroyed()) mainWindow.loadURL(opts.url);
      }, 1500);
    }
  });

  // 关窗：默认最小化到托盘；设置里关掉、或托盘没建起来时才真退出，
  // 免得用户关了窗却找不到程序。
  mainWindow.on("close", (event) => {
    rememberWindowState();
    if (quitting) return;
    if (settings.closeToTray && tray) {
      event.preventDefault();
      mainWindow.hide();
    } else if (process.platform !== "darwin") {
      // 设置了关窗退出（或托盘没建起来）：真退出，别赖在托盘里。
      // macOS 按惯例关窗不退出，点 Dock 图标还能回来。
      quitting = true;
      setImmediate(() => app.quit());
    }
  });
  mainWindow.on("closed", () => { mainWindow = null; pageReady = false; });
  mainWindow.on("resize", rememberWindowStateSoon);
  mainWindow.on("move", rememberWindowStateSoon);
  mainWindow.on("maximize", rememberWindowStateSoon);
  mainWindow.on("unmaximize", rememberWindowStateSoon);

  mainWindow.loadURL(opts.url || BASE_URL);
  return mainWindow;
}

function showWindow() {
  if (!app.isReady()) return; // 还在启动中，启动流程自己会建窗口
  if (!mainWindow || mainWindow.isDestroyed()) {
    createWindow({ url: BASE_URL });
    return;
  }
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

function openNewChat() {
  showWindow();
  sendDesktopEvent("new-chat", {});
}
function openSettingsPage() {
  showWindow();
  sendDesktopEvent("open-settings", {});
}

// ---------------- 设置变更（IPC 与菜单共用） ----------------
function setSettings(partial) {
  const input = Object.assign({}, partial && typeof partial === "object" ? partial : {});
  // UI 设置页字段别名兼容
  if (input.autostart === undefined && input.desktop_autostart !== undefined) input.autostart = input.desktop_autostart;
  if (input.hotkey === undefined && input.desktop_hotkey !== undefined) input.hotkey = input.desktop_hotkey;
  if (input.closeToTray === undefined && input.close_to_tray !== undefined) input.closeToTray = input.close_to_tray;
  const errors = [];
  const warnings = [];

  if (input.theme !== undefined) {
    const theme = input.theme === "auto" ? "system" : input.theme;
    if (["system", "light", "dark"].includes(theme)) {
      settings.theme = theme;
      settings.themeMigrated = true; // 手动选择，迁移不再覆盖
      applyTheme();
    } else {
      errors.push("主题只能是 system（跟随系统）、light（浅色）或 dark（深色）。");
    }
  }
  if (input.autostart !== undefined) {
    if (typeof input.autostart === "boolean") {
      settings.autostart = input.autostart;
      const warning = applyAutostart(input.autostart);
      if (warning) warnings.push(warning);
    } else {
      errors.push("开机自启要传 true 或 false。");
    }
  }
  if (input.closeToTray !== undefined) {
    if (typeof input.closeToTray === "boolean") {
      settings.closeToTray = input.closeToTray;
    } else {
      errors.push("关窗最小化到托盘要传 true 或 false。");
    }
  }
  if (input.hotkey !== undefined) {
    const normalized = normalizeHotkey(input.hotkey);
    if (!normalized.ok) {
      errors.push(normalized.error);
    } else if (normalized.accelerator !== settings.hotkey || !hotkeyRegistered) {
      const previous = settings.hotkey;
      const result = registerHotkey(normalized.accelerator, { interactive: false });
      if (result.ok) {
        settings.hotkey = normalized.accelerator;
        settings.hotkeyWarnedFor = "";
      } else {
        // 新快捷键没注册上：把旧的注册回来，设置保持原样。
        errors.push(result.error);
        if (previous) registerHotkey(previous, { interactive: false });
        settings.hotkey = previous;
      }
    }
  }

  saveSettings();
  refreshTrayMenu();
  buildAppMenu();
  const result = {
    ok: errors.length === 0,
    settings: publicSettings(),
    errors,
    warnings,
  };
  sendDesktopEvent("settings-changed", result);
  if (input.theme !== undefined && !errors.length) {
    sendDesktopEvent("theme-changed", { theme: settings.theme });
  }
  return result;
}

// ---------------- 托盘与菜单 ----------------
function themeSubmenu() {
  return [
    { label: "跟随系统", type: "radio", checked: settings.theme === "system",
      click: () => setSettings({ theme: "system" }) },
    { label: "浅色", type: "radio", checked: settings.theme === "light",
      click: () => setSettings({ theme: "light" }) },
    { label: "深色", type: "radio", checked: settings.theme === "dark",
      click: () => setSettings({ theme: "dark" }) },
  ];
}

function showHotkeyHelp() {
  const current = settings.hotkey
    ? settings.hotkey + (hotkeyRegistered ? "（已生效）" : "（没注册上，可能被占用）")
    : "已停用";
  dialog.showMessageBox({
    type: "info",
    title: "olaagent 快捷键说明",
    message: "全局快捷键：" + current,
    detail: "在任何软件里按一下，显示或隐藏 olaagent 窗口。\n\n" +
      "改快捷键：打开 olaagent 设置，在桌面端设置里改；" +
      "格式是 Alt/Ctrl/Shift 加一个键，例如 Ctrl+Shift+O；填 none 可停用。\n" +
      "注意：Windows 上 Alt+Space 是系统窗口菜单，可能注册不上，" +
      "这时换一个组合就行。\n\n" +
      "窗口内快捷键：Ctrl+N 新对话，Ctrl+, 打开设置。",
    buttons: ["知道了"],
  }).catch(() => {});
}

function showAbout() {
  dialog.showMessageBox({
    type: "info",
    title: "关于 olaagent",
    message: "olaagent " + app.getVersion(),
    detail: "本地服务：" + BASE_URL +
      "（" + (serverRuntime === "external" ? "本来就在运行"
        : serverRuntime === "python" ? "Python 版"
        : serverRuntime === "node" ? "Node 版（桌面端自带运行时）" : "未启动") + "）\n" +
      "全局快捷键：" + (settings.hotkey || "已停用") + "\n" +
      "数据与日志：" + app.getPath("userData") + "\n\n" +
      "更新方式：检查更新后下载新版安装包覆盖安装，数据保留。",
    buttons: ["知道了"],
  }).catch(() => {});
}

function trayTemplate() {
  return [
    { label: "打开 olaagent", click: showWindow },
    { label: "新对话", click: openNewChat },
    { type: "separator" },
    { label: "检查更新…", click: () => checkForUpdates({ interactive: true }) },
    { label: "设置…", click: openSettingsPage },
    { label: "主题", submenu: themeSubmenu() },
    { type: "separator" },
    {
      label: "开机自启",
      type: "checkbox",
      checked: settings.autostart,
      click: (item) => setSettings({ autostart: item.checked }),
    },
    {
      label: "关窗最小化到托盘",
      type: "checkbox",
      checked: settings.closeToTray,
      click: (item) => setSettings({ closeToTray: item.checked }),
    },
    { label: "快捷键说明…", click: showHotkeyHelp },
    { type: "separator" },
    { label: "在浏览器打开", click: () => openExternalSafe(BASE_URL) },
    { type: "separator" },
    { label: "退出", click: () => { quitting = true; app.quit(); } },
  ];
}

function refreshTrayMenu() {
  if (tray && !tray.isDestroyed()) {
    tray.setContextMenu(Menu.buildFromTemplate(trayTemplate()));
    tray.setToolTip("olaagent · ola 在这里" +
      (settings.hotkey ? "（" + settings.hotkey + " 显示/隐藏）" : ""));
  }
}

function createTray() {
  const icon = iconPath();
  if (!icon) {
    log("error", "没找到托盘图标，托盘不可用；关窗将直接退出。");
    return;
  }
  try {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 16, height: 16 }));
  } catch (e) {
    log("error", "托盘创建失败：" + (e && e.message) + "；关窗将直接退出。");
    tray = null;
    return;
  }
  refreshTrayMenu();
  tray.on("click", showWindow);
  tray.on("double-click", showWindow);
}

function buildAppMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac ? [{
      label: app.name,
      submenu: [
        { label: "关于 olaagent", click: showAbout },
        { type: "separator" },
        { label: "设置…", accelerator: "CommandOrControl+,", click: openSettingsPage },
        { type: "separator" },
        { role: "hide", label: "隐藏 olaagent" },
        { role: "quit", label: "退出 olaagent" },
      ],
    }] : []),
    {
      label: "olaagent",
      submenu: [
        { label: "新对话", accelerator: "CommandOrControl+N", click: openNewChat },
        { label: "设置…", accelerator: "CommandOrControl+,", click: openSettingsPage },
        { label: "检查更新…", click: () => checkForUpdates({ interactive: true }) },
        { type: "separator" },
        { label: "在浏览器打开", click: () => openExternalSafe(BASE_URL) },
        ...(isMac ? [] : [
          { type: "separator" },
          { label: "退出", accelerator: "CommandOrControl+Q",
            click: () => { quitting = true; app.quit(); } },
        ]),
      ],
    },
    {
      label: "视图",
      submenu: [
        { label: "主题", submenu: themeSubmenu() },
        { type: "separator" },
        { role: "reload", label: "重新加载" },
        { role: "togglefullscreen", label: "全屏" },
        ...(!app.isPackaged
          ? [{ role: "toggleDevTools", label: "开发者工具" }]
          : []),
      ],
    },
    {
      label: "帮助",
      submenu: [
        { label: "快捷键说明…", click: showHotkeyHelp },
        { label: "打开日志文件夹", click: () => {
          try { fs.mkdirSync(logDir(), { recursive: true }); } catch (_) {}
          shell.openPath(logDir()).catch(() => {});
        } },
        { label: "GitHub 项目页", click: () => openExternalSafe(REPO_URL) },
        { type: "separator" },
        { label: "关于 olaagent", click: showAbout },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ---------------- IPC（只认自己窗口、自己页面） ----------------
function isTrustedSender(event) {
  if (!mainWindow || mainWindow.isDestroyed()) return false;
  if (event.sender !== mainWindow.webContents) return false;
  const frameUrl = event.senderFrame ? event.senderFrame.url : "";
  return isLocalUrl(frameUrl);
}
function registerIpc() {
  const guard = (handler) => (event, ...args) => {
    if (!isTrustedSender(event)) {
      log("error", "拦下一个来源不明的桌面端请求。");
      return { ok: false, error: "来源不明的请求，已拦下。" };
    }
    return handler(...args);
  };
  ipcMain.handle("ola-desktop:get-settings", guard(() => publicSettings()));
  ipcMain.handle("ola-desktop:set-settings", guard((partial) => setSettings(partial)));
  ipcMain.handle("ola-desktop:show-window", guard(() => {
    showWindow();
    return { ok: true };
  }));
  ipcMain.handle("ola-desktop:check-for-updates",
    guard(() => checkForUpdates({ interactive: false })));
  ipcMain.handle("ola-desktop:open-external",
    guard((url) => openExternalSafe(url)));
}

// 页面权限：只给本机页面麦克风/通知/剪贴板写入，其余一律拒绝。
function hardenSession() {
  const allowed = new Set(["media", "notifications", "clipboard-sanitized-write"]);
  session.defaultSession.setPermissionRequestHandler(
    (contents, permission, callback) => {
      callback(allowed.has(permission) && isLocalUrl(contents.getURL()));
    });
  session.defaultSession.setPermissionCheckHandler(
    (_contents, permission, requestingOrigin) =>
      allowed.has(permission) && isLocalUrl(requestingOrigin));
}

// ---------------- 启动 ----------------
if (process.platform === "win32") {
  app.setAppUserModelId("com.ola.olaagent");
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow());

  app.whenReady().then(async () => {
    loadSettings();
    applyTheme();
    registerIpc();
    hardenSession();
    buildAppMenu();
    // 自启开关以持久化设置为准，每次启动向系统重申一遍
    // （用户可能在系统设置里手动关过，这里保持两边一致）。
    // 开发模式不碰系统登录项，免得把正式版的自启条目冲掉。
    if (app.isPackaged) applyAutostart(settings.autostart);
    const normalized = normalizeHotkey(settings.hotkey);
    if (normalized.ok) {
      settings.hotkey = normalized.accelerator;
      registerHotkey(normalized.accelerator, { interactive: true });
    } else {
      log("error", "保存的快捷键「" + settings.hotkey + "」格式不对：" + normalized.error);
      settings.hotkey = "";
    }
    nativeTheme.on("updated", () => {
      applyTheme();
      sendDesktopEvent("theme-changed", {
        theme: settings.theme,
        dark: nativeTheme.shouldUseDarkColors,
      });
    });

    const found = findApp();
    if (!found) {
      dialog.showErrorBox("olaagent 桌面端",
        "没找到 olaagent 程序文件，ola 醒不来。\n\n" +
        "如果你是下载的安装包，可能是安装不完整，请重新下载安装；" +
        "数据和设置不会丢。\n" +
        "也可以用一行命令安装 olaagent（PowerShell）：\n" +
        "irm https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.ps1 | iex");
      app.quit();
      return;
    }

    // 服务可能已经在跑（比如终端里 olaagent start 过），先探活，
    // 那种情况下退出桌面端不会把人家正在用的服务关掉。
    let up = await waitForServer(1200);
    if (up) {
      serverRuntime = "external";
      log("info", "本地服务本来就在运行（" + BASE_URL + "），直接打开窗口。");
    } else {
      const runtime = startServer(found);
      if (!runtime) {
        dialog.showErrorBox("olaagent 桌面端",
          "找不到能运行 ola 的环境：Python 没装，Node 版程序文件也不在。\n\n" +
          "装一个就行：\n" +
          "· Python：https://www.python.org/downloads/（安装时勾选 Add python.exe to PATH）\n" +
          "· Node.js：https://nodejs.org/（下载 LTS 版）\n\n" +
          "装完重新打开 olaagent。也可以重新下载完整的桌面端安装包，" +
          "正式安装包自带运行时，不用另外装。");
        app.quit();
        return;
      }
      up = await waitForServer(20000);
    }
    if (!up) {
      dialog.showErrorBox("olaagent 桌面端",
        "ola 的本地服务没能启动。\n\n" +
        "可以先在终端运行 olaagent doctor 检查，或 olaagent setup 重新配置；" +
        "日志在：\n" + path.join(logDir(), "server.log"));
      app.quit();
      return;
    }

    const needsSetup = await fetchNeedsSetup();
    createTray();
    createWindow({
      url: BASE_URL + (needsSetup ? "/?setup=1" : "/"),
      // 开机自启时藏到托盘；托盘没建起来就正常显示，免得找不到程序。
      startHidden: START_HIDDEN && !!tray,
    });
    if (needsSetup) {
      log("info", "还没配置 API Key，带 ?setup=1 打开，页面向导接手（不阻塞启动）。");
      sendDesktopEvent("setup-required", { needsSetup: true });
    }
    refreshTrayMenu();
    app.on("activate", showWindow);
  });

  app.on("before-quit", () => {
    quitting = true;
    rememberWindowState();
    killServer();
  });
  app.on("will-quit", () => {
    try { globalShortcut.unregisterAll(); } catch (_) {}
  });
  // 有托盘时关窗不退出；没有托盘的平台按常规退出。
  app.on("window-all-closed", () => {
    if (!tray && process.platform !== "darwin") app.quit();
  });
}
