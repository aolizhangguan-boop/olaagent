#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.1.2 视图显隐 + 聊天页下方清理测试。

真机 bug：点「控制台」后对话页输入框下面接着控制台整页内容，
所有页面叠在同一长页，点菜单像没反应。根因是
#viewChat{display:flex} 特异性压过 .view[hidden]{display:none}，
对话页永远藏不掉。本测试断言：
1. hidden 规则带 !important 且有 #viewChat[hidden] 专项规则；
2. 初始只有对话页可见，其余 7 个视图默认 hidden；
3. showView 同一时刻只显示一个视图（其余 view.hidden=true）；
4. 聊天页输入框下方无多余元素：无页脚提示行、无子代理状态行，
   composer 是 viewChat 最后一个子元素；
5. 子代理提示改挂左侧「任务看板」菜单徽章，无子代理时 hidden 不占位。
"""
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

# ---- 1. hidden 必须赢过 #viewChat 的 display:flex ----
check("全局 [hidden] !important", "[hidden]{display:none!important}" in html)
check(".view[hidden] !important", ".view[hidden]{display:none!important}" in html)
check("#viewChat[hidden] 专项隐藏",
      "#viewChat[hidden]{display:none!important}" in html)
# 不许再有无 !important 的 .view[hidden] 弱规则当唯一防线
check("无弱 hidden 规则残留", ".view[hidden]{display:none}" not in html)

# ---- 2. 初始只显示对话页，其余视图默认 hidden ----
views = re.findall(r'<section class="view[^"]*" id="(view\w+)"( hidden)?>', html)
check("共 8 个视图", len(views) == 8, views)
visible = [vid for vid, hidden in views if not hidden]
check("初始只有对话页可见", visible == ["viewChat"], visible)
for vid in ["viewStatus", "viewMarket", "viewAutomation", "viewLearn",
            "viewComputer", "viewTasks", "viewSettings"]:
    check(f"{vid} 默认 hidden",
          re.search(rf'id="{vid}" hidden>', html) is not None)

# ---- 3. showView 同一时刻只显示一个视图 ----
show = re.search(r"function showView\(name, pushHash\)\{(.*?)\n\}", html, re.S).group(1)
check("showView 遍历全部视图", "VIEWS.forEach" in show)
check("非当前视图全部 hidden", "view.hidden = v !== name" in show)
check("当前菜单高亮同步", "highlightNav(name)" in show
      and "function highlightNav" in html)
check("VIEWS 八页齐全",
      'const VIEWS = ["chat","status","market","automation","learn",'
      '"computer","tasks","settings"];' in html)
# 每个 VIEWS 名字都能拼出存在的 view id（showView 的拼接规则）
for name in ["chat", "status", "market", "automation", "learn",
             "computer", "tasks", "settings"]:
    vid = "view" + name[0].upper() + name[1:]
    check(f"视图 id {vid} 存在", f'id="{vid}"' in html)

# ---- 4. 聊天页输入框下方无多余元素 ----
chat_view = re.search(r'id="viewChat"(.*?)id="viewStatus"', html, re.S).group(1)
check("无页脚提示行", "composer-hint" not in html
      and "危险操作会先问你" not in chat_view)
check("聊天页无子代理状态行", "subagentStatusLine" not in html
      and "subagent-status-line" not in html
      and "subagentStatusText" not in html)
# composer 是 viewChat 最后一个子元素：其闭合后直接 </section>
check("输入框是聊天页最后元素",
      re.search(r"</div>\s*</section>\s*<section class=\"view\" id=\"viewStatus\"",
                html) is not None)
check("输入框贴底无下方留白", "#composer{position:sticky;bottom:0;" in html)
# 消息区下方只剩输入框：#chat 之后紧跟 #composer
check("消息区后紧跟输入框",
      re.search(r'<div id="chat"></div>\s*<div id="composer">', html) is not None)
# 进度条在输入框内、默认 hidden（运行时才显示，空闲不占位）
check("进度条在输入框内默认隐藏",
      re.search(r'id="composer">\s*<div id="runProgress" hidden>', html) is not None)
# 提醒/提问卡在消息区上方且默认不占位
check("提问卡默认 hidden 不占位",
      '<div id="questionCardsChat" class="question-cards" hidden>' in html)
check("提醒条默认 display:none", "#notify{display:none;" in html)

# ---- 5. 子代理提示改挂菜单徽章 ----
nav = re.search(r'<nav class="side-nav">(.*?)</nav>', html, re.S).group(1)
check("任务看板菜单徽章存在且默认 hidden",
      '<span class="nav-badge" id="tasksBadge" hidden></span>' in nav)
fn = re.search(r"function renderSubagentStatus\(subs\)\{(.*?)\n\}", html, re.S).group(1)
check("徽章无子代理时 hidden 不占位", "badge.hidden = !active.length" in fn)
check("徽章显示运行数量", 'badge.textContent = String(active.length)' in fn
      and "个子代理运行中" in fn and "个排队中" in fn)
check("隐藏可见性子代理不提示", 'a.visibility !== "hidden"' in fn)

# ---- 版本 ----
check("版本 12.16.1.2",
      (ROOT / "olaagent/VERSION").read_text().strip() == "12.16.1.2")

failed = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
sys.exit(1 if failed else 0)
