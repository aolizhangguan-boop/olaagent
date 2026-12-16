# -*- coding: utf-8 -*-
"""命令入口：把 olaagent <命令> 分发到各功能。"""
from ..channels.terminal import cmd_chat
from ..channels.web import serve
from ..core.config import VERSION
from .commands import (cmd_channels, cmd_config, cmd_doctor, cmd_models,
                       cmd_update)
from .extra import dispatch
from .gateway import cmd_dashboard, cmd_gateway, cmd_logs, cmd_status
from .setup import cmd_setup


HELP_TEXT = """olaagent v%s —— 属于你自己的智能体

用法：olaagent <命令>

安装配置：
  onboard    配置向导：选大脑服务商 / 模型 / 通道 / 版本通道，填 Key
  setup      同 onboard
  install    同 onboard（安装后第一次配置）

服务（本地服务，后台运行）：
  gateway start    后台启动服务，打印仪表盘地址，不占终端
  gateway stop     停止后台服务
  gateway status   看服务是否在运行、pid、端口、模型/通道
  gateway restart  重启后台服务
  stop             关闭 Agent 服务（同 gateway stop）
  restart          重启 Agent 服务（同 gateway restart）
  dashboard        确保服务在运行，并打开网页仪表盘窗口
  status           总览：版本、运行时、服务状态、模型、通道
  logs             看最近日志（logs 100 看最近 100 行）

聊天窗口：
  start      前台启动 ola，打开聊天窗口（不带命令直接运行 olaagent 也是这个）
  chat       在终端里和 ola 聊天（命令执行前会问你 y/n）

查看管理：
  config     查看当前配置（Key 只显示掩码）
             config set 键=值 修改配置，如 config set model=deepseek-reasoner
  models     列出可选的大脑服务商和模型
  channels   列出通道和开通状态
  doctor     自检：环境、配置、端口、记忆文件（doctor --net 另外测网络）
  update     按所选版本通道检查更新
  version    显示版本
  help       显示这份帮助

命令全集（olaagent <命令> --help 看用法，完整表见 COMMANDS.md）：
  安装配置：onboard setup configure config doctor update backup reset
            uninstall migrate completion
  聊天：    tui chat terminal agent resume message dashboard attach infer
  服务：    gateway daemon start stop restart status health logs system triage
  通道设备：channels pairing devices qr nodes node directory
  模型记忆：models agents memory sessions
  自动化：  cron automations hooks webhooks
  技能插件：skills plugins mcp
  安全：    security approvals exec-policy sandbox secrets
  其它：    browser（status/open/doctor）docs connect storage transcripts users usage learn

全局参数（放在命令前面）：
  --profile <名字>  用隔离的配置目录（多套配置互不干扰）
  --dev             开发模式（端口 8766，日志更详细）
  --log-level <级别> debug/info/warn/error
  --no-color        输出不要颜色
  -V / --version    显示版本
""" % VERSION


def _strip_global_flags(argv):
    """处理全局参数；--profile 已在启动垫片里生效，这里只消费掉。"""
    import os
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--profile" and i + 1 < len(argv):
            i += 2
        elif a.startswith("--profile="):
            i += 1
        elif a == "--agent" and i + 1 < len(argv):
            i += 2
        elif a.startswith("--agent="):
            i += 1
        elif a == "--dev":
            os.environ.setdefault("OLA_DEV", "1")
            i += 1
        elif a == "--log-level" and i + 1 < len(argv):
            os.environ["OLA_LOG_LEVEL"] = argv[i + 1]
            i += 2
        elif a.startswith("--log-level="):
            os.environ["OLA_LOG_LEVEL"] = a.split("=", 1)[1]
            i += 1
        elif a == "--no-color":
            os.environ["NO_COLOR"] = "1"
            i += 1
        else:
            out.append(a)
            i += 1
    return out


def main(argv):
    argv = _strip_global_flags(argv)
    cmd = argv[0] if argv else "start"
    args = argv[1:]
    if cmd in ("help", "-h", "--help"):
        print(HELP_TEXT)
        return 0
    if cmd in ("version", "--version", "-V", "-v"):
        print("olaagent v%s" % VERSION)
        return 0
    if cmd in ("setup", "install", "onboard"):
        return cmd_setup()
    if cmd in ("gateway", "daemon", "dashboard", "status", "logs",
               "config", "doctor", "update", "channels", "models",
               "stop", "restart"):
        return dispatch(cmd, args)
    if cmd == "start":
        from ..core.config import CONFIG_FILE, load_config
        cfg = load_config()
        if not CONFIG_FILE.exists() or not cfg.get("api_key"):
            print("欢迎使用 olaagent！第一次启动先花一分钟配置：")
            print("  1. 运行 olaagent setup，选大脑服务商、填 Key、选通道")
            print("  2. 然后 olaagent chat 在终端聊天，或 olaagent dashboard 打开仪表盘")
            print("  3. 不确定配没配好，运行 olaagent doctor 自检")
            print("（现在先打开聊天窗口，设置页里也能填 Key）\n")
        serve()
        return 0
    if cmd in ("chat", "tui", "terminal"):
        return cmd_chat()
    handled = dispatch(cmd, args)
    if handled is not None:
        return handled
    print("不认识这个命令：%s\n" % cmd)
    print(HELP_TEXT)
    return 1
