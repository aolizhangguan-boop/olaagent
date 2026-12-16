#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.10 黑客主题控制台测试：左侧导航不为空/可点、原创命名、
黑底蓝光默认主题、新 logo、能力库真数据（106 技能+30 插件）。"""
import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:300]) if extra and not cond else ""))
    return cond


html = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")

# ---- 左侧导航：真实内容、每项可点进对应页面 ----
nav = re.search(r'<nav class="side-nav">(.*?)</nav>', html, re.S).group(1)
for label, view in [("对话", "chat"), ("控制台", "status"), ("能力库", "market"),
                    ("自动任务", "automation"), ("学习中心", "learn"),
                    ("电脑接管", "computer"), ("任务看板", "tasks")]:
    check(f"导航「{label}」可点进 {view}",
          label in nav and f"showView('{view}')" in nav)
check("导航有设置入口", "showView('settings')" in nav)
check("无重复双入口（插件/市场旧名已去）",
      ">插件<" not in nav and ">市场<" not in nav and "navPlugin" not in html)
check("能力库徽章存在", 'id="marketBadge"' in nav)
check("侧栏会话列表容器存在", 'id="sessions"' in html)
check("窄屏折叠阈值 720（普通窗口侧栏常显）",
      "@media (max-width:720px)" in html and "window.innerWidth <= 720" in html)
check("侧栏开关常驻", "#sidebarToggle{display:inline-flex}" in html)
check("初始化懒加载（市场空闲补、不挡首屏）",
      "requestIdleCallback" in html
      and "const modelsReady = loadModels()" in html)
check("左上角 logo 五倍大图", ".logo{width:170px;height:170px" in html)
check("能力库失败不误标记、点入重试",
      "marketLoaded = !!((marketData.skills||[]).length" in html
      and "!(marketData.skills||[]).length) loadMarket()" in html)
for vid in ["viewChat", "viewStatus", "viewMarket", "viewLearn",
            "viewComputer", "viewTasks"]:
    check(f"页面 {vid} 存在", f'id="{vid}"' in html)

# ---- 原创命名：市场页签 ----
for tab in ["能力扩展", "技能库", "我的本事"]:
    check(f"市场页签「{tab}」", tab in html)
check("旧页签 Skills/技能工坊已去", ">Skills<" not in html and "技能工坊" not in html)

# ---- 黑客主题：默认黑、蓝光、无绿光 ----
check("默认主题 dark", "ola_theme_migrated" in html and "_t='dark'" in html
      and 'applyTheme(localStorage.getItem("ola_theme") || "dark", false)' in html)
dark = re.search(r'html\[data-theme="dark"\]\{(.*?)\n\}', html, re.S).group(1)
check("黑客底纯黑", "--bg:#000000" in dark)
check("蓝光强调 cyan", "#22d3ee" in dark)
check("扫描线+网格效果", "repeating-linear-gradient" in html
      and "background-size:34px 34px" in html)
check("导航激活蓝光描边", "box-shadow:inset 2px 0 0 #22d3ee" in html)
check("深浅切换保留", "function toggleTheme()" in html)
cfg = (ROOT / "olaagent/olaagent/core/config.py").read_text(encoding="utf-8")
check("后端默认主题 dark", '"theme": "dark"' in cfg)

# ---- 新 logo：黑底蓝线条，左上/favicon/头像/客户端 ----
check("左上角 logo data URI", '<img class="logo" src="data:image/png;base64,' in html)
check("favicon data URI", '<link rel="icon" type="image/png" href="data:image/png;base64,' in html)
check("聊天头像复用品牌 logo", 'document.querySelector(".brand .logo").src' in html)
for rel in ["olaagent/olaagent/ui/logo.png", "olaagent/olaagent/ui/logo-256.png",
            "desktop/assets/icon.png", "desktop/assets/icon.ico",
            "olaagent/logo.ico"]:
    p = ROOT / rel
    b64 = Path(str(p) + ".b64")
    check(f"logo 资产 {rel} 与 b64 同步",
          p.exists() and b64.exists()
          and base64.b64decode(b64.read_text().strip()) == p.read_bytes())
# logo 四角应为黑底（不是白底）
try:
    from PIL import Image
    im = Image.open(ROOT / "olaagent/olaagent/ui/logo-256.png").convert("RGB")
    corners = [im.getpixel((2, 2)), im.getpixel((253, 2)),
               im.getpixel((2, 253)), im.getpixel((253, 253))]
    check("logo 黑底（四角近黑）", all(sum(c) < 60 for c in corners), corners)
except ImportError:
    check("logo 黑底（PIL 缺失跳过）", True)

# ---- 保留 0.5 能力：停止按钮/进度条/搜索分类 ----
check("停止按钮保留", "/api/chat/cancel" in html)
check("进度条保留", 'id="runProgress"' in html and 'id="rpFill"' in html)
check("能力库搜索保留", 'id="marketSearch"' in html and 'id="marketChips"' in html)

# ---- 子代理看板归位：聊天区只留一行状态提示 ----
chat_view = re.search(r'id="viewChat"(.*?)id="viewStatus"', html, re.S).group(1)
tasks_view = re.search(r'id="viewTasks"(.*?)</main>', html, re.S).group(1)
check("聊天区无子代理进度卡", "progressCards" not in html
      and "progress-card" not in html and "renderProgressCards" not in html)
check("聊天区一行状态提示", 'id="subagentStatusLine"' in chat_view
      and 'id="subagentStatusText"' in chat_view
      and "subagent-status-line" in chat_view)
check("状态行默认隐藏、点击跳任务看板",
      re.search(r'id="subagentStatusLine"[^>]*hidden', chat_view) is not None
      and "onclick=\"showView('tasks')\"" in chat_view)
check("完整看板在任务看板页", "子代理看板" in tasks_view
      and 'id="subagentList"' in tasks_view and "子代理看板" not in chat_view)
check("状态行渲染数量", "function renderSubagentStatus(subs)" in html
      and "个子代理运行中" in html and "个排队中" in html
      and "renderSubagentStatus(t.subagents)" in html)
check("状态行直角蓝光", ".subagent-status-line{" in html
      and "border-left:3px solid var(--accent)" in html
      and "border-radius:2px" in html)
check("状态行语言包", '"个子代理运行中":"subagent(s) running"' in html
      and '"查看任务看板":"View task board"' in html)

# ---- 全页黑客黑审计：每页/弹窗/下拉/滚动条/空状态 ----
for vid in ["viewChat", "viewStatus", "viewMarket", "viewLearn",
            "viewComputer", "viewTasks"]:
    check(f"页面 {vid} 黑客黑规则", f'html[data-theme="dark"] #{vid}' in html)
for sel in [".panel", ".card", ".modal .card", ".mitem", ".chan",
            ".task-card", ".board-col", ".question-card", ".tool-card",
            ".mem-result", ".sess-menu", ".browser-live"]:
    check(f"卡片 {sel} 黑底", f'html[data-theme="dark"] {sel}' in html)
check("color-scheme dark（原生下拉/滚动条黑）",
      'html[data-theme="dark"]{color-scheme:dark' in html)
check("滚动条黑底蓝光直角",
      'html[data-theme="dark"] *::-webkit-scrollbar-track{background:#000}' in html
      and 'html[data-theme="dark"] *::-webkit-scrollbar-thumb{background:#16425f' in html)
check("下拉选项黑底", 'html[data-theme="dark"] select option' in html
      and "background:#050b12;color:#e6f6ff" in html)
check("弹窗遮罩纯黑", 'html[data-theme="dark"] .modal{background:rgba(0,0,0,.78)}' in html)
check("空状态黑客风", 'html[data-theme="dark"] .empty{' in html
      and "border:1px dashed #16425f" in html)
check("主按钮无白底残留", 'html[data-theme="dark"] .btn-primary' in html
      and 'html[data-theme="dark"] .chip.on' in html
      and 'html[data-theme="dark"] .install-btn' in html
      and 'html[data-theme="dark"] #send{' in html
      and 'html[data-theme="dark"] #toast{' in html)
dark_css = html.split("全页黑客黑审计", 1)[1].split("</style>")[0]
check("审计块无浅色底", "#fff" not in dark_css and "#faf9f6" not in dark_css
      and "#ffffff" not in dark_css)
desktop_main = (ROOT / "desktop/main.js").read_text(encoding="utf-8")
check("桌面窗口底色恒黑", 'backgroundColor: "#000000"' in desktop_main
      and "#faf9f6" not in desktop_main)

# ---- 模型列表平铺：无国内/国际分组 ----
check("模型下拉无 optgroup 分组", 'createElement("optgroup")' not in html
      and "<optgroup" not in html
      and "groups[p.group" not in html)
check("模型平铺服务商·模型名", 'o.textContent = p.label + " · " + m' in html)

# ---- 能力库真数据 ----
sys.path.insert(0, str(ROOT / "olaagent"))
from olaagent.channels.web import _market_catalog  # noqa: E402
data = _market_catalog()
check("能力库 106 技能", len(data["skills"]) == 106, len(data["skills"]))
check("能力库 30 插件", len(data["plugins"]) == 30, len(data["plugins"]))

# ---- 版本 ----
check("版本 12.16.0.10",
      (ROOT / "olaagent/VERSION").read_text().strip() == "12.16.0.10")


# ---- 直角 + 思考面板 ----
check("直角终端风", "border-radius:2px !important" in html)
check("思考面板结构", "think-panel" in html and "已思考 " in html
      and "thinkAppend" in html and "thinkFinish" in html)
check("思考事件接入", 'ev.type === "reasoning"' in html)
check("真实模型检测 UI", "fetchLiveModels" in html and "检测真实模型" in html
      and "/api/models/live" in html)

# ---- 真实模型检测（mock /models）----
import io, json as _json, urllib.error
from olaagent.core.models_live import fetch_live_models, validate_api_key, clean_key

class _Resp:
    def __init__(self, data): self._b = _json.dumps(data).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False

seen = {}
def mock_openai(req, timeout=0):
    seen["url"] = req.full_url
    seen["auth"] = req.headers.get("Authorization")
    return _Resp({"data": [{"id": "deepseek-chat"}, {"id": "deepseek-flash"},
                            {"id": "deepseek-reasoner"}]})
got = fetch_live_models("deepseek", "", " sk-test 123 ", refresh=True, opener=mock_openai)
check("DeepSeek 真实模型含 flash", got["ok"] and "deepseek-flash" in got["models"]
      and got["source"] == "live", got)
check("Key 空格已清除", seen["auth"] == "Bearer sk-test123", seen)
check("models 接口地址正确", seen["url"].endswith("/v1/models"), seen)
got2 = fetch_live_models("deepseek", "", "sk-test123", refresh=False, opener=mock_openai)
check("缓存命中", got2["source"] == "cache", got2)

def mock_401(req, timeout=0):
    raise urllib.error.HTTPError(req.full_url, 401, "unauthorized", {}, None)
got3 = fetch_live_models("deepseek", "", "sk-bad", refresh=True, opener=mock_401)
check("Key 无效明确标注", got3["key_invalid"] and "不要带空格" in got3["error"], got3)
status, note = validate_api_key("deepseek", "", "sk-bad", opener=mock_401)
check("保存前验证拦截无效 Key", status == "invalid", note)

def mock_ollama(req, timeout=0):
    seen["url"] = req.full_url
    return _Resp({"models": [{"name": "qwen2.5:7b"}, {"name": "llama3.1"}]})
got4 = fetch_live_models("ollama", "", "", refresh=True, opener=mock_ollama)
check("Ollama /api/tags 真实模型", got4["ok"] and "qwen2.5:7b" in got4["models"]
      and seen["url"].endswith("/api/tags"), got4)

def mock_gemini(req, timeout=0):
    return _Resp({"models": [
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]}]})
got5 = fetch_live_models("gemini", "", "AIza-test", refresh=True, opener=mock_gemini)
check("Gemini 只留可生成模型", got5["models"] == ["gemini-2.5-flash"], got5)
check("clean_key 去空格", clean_key(" a b\nc ") == "abc")

# 三处 UI 同步：同一 index.html 单一来源
node_src = (ROOT / "node/agent.js").read_text(encoding="utf-8")
check("Node 共用同一 index.html", '"olaagent", "ui", "index.html"' in node_src)
check("Node 模型检测+reasoning 同步", "fetchLiveModels" in node_src
      and "reasoning_content" in node_src and "/api/models/live" in node_src)
desktop_src = (ROOT / "desktop/main.js").read_text(encoding="utf-8")
check("桌面端加载同一仪表盘且默认黑", "loadURL" in desktop_src
      and 'theme: "dark"' in desktop_src)


# ---- 语言切换：左下角选择 + 设置页 + 记住选择 ----
check("左下角语言选择", 'id="langSelect"' in html and "setLanguage(this.value,true)" in html)
check("设置页语言选择", 'id="setLanguage"' in html)
check("语言包中英双语", '"zh-CN"' in html and '"en"' in html and "Ability Library" in html
      and "Computer Control" in html and "Thinking" in html)
check("语言记住选择", 'localStorage.setItem("ola_lang"' in html
      and '{language: currentLang}' in html)
check("动态文案走翻译", "translateText" in html and "MutationObserver" in html)

failed = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
sys.exit(1 if failed else 0)
