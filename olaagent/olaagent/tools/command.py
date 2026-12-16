# -*- coding: utf-8 -*-
"""命令工具：在你的电脑上运行命令。
注意：这里只负责执行；执行前必须经你确认，那道关在 core/loop.py。
"""
import subprocess

from ..core.config import WORKSPACE


def tool_run_command(args):
    command = str(args.get("command", "")).strip()
    if not command:
        return "命令是空的。"
    try:
        proc = subprocess.run(
            command, shell=True, cwd=str(WORKSPACE),
            capture_output=True, timeout=30,
        )
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        result = (out + ("\n[错误输出]\n" + err if err.strip() else "")).strip()
        if proc.returncode != 0:
            result += "\n[退出码 %d]" % proc.returncode
        return (result or "（命令执行完了，没有输出）")[:8000]
    except subprocess.TimeoutExpired:
        return "命令超时（超过30秒）已停止。"
    except Exception as e:
        return "命令执行失败：%s" % e
