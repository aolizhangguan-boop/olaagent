#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""olaagent v3 结构测试：模块分层齐全、可导入、版本与文档在位。"""
import importlib
import sys
from pathlib import Path

_here = Path(__file__).resolve().parent.parent
APP = _here if (_here / "agent.py").exists() else _here / "olaagent"
sys.path.insert(0, str(APP))

RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:300]) if extra and not cond else ""))
    return cond


MODULES = [
    "olaagent.core.config", "olaagent.core.brain", "olaagent.core.loop",
    "olaagent.core.sessions", "olaagent.channels.web",
    "olaagent.channels.terminal", "olaagent.channels.feishu",
    "olaagent.tools.files", "olaagent.tools.command", "olaagent.tools.web",
    "olaagent.tools.memory_tool", "olaagent.tools.reminders",
    "olaagent.tools.clock", "olaagent.tools.feishu",
    "olaagent.tools.registry", "olaagent.memory.store",
    "olaagent.abilities.loader", "olaagent.scheduler.reminders",
    "olaagent.cli.main", "olaagent.cli.setup", "olaagent.cli.commands",
    "olaagent.cli.prompts", "olaagent.ui.page",
]

for mod in MODULES:
    try:
        importlib.import_module(mod)
        check("模块可导入 " + mod, True)
    except Exception as e:
        check("模块可导入 " + mod, False, e)

from olaagent.core.config import VERSION  # noqa: E402
check("版本号 12.16.0.1", VERSION == "12.16.0.1", VERSION)
check("VERSION 文件", (APP / "VERSION").read_text(encoding="utf-8").strip() == "12.16.0.1")
check("ARCHITECTURE.md 在位", (APP / "ARCHITECTURE.md").exists())
check("CHANGELOG.md 在位", (APP / "CHANGELOG.md").exists())
check("ui/index.html 在位", (APP / "olaagent/ui/index.html").exists())
check("猫头鹰 logo 文件在位", (APP / "olaagent/ui/logo.png").exists() and (APP / "olaagent/ui/logo-256.png").exists() and (APP / "logo.ico").exists())
check("网页内嵌 logo", "data:image/png;base64" in (APP / "olaagent/ui/index.html").read_text(encoding="utf-8"))
check("用户数据文件位置不变",
      all((APP / n).exists() for n in ("identity.md", "owner.md", "memory.md"))
      and (APP / "abilities").is_dir() and (APP / "workspace").is_dir())

from olaagent.tools.registry import tool_definitions  # noqa: E402
names = [t["function"]["name"] for t in tool_definitions({"feishu_webhook": "x"})]
check("工具注册表齐全", names == ["list_files", "read_file", "write_file",
      "remember", "fetch_url", "get_current_time", "create_reminder",
      "list_reminders", "run_command", "browser_open", "browser_click",
      "browser_type", "browser_scroll", "browser_screenshot",
      "browser_extract", "browser_wait", "browser_close",
      "send_feishu", "send_channel"], names)

passed = sum(1 for _, ok in RESULTS if ok)
print("\n%d/%d 通过" % (passed, len(RESULTS)))
sys.exit(0 if passed == len(RESULTS) else 1)
