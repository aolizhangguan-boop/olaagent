# -*- coding: utf-8 -*-
"""命令工具：在主人的电脑上运行命令、管进程。

确认关卡在 core/loop.py（按 command_confirm 策略 + 危险清单永远确认）；
这里只负责执行。支持指定工作目录、超时、后台运行。
"""
import os
import signal
import subprocess
import sys
import time

from ..core.config import TOOL_TIMEOUT_MAX_SECONDS, WORKSPACE, is_dangerous_command
from .files import resolve_path

_BACKGROUND = {}  # pid -> {command, started_at, proc}


def kill_process_tree(proc):
    """杀掉进程树（停止按钮用）：Windows taskkill /T，Unix 杀进程组。
    proc 可以是 Popen 对象或 pid。杀不掉也返回 False，不抛错。"""
    pid = getattr(proc, "pid", proc)
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 1 or pid == os.getpid():
        return False
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/pid", str(pid), "/T", "/F"],
                           capture_output=True, timeout=10)
        else:
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except Exception:
                os.kill(pid, signal.SIGTERM)
            deadline = time.time() + 2
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except Exception:
                    break
                time.sleep(0.05)
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            except Exception:
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass
    except Exception:
        return False
    return True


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
    timeout = max(1, min(timeout, TOOL_TIMEOUT_MAX_SECONDS))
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
    # 前台命令：Popen + 轮询，主人点停止立刻杀进程树（旧版 subprocess.run
    # 阻塞到底，取消标志根本没机会生效，长命令停不下来）。
    cfg = cfg or {}
    should_cancel = cfg.get("_should_cancel")
    register = cfg.get("_register_proc")
    unregister = cfg.get("_unregister_proc")
    kwargs = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            command, shell=True, cwd=str(cwd),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, **kwargs)
    except Exception as e:
        return "命令执行失败：%s" % e
    if callable(register):
        try:
            register(proc)
        except Exception:
            pass
    deadline = time.time() + timeout
    try:
        while True:
            try:
                out_b, err_b = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if callable(should_cancel) and should_cancel():
                    kill_process_tree(proc)
                    try:
                        proc.communicate(timeout=5)
                    except Exception:
                        pass
                    _log("主人停止，命令已终止：%s" % command[:160], False)
                    return "主人点了停止，这条命令已被终止，没有继续执行。"
                if time.time() >= deadline:
                    kill_process_tree(proc)
                    try:
                        proc.communicate(timeout=5)
                    except Exception:
                        pass
                    _log("运行命令超时：%s" % command[:160], False)
                    return ("命令超时（超过 %d 秒）已停止。需要跑更久就把 "
                            "timeout 设大（上限 %d 秒），或用 background=true "
                            "后台运行。" % (timeout, TOOL_TIMEOUT_MAX_SECONDS))
    finally:
        if callable(unregister):
            try:
                unregister(proc)
            except Exception:
                pass
    out = _decode(out_b)
    err = _decode(err_b)
    result = (out + ("\n[错误输出]\n" + err if err.strip() else "")).strip()
    if proc.returncode != 0:
        result += "\n[退出码 %d]" % proc.returncode
    _log("运行命令：%s" % command[:160], proc.returncode == 0)
    return (result or "（命令执行完了，没有输出）")[:8000]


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
        else:
            kill_process_tree(pid)
    except ProcessLookupError:
        return "进程 %d 已经不在了。" % pid
    except PermissionError:
        return "没有权限结束进程 %d（可能是系统进程）。" % pid
    except Exception as e:
        return "结束进程失败：%s" % e
    _log("结束进程 pid %d" % pid)
    return "已结束进程 pid %d。" % pid


__all__ = ["tool_run_command", "tool_list_processes", "tool_kill_process",
           "kill_process_tree",
           "is_dangerous_command"]
