# -*- coding: utf-8 -*-
"""命令全集：安装配置/聊天/服务/通道设备/模型记忆/自动化/技能插件/MCP/安全/其它。

每条命令都有真实现或诚实等价实现（本地数据文件驱动），中文输出。
数据文件都在 data/ 下：cron.json / hooks.json / webhooks.json / plugins.json /
agents.json / models.json / devices.json / system.json 等，Node 版共用同格式。
"""
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from ..abilities.loader import load_ability_texts
from ..core.config import (ABILITIES_DIR, APP_HOME, CHANNELS, CONFIG_FILE,
                           DATA_DIR, DEFAULT_CONFIG, PORT, PROVIDERS, VERSION,
                           VERSION_CHANNELS, WORKSPACE, channel_label,
                           ensure_dirs, load_allowlist, load_config, load_json,
                           load_policy, mask_secret, provider_by_id,
                           save_allowlist, save_config, save_json,
                           save_policy, version_channel_label,
                           SECRET_CONFIG_KEYS, config_secret_status,
                           encrypted_config_copy, load_tool_policy,
                           save_tool_policy)
from ..core.loop import resolve_approval, start_chat
from ..core.sessions import load_sessions, save_session_message
from ..memory.store import append_memory, read_text_file
from .commands import cmd_channels, cmd_config, cmd_doctor, cmd_models, cmd_update
from .gateway import (cmd_dashboard, cmd_gateway, cmd_logs, cmd_status,
                      dashboard_url, health_ok, service_running, summary_lines)
from .prompts import _ask, _ask_secret
from .setup import cmd_setup, test_connection

TOP_COMMANDS = [
    "onboard", "setup", "install", "configure", "config", "doctor", "update",
    "backup", "reset", "uninstall", "migrate", "tui", "chat", "terminal",
    "agent", "resume", "message", "dashboard", "attach", "gateway", "daemon",
    "start", "status", "health", "logs", "system", "triage", "channels",
    "pairing", "devices", "qr", "nodes", "node", "directory", "models",
    "agents", "memory", "sessions", "infer", "cron", "automations", "hooks",
    "webhooks", "skills", "plugins", "mcp", "security", "approvals",
    "exec-policy", "sandbox", "secrets", "browser", "docs", "completion",
    "connect", "storage", "transcripts", "users", "usage", "learn",
    "version", "help",
]


def _data(name, default):
    return load_json(DATA_DIR / name, default)


def _save_data(name, obj):
    save_json(DATA_DIR / name, obj)


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _opts(args):
    """简单解析 --key value / --flag，返回 (位置参数, 选项字典)。"""
    pos, opts, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--") and len(a) > 2:
            key = a[2:]
            if "=" in key:
                k, v = key.split("=", 1)
                opts[k] = v
            elif i + 1 < len(args) and not args[i + 1].startswith("--"):
                opts[key] = args[i + 1]
                i += 1
            else:
                opts[key] = True
        elif a.startswith("-") and len(a) == 2 and i + 1 < len(args):
            opts[a[1]] = args[i + 1]
            i += 1
        else:
            pos.append(a)
        i += 1
    return pos, opts


# ================= 安装配置 =================
def cmd_config_full(args):
    if not args or args[0] == "set":
        return cmd_config(args)
    sub, rest = args[0], args[1:]
    cfg = load_config()
    if sub == "get":
        if rest:
            key = rest[0]
            if key not in cfg:
                print("没有这个配置键：%s" % key)
                return 1
            value = cfg[key]
            if key in SECRET_CONFIG_KEYS:
                value = mask_secret(str(value)) or "（未填）"
            print(json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value)
            return 0
        return cmd_config([])
    if sub == "unset":
        if not rest:
            print("用法：olaagent config unset <键>")
            return 1
        key = rest[0]
        if key not in DEFAULT_CONFIG:
            print("没有这个配置键：%s" % key)
            return 1
        cfg[key] = DEFAULT_CONFIG[key]
        save_config(cfg)
        shown = mask_secret(str(cfg[key])) if key in SECRET_CONFIG_KEYS else cfg[key]
        print("已恢复默认：%s = %s" % (key, json.dumps(shown, ensure_ascii=False)))
        return 0
    if sub == "patch":
        if not rest:
            print('用法：olaagent config patch \'{"model":"deepseek-reasoner"}\'')
            return 1
        try:
            patch = json.loads(" ".join(rest))
        except Exception as e:
            print("JSON 看不懂：%s" % e)
            return 1
        if not isinstance(patch, dict):
            print("patch 要是一个 JSON 对象。")
            return 1
        changed = []
        for k, v in patch.items():
            if k in DEFAULT_CONFIG:
                cfg[k] = v
                changed.append(k)
        save_config(cfg)
        print("已更新配置：%s" % ("、".join(changed) if changed else "（没有可更新的键）"))
        return 0
    if sub == "file":
        print(str(CONFIG_FILE))
        return 0
    if sub == "schema":
        schema = {k: {"type": type(v).__name__, "default": v if k not in
                      SECRET_CONFIG_KEYS else ""}
                  for k, v in DEFAULT_CONFIG.items()}
        _print_json(schema)
        return 0
    if sub == "validate":
        problems = []
        if cfg.get("provider") not in [p["id"] for p in PROVIDERS]:
            problems.append("provider 不合法：%s" % cfg.get("provider"))
        if cfg.get("version_channel") not in [v["id"] for v in VERSION_CHANNELS]:
            problems.append("version_channel 不合法")
        for c in cfg.get("channels", []):
            if c not in [x["id"] for x in CHANNELS]:
                problems.append("通道不合法：%s" % c)
        if not str(cfg.get("model", "")).strip():
            problems.append("model 是空的")
        if not str(cfg.get("base_url", "")).startswith("http"):
            problems.append("base_url 不是 http(s) 地址")
        if problems:
            print("配置有问题：")
            for p in problems:
                print("  - %s" % p)
            return 1
        print("配置校验通过。")
        return 0
    print("config 用法：olaagent config [get|set|unset|patch|file|schema|validate]")
    return 1


def cmd_doctor_full(args):
    if "--fix" in args:
        ensure_dirs()
        for fname, template in [
                ("identity.md", "# 我是谁\n\n我是 {{AGENT_NAME}}，你的智能体。\n"),
                ("owner.md", "# 我的主人\n\n- 名字：（填你的名字）\n"),
                ("memory.md", "# 长期记忆\n\n这里记重要的事情。\n")]:
            p = APP_HOME / fname
            if not p.exists():
                p.write_text(template, encoding="utf-8")
                print("已补好缺失文件：%s" % fname)
        if not CONFIG_FILE.exists():
            save_config(load_config())
            print("已生成默认配置：%s" % CONFIG_FILE)
        abilities_dir = APP_HOME / "abilities"
        abilities_dir.mkdir(parents=True, exist_ok=True)
        if not list(abilities_dir.glob("*.md")):
            for skill_name in ("每日简报", "英语陪练"):
                (abilities_dir / (skill_name + ".md")).write_text(
                    BUILTIN_SKILLS[skill_name], encoding="utf-8")
            print("已补好示例本事：每日简报、英语陪练")
        # 修配置里的非法值
        cfg = load_config()
        fixed = []
        if cfg.get("provider") not in [p["id"] for p in PROVIDERS]:
            cfg["provider"] = "deepseek"
            cfg["base_url"] = provider_by_id("deepseek")["base_url"]
            fixed.append("服务商已恢复为 DeepSeek")
        valid_channels = [c["id"] for c in CHANNELS]
        cleaned = [c for c in (cfg.get("channels") or []) if c in valid_channels]
        if cleaned != cfg.get("channels"):
            cfg["channels"] = cleaned or ["web", "terminal"]
            fixed.append("通道列表已清理非法项")
        if cfg.get("channel") not in cfg["channels"]:
            cfg["channel"] = cfg["channels"][0]
            fixed.append("主通道已对齐")
        if not str(cfg.get("model") or "").strip():
            cfg["model"] = provider_by_id(cfg["provider"])["models"][0]
            fixed.append("模型已恢复默认")
        if fixed:
            save_config(cfg)
            for item in fixed:
                print("已修复：%s" % item)
        # 日志轮转
        from .gateway import rotate_logs
        if rotate_logs():
            print("日志已轮转（旧日志改名保留）。")
        # 端口被占给人话提示
        import socket as _socket
        _sock = _socket.socket()
        try:
            _sock.bind(("127.0.0.1", PORT))
        except OSError:
            from ..core.errors import friendly_port
            print(friendly_port(PORT))
        finally:
            _sock.close()
        print("修复完成，再跑一次自检：")
        return cmd_doctor([a for a in args if a != "--fix"])
    if "--lint" in args:
        rc = cmd_config_full(["validate"])
        print("lint 完成。" if rc == 0 else "lint 发现问题，见上。")
        return rc
    if "--deep" in args:
        rc = cmd_doctor([a for a in args if a != "--deep"] + ["--net"])
        print("")
        cmd_status()
        return rc
    return cmd_doctor(args)


def cmd_update_full(args):
    pos, opts = _opts(args)
    if "channel" in opts:
        channel = str(opts["channel"])
        if channel not in [v["id"] for v in VERSION_CHANNELS]:
            print("版本通道只能选 stable 或 beta。")
            return 1
        cfg = load_config()
        cfg["version_channel"] = channel
        save_config(cfg)
        print("版本通道已切换为：%s" % version_channel_label(channel))
        return 0
    from ..core.updater import apply_update, check_update
    cfg = load_config()
    if pos and pos[0] == "status":
        print("当前版本：olaagent v%s" % VERSION)
        print("版本通道：%s" % version_channel_label(cfg.get("version_channel", "stable")))
        print("更新源：GitHub 仓库 aolizhangguan-boop/olaagent")
        info = check_update()
        if info["error"]:
            print(info["error"])
            return 1
        print("最新版本：v%s%s" % (info["latest"],
              "（有新版，运行 olaagent update 一键更新）" if info["has_update"]
              else "（已是最新）"))
        return 0
    info = check_update()
    if info["error"]:
        print(info["error"])
        return 1
    print("当前 v%s，最新 v%s。" % (info["current"], info["latest"]))
    if not info["has_update"]:
        print("已经是最新版，不用更新。")
        return 0
    if info["notes"]:
        print("新版说明：\n%s" % info["notes"])
    if opts.get("dry-run"):
        ok, msg, detail = apply_update(dry_run=True)
        print(msg)
        for sample in detail.get("sample", []):
            print("  将覆盖：%s" % sample)
        if detail.get("preserved"):
            print("  保留不动：%s" % "、".join(detail["preserved"][:10]))
        return 0 if ok else 1
    if not opts.get("yes") and sys.stdin.isatty():
        yn = _ask("现在更新到 v%s 吗？配置/记忆/数据会保留。(y/N)：" % info["latest"]).lower()
        if yn not in ("y", "yes"):
            print("先不更新。想看会改什么：olaagent update --dry-run")
            return 0
    ok, msg, detail = apply_update()
    print(msg)
    return 0 if ok else 1


def _backup_targets():
    targets = []
    for name in ["config.json", "identity.md", "owner.md", "memory.md"]:
        p = APP_HOME / name
        if p.exists():
            targets.append(p)
    for dirname in ["abilities", "data"]:
        d = APP_HOME / dirname
        if d.exists():
            targets.extend(sorted(x for x in d.rglob("*") if x.is_file()
                                  and "__pycache__" not in str(x)))
    return targets


def cmd_backup(args):
    ensure_dirs()
    sub = args[0] if args else "create"
    rest = args[1:]
    if sub == "create":
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = Path(rest[0]) if rest else WORKSPACE / ("olaagent-backup-%s.zip" % stamp)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in _backup_targets():
                z.write(p, str(p.relative_to(APP_HOME)))
        print("备份已创建：%s" % dest)
        return 0
    if sub in ("verify", "restore"):
        if not rest:
            print("用法：olaagent backup %s <备份zip路径>" % sub)
            return 1
        src = Path(rest[0])
        if not src.exists():
            print("备份文件不存在：%s" % src)
            return 1
        try:
            with zipfile.ZipFile(src) as z:
                bad = z.testzip()
                names = z.namelist()
                if sub == "verify":
                    if bad:
                        print("备份损坏，坏文件：%s" % bad)
                        return 1
                    print("备份完好，共 %d 个文件：%s" % (len(names), "、".join(names[:10])))
                    return 0
                for name in names:
                    target = (APP_HOME / name).resolve()
                    if APP_HOME.resolve() not in target.parents and target != APP_HOME.resolve():
                        print("跳过不安全路径：%s" % name)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(name))
            print("已从备份恢复 %d 个文件到 %s" % (len(names), APP_HOME))
            return 0
        except zipfile.BadZipFile:
            print("这不是有效的 zip 备份文件。")
            return 1
    print("backup 用法：olaagent backup create|verify|restore [路径]")
    return 1


def cmd_reset(args):
    if "--yes" not in args:
        print("reset 会把配置、会话、提醒恢复到初始状态（记忆文件会先备份）。")
        print("确认请运行：olaagent reset --yes")
        return 0
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = WORKSPACE / ("olaagent-before-reset-%s.zip" % stamp)
    cmd_backup(["create", str(backup)])
    save_config(dict(DEFAULT_CONFIG))
    for name in ["sessions.json", "reminders.json", "notifications.json"]:
        try:
            (DATA_DIR / name).unlink()
        except Exception:
            pass
    print("已重置配置与会话。重置前备份在：%s" % backup)
    print("重新配置：olaagent onboard")
    return 0


def cmd_uninstall(args):
    if "--yes" not in args:
        print("卸载 olaagent：")
        print("  Windows：运行安装目录里的 uninstall.ps1（会问是否保留记忆）")
        print("  macOS/Linux：删除 ~/.local/share/olaagent 与 ~/.local/bin/olaagent")
        print("  npm 安装的：npm uninstall -g olaagent")
        print("只清本机配置与数据（保留程序）：olaagent uninstall --yes")
        return 0
    for name in ["config.json"]:
        try:
            (APP_HOME / name).unlink()
        except Exception:
            pass
    if DATA_DIR.exists():
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    print("已清除本机配置与数据。程序文件还在，删掉安装目录即完全卸载。")
    return 0


def cmd_migrate(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    if sub == "list":
        print("可导入的来源：")
        print("  - markdown 记忆文件（.md）：追加进长期记忆")
        print("  - 通用 JSON 配置：合并已知配置键（provider/model/base_url 等）")
        print("用法：olaagent migrate plan <文件> 先看计划，olaagent migrate apply <文件> 执行")
        return 0
    if sub in ("plan", "apply"):
        if not rest:
            print("用法：olaagent migrate %s <文件路径>" % sub)
            return 1
        src = Path(rest[0]).expanduser()
        if not src.exists():
            print("文件不存在：%s" % src)
            return 1
        if src.suffix.lower() == ".md":
            text = src.read_text(encoding="utf-8", errors="replace")
            lines = [l for l in text.splitlines() if l.strip()]
            print("计划：把 %s 的 %d 行内容导入长期记忆 memory.md" % (src.name, len(lines)))
            if sub == "apply":
                append_memory("从 %s 导入的记忆：\n%s" % (src.name, text.strip()))
                print("已导入长期记忆。")
            return 0
        if src.suffix.lower() == ".json":
            try:
                data = json.loads(src.read_text(encoding="utf-8"))
            except Exception as e:
                print("JSON 看不懂：%s" % e)
                return 1
            if not isinstance(data, dict):
                print("JSON 要是一个对象。")
                return 1
            known = {k: v for k, v in data.items() if k in DEFAULT_CONFIG}
            print("计划：合并配置键 %s" % ("、".join(known.keys()) or "（无已知键）"))
            if sub == "apply" and known:
                cfg = load_config()
                cfg.update(known)
                save_config(cfg)
                print("已合并配置。")
            return 0
        print("只支持 .md 记忆与 .json 配置导入。")
        return 1
    print("migrate 用法：olaagent migrate list|plan|apply [文件]")
    return 1


# ================= 聊天 =================
def _one_shot(text, as_json=False, session_id="agent-main", image=None):
    result = start_chat(session_id, text, image=image)
    while result.get("status") == "pending_approval":
        # 一句话模式不弹窗：按策略已放行的不会到这里，到这里说明需要确认
        result = resolve_approval(result["approval_id"], False)
    if as_json:
        _print_json(result)
    else:
        for ev in result.get("tool_events", []):
            print("  [用了工具 %s]" % ev.get("tool", ""))
        print(result.get("reply", ""))
    return 0


def cmd_agent(args):
    pos, opts = _opts(args)
    text = str(opts.get("m") or opts.get("message") or " ".join(pos)).strip()
    image = None
    if opts.get("image"):
        import base64
        import mimetypes
        img_path = Path(str(opts["image"])).expanduser()
        if not img_path.exists():
            print("图片不存在：%s" % img_path)
            return 1
        mime = mimetypes.guess_type(str(img_path))[0] or "image/png"
        image = "data:%s;base64,%s" % (
            mime, base64.b64encode(img_path.read_bytes()).decode())
    if not text and not image:
        print('用法：olaagent agent -m "帮我写个计划" [--json] [--image 图片路径]')
        return 1
    return _one_shot(text, as_json=bool(opts.get("json")), image=image)


def cmd_resume(args):
    sessions = load_sessions()
    if not args:
        if not sessions:
            print("还没有对话记录。先运行 olaagent chat 聊几句。")
            return 0
        print("可恢复的对话：")
        for s in sorted(sessions.values(), key=lambda x: x.get("created_at", 0), reverse=True):
            print("  %s  %s（%d 条）" % (s["id"], s.get("title", "新对话"),
                                         len(s.get("messages", []))))
        print("恢复：olaagent resume <对话id>")
        return 0
    sid = args[0]
    if sid not in sessions:
        print("没有这个对话：%s（olaagent resume 看列表）" % sid)
        return 1
    for m in sessions[sid].get("messages", [])[-10:]:
        who = "你" if m["role"] == "user" else load_config()["name"]
        print("%s：%s" % (who, m["content"]))
    print("继续聊（输入「退出」结束）：")
    cfg = load_config()
    while True:
        try:
            text = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n%s 去休息了，下次见。" % cfg["name"])
            return 0
        if not text:
            continue
        if text in ("退出", "exit", "quit", "q", "再见"):
            return 0
        result = start_chat(sid, text)
        while result.get("status") == "pending_approval":
            print("%s 想运行命令：%s" % (cfg["name"], result.get("command", "")))
            yn = _ask("允许吗？(y/N)：").lower()
            result = resolve_approval(result["approval_id"], yn in ("y", "yes"))
        print("%s：%s\n" % (cfg["name"], result.get("reply", "")))


def cmd_message(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    if sub == "send":
        pos, opts = _opts(rest)
        text = " ".join(pos).strip()
        if not text:
            print('用法：olaagent message send "你好" [--channel feishu]')
            return 1
        channel = opts.get("channel")
        if channel:
            from ..channels.im import WEBHOOK_CHANNELS
            alias = {"feishu": "feishu_webhook"}
            channel = alias.get(channel, channel)
            if channel in WEBHOOK_CHANNELS:
                from ..tools.registry import execute_tool
                print(execute_tool("send_channel",
                                   {"channel": channel, "text": text}, load_config()))
                return 0
            print("不支持的发送通道：%s（可选 feishu/discord/wecom/dingtalk）" % channel)
            return 1
        return _one_shot(text, as_json=bool(opts.get("json")))
    if sub == "list":
        sessions = load_sessions()
        count = 0
        for s in sorted(sessions.values(), key=lambda x: x.get("created_at", 0), reverse=True):
            for m in s.get("messages", [])[-3:]:
                print("[%s] %s：%s" % (s.get("title", s["id"]), m["role"], m["content"][:120]))
                count += 1
        if not count:
            print("还没有消息记录。")
        return 0
    print("message 用法：olaagent message send|list")
    return 1


def cmd_attach(args):
    cfg = load_config()
    print("接入信息（把 olaagent 接到别的工具/客户端时用）：")
    print("  仪表盘：%s" % dashboard_url())
    print("  健康检查：%s/api/health" % dashboard_url())
    print("  状态接口：%s/api/status" % dashboard_url())
    print("  MCP 服务端（stdio）：olaagent mcp serve")
    print("  MCP 客户端配置示例：")
    _print_json({"mcpServers": {"olaagent": {
        "command": "olaagent", "args": ["mcp", "serve"]}}})
    print("  当前大脑：%s · %s" % (provider_by_id(cfg.get("provider"))["label"], cfg["model"]))
    return 0


# ================= 服务 =================
def cmd_gateway_full(args):
    sub = args[0] if args else "status"
    rest = args[1:]
    if sub in ("start", "stop", "status", "restart"):
        return cmd_gateway(args)
    if sub == "run":
        from ..channels.web import serve
        print("前台运行本地服务（Ctrl+C 停止），仪表盘：%s" % dashboard_url())
        serve()
        return 0
    if sub in ("install", "uninstall"):
        return _gateway_autostart(sub)
    if sub in ("health", "probe"):
        ok = health_ok()
        print("服务健康：%s（%s）" % ("正常" if ok else "没在运行或不健康", dashboard_url()))
        if sub == "probe":
            for line in summary_lines():
                print(line)
        return 0 if ok else 1
    if sub == "call":
        method = rest[0] if rest else "health"
        if method == "health":
            print(json.dumps({"ok": health_ok(), "url": dashboard_url()}, ensure_ascii=False))
            return 0
        if method == "status":
            from ..channels.web import build_status
            _print_json(build_status(refresh_update=False))
            return 0
        if method == "chat":
            text = " ".join(rest[1:]).strip()
            if not text:
                print('用法：olaagent gateway call chat "你好"')
                return 1
            return _one_shot(text, as_json=True)
        print("gateway call 支持：health / status / chat <话>")
        return 1
    if sub == "discover":
        print("本地服务发现：")
        print("  仪表盘：%s" % dashboard_url())
        print("  健康检查：%s/api/health" % dashboard_url())
        print("  状态接口：%s/api/status" % dashboard_url())
        print("  服务状态：%s" % ("运行中" if service_running() else "没有运行"))
        return 0
    if sub == "auth-token":
        data = _data("system.json", {})
        if rest and rest[0] == "rotate":
            data["auth_token"] = uuid.uuid4().hex
            _save_data("system.json", data)
            print("已生成新令牌。")
        if not data.get("auth_token"):
            data["auth_token"] = uuid.uuid4().hex
            _save_data("system.json", data)
        print("本地服务令牌：%s" % data["auth_token"])
        print("（只存本机 data/system.json，不要发给别人）")
        return 0
    if sub == "usage-cost":
        return cmd_usage([])
    print("gateway 用法：olaagent gateway run|install|uninstall|start|stop|restart|"
          "status|health|probe|call|discover|auth-token|usage-cost")
    return 1


def _gateway_autostart(action):
    home = Path.home()
    if sys.platform.startswith("win"):
        if action == "install":
            cmd = ('schtasks /Create /TN "olaagent" /SC ONLOGON /TR '
                   '"\\"%s\\" gateway start" /F' % (APP_HOME / "olaagent.cmd"))
            print("Windows 开机自启（任务计划程序）：")
            print("  " + cmd)
            try:
                r = subprocess.run(cmd, shell=True, capture_output=True, timeout=20)
                print("已创建开机自启任务。" if r.returncode == 0
                      else "创建失败，可手动在任务计划程序里添加上面这条。")
                return 0 if r.returncode == 0 else 1
            except Exception as e:
                print("创建失败：%s" % e)
                return 1
        r = subprocess.run('schtasks /Delete /TN "olaagent" /F',
                           shell=True, capture_output=True, timeout=20)
        print("已删除开机自启任务。" if r.returncode == 0 else "没有找到开机自启任务。")
        return 0
    if sys.platform == "darwin":
        plist = home / "Library" / "LaunchAgents" / "com.ola.olaagent.plist"
        if action == "install":
            plist.parent.mkdir(parents=True, exist_ok=True)
            plist.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<plist version="1.0"><dict>'
                '<key>Label</key><string>com.ola.olaagent</string>'
                '<key>ProgramArguments</key><array>'
                '<string>%s</string><string>gateway</string><string>start</string>'
                '</array><key>RunAtLoad</key><true/></dict></plist>\n'
                % (home / ".local" / "bin" / "olaagent"), encoding="utf-8")
            print("已写入开机自启：%s" % plist)
            return 0
        try:
            plist.unlink()
            print("已删除开机自启。")
        except Exception:
            print("没有开机自启文件。")
        return 0
    unit = home / ".config" / "systemd" / "user" / "olaagent.service"
    if action == "install":
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(
            "[Unit]\nDescription=olaagent\n[Service]\n"
            "ExecStart=%s gateway start\nRestart=on-failure\n"
            "[Install]\nWantedBy=default.target\n" % (home / ".local" / "bin" / "olaagent"),
            encoding="utf-8")
        print("已写入 systemd 用户服务：%s" % unit)
        print("启用：systemctl --user enable --now olaagent")
        return 0
    try:
        unit.unlink()
        print("已删除 systemd 用户服务文件。")
    except Exception:
        print("没有 systemd 用户服务文件。")
    return 0


def cmd_status_full(args):
    pos, opts = _opts(args)
    if opts.get("json"):
        from ..channels.web import build_status
        st = build_status(refresh_update=False)
        st["service_running"] = bool(service_running())
        _print_json(st)
        return 0
    rc = cmd_status()
    if opts.get("all") or opts.get("deep"):
        print("")
        cmd_channels()
        print("")
        cmd_models()
    if opts.get("usage") or opts.get("deep"):
        cmd_gateway_full(["usage-cost"])
    return rc


def cmd_health(args):
    ok = health_ok()
    print("健康状态：%s" % ("正常" if ok else "服务没有运行（olaagent gateway start 启动）"))
    return 0 if ok else 1


def cmd_logs_full(args):
    pos, opts = _opts(args)
    if opts.get("json"):
        from .gateway import LOG_FILE
        lines = []
        if LOG_FILE.exists():
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        n = int(opts.get("limit") or 50)
        _print_json({"log_file": str(LOG_FILE), "lines": lines[-n:]})
        return 0
    if opts.get("follow"):
        from .gateway import LOG_FILE
        print("跟随日志（Ctrl+C 退出）：%s" % LOG_FILE)
        seen = 0
        try:
            while True:
                if LOG_FILE.exists():
                    lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
                    for line in lines[seen:]:
                        print(line)
                    seen = len(lines)
                time.sleep(1)
        except KeyboardInterrupt:
            return 0
    limit = opts.get("limit")
    return cmd_logs([str(limit)] if limit else pos)


def cmd_system(args):
    sub = args[0] if args else "presence"
    rest = args[1:]
    data = _data("system.json", {})
    if sub == "heartbeat":
        action = rest[0] if rest else "last"
        if action == "enable":
            data["heartbeat_enabled"] = True
            _save_data("system.json", data)
            print("心跳已开启。")
        elif action == "disable":
            data["heartbeat_enabled"] = False
            _save_data("system.json", data)
            print("心跳已关闭。")
        elif action in ("run", "check"):
            return run_heartbeat()
        else:
            print("心跳：%s，上次：%s" % (
                "开启" if data.get("heartbeat_enabled", True) else "关闭",
                data.get("last_heartbeat") or "（还没有）"))
            print("立即检查一次：olaagent system heartbeat run")
        return 0
    if sub == "event":
        text = " ".join(rest).strip() or "手动事件"
        events = data.get("events") or []
        events.append({"text": text, "ts": time.time()})
        data["events"] = events[-100:]
        data["last_heartbeat"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _save_data("system.json", data)
        print("已记录系统事件：%s" % text)
        return 0
    if sub == "presence":
        cfg = load_config()
        print("%s 在线状态：%s" % (cfg["name"],
              "服务运行中" if service_running() else "服务没有运行"))
        print("仪表盘：%s" % dashboard_url())
        return 0
    print("system 用法：olaagent system heartbeat last|enable|disable|run / event <话> / presence")
    return 1


def cmd_triage(args):
    ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = WORKSPACE / ("olaagent-triage-%s.zip" % stamp)
    cfg = load_config()
    masked = dict(cfg)
    for k in SECRET_CONFIG_KEYS:
        masked[k] = mask_secret(str(masked.get(k, "")))
    from ..channels.web import build_status
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("status.json", json.dumps(build_status(refresh_update=False), ensure_ascii=False, indent=2))
        z.writestr("config-masked.json", json.dumps(masked, ensure_ascii=False, indent=2))
        from .gateway import LOG_FILE
        if LOG_FILE.exists():
            z.write(LOG_FILE, "olaagent.log")
        z.writestr("README.txt", "olaagent 诊断包（配置已掩码，不含 Key 明文）\n")
    print("诊断包已生成：%s" % dest)
    return 0


# ================= 通道与设备 =================
_CHANNEL_GUIDE = {
    "feishu_webhook": ("飞书群机器人 webhook",
        "飞书群 → 设置 → 群机器人 → 添加自定义机器人，复制 webhook 地址。"),
    "feishu_bot": ("飞书机器人（接收+回复）",
        "飞书开放平台 open.feishu.cn 建企业自建应用，拿 App ID/Secret，"
        "开机器人能力与 im.message.receive_v1 事件订阅。"),
    "telegram": ("Telegram 机器人",
        "在 Telegram 找 @BotFather，发 /newbot 按提示建机器人，拿到 Bot Token。"),
    "discord": ("Discord（Bot 网关接收 + webhook 发送）",
        "Discord 开发者后台建应用与 Bot，拿 Bot Token 并开启 Message Content Intent；"
        "webhook 在频道设置 → 整合里建。"),
    "wecom": ("企业微信群机器人",
        "企业微信群 → 群设置 → 群机器人 → 添加，复制 webhook 地址。"),
    "dingtalk": ("钉钉群机器人",
        "钉钉群 → 群设置 → 智能群助手 → 添加机器人（自定义），复制 webhook，"
        "安全设置选加签时把密钥也填上。"),
    "whatsapp": ("WhatsApp（资质限制）", "需 WhatsApp Business 账号、号码与模板审核；替代方案：飞书/企业微信/Telegram。"),
    "wechat": ("微信（资质限制）", "个人微信无官方机器人接口；替代方案：飞书/企业微信/Telegram。"),
}


def _channel_wizard(cfg, channel=None):
    """channels add 交互式中文向导：选通道→看开通说明→填凭证（掩码）→测连接。"""
    from .prompts import _choose
    if channel is None:
        ids = [c["id"] for c in CHANNELS if c["id"] not in ("web", "terminal")]
        labels = [channel_label(c) for c in ids]
        channel = ids[_choose("选要配置的通道：", labels, 1)]
    title, guide = _CHANNEL_GUIDE.get(channel, (channel_label(channel), ""))
    print("\n配置%s" % title)
    print("开通方法：%s" % guide)
    print("详细分步说明见 docs/channels.md（凭证只存本机，输入时不显示）\n")
    fields = {
        "feishu_webhook": [("feishu_webhook", "粘贴飞书群 webhook 地址", True)],
        "feishu_bot": [("feishu_app_id", "App ID", False),
                       ("feishu_app_secret", "App Secret", True),
                       ("feishu_verification_token", "Verification Token（没设可回车跳过）", True),
                       ("feishu_encrypt_key", "Encrypt Key（开了事件加密才填，可回车跳过）", True)],
        "telegram": [("telegram_bot_token", "粘贴 Bot Token", True)],
        "discord": [("discord_webhook", "粘贴 Discord Webhook URL", True),
                    ("discord_bot_token", "Bot Token（Gateway 长连接接收，可回车跳过）", True)],
        "wecom": [("wecom_webhook", "粘贴企业微信群 webhook 地址", True)],
        "dingtalk": [("dingtalk_webhook", "粘贴钉钉群 webhook 地址", True),
                     ("dingtalk_secret", "加签密钥（没开加签可回车跳过）", True)],
        "whatsapp": [("whatsapp_token", "粘贴 WhatsApp token", True)],
        "wechat": [("wechat_app_id", "App ID", False),
                   ("wechat_app_secret", "App Secret", True)],
    }.get(channel, [])
    for key, label, secret in fields:
        hint = "（回车保留已有）" if cfg.get(key) else "（回车跳过）"
        value = _ask_secret("  %s%s：" % (label, hint)) if secret else _ask(
            "  %s%s：" % (label, hint))
        if value:
            cfg[key] = value
    if channel not in cfg["channels"]:
        cfg["channels"].append(channel)
    save_config(cfg)
    print("已保存，通道已开启：%s" % channel_label(channel))
    yn = _ask("现在测一下这个通道吗？(y/N)：").lower()
    if yn in ("y", "yes"):
        return cmd_channels_full(["doctor", "--test"])
    print("之后随时体检：olaagent channels doctor --test")
    return 0


def cmd_channels_full(args):
    if not args:
        return cmd_channels()
    sub, rest = args[0], args[1:]
    cfg = load_config()
    if sub in ("list", "status"):
        return cmd_channels()
    if sub == "add":
        if not rest:
            return _channel_wizard(cfg)
        if rest[0] not in [c["id"] for c in CHANNELS]:
            print("可加的通道：%s" % "、".join(c["id"] for c in CHANNELS))
            print("不带名字运行 olaagent channels add 进入中文配置向导。")
            return 1
        channel = rest[0]
        if "--wizard" in rest or sys.stdin.isatty():
            return _channel_wizard(cfg, channel)
        if channel not in cfg["channels"]:
            cfg["channels"].append(channel)
            save_config(cfg)
        print("通道已开启：%s" % channel_label(channel))
        print("配置凭证：olaagent channels add %s --wizard；体检：olaagent channels doctor"
              % channel)
        return 0
    if sub == "doctor":
        from ..channels.im import channel_doctor
        rows = channel_doctor(cfg, send_test="--test" in rest)
        print("通道体检（%s）：" % ("含真发测试" if "--test" in rest else "只查配置，--test 真发验证"))
        bad = 0
        for cid, ok, note in rows:
            print("  %s %s（%s）：%s" % ("[好]" if ok else "[注意]",
                  channel_label(cid), cid, note))
            bad += 0 if ok else 1
        print("开通步骤见 docs/channels.md" if bad else "通道都正常。")
        return 0 if not bad else 1
    if sub == "pair":
        if len(rest) >= 2 and rest[0] == "telegram":
            from ..channels.im import telegram_pair_approve
            ok, msg = telegram_pair_approve(rest[1])
            print(msg)
            return 0 if ok else 1
        print("用法：olaagent channels pair telegram <配对码>")
        return 1
    if sub == "test":
        channel = rest[0] if rest else ""
        from ..channels.im import WEBHOOK_CHANNELS, webhook_send
        if channel in WEBHOOK_CHANNELS:
            key = WEBHOOK_CHANNELS[channel]["config_key"]
            if not cfg.get(key):
                print("%s还没填 webhook 地址，先运行 olaagent channels add %s --wizard"
                      % (channel_label(channel), channel))
                return 1
            try:
                resp = webhook_send(channel, cfg,
                                    "olaagent 通道测试：能看到这条说明通道通了。")
                print("测试消息已发送到%s，响应：%s"
                      % (channel_label(channel), str(resp)[:200]))
                return 0
            except Exception as e:
                from ..core.errors import friendly_channel
                print(friendly_channel(channel_label(channel), e))
                return 1
        print("可测试的 webhook 通道：%s" % "、".join(WEBHOOK_CHANNELS))
        return 1
    if sub == "remove":
        if not rest:
            print("用法：olaagent channels remove <通道id>")
            return 1
        cfg["channels"] = [c for c in cfg["channels"] if c != rest[0]] or ["web"]
        if cfg.get("channel") == rest[0]:
            cfg["channel"] = cfg["channels"][0]
        save_config(cfg)
        print("通道已关闭：%s" % channel_label(rest[0]))
        return 0
    if sub == "login":
        channel = rest[0] if rest else "feishu_bot"
        if channel == "feishu_bot":
            app_id = _ask("飞书机器人 App ID（回车保留已有）：")
            if app_id:
                cfg["feishu_app_id"] = app_id
            secret = _ask_secret("飞书机器人 App Secret（不显示，回车保留已有）：")
            if secret:
                cfg["feishu_app_secret"] = secret
            if "feishu_bot" not in cfg["channels"]:
                cfg["channels"].append("feishu_bot")
            save_config(cfg)
            print("飞书机器人凭证已存本机。事件订阅地址：/channels/feishu/event（需公网可达或内网穿透）。")
            return 0
        if channel == "telegram":
            token = _ask_secret("Telegram Bot Token（不显示，回车保留已有）：")
            if token:
                cfg["telegram_bot_token"] = token
            if "telegram" not in cfg["channels"]:
                cfg["channels"].append("telegram")
            save_config(cfg)
            print("Telegram 凭证已存本机，服务运行时自动长轮询收消息。")
            return 0
        if channel == "discord":
            token = _ask_secret("Discord Bot Token（回车保留已有）：")
            if token:
                cfg["discord_bot_token"] = token
            hook = _ask("Discord webhook 地址（回车保留已有/跳过）：")
            if hook:
                cfg["discord_webhook"] = hook
            if "discord" not in cfg["channels"]:
                cfg["channels"].append("discord")
            save_config(cfg)
            print("Discord 凭证已加密存本机，服务运行时 Gateway 长连接接收"
                  "（记得开启 Message Content Intent）。")
            return 0
        if channel in ("wecom", "dingtalk"):
            hook = _ask("%s webhook 地址（回车保留已有）：" % channel_label(channel))
            if hook:
                cfg[channel + "_webhook"] = hook
            if channel == "dingtalk":
                secret = _ask_secret("钉钉加签 Secret（回车保留已有/跳过）：")
                if secret:
                    cfg["dingtalk_secret"] = secret
            if channel not in cfg["channels"]:
                cfg["channels"].append(channel)
            save_config(cfg)
            print("%s webhook 已加密存本机。" % channel_label(channel))
            return 0
        from ..channels.im import PLUGIN_CHANNELS
        if channel in PLUGIN_CHANNELS:
            info = PLUGIN_CHANNELS[channel]
            token = _ask_secret("%s 凭证（不显示，回车保留已有）：" % info["label"])
            if token:
                cfg[info["config_key"]] = token
            if channel not in cfg["channels"]:
                cfg["channels"].append(channel)
            save_config(cfg)
            print("%s：%s" % (info["label"], info["status"]))
            return 0
        print("通道 %s 不需要登录。" % channel_label(channel))
        return 0
    if sub == "logout":
        channel = rest[0] if rest else "feishu_bot"
        if channel == "feishu_bot":
            cfg["feishu_app_id"] = ""
            cfg["feishu_app_secret"] = ""
        elif channel == "feishu_webhook":
            cfg["feishu_webhook"] = ""
        elif channel == "telegram":
            cfg["telegram_bot_token"] = ""
        elif channel in ("discord", "wecom", "dingtalk"):
            from ..channels.im import WEBHOOK_CHANNELS
            cfg[WEBHOOK_CHANNELS[channel]["config_key"]] = ""
            if channel == "dingtalk":
                cfg["dingtalk_secret"] = ""
            if channel == "discord":
                cfg["discord_bot_token"] = ""
        elif channel in ("whatsapp", "wechat"):
            from ..channels.im import PLUGIN_CHANNELS
            cfg[PLUGIN_CHANNELS[channel]["config_key"]] = ""
        save_config(cfg)
        print("已清除 %s 的凭证。" % channel_label(channel))
        return 0
    if sub == "logs":
        return cmd_logs(rest)
    if sub == "capabilities":
        caps = {
            "web": ["聊天", "仪表盘", "设置", "提醒通知"],
            "terminal": ["聊天", "命令确认"],
            "feishu_webhook": ["往飞书群发消息"],
            "feishu_bot": ["事件回调接收（含加密事件）", "群聊话题回复",
                           "卡片按钮", "发图片/文件", "应用 API 回复"],
            "telegram": ["Bot API 长轮询接收", "按钮回调", "图片/文件消息",
                         "命令菜单", "配对白名单"],
            "discord": ["Bot Gateway 长连接接收", "频道/用户白名单",
                        "webhook 往频道发消息"],
            "wecom": ["webhook 往企业微信群发消息（接收需企业应用回调资质）"],
            "dingtalk": ["webhook 往钉钉群发消息（支持加签；接收需企业应用回调资质）"],
            "whatsapp": ["需 Business 账号/号码/模板审核；替代：飞书/企业微信/Telegram"],
            "wechat": ["个人微信无官方机器人接口；替代：飞书/企业微信/Telegram"],
        }
        for ch in CHANNELS:
            print("%s（%s）：%s" % (ch["label"], ch["id"], "、".join(caps[ch["id"]])))
        return 0
    if sub == "resolve":
        name = " ".join(rest).strip()
        for ch in CHANNELS:
            if name in (ch["id"], ch["label"]) or name in ch["label"]:
                print("%s -> %s" % (name, ch["id"]))
                return 0
        print("没找到这个通道：%s" % name)
        return 1
    if sub == "dead-letters":
        data = _data("dead_letters.json", {"items": []})
        items = data.get("items") or []
        if not items:
            print("没有投递失败的消息。")
        for item in items:
            print("- %s" % json.dumps(item, ensure_ascii=False))
        return 0
    print("channels 用法：olaagent channels add|remove|list|status|login|logout|logs|"
          "capabilities|resolve|dead-letters|doctor|pair|test")
    return 1


def _devices_data():
    data = _data("devices.json", {"devices": [], "pairing": []})
    if not data.get("devices"):
        data["devices"] = [{"id": "local", "name": "这台电脑", "status": "approved",
                            "token": uuid.uuid4().hex[:16]}]
    return data


def cmd_pairing(args):
    sub = args[0] if args else "list"
    data = _devices_data()
    if sub == "list":
        pending = [p for p in data.get("pairing", []) if p.get("status") == "pending"]
        if not pending:
            print("没有待配对的设备。用 olaagent qr 生成配对码。")
        for p in pending:
            print("  配对码 %s（%s）" % (p["code"], p.get("name", "新设备")))
        return 0
    if sub == "approve":
        if len(args) < 2:
            print("用法：olaagent pairing approve <配对码>")
            return 1
        code = args[1]
        for p in data.get("pairing", []):
            if p.get("code") == code and p.get("status") == "pending":
                p["status"] = "approved"
                data["devices"].append({"id": uuid.uuid4().hex[:8],
                                         "name": p.get("name", "新设备"),
                                         "status": "approved",
                                         "token": uuid.uuid4().hex[:16]})
                _save_data("devices.json", data)
                print("配对已批准：%s" % p.get("name", "新设备"))
                return 0
        print("没有这个待配对码：%s" % code)
        return 1
    print("pairing 用法：olaagent pairing list|approve <配对码>")
    return 1


def cmd_qr(args):
    data = _devices_data()
    code = uuid.uuid4().hex[:6].upper()
    data.setdefault("pairing", []).append(
        {"code": code, "name": "新设备", "status": "pending", "ts": time.time()})
    _save_data("devices.json", data)
    print("配对信息（在新设备上输入配对码，或扫码打开仪表盘）：")
    print("  仪表盘：%s" % dashboard_url())
    print("  配对码：%s" % code)
    # ASCII 方块码（由配对码哈希生成图案，方便终端里看）
    seed = sum(ord(c) for c in code)
    for row in range(9):
        line = "  "
        for col in range(18):
            line += "██" if ((seed >> ((row * 18 + col) % 24)) & 1) else "  "
        print(line)
    print("批准配对：olaagent pairing approve %s" % code)
    return 0


def cmd_devices(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    data = _devices_data()
    if sub == "list":
        for d in data["devices"]:
            print("  %s  %s（%s）" % (d["id"], d["name"], d["status"]))
        return 0
    if sub in ("approve", "reject", "revoke", "rotate"):
        if not rest:
            print("用法：olaagent devices %s <设备id>" % sub)
            return 1
        for d in data["devices"]:
            if d["id"] == rest[0]:
                if sub == "approve":
                    d["status"] = "approved"
                elif sub == "reject":
                    d["status"] = "rejected"
                elif sub == "revoke":
                    d["status"] = "revoked"
                    d["token"] = ""
                elif sub == "rotate":
                    d["token"] = uuid.uuid4().hex[:16]
                    print("新令牌：%s" % d["token"])
                _save_data("devices.json", data)
                print("设备 %s 已%s。" % (d["name"],
                      {"approve": "批准", "reject": "拒绝", "revoke": "吊销",
                       "rotate": "轮换令牌"}[sub]))
                return 0
        print("没有这个设备：%s（olaagent devices list 看列表）" % rest[0])
        return 1
    print("devices 用法：olaagent devices list|approve|reject|revoke|rotate")
    return 1


def cmd_nodes(args):
    data = _devices_data()
    print("节点列表：")
    print("  local  这台电脑（%s）" % ("服务运行中" if service_running() else "服务未运行"))
    for d in data["devices"]:
        if d["id"] != "local":
            print("  %s  %s（%s）" % (d["id"], d["name"], d["status"]))
    return 0


def cmd_node(args):
    sub = args[0] if args else "list"
    if sub == "list":
        return cmd_nodes(args)
    if sub == "run":
        text = " ".join(args[1:]).strip()
        if not text:
            print('用法：olaagent node run "帮我看看现在几点"')
            return 1
        return _one_shot(text)
    print("node 用法：olaagent node list|run <话>")
    return 1


def cmd_directory(args):
    cfg = load_config()
    print("目录（通道 / 智能体 / 设备）：")
    for ch in CHANNELS:
        print("  [通道] %s（%s）%s" % (ch["label"], ch["id"],
              " 已开启" if ch["id"] in cfg.get("channels", []) else ""))
    for a in _agents_data()["agents"]:
        print("  [智能体] %s（%s）" % (a["name"], a["id"]))
    for d in _devices_data()["devices"]:
        print("  [设备] %s（%s，%s）" % (d["name"], d["id"], d["status"]))
    return 0


# ================= 模型与记忆 =================
def _models_data():
    return _data("models.json", {"fallbacks": [], "aliases": {}})


def cmd_models_full(args):
    if not args:
        return cmd_models()
    sub, rest = args[0], args[1:]
    cfg = load_config()
    data = _models_data()
    if sub == "list":
        return cmd_models(rest[0] if rest else "")
    if sub == "status":
        prov = provider_by_id(cfg.get("provider"))
        print("当前大脑：%s · 模型 %s" % (prov["label"], cfg["model"]))
        print("接口：%s" % cfg["base_url"])
        print("Key：%s" % ("已填（" + mask_secret(cfg["api_key"]) + "）"
                           if cfg.get("api_key") else "未填"))
        print("备用模型：%s" % ("、".join(data.get("fallbacks") or []) or "（无）"))
        return 0
    if sub == "set":
        if not rest:
            print("用法：olaagent models set <模型名>")
            return 1
        model = data.get("aliases", {}).get(rest[0], rest[0])
        cfg["model"] = model
        save_config(cfg)
        print("模型已切换为：%s" % model)
        return 0
    if sub == "fallbacks":
        if rest and rest[0] == "add" and len(rest) > 1:
            data.setdefault("fallbacks", []).append(rest[1])
            _save_data("models.json", data)
            print("备用模型已添加：%s" % rest[1])
        elif rest and rest[0] in ("remove", "rm") and len(rest) > 1:
            data["fallbacks"] = [x for x in data.get("fallbacks", []) if x != rest[1]]
            _save_data("models.json", data)
            print("备用模型已移除：%s" % rest[1])
        else:
            print("备用模型：%s" % ("、".join(data.get("fallbacks") or []) or "（无）"))
            print("添加：olaagent models fallbacks add <模型名>")
        return 0
    if sub == "aliases":
        if rest and rest[0] == "set" and len(rest) > 2:
            data.setdefault("aliases", {})[rest[1]] = rest[2]
            _save_data("models.json", data)
            print("别名已设置：%s -> %s" % (rest[1], rest[2]))
        else:
            aliases = data.get("aliases") or {}
            if not aliases:
                print("还没有模型别名。设置：olaagent models aliases set 快 deepseek-chat")
            for k, v in aliases.items():
                print("  %s -> %s" % (k, v))
        return 0
    if sub == "auth":
        prov = provider_by_id(cfg.get("provider"))
        print("大脑鉴权：%s" % prov["label"])
        print("Key：%s" % ("已填（" + mask_secret(cfg["api_key"]) + "，只存本机）"
                           if cfg.get("api_key") else "未填，运行 olaagent onboard"))
        return 0
    if sub == "scan":
        print("服务商清单（共 %d 家，olaagent setup 选择）：" % len(PROVIDERS))
        for prov in PROVIDERS:
            print("  %s（%s）：%s" % (prov["label"], prov["id"],
                  "、".join(prov["models"]) or "自定义模型"))
        print("\n探测连通性（当前服务商 + 全部本地服务；--all 探测全部）：")
        targets = [provider_by_id(cfg.get("provider"))]
        for prov in PROVIDERS:
            if prov.get("group") == "本地/自托管" and prov not in targets:
                targets.append(prov)
        if "--all" in rest:
            targets = list(PROVIDERS)
        for prov in targets:
            probe = dict(cfg)
            probe["provider"] = prov["id"]
            if prov["base_url"]:
                probe["base_url"] = prov["base_url"]
            if prov["id"] != cfg.get("provider"):
                probe["api_key"] = cfg.get("api_key") if prov["id"] == "custom" else ""
            if not probe.get("base_url"):
                print("  %s：自定义接口，未填写地址，跳过" % prov["label"])
                continue
            ok, msg = test_connection(probe)
            print("  %s：%s" % (prov["label"], msg))
        return 0
    print("models 用法：olaagent models list|status|set|fallbacks|aliases|auth|scan")
    return 1


def _agents_data():
    data = _data("agents.json", {"agents": []})
    if not data.get("agents"):
        cfg = load_config()
        data["agents"] = [{"id": "main", "name": cfg["name"],
                           "identity": "identity.md", "bindings": []}]
    return data


def cmd_agents(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    data = _agents_data()
    agents = data["agents"]
    if sub == "list":
        for a in agents:
            print("  %s  %s（绑定：%s；模型：%s；thinking：%s）" % (
                  a["id"], a["name"],
                  "、".join(a.get("bindings") or []) or "无",
                  a.get("model") or "跟随全局", a.get("thinking") or "跟随全局"))
        return 0
    if sub == "add":
        if not rest:
            print("用法：olaagent agents add <名字>")
            return 1
        name = rest[0]
        aid = uuid.uuid4().hex[:8]
        agents.append({"id": aid, "name": name, "identity": "identity.md", "bindings": []})
        _save_data("agents.json", data)
        # 隔离目录：各自的记忆/配置/本事（profiles/agent-<id>）
        home = APP_HOME / "profiles" / ("agent-" + aid)
        for d in (home, home / "abilities", home / "workspace", home / "data"):
            d.mkdir(parents=True, exist_ok=True)
        cfg = load_config()
        cfg["name"] = name
        (home / "config.json").write_text(
            json.dumps(encrypted_config_copy(cfg), ensure_ascii=False, indent=2),
            encoding="utf-8")
        for fname, template in [
                ("identity.md", "# 我是谁\n\n我是 {{AGENT_NAME}}，你的智能体。\n"),
                ("owner.md", "# 我的主人\n\n- 名字：（填你的名字）\n"),
                ("memory.md", "# 长期记忆\n\n这里记重要的事情。\n")]:
            if not (home / fname).exists():
                (home / fname).write_text(template, encoding="utf-8")
        print("智能体已添加：%s（%s），隔离目录 %s" % (name, aid, home))
        print("和它聊天：olaagent --agent %s chat" % aid)
        return 0
    if sub in ("delete", "remove", "rm"):
        if not rest or rest[0] == "main":
            print("主智能体不能删。用法：olaagent agents delete <id>")
            return 1
        data["agents"] = [a for a in agents if a["id"] != rest[0]]
        _save_data("agents.json", data)
        print("智能体已删除：%s" % rest[0])
        return 0
    if sub in ("bind", "unbind"):
        if len(rest) < 2:
            print("用法：olaagent agents %s <智能体id> <绑定>，如 telegram:12345 或 feishu_bot" % sub)
            return 1
        for a in agents:
            if a["id"] == rest[0]:
                bindings = a.setdefault("bindings", [])
                if sub == "bind" and rest[1] not in bindings:
                    bindings.append(rest[1])
                if sub == "unbind":
                    a["bindings"] = [b for b in bindings if b != rest[1]]
                _save_data("agents.json", data)
                print("已%s：%s <-> %s" % ("绑定" if sub == "bind" else "解绑",
                                           a["name"], rest[1]))
                return 0
        print("没有这个智能体：%s" % rest[0])
        return 1
    if sub == "bindings":
        for a in agents:
            print("  %s：%s" % (a["name"], "、".join(a.get("bindings") or []) or "（无绑定）"))
        return 0
    if sub == "set-identity":
        if len(rest) < 2:
            print("用法：olaagent agents set-identity <智能体id> <新名字>")
            return 1
        for a in agents:
            if a["id"] == rest[0]:
                a["name"] = rest[1][:40]
                _save_data("agents.json", data)
                if rest[0] == "main":
                    cfg = load_config()
                    cfg["name"] = a["name"]
                    save_config(cfg)
                print("智能体名字已改为：%s" % a["name"])
                return 0
        print("没有这个智能体：%s" % rest[0])
        return 1
    if sub == "set-model":
        if len(rest) < 2:
            print("用法：olaagent agents set-model <智能体id> <模型> [--provider 服务商] [--thinking off|low|medium|high|auto]")
            return 1
        pos, opts = _opts(rest[1:])
        from ..core.tasks import save_agent_config
        item = save_agent_config(
            rest[0], model=pos[0] if pos else None,
            provider=str(opts.get("provider") or "") or None,
            thinking=str(opts.get("thinking") or "") or None)
        print("智能体模型已设置：%s -> %s（thinking %s）" % (
            item["id"], item.get("model"), item.get("thinking") or "跟随全局"))
        return 0
    if sub == "collect":
        from ..core.tasks import collect_subagents
        result = collect_subagents(rest or None)
        print(result["summary"])
        print("汇总：完成 %d / 失败 %d / 进行中 %d" % (
            result["done"], result["failed"], result["running"]))
        return 0
    if sub == "route":
        if len(rest) < 2:
            print("用法：olaagent agents route <通道> <外部id> [消息]")
            print("绑定格式：telegram:12345、feishu_bot、discord:频道id；消息也可 @智能体名 开头临时路由")
            return 1
        from ..core.tasks import route_agent
        agent_id, routed = route_agent(rest[0], rest[1], " ".join(rest[2:]))
        print("路由到智能体：%s；消息：%s" % (agent_id, routed))
        return 0
    if sub == "spawn":
        pos, opts = _opts(rest)
        task = " ".join(pos).strip()
        if not task:
            print("用法：olaagent agents spawn <任务> [--hidden] [--model 模型] [--thinking high] [--agent id]")
            return 1
        from ..core.tasks import spawn_subagent
        item = spawn_subagent(
            task, agent_id=str(opts.get("agent") or "main"),
            visibility="hidden" if opts.get("hidden") else "visible",
            model=str(opts.get("model") or ""),
            provider=str(opts.get("provider") or ""),
            thinking=str(opts.get("thinking") or ""))
        print("子代理已后台开始：%s（%s）" % (item["title"], item["id"]))
        print("看进度：olaagent agents tasks；取消：olaagent agents cancel %s" % item["id"])
        return 0
    if sub == "tasks":
        from ..core.tasks import list_subagents
        items = list_subagents()
        if not items:
            print("还没有子代理任务。派一个：olaagent agents spawn <任务>")
        for item in items:
            print("  %s [%s %s%%] %s" % (item["id"], item["status"],
                  item.get("progress", 0), item["title"]))
            if item.get("result"):
                print("    结果：%s" % item["result"][:200])
        return 0
    if sub == "cancel":
        if not rest:
            print("用法：olaagent agents cancel <子代理id>")
            return 1
        from ..core.tasks import cancel_subagent
        item = cancel_subagent(rest[0])
        print("已请求取消：%s" % rest[0] if item else "没找到子代理：%s" % rest[0])
        return 0 if item else 1
    if sub == "goals":
        from ..core.tasks import create_goal, delete_goal, list_goals, update_goal
        action = rest[0] if rest else "list"
        if action == "add":
            title = " ".join(rest[1:]).strip()
            if not title:
                print("用法：olaagent agents goals add <目标>")
                return 1
            goal = create_goal(title)
            print("目标已创建：%s（%s）" % (goal["title"], goal["id"]))
            return 0
        if action == "update" and len(rest) >= 3:
            goal = update_goal(rest[1], progress=float(rest[2]))
            print("目标进度已更新" if goal else "没找到目标")
            return 0 if goal else 1
        if action in ("done", "delete", "rm") and len(rest) >= 2:
            if action == "done":
                goal = update_goal(rest[1], status="done", progress=100)
                print("目标已完成" if goal else "没找到目标")
                return 0 if goal else 1
            ok = delete_goal(rest[1])
            print("目标已删除" if ok else "没找到目标")
            return 0 if ok else 1
        goals = list_goals()
        if not goals:
            print("还没有目标。添加：olaagent agents goals add <目标>")
        for goal in goals:
            print("  %s [%s %s%%] %s" % (goal["id"], goal["status"],
                  goal.get("progress", 0), goal["title"]))
        return 0
    print("agents 用法：olaagent agents list|add|delete|bind|unbind|bindings|set-identity|set-model|route|spawn|tasks|collect|cancel|goals")
    return 1


def cmd_memory(args):
    sub = args[0] if args else "status"
    rest = args[1:]
    text = read_text_file("memory.md")
    lines = [l for l in text.splitlines() if l.strip().startswith("- ")]
    if sub == "status":
        print("长期记忆：%d 条（memory.md）" % len(lines))
        print("本事：%d 个" % len(load_ability_texts()))
        return 0
    if sub == "search":
        keyword = " ".join(rest).strip()
        if not keyword:
            print("用法：olaagent memory search <关键词>")
            return 1
        from ..core.memory_search import search_memory
        results = search_memory(keyword)
        for item in results:
            label = {"long_term": "长期记忆", "owner": "主人资料",
                     "daily": "每日笔记", "session": "会话",
                     "experience": "经验", "lesson": "教训",
                     "ability": "本事"}.get(item["source"], item["source"])
            print("  [%s %.2f] %s" % (label, item["score"], item["text"][:160]))
        if not results:
            print("记忆里没找到：%s" % keyword)
        return 0
    if sub == "index":
        from ..core.memory_search import build_index
        index = build_index()
        documents = index.get("documents", []) if isinstance(index, dict) else index
        print("记忆索引已重建：%d 条（长期/每日/会话/经验/教训/本事分层）"
              % len(documents))
        for item in documents[:30]:
            print("  [%s] %s" % (item["source"], item["text"][:100]))
        return 0
    if sub == "daily":
        from ..core.memory_search import append_daily_note, list_daily_notes
        if rest and rest[0] == "add":
            note = " ".join(rest[1:]).strip()
            if not note:
                print("用法：olaagent memory daily add <内容>")
                return 1
            path = append_daily_note(note)
            print("已写入每日笔记：%s" % path)
            return 0
        notes = list_daily_notes()
        if not notes:
            print("还没有每日笔记。添加：olaagent memory daily add <内容>")
        for note in notes:
            print("  %s（%d 字符）" % (note["date"], note["chars"]))
        return 0
    if sub == "organize":
        from ..core.memory_search import organize_memory
        result = organize_memory()
        layers = result.get("layers") or {}
        print("记忆分层整理完成：长期 %d、每日笔记 %d、会话 %d、经验 %d、教训 %d、本事 %d；索引 %d 条"
              % (layers.get("长期记忆", 0), layers.get("每日笔记", 0),
                 layers.get("会话", 0), layers.get("经验", 0),
                 layers.get("教训", 0), layers.get("本事", 0),
                 result.get("documents", 0)))
        return 0
    if sub == "forget":
        keyword = " ".join(rest).strip()
        if not keyword:
            print("用法：olaagent memory forget <关键词>")
            return 1
        kept = [l for l in text.splitlines() if keyword not in l]
        removed = len(text.splitlines()) - len(kept)
        (APP_HOME / "memory.md").write_text("\n".join(kept) + "\n", encoding="utf-8")
        print("已忘记 %d 行含「%s」的记忆。" % (removed, keyword))
        return 0
    if sub == "reset":
        if "--yes" not in rest:
            print("清空长期记忆前会先备份。确认：olaagent memory reset --yes")
            return 0
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = APP_HOME / ("memory-backup-%s.md" % stamp)
        backup.write_text(text, encoding="utf-8")
        (APP_HOME / "memory.md").write_text(
            "# 长期记忆\n\n这里记重要的事情。\n", encoding="utf-8")
        print("长期记忆已清空，备份在：%s" % backup)
        return 0
    print("memory 用法：olaagent memory status|search|index|daily|organize|forget|reset")
    return 1


def cmd_sessions(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    sessions = load_sessions()
    if sub == "list":
        if not sessions:
            print("还没有对话。")
        for s in sorted(sessions.values(), key=lambda x: x.get("created_at", 0), reverse=True):
            print("  %s  %s（%d 条）" % (s["id"], s.get("title", "新对话"),
                                         len(s.get("messages", []))))
        return 0
    if sub == "create":
        from ..core.sessions import create_session
        sess = create_session(" ".join(rest).strip() or "新对话")
        print("新对话已创建：%s（%s）" % (sess["title"], sess["id"]))
        return 0
    if sub == "search":
        from ..core.sessions import search_sessions
        query = " ".join(rest).strip()
        items = search_sessions(query)
        if not items:
            print("没找到含「%s」的对话。" % query)
        for item in items:
            print("  %s  [%s] %s（%d 处）%s" % (
                item["id"], item["group"] or "未分组", item["title"],
                item["matches"],
                (" - " + item["snippets"][0][:80]) if item["snippets"] else ""))
        return 0
    if sub in ("group", "pin", "unpin", "unarchive"):
        if not rest:
            print("用法：olaagent sessions %s <id> [组名]" % sub)
            return 1
        from ..core.sessions import (archive_session, pin_session,
                                     set_session_group)
        if sub == "group":
            sess = set_session_group(rest[0], " ".join(rest[1:]))
        elif sub == "unarchive":
            sess = archive_session(rest[0], False)
        else:
            sess = pin_session(rest[0], sub == "pin")
        print("已更新会话：%s" % rest[0] if sess else "没找到对话：%s" % rest[0])
        return 0 if sess else 1
    if sub == "groups":
        from ..core.sessions import session_groups
        for group in session_groups():
            print("  %s：%d 个（归档 %d）" % (
                group["name"] or "未分组", group["count"],
                group["archived_count"]))
        return 0
    if sub == "rename":
        if len(rest) < 2:
            print("用法：olaagent sessions rename <id> <新标题>")
            return 1
        from ..core.sessions import rename_session
        sess = rename_session(rest[0], " ".join(rest[1:]))
        print("已重命名：%s" % sess["title"] if sess else "没找到对话：%s" % rest[0])
        return 0 if sess else 1
    if sub in ("delete", "remove", "rm"):
        if not rest:
            print("用法：olaagent sessions delete <id>")
            return 1
        from ..core.sessions import delete_session
        ok = delete_session(rest[0])
        print("对话已删除：%s" % rest[0] if ok else "没找到对话：%s" % rest[0])
        return 0 if ok else 1
    if sub == "show":
        sid = rest[0] if rest else ""
        sess = sessions.get(sid)
        if not sess:
            print("没找到对话：%s" % sid)
            return 1
        print("%s（%s，%d 条）" % (sess.get("title", "新对话"), sid,
              len(sess.get("messages", []))))
        for m in sess.get("messages", []):
            print("%s：%s" % (m["role"], m["content"]))
        return 0
    if sub == "tail":
        sid = rest[0] if rest else None
        sess = sessions.get(sid) if sid else None
        if sess is None and sessions:
            sess = sorted(sessions.values(), key=lambda x: x.get("created_at", 0))[-1]
        if not sess:
            print("还没有对话。")
            return 0
        for m in sess.get("messages", [])[-20:]:
            print("%s：%s" % (m["role"], m["content"]))
        return 0
    if sub == "export":
        dest = Path(rest[0]) if rest else WORKSPACE / "sessions-export.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(sessions, ensure_ascii=False, indent=2), encoding="utf-8")
        print("对话已导出：%s" % dest)
        return 0
    if sub == "archive" and rest and rest[0] in sessions:
        from ..core.sessions import archive_session
        archive_session(rest[0], True)
        print("对话已归档：%s（sessions unarchive %s 可恢复）" % (rest[0], rest[0]))
        return 0
    if sub == "archive":
        dest = WORKSPACE / ("sessions-archive-%s.json" %
                            datetime.now().strftime("%Y%m%d-%H%M%S"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(sessions, ensure_ascii=False, indent=2), encoding="utf-8")
        save_json(DATA_DIR / "sessions.json", {})
        print("对话已归档到 %s，当前会话已清空。" % dest)
        return 0
    if sub == "cleanup":
        keep = 50
        pos, opts = _opts(rest)
        if opts.get("keep"):
            keep = int(opts["keep"])
        items = sorted(sessions.values(), key=lambda x: x.get("created_at", 0), reverse=True)
        kept = {s["id"]: s for s in items[:keep]}
        save_json(DATA_DIR / "sessions.json", kept)
        print("清理完成：保留最近 %d 个对话，删除 %d 个。" %
              (len(kept), len(sessions) - len(kept)))
        return 0
    print("sessions 用法：olaagent sessions list|create|search|rename|delete|show|tail|export|group|groups|pin|unpin|archive|unarchive|cleanup")
    return 1


# ================= 自动化 =================
def _cron_data():
    return _data("cron.json", {"jobs": [], "runs": []})


def run_cron_job(job):
    """执行定时任务（统一走自动化引擎，含失败告警与运行记录）。"""
    from ..core.automation import run_cron_job as _run
    return _run(job)

def cmd_cron(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    data = _cron_data()
    jobs = data.setdefault("jobs", [])
    if sub == "add":
        pos, opts = _opts(rest)
        text = str(opts.get("text") or " ".join(pos)).strip()
        job = {
            "id": uuid.uuid4().hex[:8],
            "text": text or "定时提醒",
            "every_minutes": float(opts["every"]) if opts.get("every") else None,
            "at": str(opts["at"]) if opts.get("at") else None,
            "command": str(opts["command"]) if opts.get("command") else None,
            "message": str(opts["message"]) if opts.get("message") else None,
            "expr": str(opts["expr"]) if opts.get("expr") else None,
            "expression": str(opts["expr"]) if opts.get("expr") else None,
            "action_type": str(opts.get("action-type") or
                               ("command" if opts.get("command") else
                                "message" if opts.get("message") else "notify")),
            "action": str(opts.get("action") or opts.get("command") or
                          opts.get("message") or text or "定时提醒"),
            "alert": str(opts["alert"]) if opts.get("alert") else None,
            "alert_channel": str(opts["alert"]) if opts.get("alert") else None,
            "enabled": True,
            "created_at": time.time(),
            "last_run": None,
            "timezone": str(opts.get("tz") or opts.get("timezone") or "") or None,
            "every_seconds": float(opts["every-seconds"]) if opts.get("every-seconds") else None,
            "trigger_type": str(opts.get("trigger") or "") or None,
            "stream": ({"type": str(opts.get("stream-type") or "url"),
                        "target": str(opts.get("stream") or "")}
                       if opts.get("stream") else None),
            "condition_regex": str(opts.get("condition") or "") or None,
            "condition_script": str(opts.get("condition-script") or "") or None,
            "dedupe_window_seconds": float(opts.get("dedupe") or 0),
            "interval_seconds": float(opts.get("interval") or 60),
        }
        jobs.append(job)
        _save_data("cron.json", data)
        print("定时任务已添加：%s（%s）" % (job["text"], job["id"]))
        print("用法示例：olaagent cron add --every 60 --text 喝水；"
              "olaagent cron add --expr \"0 9 * * 1-5\" --message \"给我今日简报\" --alert feishu_webhook")
        return 0
    if sub == "list":
        if not jobs:
            print("还没有定时任务。添加：olaagent cron add --every 60 --text 喝水")
        for j in jobs:
            when = ("cron " + j["expr"]) if j.get("expr") else \
                   ("每 %s 分钟" % j["every_minutes"]) if j.get("every_minutes") else \
                   ("每天 %s" % j["at"]) if j.get("at") else "手动"
            print("  %s  %s（%s，%s）" % (j["id"], j["text"], when,
                  "开启" if j.get("enabled") else "关闭"))
        return 0
    if sub == "status":
        print("定时任务：%d 个，开启 %d 个，历史运行 %d 次" % (
            len(jobs), sum(1 for j in jobs if j.get("enabled")),
            len(data.get("runs") or [])))
        return 0
    if sub in ("edit", "enable", "disable", "rm", "remove", "run"):
        if not rest:
            print("用法：olaagent cron %s <任务id>" % sub)
            return 1
        job = next((j for j in jobs if j["id"] == rest[0]), None)
        if not job:
            print("没有这个定时任务：%s" % rest[0])
            return 1
        if sub == "run":
            record = run_cron_job(job)
            job["last_run"] = record["ts"]
            data2 = _cron_data()
            for j in data2["jobs"]:
                if j["id"] == job["id"]:
                    j["last_run"] = record["ts"]
            _save_data("cron.json", data2)
            print("已运行：%s（%s）%s" % (job["text"],
                  "成功" if record["ok"] else "失败", record["detail"]))
            return 0 if record["ok"] else 1
        if sub in ("rm", "remove"):
            data["jobs"] = [j for j in jobs if j["id"] != rest[0]]
            print("定时任务已删除：%s" % job["text"])
        elif sub == "enable":
            job["enabled"] = True
            print("定时任务已开启：%s" % job["text"])
        elif sub == "disable":
            job["enabled"] = False
            print("定时任务已关闭：%s" % job["text"])
        elif sub == "edit":
            pos, opts = _opts(rest[1:])
            if opts.get("text"):
                job["text"] = str(opts["text"])
            if opts.get("every"):
                job["every_minutes"] = float(opts["every"])
            if opts.get("at"):
                job["at"] = str(opts["at"])
            if opts.get("command"):
                job["command"] = str(opts["command"])
            if opts.get("message"):
                job["message"] = str(opts["message"])
            if opts.get("expr"):
                job["expr"] = job["expression"] = str(opts["expr"])
            if opts.get("alert"):
                job["alert"] = job["alert_channel"] = str(opts["alert"])
            if opts.get("action"):
                job["action"] = str(opts["action"])
            if opts.get("action-type"):
                job["action_type"] = str(opts["action-type"])
            print("定时任务已更新：%s" % job["text"])
        _save_data("cron.json", data)
        return 0
    if sub == "runs":
        runs = data.get("runs") or []
        if not runs:
            print("还没有运行记录。")
        for r in runs[-20:]:
            print("  %s  %s %s" % (
                datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S"),
                "成功" if r.get("ok") else "失败", str(r.get("detail", ""))[:100]))
        return 0
    if sub == "watchers":
        from ..core.automation import (add_watcher, check_watcher,
                                       list_watchers, remove_watcher)
        action = rest[0] if rest else "list"
        if action == "add":
            pos, opts = _opts(rest[1:])
            kind = str(opts.get("type") or ("url" if pos and pos[0].startswith("http") else "file"))
            target = str(opts.get("target") or " ".join(pos)).strip()
            if not target:
                print("用法：olaagent cron watchers add <文件或网址> [--type file|url] [--action-type message|command|notify] [--action 动作] [--alert 通道]")
                return 1
            item = add_watcher(str(opts.get("name") or target), kind, target,
                               action_type=str(opts.get("action-type") or "notify"),
                               action=str(opts.get("action") or ""),
                               alert_channel=str(opts.get("alert") or ""),
                               interval_seconds=float(opts.get("interval") or 60),
                               condition_regex=str(opts.get("condition") or ""),
                               condition_script=str(opts.get("condition-script") or ""),
                               dedupe_window_seconds=float(opts.get("dedupe") or 0),
                               adaptive=not bool(opts.get("no-adaptive")),
                               max_interval_seconds=float(opts.get("max-interval") or 3600))
            print("watcher 已添加：%s %s（%s，首次只建基线，变化才触发）"
                  % (item["type"], item["target"], item["id"]))
            return 0
        if action in ("remove", "rm") and len(rest) > 1:
            ok = remove_watcher(rest[1])
            print("watcher 已删除" if ok else "没找到 watcher")
            return 0 if ok else 1
        if action == "check" and len(rest) > 1:
            watcher = next((w for w in list_watchers() if w.get("id") == rest[1]), None)
            if not watcher:
                print("没找到 watcher：%s" % rest[1])
                return 1
            result = check_watcher(dict(watcher), force=True)
            print("检查完成：%s" % json.dumps(result or {"ok": True, "detail": "已建基线或无变化"}, ensure_ascii=False))
            return 0 if not result or result.get("ok") else 1
        items = list_watchers()
        if not items:
            print("还没有 watcher。添加：olaagent cron watchers add <文件或网址>")
        for item in items:
            print("  %s [%s] %s（%s）" % (item["id"], item["type"],
                  item["target"], "开启" if item.get("enabled") else "关闭"))
        return 0
    print("cron 用法：olaagent cron add|list|edit|run|runs|enable|disable|rm|status|watchers")
    return 1


def cmd_hooks(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    data = _data("hooks.json", {"hooks": []})
    hooks = data.setdefault("hooks", [])
    if sub == "list":
        if not hooks:
            print("还没有钩子。添加：olaagent hooks add <事件> <命令或一句话>")
        for h in hooks:
            print("  %s  %s -> %s" % (h["id"], h["event"], h["action"]))
        return 0
    if sub == "add":
        if len(rest) < 2:
            print("用法：olaagent hooks add <事件> <命令或一句话>")
            return 1
        hook = {"id": uuid.uuid4().hex[:8], "event": rest[0],
                "action": " ".join(rest[1:])}
        hooks.append(hook)
        _save_data("hooks.json", data)
        print("钩子已添加：%s -> %s" % (hook["event"], hook["action"]))
        return 0
    if sub in ("remove", "rm"):
        if not rest:
            print("用法：olaagent hooks remove <钩子id>")
            return 1
        data["hooks"] = [h for h in hooks if h["id"] != rest[0]]
        _save_data("hooks.json", data)
        print("钩子已删除：%s" % rest[0])
        return 0
    if sub == "trigger":
        if not rest:
            print("用法：olaagent hooks trigger <事件> [JSON数据]")
            return 1
        payload = {}
        if len(rest) > 1:
            try:
                payload = json.loads(" ".join(rest[1:]))
            except Exception:
                payload = {"text": " ".join(rest[1:])}
        from ..core.automation import trigger_hooks
        results = trigger_hooks(rest[0], payload)
        print("钩子已触发 %d 个：%s" % (len(results),
              json.dumps(results, ensure_ascii=False)[:300]))
        return 0
    print("hooks 用法：olaagent hooks list|add|remove|trigger（动作可加 command:/message: 前缀）")
    return 1


def cmd_webhooks(args):
    sub = args[0] if args else "list"
    rest = args[1:]
    data = _data("webhooks.json", {"webhooks": [], "events": []})
    hooks = data.setdefault("webhooks", [])
    if sub == "list":
        if not hooks:
            print("还没有 webhook。添加：olaagent webhooks add <名字>，"
                  "然后外部 POST 到 %s/hooks/<名字>" % dashboard_url())
        for h in hooks:
            print("  %s  %s/hooks/%s（动作 %s，token %s）" % (
                h["name"], dashboard_url(), h["name"],
                h.get("action_type", "notify"),
                "已设" if h.get("token") else "未设"))
        return 0
    if sub == "add":
        if not rest:
            print("用法：olaagent webhooks add <名字> [--token 令牌] [--action-type message|command|notify] [--action 动作] [--alert 通道]")
            return 1
        pos, opts = _opts(rest)
        name = pos[0] if pos else rest[0]
        entry = {"name": name, "created_at": time.time(),
                 "token": str(opts.get("token") or ""),
                 "action_type": str(opts.get("action-type") or "notify"),
                 "action": str(opts.get("action") or ""),
                 "alert": str(opts.get("alert") or "") or None,
                 "alert_channel": str(opts.get("alert") or "") or None}
        existing = next((h for h in hooks if h["name"] == name), None)
        if existing:
            existing.update(entry)
        else:
            hooks.append(entry)
        _save_data("webhooks.json", data)
        print("webhook 已添加：POST %s/hooks/%s" % (dashboard_url(), name))
        return 0
    if sub in ("remove", "rm"):
        if not rest:
            print("用法：olaagent webhooks remove <名字>")
            return 1
        data["webhooks"] = [h for h in hooks if h["name"] != rest[0]]
        _save_data("webhooks.json", data)
        print("webhook 已删除：%s" % rest[0])
        return 0
    print("webhooks 用法：olaagent webhooks list|add|remove")
    return 1


# ================= 技能与插件 =================
# 生态实现见 core/ecosystem.py：skills-library/ 内置技能库 +
# registry/ 市场索引 + plugins/ 内置插件，离线优先、GitHub raw 兜底。
BUILTIN_SKILLS = {
    "每日简报": "# 每日简报\n\n早上给用户一份简短简报：日期、天气提醒（如能查）、今日提醒、一个小目标。中文，简洁。\n",
    "英语陪练": "# 英语陪练\n\n陪用户练英语：先讲小词意思，再连成句子；英文在上、中文注解在下；难词加汉语谐音读法。\n",
    "写作助手": "# 写作助手\n\n帮用户写和改文字：先问清用途和语气，再给稿子，保留用户原意。\n",
    "代码助手": "# 代码助手\n\n帮用户写代码：先说清思路，再给完整可运行代码，最后说怎么运行和测试。\n",
}


def _skill_installed_names():
    return [name for name, _ in load_ability_texts()]


def _print_skill_entry(entry, installed):
    mark = "（已安装）" if entry.get("name") in installed else ""
    print("  %s [%s] v%s %s%s" % (
        entry.get("name"), entry.get("id"), entry.get("version", ""),
        entry.get("description", ""), mark))


def cmd_skills(args):
    from ..core import ecosystem
    sub = args[0] if args else "list"
    rest = args[1:]
    ensure_dirs()
    installed = _skill_installed_names()
    if sub == "list":
        print("已安装的本事（skills）：")
        try:
            from ..core import learning
            self_map = {s["name"]: s for s in learning.self_skills()}
        except Exception:
            self_map = {}
        for name in installed:
            mark = "（自创，已批准）" if name in self_map else ""
            print("  %s%s" % (name, mark))
        for name, skill in self_map.items():
            if skill.get("status") == "pending":
                print("  %s（自创，待批准：olaagent learn approve %s）"
                      % (name, name))
        if not installed:
            print("  （还没有）")
        total = len(ecosystem.load_registry("skills"))
        print("技能市场共 %d 个技能：olaagent skills library 看全部，"
              "olaagent skills install <名字> 安装。" % total)
        return 0
    if sub == "audit":
        from ..core.security import skill_security_audit
        result = skill_security_audit()
        print("技能/插件安全审计：扫描 %d 个文件，%d 个含风险模式" % (
            result["scanned"], result["flagged"]))
        for item in result["items"][:50]:
            print("  [%s] %s：%s" % (item["level"], item["name"],
                                     "、".join(item["risks"])))
        if not result["items"]:
            print("  没发现高风险模式。")
        return 0 if result["ok"] else 1
    if sub == "library":
        entries = ecosystem.load_registry("skills")
        print("技能市场（共 %d 个，olaagent skills install <名字> 安装）：" % len(entries))
        for entry in entries:
            _print_skill_entry(entry, installed)
        return 0
    if sub == "search":
        keyword = " ".join(rest).strip()
        print("搜索技能：%s" % (keyword or "（全部）"))
        found = False
        for entry in ecosystem.search_registry("skills", keyword):
            _print_skill_entry(entry, installed)
            found = True
        for name in installed:
            if (not keyword or keyword in name) and \
                    not ecosystem.find_registry_entry("skills", name):
                print("  %s（已安装，本地技能）" % name)
                found = True
        if not found:
            print("  没找到。olaagent skills library 看市场全部技能，"
                  "也可以把 .md 技能文件放进 abilities/ 文件夹。")
        return 0
    if sub == "install":
        if not rest:
            print("用法：olaagent skills install <技能名|技能id|文件路径|网址>")
            return 1
        src = rest[0]
        dry_run = "--dry-run" in rest
        if src.startswith("github:"):
            spec = src[len("github:"):]
            parts = spec.split("/", 2)
            if len(parts) < 3:
                print("用法：olaagent skills install github:用户/仓库/路径.md")
                return 1
            url = ("https://raw.githubusercontent.com/%s/%s/main/%s"
                   % (parts[0], parts[1], parts[2]))
            if dry_run:
                print("将从 GitHub 下载本事：%s" % url)
                return 0
            src = url
        entry = ecosystem.find_registry_entry("skills", src)
        if entry:
            if dry_run:
                print("将从技能市场安装：%s [%s]（%s）" % (
                    entry.get("name"), entry.get("id"), entry.get("path")))
                return 0
            try:
                dest, source = ecosystem.install_skill_entry(entry)
            except Exception as e:
                print("技能安装失败：%s" % e)
                return 1
            print("技能已安装：%s（来源：%s，文件：%s）" % (entry.get("name"), source, dest))
            print("下次对话自动生效，直接对 ola 说触发场景里的话就行。")
            return 0
        if src in BUILTIN_SKILLS:
            (ABILITIES_DIR / (src + ".md")).write_text(BUILTIN_SKILLS[src], encoding="utf-8")
            print("本事已安装：%s" % src)
            return 0
        if src.startswith("http"):
            if dry_run:
                print("将从网址下载本事：%s" % src)
                return 0
            try:
                text = ecosystem._fetch_text(src)
            except Exception as e:
                print("下载本事失败：%s" % e)
                return 1
            name = Path(src.split("?")[0]).stem or "新本事"
            (ABILITIES_DIR / (name + ".md")).write_text(text, encoding="utf-8")
            print("本事已安装：%s" % name)
            return 0
        p = Path(src).expanduser()
        if p.exists() and p.suffix == ".md":
            shutil.copy(p, ABILITIES_DIR / p.name)
            print("本事已安装：%s" % p.stem)
            return 0
        if p.exists() and p.is_dir() and (p / "SKILL.md").exists():
            shutil.copy(p / "SKILL.md", ABILITIES_DIR / (p.name + ".md"))
            print("本事已安装：%s" % p.name)
            return 0
        print("没找到这个技能：%s（olaagent skills library 看市场，"
              "olaagent skills search <关键词> 搜索）" % src)
        return 1
    if sub == "update":
        updated = 0
        for name in installed:
            entry = ecosystem.find_registry_entry("skills", name)
            if entry:
                try:
                    ecosystem.install_skill_entry(entry)
                    updated += 1
                except Exception:
                    pass
            elif name in BUILTIN_SKILLS:
                p = ABILITIES_DIR / (name + ".md")
                if p.exists() and p.read_text(encoding="utf-8") != BUILTIN_SKILLS[name]:
                    p.write_text(BUILTIN_SKILLS[name], encoding="utf-8")
                    updated += 1
        print("技能更新完成：从市场更新了 %d 个已安装技能。" % updated)
        return 0
    if sub in ("remove", "uninstall"):
        if not rest:
            print("用法：olaagent skills remove <名字>")
            return 1
        entry = ecosystem.find_registry_entry("skills", rest[0])
        name = entry.get("name") if entry else rest[0]
        p = ABILITIES_DIR / (name + ".md")
        if not p.exists():
            print("没有安装这个技能：%s" % rest[0])
            return 1
        p.unlink()
        print("技能已卸载：%s" % name)
        return 0
    if sub in ("info", "check", "verify"):
        if not rest:
            print("用法：olaagent skills %s <名字>" % sub)
            return 1
        entry = ecosystem.find_registry_entry("skills", rest[0])
        name = entry.get("name") if entry else rest[0]
        p = ABILITIES_DIR / (name + ".md")
        text = None
        if p.exists():
            text = p.read_text(encoding="utf-8")
        elif entry:
            text = ecosystem.skill_library_text(entry)
        if text is None:
            print("没有这个技能：%s" % rest[0])
            return 1
        if sub == "info":
            if entry:
                print("%s [%s] v%s 作者：%s" % (
                    entry.get("name"), entry.get("id"),
                    entry.get("version", ""), entry.get("author", "")))
                print(entry.get("description", ""))
                print("标签：%s" % "、".join(entry.get("tags") or []))
                print("状态：%s" % ("已安装" if p.exists() else "未安装，"
                                    "olaagent skills install %s 安装" % name))
                print()
            print(text[:1500])
            return 0
        sections = [s for s in ("说明", "触发场景", "步骤", "示例") if s in text]
        ok = len(text.strip()) >= 50 and len(sections) >= 2
        print("技能 %s 检查：%s（%d 字符，含章节：%s）" % (
            name, "通过" if ok else "内容太少或缺章节", len(text),
            "、".join(sections) or "无"))
        return 0 if ok else 1
    print("skills 用法：olaagent skills search|install|update|list|info|check|verify|library|remove")
    return 1


def _plugins_data():
    from ..core import ecosystem
    return ecosystem.plugins_registry_data()


def _find_plugin(plugins, key):
    return next((p for p in plugins
                 if key in (p.get("name"), p.get("id"))), None)


def _plugins_install_remote(spec, plugins, data, dry_run=False):
    """从 npm / GitHub 安装插件到 workspace/plugins/。"""
    import tarfile
    import urllib.request
    dest_root = WORKSPACE / "plugins"
    dest_root.mkdir(parents=True, exist_ok=True)
    if spec.startswith("npm:"):
        pkg = spec[4:]
        if dry_run:
            print("将从 npm 安装插件：%s（npm pack 后解包到 %s）" % (pkg, dest_root))
            return 0
        proc = subprocess.run(["npm", "pack", pkg], cwd=str(dest_root),
                              capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            print("npm 下载插件失败（需要先装 Node/npm）：%s"
                  % (proc.stderr or proc.stdout)[:300])
            return 1
        tgz = sorted(dest_root.glob("*.tgz"))[-1]
        name = pkg.split("/")[-1]
        dest = dest_root / name
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(tgz) as tar:
            for member in tar.getmembers():
                if member.name.startswith("package/"):
                    member.name = member.name[len("package/"):]
                    tar.extract(member, dest)
        tgz.unlink(missing_ok=True)
    else:
        repo = spec[len("github:"):]
        url = "https://codeload.github.com/%s/tar.gz/refs/heads/main" % repo
        if dry_run:
            print("将从 GitHub 下载插件：%s" % url)
            return 0
        name = repo.split("/")[-1]
        dest = dest_root / name
        dest.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                payload = resp.read()
        except Exception as e:
            print("GitHub 下载插件失败：%s" % e)
            return 1
        import io
        with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
            for member in tar.getmembers():
                parts = member.name.split("/", 1)
                if len(parts) == 2 and parts[1]:
                    member.name = parts[1]
                    tar.extract(member, dest)
    from ..core import ecosystem
    meta = ecosystem.load_plugin_manifest(dest) or {"name": name, "id": name}
    entry = ecosystem.register_plugin(meta, dest)
    print("插件已安装：%s（%s）" % (entry["name"], dest))
    return 0


_PLUGIN_PY_TEMPLATE = '''# -*- coding: utf-8 -*-
"""%s 插件（Python 入口）。改这里加你的工具。"""
TOOLS = [{
    "name": "%s_hello",
    "description": "示例工具：打个招呼",
    "parameters": {"type": "object",
                   "properties": {"name": {"type": "string"}},
                   "required": []},
}]


def call_tool(name, args, ctx):
    if name == "%s_hello":
        return "你好，%%s！这是 %s 插件。" %% (args.get("name") or "朋友")
    return "未知工具：%%s" %% name
'''

_PLUGIN_JS_TEMPLATE = '''"use strict";
// %s 插件（Node 入口）。改这里加你的工具。
const TOOLS = [{
  name: "%s_hello",
  description: "示例工具：打个招呼",
  parameters: { type: "object",
    properties: { name: { type: "string" } }, required: [] },
}];
async function callTool(name, args, ctx) {
  if (name === "%s_hello") {
    return "你好，" + ((args && args.name) || "朋友") + "！这是 %s 插件。";
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
'''


def cmd_plugins(args):
    from ..core import ecosystem
    sub = args[0] if args else "list"
    rest = args[1:]
    ensure_dirs()
    data = _plugins_data()
    plugins = data.setdefault("plugins", [])
    if sub == "list":
        if not plugins:
            print("还没有安装插件。")
        for p in plugins:
            print("  %s [%s] %s（%s）%s" % (
                p["name"], p.get("id", ""), p.get("version", ""),
                "开启" if p.get("enabled", True) else "关闭",
                p.get("description", "")))
        total = len(ecosystem.load_registry("plugins"))
        print("插件市场共 %d 个插件：olaagent plugins search 看全部，"
              "olaagent plugins install <名字> 安装。" % total)
        return 0
    if sub == "search":
        keyword = " ".join(rest).strip()
        print("搜索插件：%s" % (keyword or "（全部，插件市场）"))
        installed_ids = {p.get("id") for p in plugins}
        found = False
        for entry in ecosystem.search_registry("plugins", keyword):
            mark = "（已安装）" if entry.get("id") in installed_ids else ""
            print("  %s [%s] v%s %s%s" % (
                entry.get("name"), entry.get("id"), entry.get("version", ""),
                entry.get("description", ""), mark))
            if entry.get("tools"):
                print("      工具：%s" % "、".join(entry["tools"]))
            found = True
        for p in plugins:
            if (not keyword or keyword in p["name"]) and \
                    p.get("id") not in {e.get("id") for e in
                                        ecosystem.load_registry("plugins")}:
                print("  %s（已安装，本地插件）" % p["name"])
                found = True
        if not found:
            print("  没找到。也可以装本地目录：olaagent plugins install <目录>，"
                  "或 npm:<包名> / github:用户/仓库。")
        return 0
    if sub == "init":
        if not rest:
            print("用法：olaagent plugins init <名字>")
            return 1
        name = rest[0]
        pid = "".join(c if c.isalnum() or c in "-_" else "-" for c in name.lower())
        dest = WORKSPACE / "plugins" / pid
        dest.mkdir(parents=True, exist_ok=True)
        meta = {"id": pid, "name": name, "version": "0.1.0",
                "description": "我的插件", "author": "",
                "tags": [], "entry": {"python": "plugin.py", "node": "plugin.js"},
                "tools": [{"name": pid.replace("-", "_") + "_hello",
                           "description": "示例工具：打个招呼",
                           "parameters": {"type": "object",
                                          "properties": {"name": {"type": "string"}},
                                          "required": []}}]}
        (dest / "manifest.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        tool_prefix = pid.replace("-", "_")
        (dest / "plugin.py").write_text(
            _PLUGIN_PY_TEMPLATE % (name, tool_prefix, tool_prefix, name),
            encoding="utf-8")
        (dest / "plugin.js").write_text(
            _PLUGIN_JS_TEMPLATE % (name, tool_prefix, tool_prefix, name),
            encoding="utf-8")
        (dest / "README.md").write_text(
            "# %s\n\n插件说明写在这里。开发指南见仓库 docs/skills-and-plugins.md。\n"
            % name, encoding="utf-8")
        ecosystem.register_plugin(meta, dest)
        print("插件已创建并开启：%s" % dest)
        print("改 plugin.py / plugin.js 加你的工具，下次对话大脑就能调用。")
        return 0
    if sub == "install":
        if not rest:
            print("用法：olaagent plugins install <插件名|插件id|目录|npm:包名|github:用户/仓库>")
            return 1
        dry_run = "--dry-run" in rest
        if rest[0].startswith(("npm:", "github:")):
            return _plugins_install_remote(rest[0], plugins, data, dry_run=dry_run)
        entry = ecosystem.find_registry_entry("plugins", rest[0])
        if entry:
            if dry_run:
                print("将从插件市场安装：%s [%s]（%s）" % (
                    entry.get("name"), entry.get("id"), entry.get("path")))
                return 0
            try:
                installed_entry = ecosystem.install_plugin_entry(entry)
            except Exception as e:
                print("插件安装失败：%s" % e)
                return 1
            print("插件已安装并开启：%s [%s]，工具：%s" % (
                installed_entry["name"], installed_entry["id"],
                "、".join(installed_entry.get("tools") or []) or "无"))
            print("下次对话大脑就能调用这些工具。")
            return 0
        src = Path(rest[0]).expanduser()
        if src.is_dir() and ecosystem.load_plugin_manifest(src):
            try:
                installed_entry = ecosystem.install_plugin_dir(src)
            except Exception as e:
                print("插件安装失败：%s" % e)
                return 1
            print("插件已安装并开启：%s [%s]" % (
                installed_entry["name"], installed_entry["id"]))
            return 0
        print("没找到这个插件：%s（olaagent plugins search 看市场）" % rest[0])
        return 1
    if sub == "tools":
        definitions, dispatch, errors = ecosystem.enabled_plugin_tools()
        if not definitions:
            print("没有已开启插件的工具。olaagent plugins search 看市场，"
                  "install <名字> 安装。")
        for d in definitions:
            f = d["function"]
            print("  %s：%s" % (f["name"], f["description"]))
        for err in errors:
            print("  [注意] %s" % err)
        return 0
    if sub in ("inspect", "uninstall", "update", "enable", "disable"):
        if not rest:
            print("用法：olaagent plugins %s <名字>" % sub)
            return 1
        plugin = _find_plugin(plugins, rest[0])
        if not plugin:
            print("没有这个插件：%s" % rest[0])
            return 1
        if sub == "inspect":
            meta = ecosystem.load_plugin_manifest(plugin.get("path", "")) or {}
            _print_json({**plugin, "manifest": meta})
            return 0
        if sub == "uninstall":
            data["plugins"] = [p for p in plugins if p is not plugin]
            ecosystem.save_plugins_registry(data)
            print("插件已卸载：%s（文件保留在 %s）" % (plugin["name"], plugin.get("path")))
            return 0
        if sub == "update":
            entry = ecosystem.find_registry_entry(
                "plugins", plugin.get("id") or plugin["name"])
            if entry:
                try:
                    updated = ecosystem.install_plugin_entry(entry)
                    print("插件已从市场更新：%s %s" % (updated["name"], updated["version"]))
                    return 0
                except Exception as e:
                    print("插件更新失败：%s" % e)
                    return 1
            meta = ecosystem.load_plugin_manifest(plugin.get("path", ""))
            if meta:
                plugin["version"] = meta.get("version", plugin.get("version", ""))
                ecosystem.save_plugins_registry(data)
            print("插件已更新：%s %s" % (plugin["name"], plugin.get("version", "")))
            return 0
        plugin["enabled"] = (sub == "enable")
        ecosystem.save_plugins_registry(data)
        print("插件已%s：%s" % ("开启" if sub == "enable" else "关闭", plugin["name"]))
        return 0
    if sub == "doctor":
        lines, bad = ecosystem.plugin_doctor()
        for line in lines:
            print("  " + line)
        return 1 if bad else 0
    print("plugins 用法：olaagent plugins list|search|inspect|install|uninstall|"
          "update|enable|disable|doctor|init|tools")
    return 1


# ================= MCP =================
def cmd_mcp(args):
    from ..core import mcp as mcp_mod
    sub = args[0] if args else "list"
    rest = args[1:]
    servers = mcp_mod.get_servers()
    if sub == "serve":
        return mcp_mod.serve_mcp()
    if sub == "add":
        pos, opts = _opts(rest)
        if not pos:
            print("用法：olaagent mcp add <名字> <命令...> 或 olaagent mcp add <名字> --url <地址>")
            return 1
        name = pos[0]
        if opts.get("url"):
            servers[name] = {"url": str(opts["url"])}
        elif len(pos) > 1:
            servers[name] = {"command": pos[1:]}
        else:
            print("用法：olaagent mcp add <名字> <命令...> 或 --url <地址>")
            return 1
        mcp_mod.save_servers(servers)
        print("MCP server 已添加：%s" % name)
        try:
            cache = mcp_mod.refresh_tools_cache(name)
            tools = cache.get(name) or []
            print("已连接，发现 %d 个工具：%s" % (
                len(tools), "、".join(t.get("name", "") for t in tools) or "（无）"))
            print("大脑现在可以调用这些工具了（名字 mcp__%s__<工具>）。" % name)
        except Exception as e:
            print("配置已保存，但连接测试没成功：%s" % e)
            print("修好后运行 olaagent mcp probe %s 再测。" % name)
        return 0
    if sub == "list":
        if not servers:
            print("还没有 MCP server。添加：olaagent mcp add <名字> <命令...>")
        cache = mcp_mod.cached_tools()
        for name, spec in servers.items():
            where = spec.get("url") or " ".join(spec.get("command") or [])
            print("  %s  %s（工具 %d 个）" % (name, where, len(cache.get(name) or [])))
        return 0
    if sub == "show":
        if not rest or rest[0] not in servers:
            print("用法：olaagent mcp show <名字>")
            return 1
        _print_json({rest[0]: servers[rest[0]]})
        return 0
    if sub == "probe":
        names = rest or list(servers.keys())
        if not names:
            print("还没有 MCP server。")
            return 1
        rc = 0
        for name in names:
            try:
                cache = mcp_mod.refresh_tools_cache(name)
                print("%s：连接正常，工具 %d 个：%s" % (name, len(cache.get(name) or []), "、".join(t.get("name", "") for t in (cache.get(name) or []))))
            except Exception as e:
                print("%s：连接失败，%s" % (name, e))
                rc = 1
        return rc
    if sub == "tools":
        if rest:
            try:
                cache = mcp_mod.refresh_tools_cache(rest[0])
            except Exception as e:
                print("连接失败：%s" % e)
                return 1
            names = [rest[0]]
        else:
            cache = mcp_mod.cached_tools()
            names = list(cache.keys())
            if not names:
                print("还没有缓存的 MCP 工具。先 olaagent mcp add 添加 server。")
                return 0
        for name in names:
            print("%s 的工具：" % name)
            for t in cache.get(name) or []:
                print("  mcp__%s__%s  %s" % (name, t.get("name", ""),
                                             t.get("description", "")))
        return 0
    if sub == "call":
        if len(rest) < 2:
            print('用法：olaagent mcp call <server> <工具> \'{"参数":"值"}\'')
            return 1
        server, tool = rest[0], rest[1]
        arguments = {}
        if len(rest) > 2:
            try:
                arguments = json.loads(" ".join(rest[2:]))
            except Exception as e:
                print("参数 JSON 看不懂：%s" % e)
                return 1
        print(mcp_mod.call_mcp_tool("mcp__%s__%s" % (server, tool), arguments))
        return 0
    if sub == "login":
        name = rest[0] if rest else ""
        if name not in servers:
            print("用法：olaagent mcp login <名字>（给需要鉴权的 MCP server 填令牌）")
            return 1
        token = _ask_secret("粘贴 %s 的令牌（不显示）： " % name)
        if token:
            spec = servers[name]
            headers = spec.get("headers") or {}
            headers["Authorization"] = "Bearer " + token
            spec["headers"] = headers
            servers[name] = spec
            mcp_mod.save_servers(servers)
            print("令牌已存本机配置。")
        else:
            print("没填令牌，保持不变。")
        return 0
    if sub in ("remove", "rm"):
        if not rest or rest[0] not in servers:
            print("用法：olaagent mcp remove <名字>")
            return 1
        del servers[rest[0]]
        mcp_mod.save_servers(servers)
        cache = mcp_mod.cached_tools()
        cache.pop(rest[0], None)
        save_json(mcp_mod.MCP_TOOLS_CACHE, cache)
        print("MCP server 已移除：%s" % rest[0])
        return 0
    print("mcp 用法：olaagent mcp add|list|show|probe|tools|call|login|remove|serve")
    return 1


# ================= 安全 =================
def cmd_security(args):
    sub = args[0] if args else "audit"
    if sub != "audit":
        print("security 用法：olaagent security audit")
        return 1
    from ..core.security import security_audit
    result = security_audit(load_config())
    print("安全审计：")
    for check in result["checks"]:
        print("  %s %s" % ("[好]" if check["ok"] else "[注意]", check["label"]))
    print("结论：%s" % ("没有发现明显风险。" if result["ok"]
                        else "有上面标 [注意] 的项，建议处理。"))
    return 0 if result["ok"] else 1


def cmd_approvals(args):
    sub = args[0] if args else "get"
    rest = args[1:]
    if sub == "get":
        print("命令确认策略：%s" % load_policy())
        print("免确认白名单：%s" % ("、".join(load_allowlist()) or "（空）"))
        tools = load_tool_policy()
        print("工具策略：%s" % ("、".join("%s=%s" % kv for kv in sorted(tools.items())) or "按自由度默认"))
        return 0
    if sub == "allowlist":
        action = rest[0] if rest else "list"
        items = load_allowlist()
        if action == "add" and len(rest) > 1:
            prefix = " ".join(rest[1:])
            if prefix not in items:
                items.append(prefix)
                save_allowlist(items)
            print("已加入免确认白名单：%s（以它开头的命令不再弹窗）" % prefix)
            return 0
        if action in ("remove", "rm") and len(rest) > 1:
            prefix = " ".join(rest[1:])
            save_allowlist([x for x in items if x != prefix])
            print("已移出白名单：%s" % prefix)
            return 0
        print("免确认白名单：%s" % ("、".join(items) or "（空）"))
        print("添加：olaagent approvals allowlist add <命令前缀>")
        return 0
    if sub == "exec":
        action = rest[0] if rest else "status"
        from ..core.config import exec_approvals_status, grant_exec_approval
        if action in ("allow-once", "allow-always") and len(rest) > 1:
            command = " ".join(rest[1:])
            ok = grant_exec_approval(
                command, "always" if action == "allow-always" else "once")
            print("已批准（%s）：%s" % (action, command) if ok else
                  "危险命令不能预批准，每次都要确认。")
            return 0 if ok else 1
        status = exec_approvals_status()
        print("exec 审批：allow-always %d 条，allow-once 待用 %d 条" % (
            len(status["allowlist"]), status["allow_once_pending"]))
        print("用法：olaagent approvals exec allow-once|allow-always <命令>")
        return 0
    if sub == "tools":
        action = rest[0] if rest else "list"
        # 按 agent 策略：approvals tools --agent <id> list|set|unset
        agent_id = None
        if "--agent" in rest:
            idx = rest.index("--agent")
            if idx + 1 < len(rest):
                agent_id = rest[idx + 1]
                rest = rest[:idx] + rest[idx + 2:]
                action = rest[0] if rest else "list"
        tools = load_tool_policy(agent_id)
        if action == "list":
            if not tools:
                print("工具审批策略：全部按自由度默认（未单独配置）")
            for name, decision in sorted(tools.items()):
                print("  %s = %s" % (name, decision))
            print("设置：olaagent approvals tools set <工具或通配> allow|ask|deny")
            return 0
        if action == "set" and len(rest) >= 3:
            if rest[2] not in ("allow", "ask", "deny"):
                print("只能选 allow（直接做）/ ask（先问）/ deny（禁止）")
                return 1
            tools[rest[1]] = rest[2]
            save_tool_policy(tools, agent_id)
            print("工具策略已设置：%s = %s（危险底线仍永远确认）"
                  % (rest[1], rest[2]))
            return 0
        if action == "unset" and len(rest) >= 2:
            tools.pop(rest[1], None)
            save_tool_policy(tools, agent_id)
            print("工具策略已恢复默认：%s" % rest[1])
            return 0
        print("用法：olaagent approvals tools list|set <工具> allow|ask|deny|unset <工具>")
        return 1
    print("approvals 用法：olaagent approvals get|allowlist add|remove|exec allow-once|allow-always|tools [--agent id] list|set|unset")
    return 1


def cmd_exec_policy(args):
    if args and args[0] in ("confirm", "allowlist", "deny"):
        save_policy(args[0])
        print("命令执行策略已设为：%s" % args[0])
        return 0
    print("当前命令执行策略：%s" % load_policy())
    print("  confirm   每条命令先问你确认（默认，最安全）")
    print("  allowlist 只有白名单开头的命令能跑，其它拒绝")
    print("  deny      不许运行任何命令")
    print("修改：olaagent exec-policy confirm|allowlist|deny")
    return 0


def cmd_sandbox(args):
    sub = args[0] if args else "explain"
    if sub == "list":
        from ..core.config import USER_HOME, file_access_mode
        print("文件权限：%s（full 全盘 / home 用户目录 / sandbox 仅 workspace）"
              % file_access_mode())
        print("  workspace：%s" % WORKSPACE)
        print("  用户目录：%s" % USER_HOME)
        print("  系统关键目录写入在任何模式下都拦截。改权限："
              "olaagent config set freedom=high|medium|low")
        print("workspace 里有：")
        if WORKSPACE.exists():
            for p in sorted(WORKSPACE.iterdir()):
                print("  %s" % p.name)
        return 0
    if sub == "recreate":
        if "--yes" not in args:
            print("recreate 会清空 workspace 沙箱。确认：olaagent sandbox recreate --yes")
            return 0
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        print("沙箱已重建：%s" % WORKSPACE)
        return 0
    print("电脑操控说明：文件工具按 file_access 权限操作（默认全盘，系统目录写入拦截）；")
    print("run_command 普通命令直接执行、危险命令先确认；桌面截图/鼠标/键盘可用；")
    print("所有操作留痕在仪表盘「电脑」页；Key 只存本机 config.json。")
    print("详见 docs/computer-control.md。")
    return 0


def cmd_secrets(args):
    sub = args[0] if args else "audit"
    cfg = load_config()
    if sub == "reload":
        print("密钥已重新从配置文件读取（Key %s）。" %
              ("已填" if cfg.get("api_key") else "未填"))
        return 0
    if sub == "configure":
        key = _ask_secret("粘贴 API Key（不显示，回车保持不变）：")
        if key:
            cfg["api_key"] = key
            save_config(cfg)
            print("Key 已保存到本机配置。")
        else:
            print("保持不变。")
        return 0
    if sub == "vault":
        from ..core.vault import vault_list, vault_remove, vault_set
        action = args[1] if len(args) > 1 else "list"
        if action == "set":
            if len(args) < 3:
                print("用法：olaagent secrets vault set <名字>（随后掩码录入）")
                return 1
            value = _ask_secret("粘贴凭证（不显示）：")
            if not value:
                print("没输入，取消。")
                return 1
            item = vault_set(args[2], value)
            print("已存入保险箱：%s（%s）。配置里写 %s 引用，明文不落 config。"
                  % (item["name"], item["masked"], item["ref"]))
            return 0
        if action in ("remove", "rm") and len(args) > 2:
            ok = vault_remove(args[2])
            print("已从保险箱删除：%s" % args[2] if ok else "保险箱里没有：%s" % args[2])
            return 0 if ok else 1
        items = vault_list()
        print("Secrets 保险箱（只看掩码）：")
        for item in items:
            print("  %s  %s  %s" % (item["name"], item["masked"], item["ref"]))
        if not items:
            print("  （空）添加：olaagent secrets vault set <名字>")
        return 0
    if sub in ("status", "encrypt"):
        if sub == "encrypt":
            save_config(cfg)
            print("凭证已用本机密钥派生加密保存（config.json 里是密文）。")
        status = config_secret_status()
        print("密钥状态（只看有没有与是否加密，不露明文）：")
        for key in sorted(SECRET_CONFIG_KEYS):
            state = ("已填，已加密" if key in status["encrypted"] else
                     "已填，仍是明文（运行 secrets encrypt）" if key in status["plaintext"] else "未填")
            print("  %s：%s" % (key, state))
        return 0
    print("密钥审计（只看有没有，不露明文）：")
    for key in sorted(SECRET_CONFIG_KEYS):
        print("  %s：%s" % (key, "已填（" + mask_secret(str(cfg.get(key, ""))) + "）"
                            if cfg.get(key) else "未填"))
    print("密钥在本机 config.json 里加密保存，日志和界面只显示掩码；secrets encrypt 可迁移旧明文。")
    return 0


# ================= 其它 =================
def cmd_browser(args):
    sub = args[0] if args else "status"
    if sub in ("status", "doctor"):
        state = _data("browser_state.json", {})
        exe = None
        try:
            from ..tools.browser_tool import find_browser
            exe = find_browser()
        except Exception:
            pass
        print("浏览器自动化：%s" % (
            "可用（" + exe + "）" if exe else
            "没找到 Edge/Chrome，装一个或设 OLA_BROWSER_EXE"))
        print("当前步骤：%s，页面：%s" % (
            state.get("step", "空闲"), state.get("url", "") or "（无）"))
        print("仪表盘：%s（服务%s）" % (
            dashboard_url(), "运行中" if service_running() else "未运行"))
        return 0 if exe or sub == "status" else 1
    if sub == "open":
        url = args[1] if len(args) > 1 else dashboard_url()
        if url == dashboard_url() and not service_running():
            return cmd_dashboard()
        from ..channels.web import open_app_window
        open_app_window(url)
        print("已打开：%s" % url)
        return 0
    print("browser 用法：olaagent browser status|open [网址]|doctor")
    return 1


def cmd_docs(args):
    keyword = " ".join(args).strip()
    docs = ["README.txt", "ARCHITECTURE.md", "CHANGELOG.md", "COMMANDS.md"]
    found = 0
    for name in docs:
        p = APP_HOME / name
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if not keyword:
            print("%s（%d 字符）" % (name, len(text)))
            found += 1
            continue
        for line in text.splitlines():
            if keyword in line:
                print("%s：%s" % (name, line.strip()[:140]))
                found += 1
                if found >= 30:
                    return 0
    if not found:
        print("文档里没找到：%s" % keyword)
    return 0


def cmd_completion(args):
    shell = (args[0] if args else "").lower()
    cmds = " ".join(TOP_COMMANDS)
    if shell in ("powershell", "pwsh"):
        print("# olaagent PowerShell 补全：把这段加进 $PROFILE")
        print("Register-ArgumentCompleter -CommandName olaagent -ScriptBlock {")
        print("  param($wordToComplete)")
        print("  '%s'.Split(' ') | Where-Object { $_ -like \"$wordToComplete*\" } |" % cmds)
        print("    ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }")
        print("}")
        return 0
    if shell in ("bash", "zsh"):
        print("# olaagent bash 补全：把这段加进 ~/.bashrc")
        print("_olaagent() { COMPREPLY=( $(compgen -W \"%s\" -- \"${COMP_WORDS[COMP_CWORD]}\") ); }" % cmds)
        print("complete -F _olaagent olaagent")
        return 0
    print("用法：olaagent completion powershell|bash")
    return 1


def cmd_connect(args):
    return cmd_attach(args)


def cmd_storage(args):
    def size_of(p):
        if not p.exists():
            return 0
        if p.is_file():
            return p.stat().st_size
        return sum(x.stat().st_size for x in p.rglob("*") if x.is_file())
    print("存储占用（%s）：" % APP_HOME)
    for name in ["config.json", "memory.md", "data", "workspace", "abilities"]:
        print("  %-14s %d 字节" % (name, size_of(APP_HOME / name)))
    return 0


def cmd_transcripts(args):
    sessions = load_sessions()
    if not sessions:
        print("还没有对话记录。")
    for s in sorted(sessions.values(), key=lambda x: x.get("created_at", 0), reverse=True):
        print("  %s  %s（%d 条）" % (s["id"], s.get("title", "新对话"),
                                     len(s.get("messages", []))))
    print("看内容：olaagent sessions tail <id>；导出：olaagent sessions export")
    return 0


def cmd_users(args):
    cfg = load_config()
    print("用户列表：")
    print("  owner  主人（本机用户）")
    for a in _agents_data()["agents"]:
        print("  agent:%s  %s" % (a["id"], a["name"]))
    print("智能体名字：%s" % cfg["name"])
    return 0


# ================= 总分发 =================
def cmd_usage(args):
    from ..core.usage import usage_summary
    summary = usage_summary()
    if "--json" in args:
        _print_json(summary)
        return 0
    print("用量统计（费用为粗估，不是账单）：")
    print("  大脑调用：%d 次" % summary["calls"])
    print("  Token：输入 %d，输出 %d，共 %d" % (
        summary["prompt_tokens"], summary["completion_tokens"],
        summary["total_tokens"]))
    print("  估算费用：约 %.4f 元" % summary["est_cost_cny"])
    for model, m in summary["by_model"].items():
        print("  %s：%d 次，%d token，约 %.4f 元" % (
            model, m["calls"], m["total_tokens"], m["est_cost_cny"]))
    if not summary["calls"]:
        print("  还没有记录，聊几句之后再看。")
    return 0


def run_heartbeat():
    """主动心跳：检查提醒/通道/HEARTBEAT.md 清单，生成通知。"""
    from ..core.config import NOTIFICATIONS_FILE, REMINDERS_FILE
    cfg = load_config()
    now = time.time()
    findings = []
    reminders = load_json(REMINDERS_FILE, [])
    due = [r for r in reminders
           if not r.get("fired") and r.get("due_at", 0) <= now + 3600]
    if due:
        findings.append("1 小时内有 %d 个提醒：%s" % (
            len(due), "、".join(r.get("text", "") for r in due)))
    channels = cfg.get("channels") or []
    if "telegram" in channels and not cfg.get("telegram_bot_token"):
        findings.append("Telegram 通道已开启但还没填 Bot Token")
    if "feishu_bot" in channels and not cfg.get("feishu_app_id"):
        findings.append("飞书机器人通道已开启但还没填 App ID/Secret")
    checklist = APP_HOME / "HEARTBEAT.md"
    if checklist.exists():
        items = [line.strip("- ").strip() for line in
                 checklist.read_text(encoding="utf-8").splitlines()
                 if line.strip().startswith("- ")]
        if items:
            findings.append("心跳清单：%s" % "；".join(items))
    # 自主学习：心跳时整理记忆；升级检查每天一次
    try:
        from ..core import learning
        if learning.learning_enabled(cfg):
            result = learning.consolidate_memory()
            if result.get("deduped") or result.get("archived") \
                    or result.get("profile"):
                findings.append("学习系统整理记忆：去重 %d、归档 %d、"
                                "画像偏好 %d 条（learn review 可看可撤销）"
                                % (result.get("deduped", 0),
                                   result.get("archived", 0),
                                   len(result.get("profile") or [])))
            up = load_json(DATA_DIR / "learning" / "upgrade.json", {})
            if now - up.get("checked_at", 0) > 86400:
                checked = learning.upgrade_check()
                if checked.get("has_update"):
                    findings.append("有新版本 v%s，仪表盘或 "
                                    "olaagent learn upgrade 可一键升级"
                                    % checked["latest"])
    except Exception:
        pass
    data = _data("system.json", {})
    data["last_heartbeat"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_data("system.json", data)
    if findings:
        notes = load_json(NOTIFICATIONS_FILE, [])
        notes.append({"id": uuid.uuid4().hex[:8],
                      "text": "心跳检查：" + "；".join(findings),
                      "ts": now, "read": False})
        save_json(NOTIFICATIONS_FILE, notes)
        print("心跳检查发现：")
        for f in findings:
            print("  - " + f)
    else:
        print("心跳检查完成，一切正常。")
    return 0


# ================= 自主学习 =================
def cmd_learn(args):
    from ..core import learning
    sub = args[0] if args else "status"
    rest = args[1:]
    cfg = load_config()
    if sub == "status":
        st = learning.learning_status()
        print("自主学习：%s" % ("开启" if st["enabled"] else "关闭"))
        print("经验库：%d 条（data/experience/experience.json）"
              % st["experience_count"])
        print("教训库：%d 条（data/experience/lessons.json）"
              % st["lesson_count"])
        print("自创技能：%d 个（%s）" % (
            len(st["self_skills"]),
            "、".join("%s[%s]" % (s["name"], s["status"])
                      for s in st["self_skills"]) or "暂无"))
        up = st.get("upgrade") or {}
        if up:
            print("升级检查：当前 v%s%s" % (
                up.get("current", ""),
                "，有新版 v%s 可升级（olaagent update）" % up["latest"]
                if up.get("has_update") else "，已是最新"))
        print("看最近学了什么：olaagent learn review；关闭：olaagent learn off")
        return 0
    if sub in ("on", "off"):
        cfg["learning"] = sub == "on"
        save_config(cfg)
        print("自主学习已%s。%s" % (
            "开启" if cfg["learning"] else "关闭",
            "它会记经验/教训、沉淀技能，成果都在 learn review 可见可撤销。"
            if cfg["learning"] else "它不会再写经验、教训和自创技能。"))
        return 0
    if sub == "review":
        log = learning.learning_log(30)
        if not log:
            print("还没有学习成果。聊几次、让它干点活之后再来看。")
            return 0
        print("最近的学习成果（撤销：olaagent learn forget <id>）：")
        for item in log:
            when = datetime.fromtimestamp(item["ts"]).strftime("%m-%d %H:%M")
            mark = "（已撤销）" if item.get("undone") else ""
            print("  [%s] %s %s%s" % (item["id"], when, item["title"], mark))
            if item.get("detail"):
                print("      %s" % item["detail"][:120])
        return 0
    if sub == "forget":
        if not rest:
            print("用法：olaagent learn forget <id>（id 在 learn review 里）")
            return 1
        entry = learning.undo_learning(rest[0])
        if not entry:
            print("没找到这条学习成果，或已经撤销过了：%s" % rest[0])
            return 1
        print("已撤销：%s" % entry["title"])
        return 0
    if sub == "approve":
        if not rest:
            print("用法：olaagent learn approve <自创技能名|id>")
            return 1
        skill = learning.approve_skill(rest[0])
        if not skill:
            print("没找到这个自创技能：%s" % rest[0])
            return 1
        print("自创技能已批准生效：%s" % skill["name"])
        return 0
    if sub == "consolidate":
        result = learning.consolidate_memory()
        print("记忆整理完成：去重 %d 条，归档过期 %d 条，画像偏好 %d 条。"
              % (result.get("deduped", 0), result.get("archived", 0),
                 len(result.get("profile") or [])))
        return 0
    if sub == "upgrade-check":
        result = learning.upgrade_check()
        if result.get("error"):
            print("升级检查没连上：%s" % result["error"])
            return 1
        if result.get("has_update"):
            print("有新版本 v%s（当前 v%s）。升级前会自动备份："
                  "olaagent learn upgrade" % (result["latest"],
                                              result["current"]))
            if result.get("notes"):
                print(result["notes"][:500])
        else:
            print("已是最新版本 v%s。技能市场 %d 个、插件 %d 个可更新检查。"
                  % (result["current"], result.get("skills_updatable", 0),
                     result.get("plugins_updatable", 0)))
        return 0
    if sub == "upgrade":
        backup = learning.backup_before_upgrade()
        print("已备份用户数据到：%s" % backup)
        from ..core.updater import apply_update
        ok, msg, _ = apply_update()
        print(msg)
        if not ok:
            print("升级失败，数据没动；备份在 %s，可手动恢复。" % backup)
        return 0 if ok else 1
    print("learn 用法：olaagent learn status|on|off|review|forget <id>|"
          "approve <技能>|consolidate|upgrade-check|upgrade")
    return 1



def dispatch(cmd, args):
    """处理命令全集；返回退出码，未处理返回 None。"""
    ensure_dirs()
    if cmd == "configure":
        return cmd_setup()
    if cmd == "config":
        return cmd_config_full(args)
    if cmd == "doctor":
        return cmd_doctor_full(args)
    if cmd == "update":
        return cmd_update_full(args)
    if cmd == "backup":
        return cmd_backup(args)
    if cmd == "reset":
        return cmd_reset(args)
    if cmd == "uninstall":
        return cmd_uninstall(args)
    if cmd == "migrate":
        return cmd_migrate(args)
    if cmd == "agent":
        return cmd_agent(args)
    if cmd == "resume":
        return cmd_resume(args)
    if cmd == "message":
        return cmd_message(args)
    if cmd == "attach":
        return cmd_attach(args)
    if cmd in ("gateway", "daemon"):
        return cmd_gateway_full(args)
    if cmd == "dashboard":
        if "--no-open" in args:
            os.environ["OLA_NO_BROWSER"] = "1"
        return cmd_dashboard()
    if cmd == "status":
        return cmd_status_full(args)
    if cmd == "health":
        return cmd_health(args)
    if cmd == "logs":
        return cmd_logs_full(args)
    if cmd == "system":
        return cmd_system(args)
    if cmd == "triage":
        return cmd_triage(args)
    if cmd == "channels":
        return cmd_channels_full(args)
    if cmd == "pairing":
        return cmd_pairing(args)
    if cmd == "devices":
        return cmd_devices(args)
    if cmd == "qr":
        return cmd_qr(args)
    if cmd == "nodes":
        return cmd_nodes(args)
    if cmd == "node":
        return cmd_node(args)
    if cmd == "directory":
        return cmd_directory(args)
    if cmd == "models":
        return cmd_models_full(args)
    if cmd == "learn":
        return cmd_learn(args)
    if cmd == "agents":
        return cmd_agents(args)
    if cmd == "memory":
        return cmd_memory(args)
    if cmd == "sessions":
        return cmd_sessions(args)
    if cmd == "infer":
        text = " ".join(args).strip()
        if not text:
            print('用法：olaagent infer "用一句话介绍你自己"')
            return 1
        return _one_shot(text)
    if cmd in ("cron", "automations"):
        return cmd_cron(args)
    if cmd == "hooks":
        return cmd_hooks(args)
    if cmd == "webhooks":
        return cmd_webhooks(args)
    if cmd == "skills":
        return cmd_skills(args)
    if cmd == "plugins":
        return cmd_plugins(args)
    if cmd == "mcp":
        return cmd_mcp(args)
    if cmd == "security":
        return cmd_security(args)
    if cmd == "approvals":
        return cmd_approvals(args)
    if cmd == "exec-policy":
        return cmd_exec_policy(args)
    if cmd == "sandbox":
        return cmd_sandbox(args)
    if cmd == "secrets":
        return cmd_secrets(args)
    if cmd == "browser":
        return cmd_browser(args)
    if cmd == "docs":
        return cmd_docs(args)
    if cmd == "completion":
        return cmd_completion(args)
    if cmd == "connect":
        return cmd_connect(args)
    if cmd == "storage":
        return cmd_storage(args)
    if cmd == "transcripts":
        return cmd_transcripts(args)
    if cmd == "users":
        return cmd_users(args)
    if cmd == "usage":
        return cmd_usage(args)
    return None
