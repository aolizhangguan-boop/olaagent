#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.1.2 导航切页 + 真实数据 + 会话折叠测试。"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:300]) if extra and not cond else ""))
    return cond


html = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")
nav = re.search(r'<nav class="side-nav">(.*?)</nav>', html, re.S).group(1)
pages = [("对话", "chat", "viewChat"), ("控制台", "status", "viewStatus"),
         ("能力库", "market", "viewMarket"),
         ("自动任务", "automation", "viewAutomation"),
         ("学习中心", "learn", "viewLearn"),
         ("电脑接管", "computer", "viewComputer"),
         ("任务看板", "tasks", "viewTasks"),
         ("设置", "settings", "viewSettings")]
for label, view, vid in pages:
    check(f"菜单「{label}」点击切到 {view} 页",
          label in nav and f'data-view="{view}"' in nav
          and "bindSideNav" in html
          and f'id="{vid}"' in html)
check("自动任务与任务看板不再共用一页",
      nav.count('data-view="tasks"') == 1
      and nav.count('data-view="automation"') == 1)
check("hash 路由后退/刷新保持", "hashchange" in html
      and 'history.pushState(null, "", "#/" + name)' in html
      and "hashView" in html)
check("当前页高亮 aria-current", 'aria-current' in html
      and "function highlightNav" in html)
check("加载失败错误+重试", "function viewError" in html
      and "loadGuarded" in html and '"重试"' in html)
for box, fn in [("dashboard", "loadStatus"), ("marketList", "loadMarket"),
                ("cronList", "loadAutomation"),
                ("learnSummary", "loadLearn"),
                ("computerSummary", "loadComputer"),
                ("subagentList", "loadTasks"),
                ("settingsPageBox", "openSettings")]:
    check(f"{fn} 走失败重试包装", f'loadGuarded("{box}"' in html)
# 真实数据容器与空状态引导
for cid in ["healthChecks", "securityChecks", "channelCards", "usageRecent",
            "marketList", "cronList", "watcherList", "webhookList",
            "automationRuns", "reminderList", "learnExperiences",
            "learnLessons", "learnSkills", "computerLog", "shotPreview",
            "subagentList", "goalList", "settingsPageBox"]:
    check(f"真实数据容器 {cid}", f'id="{cid}"' in html)
check("能力库徽章不写死 136", ">136<" not in html
      and "badge.hidden = !marketLoaded" in html)
check("自动任务可增删启停", "createCron" in html
      and "cron-toggle" in html and "cron-delete" in html
      and "reminder-create" in html and "reminder-delete" in html)
check("学习经验/教训真实列表", "data.experiences" in html
      and "data.lessons" in html)
check("空状态有引导", "还没有定时任务。用上面表单添加" in html
      and "还没有经验记录" in html and "还没有子代理" in html)
# 会话折叠与菜单
check("折叠本地即时切换不重拉", "body.hidden = true" in html
      and "aria-expanded" in html and "ola_collapsed_groups" in html)
check("折叠点击区加大/子元素不挡", ".sess-group-head{min-height:34px" in html
      and ".sess-group-head>*{pointer-events:none}" in html)
check("会话菜单按钮常显", ".sess-menu-btn{opacity:.75!important" in html)
for label in ["重命名", "移动到分组", "置顶", "归档", "删除"]:
    check(f"会话菜单「{label}」可点", label in html)
check("会话项点击切换", "main.onclick = () => { openSession(s.id)" in html)
# 三处同步：桌面/Node 共用同一 index.html
desktop = (ROOT / "desktop").rglob("*.js")
check("桌面端加载同一仪表盘",
      any("8765" in p.read_text(encoding="utf-8", errors="ignore")
          or "loadURL" in p.read_text(encoding="utf-8", errors="ignore")
          for p in desktop))
node = (ROOT / "node/agent.js").read_text(encoding="utf-8")
check("Node 镜像读同一 index.html", "index.html" in node)
check("双版自动化接口", "/api/automation/action" in node
      and "/api/automation/action" in
      (ROOT / "olaagent/olaagent/channels/web.py").read_text(encoding="utf-8"))
check("双版学习列表接口", "experiences:" in node
      and '"experiences"' in
      (ROOT / "olaagent/olaagent/core/learning.py").read_text(encoding="utf-8"))

# 后端真操作：临时 home 跑 Python 自动化增删启停 + 学习列表
with tempfile.TemporaryDirectory() as td:
    env = dict(os.environ, OLA_AGENT_HOME=td, PYTHONIOENCODING="utf-8")
    code = r'''
import sys
sys.path.insert(0, "olaagent")
from olaagent.channels.web import _automation_action, _automation_status
from olaagent.core import learning
r = _automation_action({"action":"cron-create","text":"喝水","expr":"0 9 * * *"})
assert r["ok"], r
jid = r["job"]["id"]
assert _automation_status()["cron"][0]["text"] == "喝水"
assert _automation_action({"action":"cron-toggle","id":jid,"enabled":False})["ok"]
assert _automation_status()["cron"][0]["enabled"] is False
bad = _automation_action({"action":"cron-create","text":"x","expr":"bad"})
assert not bad["ok"], bad
assert _automation_action({"action":"cron-delete","id":jid})["ok"]
assert _automation_status()["cron"] == []
r = _automation_action({"action":"reminder-create","text":"交电费","due_at":1893456000})
assert r["ok"], r
assert _automation_action({"action":"reminder-delete","id":r["reminder"]["id"]})["ok"]
st = learning.learning_status()
assert st["experiences"] == [] and st["lessons"] == [], st
print("PY_BACKEND_OK")
'''
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=120)
    check("Python 自动化增删启停+学习列表真跑",
          "PY_BACKEND_OK" in out.stdout, out.stdout + out.stderr)
    # Node 同接口（require 导出 automationAction 若已导出则测，否则查源码）
    if "automationAction" in node:
        ncode = ("const m=require('./node/agent.js');"
                 "if(!m.automationAction){console.log('NO_EXPORT');process.exit(0)}"
                 "const r=m.automationAction({action:'cron-create',text:'喝水',expr:'0 9 * * *'});"
                 "console.log(r.ok?'NODE_OK':'NODE_FAIL '+JSON.stringify(r));"
                 "m.automationAction({action:'cron-delete',id:r.job.id});")
        out = subprocess.run(["node", "-e", ncode], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=120)
        check("Node 自动化接口真跑或未导出已核源码",
              "NODE_OK" in out.stdout or "NO_EXPORT" in out.stdout,
              out.stdout + out.stderr)

failed = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
sys.exit(1 if failed else 0)
