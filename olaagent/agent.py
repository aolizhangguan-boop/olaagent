# -*- coding: utf-8 -*-
"""olaagent 启动垫片（兼容 v1/v2 的启动方式）。

真正的代码在 olaagent/ 包里，按层分好：
  olaagent/core/      配置、大脑、智能体循环、会话
  olaagent/channels/  网页窗口、终端聊天、飞书
  olaagent/tools/     文件、命令、网页、记忆、提醒等工具
  olaagent/memory/    长期记忆
  olaagent/abilities/ 本事加载
  olaagent/scheduler/ 定时提醒
  olaagent/cli/       配置向导与终端命令
  olaagent/ui/        网页界面
想看懂或自己扩展，先读 ARCHITECTURE.md。
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("OLA_AGENT_HOME", str(Path(__file__).resolve().parent))

# 全局参数 --profile <名字>：隔离配置目录 profiles/<名字>（数据互不干扰）
_argv = sys.argv[1:]
for _i, _a in enumerate(_argv):
    _name = None
    if _a == "--profile" and _i + 1 < len(_argv):
        _name = _argv[_i + 1]
    elif _a.startswith("--profile="):
        _name = _a.split("=", 1)[1]
    elif _a == "--agent" and _i + 1 < len(_argv):
        _name = "agent-" + _argv[_i + 1]
    elif _a.startswith("--agent="):
        _name = "agent-" + _a.split("=", 1)[1]
    if _name:
        _safe = "".join(c for c in _name if c.isalnum() or c in "-_") or "default"
        _home = Path(os.environ["OLA_AGENT_HOME"]) / "profiles" / _safe
        _home.mkdir(parents=True, exist_ok=True)
        os.environ["OLA_AGENT_HOME"] = str(_home)
        break
if "--dev" in _argv:
    os.environ.setdefault("OLA_PORT", "8766")
    os.environ.setdefault("OLA_LOG_LEVEL", "debug")


from olaagent.cli.main import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
