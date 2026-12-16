# -*- coding: utf-8 -*-
"""服务命令：gateway start/stop/status/restart、dashboard、status、logs。

gateway 就是 ola 的本地服务（仪表盘+聊天接口），后台运行不占终端。
pid 写 data/gateway.pid，日志写 data/logs/olaagent.log。
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from ..core.config import (APP_HOME, DATA_DIR, PORT, VERSION, channel_label,
                           ensure_dirs, load_config, provider_by_id,
                           version_channel_label)

PID_FILE = DATA_DIR / "gateway.pid"
LOG_DIR = DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "olaagent.log"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_KEEP = 3
LOG_LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40}


def rotate_logs(max_bytes=LOG_MAX_BYTES, keep=LOG_KEEP):
    """日志超过上限就轮转：olaagent.log -> .1 -> .2 -> .3。返回是否轮转。"""
    try:
        if not LOG_FILE.exists() or LOG_FILE.stat().st_size < max_bytes:
            return False
    except Exception:
        return False
    for i in range(keep - 1, 0, -1):
        src = LOG_DIR / ("olaagent.log.%d" % i)
        dst = LOG_DIR / ("olaagent.log.%d" % (i + 1))
        if src.exists():
            src.replace(dst)
    LOG_FILE.replace(LOG_DIR / "olaagent.log.1")
    return True


def log_line(level, message):
    """分级日志：低于 OLA_LOG_LEVEL 的不写。"""
    want = LOG_LEVELS.get(os.environ.get("OLA_LOG_LEVEL", "info").lower(), 20)
    if LOG_LEVELS.get(level.lower(), 20) < want:
        return False
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rotate_logs()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write("[%s] [%s] %s\n" % (stamp, level.upper(), message))
    return True


def dashboard_url():
    return "http://127.0.0.1:%d" % PORT


def read_pid():
    try:
        return int(PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def pid_alive(pid):
    if not pid:
        return False
    if sys.platform.startswith("win"):
        try:
            out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid],
                                 capture_output=True, timeout=10)
            return str(pid).encode() in out.stdout
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def health_ok(timeout=2):
    try:
        with urllib.request.urlopen(dashboard_url() + "/api/health",
                                    timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return bool(data.get("ok"))
    except Exception:
        return False


def service_running():
    pid = read_pid()
    if pid and pid_alive(pid):
        return pid
    if health_ok():
        return pid or -1  # 服务在跑但 pid 文件不在（比如前台 start 的）
    return None


def summary_lines(cfg=None):
    cfg = cfg or load_config()
    prov = provider_by_id(cfg.get("provider", "deepseek"))
    return [
        "  大脑：%s · 模型 %s" % (prov["label"], cfg["model"]),
        "  通道：%s" % "、".join(channel_label(c) for c in cfg.get("channels", [])),
        "  版本：olaagent v%s（%s）" % (
            VERSION, version_channel_label(cfg.get("version_channel", "stable"))),
    ]


def cmd_gateway_start():
    ensure_dirs()
    pid = service_running()
    if pid:
        print("ola 的服务已经在运行了（pid %s）。" % (pid if pid > 0 else "未知"))
        print("仪表盘地址：%s" % dashboard_url())
        return 0
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rotate_logs()
    log_line("info", "gateway start 请求")
    agent_py = Path(__file__).resolve().parents[2] / "agent.py"
    if not agent_py.exists():
        agent_py = APP_HOME / "agent.py"
    env = dict(os.environ)
    env["OLA_NO_BROWSER"] = "1"
    env.setdefault("OLA_AGENT_HOME", str(APP_HOME))
    log = open(LOG_FILE, "a", encoding="utf-8")
    kwargs = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP |
                                   subprocess.DETACHED_PROCESS)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [sys.executable, str(agent_py), "start"],
        cwd=str(APP_HOME), env=env, stdout=log, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, **kwargs)
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    for _ in range(50):
        if health_ok(timeout=1):
            break
        if proc.poll() is not None:
            print("服务没能启动，看看日志：olaagent logs")
            return 1
        time.sleep(0.3)
    else:
        print("服务启动超时，看看日志：olaagent logs")
        return 1
    print("ola 的服务已在后台启动（pid %d）。" % proc.pid)
    print("仪表盘地址：%s" % dashboard_url())
    for line in summary_lines():
        print(line)
    print("停止：olaagent gateway stop；看日志：olaagent logs")
    return 0


def cmd_gateway_stop():
    pid = read_pid()
    if not pid or not pid_alive(pid):
        if health_ok():
            print("服务在运行，但 pid 文件不在（可能是前台 olaagent start 启动的），"
                  "请到那个终端窗口按 Ctrl+C 停止。")
            return 1
        print("ola 的服务没有在运行，不用停。")
        try:
            PID_FILE.unlink()
        except Exception:
            pass
        return 0
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=15)
        else:
            os.kill(pid, signal.SIGTERM)
            for _ in range(30):
                if not pid_alive(pid):
                    break
                time.sleep(0.2)
            if pid_alive(pid):
                os.kill(pid, signal.SIGKILL)
    except Exception as e:
        print("停止失败：%s" % e)
        return 1
    try:
        PID_FILE.unlink()
    except Exception:
        pass
    print("ola 的服务已停止（pid %d）。" % pid)
    return 0


def cmd_gateway_status():
    cfg = load_config()
    pid = service_running()
    if pid:
        print("服务状态：运行中（pid %s，端口 %d）" % (pid if pid > 0 else "未知", PORT))
        print("仪表盘地址：%s" % dashboard_url())
    else:
        print("服务状态：没有运行（端口 %d）" % PORT)
        print("启动：olaagent gateway start")
    for line in summary_lines(cfg):
        print(line)
    return 0 if pid else 1


def cmd_gateway(args):
    sub = args[0] if args else "status"
    if sub == "start":
        return cmd_gateway_start()
    if sub == "stop":
        return cmd_gateway_stop()
    if sub == "status":
        return cmd_gateway_status()
    if sub == "restart":
        cmd_gateway_stop()
        time.sleep(0.5)
        return cmd_gateway_start()
    print("gateway 命令用法：olaagent gateway start|stop|status|restart")
    return 1


def cmd_dashboard():
    if not service_running():
        rc = cmd_gateway_start()
        if rc != 0:
            return rc
    else:
        print("ola 的服务已在运行，打开仪表盘：%s" % dashboard_url())
    if os.environ.get("OLA_NO_BROWSER"):
        print("（OLA_NO_BROWSER 已设置，不自动打开窗口）")
        return 0
    from ..channels.web import open_app_window
    open_app_window(dashboard_url())
    return 0


def cmd_status():
    cfg = load_config()
    pid = service_running()
    print("olaagent 总览")
    print("  名字：%s" % cfg["name"])
    print("  版本：v%s（%s）" % (
        VERSION, version_channel_label(cfg.get("version_channel", "stable"))))
    print("  运行时：Python %s" % sys.version.split()[0])
    if pid:
        print("  服务状态：运行中（pid %s，端口 %d）" % (pid if pid > 0 else "未知", PORT))
        print("  仪表盘：%s" % dashboard_url())
    else:
        print("  服务状态：没有运行（olaagent gateway start 启动）")
    for line in summary_lines(cfg)[0:2]:
        print(line)
    return 0


def cmd_logs(args):
    n = 50
    for a in args:
        if a.isdigit():
            n = max(1, int(a))
    if not LOG_FILE.exists():
        print("还没有日志。先运行 olaagent gateway start，后台服务的日志会写到 %s" % LOG_FILE)
        return 0
    lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    print("最近 %d 行日志（%s）：" % (min(n, len(lines)), LOG_FILE))
    for line in lines[-n:]:
        print(line)
    return 0
