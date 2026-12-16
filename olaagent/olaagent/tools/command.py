# -*- coding: utf-8 -*-
"""命令工具：在主人的电脑上运行命令、管进程。

确认关卡在 core/loop.py（按 command_confirm 策略 + 危险清单永远确认）；
这里只负责执行。支持指定工作目录、超时、后台运行。
"""
import os
import subprocess
import sys
import time

from ..core.config import WORKSPACE, is_dangerous_command
from .files import resolve_path

_BACKGROUND = {}  # pid -> {command, started_at, proc}


def _log(summary, ok=True):
    try:
        from ..core.activity import log_computer_action
        log_computer_action("run_command", summary, ok)
    except Exception:
        pass


def _decode(data):
    if not data:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")


def tool_run_command(args, cfg=None):
    command = str(args.get("command", "")).strip()
    if not command:
        return "命令是空的。"
    cwd = WORKSPACE
    if args.get("cwd"):
        p, err = resolve_path(args["cwd"], cfg=cfg)
        if p is None:
            return err
        if not p.is_dir():
            return "工作目录不存在：%s" % p
        cwd = p
    try:
        timeout = float(args.get("timeout") or 60)
    except Exception:
        timeout = 60
    timeout = max(1, min(timeout, 1800))
    if args.get("background"):
        try:
            proc = subprocess.Popen(
                command, shell=True, cwd=str(cwd),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL)
        except Exception as e:
            return "后台启动失败：%s" % e
        _BACKGROUND[proc.pid] = {"command": command,
                                 "started_at": time.time(), "proc": proc}
        _log("后台运行命令：%s（pid %d）" % (command[:120], proc.pid))
        return ("已在后台启动（进程号 pid %d）：%s\n"
                "用 list_processes 看它还在不在，kill_process 可以结束它。"
                % (proc.pid, command))
    try:
        proc = subprocess.run(
            command, shell=True, cwd=str(cwd),
            capture_output=True, timeout=timeout,
        )
        out = _decode(proc.stdout)
        err = _decode(proc.stderr)
        result = (out + ("\n[错误输出]\n" + err if err.strip() else "")).strip()
        if proc.returncode != 0:
            result += "\n[退出码 %d]" % proc.returncode
        _log("运行命令：%s" % command[:160], proc.returncode == 0)
        return (result or "（命令执行完了，没有输出）")[:8000]
    except subprocess.TimeoutExpired:
        _log("运行命令超时：%s" % command[:160], False)
        return ("命令超时（超过 %d 秒）已停止。需要跑更久就把 timeout 设大，"
                "或用 background=true 后台运行。" % timeout)
    except Exception as e:
        return "命令执行失败：%s" % e


def tool_list_processes(args, cfg=None):
    keyword = str(args.get("keyword") or "").strip().lower()
    lines = []
    # 自己后台启动的进程
    for pid, info in list(_BACKGROUND.items()):
        running = info["proc"].poll() is None
        lines.append("- [我后台启动的] pid %d %s：%s"
                     % (pid, "运行中" if running else "已结束",
                        info["command"][:120]))
    # 系统进程列表（零依赖：Windows tasklist / Unix ps）
    try:
        if sys.platform.startswith("win"):
            proc = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                                  capture_output=True, timeout=20)
            rows = _decode(proc.stdout).splitlines()
            parsed = []
            for row in rows:
                parts = [c.strip('"') for c in row.split('","')]
                if len(parts) >= 2:
                    parsed.append((parts[0], parts[1].strip('"')))
        else:
            proc = subprocess.run(["ps", "-eo", "pid,comm"],
                                  capture_output=True, timeout=20)
            parsed = []
            for row in _decode(proc.stdout).splitlines()[1:]:
                bits = row.strip().split(None, 1)
                if len(bits) == 2:
                    parsed.append((bits[1], bits[0]))
        shown = 0
        for name, pid in parsed:
            if keyword and keyword not in name.lower():
                continue
            lines.append("- pid %s %s" % (pid, name))
            shown += 1
            if shown >= 80:
                lines.append("…（还有更多，用 keyword 缩小范围）")
                break
    except Exception as e:
        lines.append("（系统进程列表读取失败：%s）" % e)
    return "\n".join(lines) if lines else "没有找到进程。"


def tool_kill_process(args, cfg=None):
    raw = args.get("pid")
    try:
        pid = int(raw)
    except Exception:
        return "没说要结束哪个进程（给 pid 数字，先用 list_processes 查）。"
    if pid <= 1 or pid == os.getpid():
        return "已拦截：不能结束系统关键进程或我自己（pid %d）。" % pid
    info = _BACKGROUND.pop(pid, None)
    try:
        if info and info["proc"].poll() is None:
            info["proc"].terminate()
            try:
                info["proc"].wait(timeout=5)
            except Exception:
                info["proc"].kill()
        elif sys.platform.startswith("win"):
            proc = subprocess.run(["taskkill", "/pid", str(pid), "/f"],
                                  capture_output=True, timeout=20)
            if proc.returncode != 0:
                return "结束进程失败：%s" % _decode(proc.stderr or proc.stdout)[:300]
        else:
            os.kill(pid, 15)
    except ProcessLookupError:
        return "进程 %d 已经不在了。" % pid
    except PermissionError:
        return "没有权限结束进程 %d（可能是系统进程）。" % pid
    except Exception as e:
        return "结束进程失败：%s" % e
    _log("结束进程 pid %d" % pid)
    return "已结束进程 pid %d。" % pid


__all__ = ["tool_run_command", "tool_list_processes", "tool_kill_process",
           "is_dangerous_command"]
