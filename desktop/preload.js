// olaagent 桌面端 preload：页面与主进程之间唯一的桥。
// 安全约定：contextIsolation=true、nodeIntegration=false、sandbox=true，
// 页面拿不到 Node/Electron，只能用下面这组白名单方法。
//
// 页面用法（仪表盘 index.html）：
//   if (window.olaDesktop) {
//     const s = await window.olaDesktop.getSettings();
//     // s: { theme, autostart, hotkey, closeToTray, hotkeyRegistered,
//     //      version, platform, isPackaged, serverUrl }
//     await window.olaDesktop.setSettings({ theme: "dark" });
//     // -> { ok, settings, errors: [], warnings: [] }，失败看 errors（中文）
//     await window.olaDesktop.showWindow();
//     const u = await window.olaDesktop.checkForUpdates();
//     // -> { ok, hasUpdate, current, latest, notes, error, message, ... }
//     //    这是本地服务查 GitHub 版本，不是 electron-updater 自动安装；
//     //    有新版时引导用户去下载页手动覆盖安装（数据保留）。
//     await window.olaDesktop.openExternal("https://example.com");
//     // -> { ok, error? }，只允许 http/https
//     const off = window.olaDesktop.onDesktopEvent((ev) => { ... });
//     // ev.type: "new-chat" | "open-settings" | "theme-changed"
//     //        | "settings-changed" | "setup-required" | "update-status"
//     // off() 取消订阅。
//   }
"use strict";
const { contextBridge, ipcRenderer } = require("electron");

const EVENT_CHANNEL = "ola-desktop:event";

contextBridge.exposeInMainWorld("olaDesktop", {
  isDesktop: true,

  getSettings: () => ipcRenderer.invoke("ola-desktop:get-settings"),

  setSettings: (partial) =>
    ipcRenderer.invoke("ola-desktop:set-settings", partial || {}),

  showWindow: () => ipcRenderer.invoke("ola-desktop:show-window"),

  checkForUpdates: () => ipcRenderer.invoke("ola-desktop:check-for-updates"),

  openExternal: (url) =>
    ipcRenderer.invoke("ola-desktop:open-external", String(url || "")),

  onDesktopEvent: (callback) => {
    if (typeof callback !== "function") return () => {};
    const listener = (_event, payload) => {
      try {
        callback(payload || {});
      } catch (_) {
        /* 页面回调出错不影响桌面端 */
      }
    };
    ipcRenderer.on(EVENT_CHANNEL, listener);
    return () => ipcRenderer.removeListener(EVENT_CHANNEL, listener);
  },
});
