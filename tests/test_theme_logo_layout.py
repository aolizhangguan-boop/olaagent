#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.10 追加缺陷测试：主题迁移/透明 logo/下拉框被盖/聊天靠左/身份残留。

真机截图：更新后页面白色（旧浅色偏好压过黑客黑）、问候语仍猫头鹰、
左上角 logo 有黑色方块底、黑主题下拉框被蓝光波纹盖住、聊天居中。
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


HTML = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")

# ---- 主题迁移（前端）----
check("head 迁移脚本：无标记强制 dark 并置标记",
      "ola_theme_migrated" in HTML and "_t='dark'" in HTML)
check("手动切主题置迁移标记（之后浅色保留）",
      'localStorage.setItem("ola_theme_migrated", "1")' in HTML)
check("主题按钮状态与实际同步（title/aria/设置下拉）",
      "aria-pressed" in HTML and 'getElementById("setTheme")' in HTML
      and "sel.value = pref" in HTML)
check("桌面旧主题不再压过本地偏好",
      "applyTheme(d.theme, true)" not in HTML)
check("设置页主题默认 dark 不是 system",
      'localStorage.getItem("ola_theme") || s.theme || "dark"' in HTML)

# ---- 下拉框不被图案盖 ----
check("扫描线层级在内容之下（z-index:0，非 60）",
      "#content::after{content:\"\";position:absolute;inset:0;"
      "pointer-events:none;z-index:0" in HTML)
check("黑主题下拉框实底蓝字",
      '.mini-select{background-color:#02070c;color:#a5f3fc' in HTML)
check("输入卡层级在图案之上", "#composer{position:sticky;bottom:18px;z-index:5" in HTML)

# ---- 聊天靠左整屏宽 ----
check("页面靠左不居中", ".view{max-width:none;margin:0;" in HTML
      and "max-width:940px;margin:0 auto" not in HTML)
check("聊天区整屏宽", "#viewChat{display:flex;flex-direction:column;"
      "min-height:100%;max-width:none" in HTML)
check("用户消息靠左", ".msg.user{align-self:flex-start" in HTML)

# ---- 透明 logo ----
try:
    from PIL import Image
    for rel in ("olaagent/olaagent/ui/logo.png",
                "olaagent/olaagent/ui/logo-256.png",
                "desktop/assets/icon.png"):
        im = Image.open(ROOT / rel).convert("RGBA")
        corners = [im.getpixel(xy)[3] for xy in
                   ((0, 0), (im.width - 1, 0), (0, im.height - 1),
                    (im.width - 1, im.height - 1))]
        check(rel + " 四角透明", max(corners) < 16, corners)
        check(rel + " 有不透明蓝光线条", im.getchannel("A").getextrema()[1] > 200)
        b64 = (ROOT / (rel + ".b64")).read_text(encoding="utf-8").strip()
        check(rel + ".b64 与文件一致",
              base64.b64decode(b64) == (ROOT / rel).read_bytes())
    embedded = re.findall(r"data:image/png;base64,([A-Za-z0-9+/=]+)", HTML)
    check("内嵌图两张（favicon+侧栏）", len(embedded) == 2, len(embedded))
    for i, b in enumerate(embedded):
        im = Image.open(io.BytesIO(base64.b64decode(b))).convert("RGBA")
        check("内嵌图%d 角部透明" % i, im.getpixel((0, 0))[3] < 16)
except ImportError:
    check("PIL 可用", False, "no PIL")
check("logo CSS 无黑底方块", ".logo{width:170px" in HTML
      and "background:transparent" in HTML
      and 'html[data-theme="dark"] .logo{background:#000' not in HTML)
check("头像 CSS 透明无边框", ".msg-head img{width:22px;height:22px;"
      "object-fit:contain" in HTML)

check("左下角本机运行文案已删", "本机运行" not in HTML and "数据不出电脑" not in HTML)
check("名字/主页/语言选择保留", 'id="ownerName"' in HTML
      and 'id="langSelect"' in HTML and "主页" in HTML)
check("语言下拉黑主题实底清晰",
      '#langSelect{background-color:#02070c;color:#a5f3fc' in HTML)

# ---- 后端主题迁移 + 身份扩清（Python）----
def make_env(tag, cfg_extra, with_owl=True):
    base = Path(tempfile.mkdtemp(prefix="ola-theme-%s-" % tag))
    home = base / "app"
    (home / "workspace").mkdir(parents=True)
    (home / "data" / "experience").mkdir(parents=True)
    (home / "abilities").mkdir(parents=True)
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    cfg = {"name": "xi", "provider": "deepseek", "model": "deepseek-chat",
           "freedom_migrated": True}
    cfg.update(cfg_extra)
    (home / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    if with_owl:
        (home / "data" / "sessions.json").write_text(json.dumps(
            [{"id": "s1", "messages": [
                {"role": "assistant",
                 "content": "你好，我是 xi，一只浅蓝色猫头鹰。"}]}],
            ensure_ascii=False), encoding="utf-8")
        (home / "data" / "experience" / "experience.json").write_text(
            json.dumps([{"task": "打招呼", "method": "自称猫头鹰",
                         "outcome": "好"}], ensure_ascii=False),
            encoding="utf-8")
        (home / "abilities" / "x.md").write_text(
            "# 本事\n形象是猫头鹰\n", encoding="utf-8")
    return base, home


def py_load(home):
    env = dict(os.environ, OLA_AGENT_HOME=str(home),
               PYTHONIOENCODING="utf-8")
    code = ('import sys,json;sys.path.insert(0,".");'
            'from olaagent.core.config import load_config;'
            'c=load_config();print(json.dumps('
            '{"theme":c.get("theme"),"migrated":c.get("theme_migrated"),'
            '"name":c.get("name")},ensure_ascii=False))')
    proc = subprocess.run([sys.executable, "-c", code],
                          cwd=str(ROOT / "olaagent"), env=env,
                          capture_output=True, text=True, timeout=60)
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    return lines[-1] if lines else {"err": proc.stderr[-300:]}


base, home = make_env("old", {"theme": "light"})
out = py_load(home)
check("旧浅色配置迁移切黑客黑", out.get("theme") == "dark"
      and out.get("migrated") is True, out)
check("名字保留用户配置 xi", out.get("name") == "xi", out)
sess = (home / "data" / "sessions.json").read_text(encoding="utf-8")
check("会话历史猫头鹰说法已换", "猫头鹰" not in sess
      and "蓝光线条小女孩" in sess and "xi" in sess)
exp = (home / "data" / "experience" / "experience.json").read_text(
    encoding="utf-8")
check("经验库猫头鹰说法已换", "猫头鹰" not in exp)
ab = (home / "abilities" / "x.md").read_text(encoding="utf-8")
check("abilities 猫头鹰说法已换", "猫头鹰" not in ab)
shutil.rmtree(base, ignore_errors=True)

base, home = make_env("manual", {"theme": "light", "theme_migrated": True},
                      with_owl=False)
out = py_load(home)
check("手动切的浅色保留不被迁移覆盖", out.get("theme") == "light", out)
shutil.rmtree(base, ignore_errors=True)

# ---- Node 镜像：静态断言 ----
NODE = (ROOT / "node/agent.js").read_text(encoding="utf-8")
check("Node 主题迁移", "themeMigration" in NODE
      and 'cfg.theme = "dark"; cfg.theme_migrated = true' in NODE)
check("Node 身份扩清会话/经验", "蓝光线条小女孩" in NODE
      and "sessions.json" in NODE)
DESK = (ROOT / "desktop/main.js").read_text(encoding="utf-8")
check("桌面主题迁移", "themeMigrated" in DESK
      and 'settings.theme = "dark"; settings.themeMigrated = true' in DESK)

passed = sum(1 for _, ok in RESULTS if ok)
print("== %d/%d 通过 ==" % (passed, len(RESULTS)))
sys.exit(0 if passed == len(RESULTS) else 1)
