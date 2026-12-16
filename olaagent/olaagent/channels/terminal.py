# -*- coding: utf-8 -*-
"""终端聊天通道：在终端里和 ola 对话，命令执行前 y/n 确认。"""
import threading

from ..cli.prompts import _ask
from ..core.config import ensure_dirs, load_config, provider_by_id
from ..core.loop import resolve_approval, start_chat
from ..scheduler.reminders import reminder_worker


def cmd_chat():
    ensure_dirs()
    cfg = load_config()
    threading.Thread(target=reminder_worker, daemon=True).start()
    print("%s 在终端里醒了（大脑 %s · %s）。输入「退出」结束。" % (
        cfg["name"], provider_by_id(cfg.get("provider"))["label"], cfg["model"]))
    session_id = "terminal-main"
    while True:
        try:
            text = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n%s 去休息了，下次见。" % cfg["name"])
            return 0
        if not text:
            continue
        if text in ("退出", "exit", "quit", "q", "再见"):
            print("%s 去休息了，下次见。" % cfg["name"])
            return 0
        result = start_chat(session_id, text)
        while result.get("status") == "pending_approval":
            print("%s 想运行命令：%s" % (cfg["name"], result.get("command", "")))
            yn = _ask("允许吗？(y/N)：").lower()
            result = resolve_approval(result["approval_id"], yn in ("y", "yes"))
        for ev in result.get("tool_events", []):
            print("  [用了工具 %s]" % ev.get("tool", ""))
        print("%s：%s\n" % (cfg["name"], result.get("reply", "")))
