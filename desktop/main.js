// olaagent 桌面端（Electron）：启动时拉起本地 olaagent 服务，打开仪表盘窗口。
// 自动找运行时：有 Python 用 Python 版，没有用 Node 版（桌面端自带 Node 运行时
// 时优先用 Electron 内置 Node 跑 node/agent.js，零额外依赖）。
// 关窗默认最小化到托盘，托盘菜单可重新打开/退出。
"use strict";
const { app, BrowserWindow, Tray, Menu, dialog, nativeImage, shell } = require("electron");
const { spawn, spawnSync } = require("child_process");
const path = require("path");
const fs = require("fs");
const http = require("http");

const PORT = parseInt(process.env.OLA_PORT || "8765", 10);
const URL = "http://127.0.0.1:" + PORT;
let mainWindow = null;
let tray = null;
let serverProc = null;
let quitting = false;

// ---------- 找 olaagent 程序位置 ----------
// 开发布局：desktop/ 在仓库根，程序在 ../olaagent/agent.py 与 ../node/agent.js
// 打包布局：extraResources 把 olaagent/ 与 node/ 放进 resources/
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
    const pyInstalled = path.join(root, "agent.py");
    const jsInstalled = path.join(root, "node", "agent.js");
    if (fs.existsSync(py) || fs.existsSync(js)) {
      return { agentPy: py, agentJs: js, appHome: path.join(root, "olaagent") };
    }
    if (fs.existsSync(pyInstalled)) {
      return { agentPy: pyInstalled, agentJs: jsInstalled, appHome: root };
    }
  }
  return null;
}

function probePython() {
  const candidates = process.platform === "win32"
    ? [["py", ["-3"]], ["python", []], ["python3", []]]
    : [["python3", []], ["python", []]];
  for (const [cmd, pre] of candidates) {
    try {
      const r = spawnSync(cmd, [...pre, "--version"], { encoding: "utf8" });
      if (r.error || r.status !== 0) continue;
      const m = (String(r.stdout || "") + String(r.stderr || "")).match(/Python\s+(\d+)\.(\d+)/);
      if (m && (parseInt(m[1], 10) > 3 || (parseInt(m[1], 10) === 3 && parseInt(m[2], 10) >= 8))) {
        return [cmd, pre];
      }
    } catch (_) { /* 继续试 */ }
  }
  return null;
}

function probeNode() {
  // Electron 自带 Node：用 ELECTRON_RUN_AS_NODE 让 electron 二进制当 node 用
  return process.execPath;
}

function startServer(found) {
  const env = Object.assign({}, process.env, {
    OLA_NO_BROWSER: "1",
    OLA_PORT: String(PORT),
    OLA_AGENT_HOME: found.appHome,
  });
  const forced = String(process.env.OLA_RUNTIME || "").toLowerCase();
  const python = forced === "node" ? null : probePython();
  if (python && fs.existsSync(found.agentPy)) {
    serverProc = spawn(python[0], [...python[1], found.agentPy, "start"],
      { env, stdio: "ignore", windowsHide: true });
    return "python";
  }
  if (fs.existsSync(found.agentJs)) {
    env.ELECTRON_RUN_AS_NODE = "1";
    serverProc = spawn(probeNode(), [found.agentJs, "start"],
      { env, stdio: "ignore", windowsHide: true });
    return "node";
  }
  return null;
}

function waitForServer(timeoutMs) {
  const deadline = Date.now() + (timeoutMs || 15000);
  return new Promise(resolve => {
    const tick = () => {
      const req = http.get(URL + "/api/health", res => {
        res.resume();
        resolve(res.statusCode === 200);
      });
      req.on("error", () => {
        if (Date.now() > deadline) resolve(false);
        else setTimeout(tick, 400);
      });
      req.setTimeout(2000, () => req.destroy());
    };
    tick();
  });
}

function iconPath() {
  const candidates = [
    path.join(__dirname, "assets", process.platform === "win32" ? "icon.ico" : "icon.png"),
    path.join(process.resourcesPath || "", "assets", "icon.png"),
    path.join(__dirname, "assets", "icon.png"),
  ];
  for (const c of candidates) if (c && fs.existsSync(c)) return c;
  return undefined;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 800,
    minWidth: 860,
    minHeight: 600,
    title: "olaagent",
    icon: iconPath(),
    autoHideMenuBar: true,
    backgroundColor: "#eaf4ff",
    webPreferences: { nodeIntegration: false, contextIsolation: true },
  });
  mainWindow.loadURL(URL);
  // 关窗最小化到托盘，不退出（托盘菜单里点「退出」才真退出）
  mainWindow.on("close", event => {
    if (!quitting) {
      event.preventDefault();
      mainWindow.hide();
    }
  });
  mainWindow.on("closed", () => { mainWindow = null; });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });
}

function showWindow() {
  if (!mainWindow) createWindow();
  else { mainWindow.show(); mainWindow.focus(); }
}

function createTray() {
  const icon = iconPath();
  if (!icon) return;
  try {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 16, height: 16 }));
  } catch (_) { return; }
  tray.setToolTip("olaagent · ola 在这里");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "打开 olaagent 仪表盘", click: showWindow },
    { label: "在浏览器打开", click: () => shell.openExternal(URL) },
    { type: "separator" },
    {
      label: "退出",
      click: () => { quitting = true; app.quit(); },
    },
  ]));
  tray.on("click", showWindow);
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", showWindow);
  app.whenReady().then(async () => {
    const found = findApp();
    if (!found) {
      dialog.showErrorBox("olaagent 桌面端",
        "没找到 olaagent 程序文件。\n\n请先用一行命令安装 olaagent，或把桌面端放在 olaagent 仓库里运行。\n" +
        "安装命令（PowerShell）：\nirm https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.ps1 | iex");
      app.quit();
      return;
    }
    // 服务可能已经在跑（比如终端里 olaagent start 过），先探活
    let up = await waitForServer(1200);
    if (!up) {
      const runtime = startServer(found);
      if (!runtime) {
        dialog.showErrorBox("olaagent 桌面端",
          "找不到 Python，也找不到 Node 版程序，ola 醒不来。\n\n" +
          "装一个就行：\n· Python：https://www.python.org/downloads/（勾选 Add python.exe to PATH）\n" +
          "· Node.js：https://nodejs.org/（下载 LTS 版）\n装完重新打开 olaagent。");
        app.quit();
        return;
      }
      up = await waitForServer(20000);
    }
    if (!up) {
      dialog.showErrorBox("olaagent 桌面端",
        "ola 的本地服务没能启动。可以先在终端运行 olaagent doctor 检查，或 olaagent setup 重新配置。");
      app.quit();
      return;
    }
    createWindow();
    createTray();
    app.on("activate", showWindow);
  });

  app.on("before-quit", () => {
    quitting = true;
    if (serverProc && !serverProc.killed) {
      try { serverProc.kill(); } catch (_) {}
    }
  });
  // 有托盘时关窗不退出；没有托盘的平台按常规退出
  app.on("window-all-closed", () => {
    if (!tray && process.platform !== "darwin") app.quit();
  });
}
