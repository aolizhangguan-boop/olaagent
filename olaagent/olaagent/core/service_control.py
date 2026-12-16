# -*- coding: utf-8 -*-
"""关闭 / 重启 Agent 服务：仪表盘按钮、聊天 /restart、CLI 共用。

重启走进程内 exec：先停全部任务、关监听端口，再用原命令重新拉起自己，
不依赖 pid 文件杀进程树（避免把重启助手一起杀掉）。
关闭：停全部任务后退出进程，仪表盘显示已关闭页与重新开启指引。
"""
import os
import sys
import threading
import time

from .config import DATA_DIR

_SERVER = None
_PID_FILE = DATA_DIR / "gateway.pid"


def set_server(server):
    global _SERVER
    _SERVER = server
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def _clear_pid_file():
    try:
        if _PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            _PID_FILE.unlink()
    except Exception:
        pass


def _stop_all_work():
    try:
        from .loop import cancel_all_chats
        cancel_all_chats()
    except Exception:
        pass
    try:
        from .tasks import cancel_subagent, list_subagents
        for task in list_subagents(50):
            if task.get("status") in ("queued", "running", "cancelling"):
                cancel_subagent(task["id"])
    except Exception:
        pass


def schedule_shutdown(delay=0.6):
    """确认后停服务：先让 HTTP 响应发出去，再退出进程。"""
    if _SERVER is None and os.environ.get("OLA_ALLOW_SHUTDOWN") != "1":
        return False

    def _run():
        time.sleep(delay)
        _stop_all_work()
        _clear_pid_file()
        os._exit(0)

    threading.Thread(target=_run, daemon=True).start()
    return True


def schedule_restart(delay=0.6):
    """重启服务：停任务 → 关端口 → 原命令 exec 拉起新进程。"""
    if _SERVER is None:
        return False
    server = _SERVER

    def _run():
        time.sleep(delay)
        _stop_all_work()
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
        _clear_pid_file()
        os.environ["OLA_NO_BROWSER"] = "1"
        argv = [sys.executable] + list(sys.argv)
        # agent.py start / -m olaagent start 都原样重跑；没带 start 时补上
        if len(argv) < 3:
            argv.append("start")
        try:
            os.execv(sys.executable, argv)
        except Exception:
            os._exit(1)

    threading.Thread(target=_run, daemon=True).start()
    return True
