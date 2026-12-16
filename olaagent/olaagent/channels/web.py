# -*- coding: utf-8 -*-
"""网页窗口通道：本地服务（只监听 127.0.0.1）+ 打开应用窗口。
界面长相在 olaagent/ui/index.html，这里只管接口。
"""
import json
import os
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ..abilities.loader import load_ability_texts
from ..core.config import (APP_HOME, CHANNELS, CONFIG_FILE, DATA_DIR, HOST, LOCK,
                           NOTIFICATIONS_FILE, PORT, PROVIDERS,
                           REMINDERS_FILE, VERSION, VERSION_CHANNELS,
                           channel_label, ensure_dirs, load_config, load_json,
                           provider_by_id, public_settings, save_config,
                           save_json, version_channel_label)
from ..memory.store import read_text_file
from ..core.loop import resolve_approval, start_chat
from ..core.sessions import load_sessions
from ..scheduler.reminders import reminder_worker
from ..ui.page import HTML_PAGE



def build_status():
    """仪表盘状态概览：模型/通道/版本、记忆条数、本事、提醒、会话、健康。"""
    cfg = load_config()
    prov = provider_by_id(cfg.get("provider", "deepseek"))
    memory_text = read_text_file("memory.md")
    memory_count = sum(1 for line in memory_text.splitlines()
                       if line.strip().startswith("- "))
    abilities = [name for name, _ in load_ability_texts()]
    reminders = [r for r in load_json(REMINDERS_FILE, []) if not r.get("fired")]
    reminders.sort(key=lambda r: r.get("due_at", 0))
    checks = [
        {"label": "配置文件", "ok": CONFIG_FILE.exists()},
        {"label": "API Key", "ok": bool(cfg.get("api_key")) or not prov["need_key"]},
        {"label": "性格文件 identity.md", "ok": (APP_HOME / "identity.md").exists()},
        {"label": "主人资料 owner.md", "ok": (APP_HOME / "owner.md").exists()},
        {"label": "长期记忆 memory.md", "ok": (APP_HOME / "memory.md").exists()},
        {"label": "本事文件夹", "ok": bool(abilities)},
    ]
    return {
        "ok": True,
        "name": cfg["name"],
        "version": VERSION,
        "runtime": "python",
        "provider": prov["id"],
        "provider_label": prov["label"],
        "model": cfg["model"],
        "channel": cfg.get("channel", "web"),
        "channels": cfg.get("channels", ["web", "terminal"]),
        "channel_labels": [channel_label(c) for c in cfg.get("channels", [])],
        "version_channel": cfg.get("version_channel", "stable"),
        "version_channel_label": version_channel_label(cfg.get("version_channel", "stable")),
        "has_key": bool(cfg.get("api_key")),
        "memory_count": memory_count,
        "abilities": abilities,
        "reminders": [{"text": r.get("text", ""), "due_at": r.get("due_at", 0)}
                      for r in reminders],
        "sessions_count": len(load_sessions()),
        "health": {"ok": all(c["ok"] for c in checks), "checks": checks},
        "usage": _usage_summary(),
        "browser": load_json(DATA_DIR / "browser_state.json",
                             {"running": False, "step": "空闲", "url": ""}),
        "channels_detail": _channels_detail(cfg),
        "heartbeat": _heartbeat_status(),
    }


# 通道状态卡：(id, 中文名, 凭证判断用的 config 键组, 未配置时的人话提示)
# 键组里任一组全部填了就算已配置；网页/终端不需要凭证。
_CHANNEL_DETAIL_DEFS = [
    ("web", "网页窗口", [], "用浏览器打开就能聊天"),
    ("terminal", "终端聊天", [], "在黑色窗口里打字聊天"),
    ("feishu_webhook", "飞书群通知", [("feishu_webhook",)],
     "还没填飞书群 webhook，填了 ola 就能往群里发消息"),
    ("feishu_bot", "飞书机器人", [("feishu_app_id", "feishu_app_secret")],
     "还没填飞书应用的 App ID 和 Secret，填了才能在飞书里跟 ola 对话"),
    ("telegram", "Telegram 机器人", [("telegram_bot_token",)],
     "还没填 Telegram 机器人 Token，填了就能在 Telegram 里聊天"),
    ("discord", "Discord", [("discord_webhook",), ("discord_bot_token",)],
     "还没填 Discord 频道 webhook，填了 ola 就能往频道发消息（Bot 接收预留）"),
    ("wecom", "企业微信",
     [("wecom_webhook",), ("wecom_corp_id", "wecom_corp_secret")],
     "还没填企业微信群 webhook，填了 ola 就能往群里发消息"),
    ("dingtalk", "钉钉",
     [("dingtalk_webhook",), ("dingtalk_app_key", "dingtalk_app_secret")],
     "还没填钉钉群 webhook，填了 ola 就能往群里发消息"),
    ("whatsapp", "WhatsApp", [("whatsapp_token",)],
     "还没填 WhatsApp Token；这是预留通道，需 Business 账号与审核"),
    ("wechat", "微信", [("wechat_app_id", "wechat_app_secret")],
     "还没填微信 AppID 和 Secret；这是预留通道，需公众号/企业微信资质与审核"),
]


def _channels_detail(cfg):
    """每个通道一张状态卡：是否开启、凭证是否填好、一句人话说明。

    企业微信/钉钉的凭证键不在 DEFAULT_CONFIG 里（load_config 会过滤掉），
    所以额外直读 config.json 原文来判断，避免填了也显示未配置。
    """
    raw = load_json(CONFIG_FILE, {})
    if not isinstance(raw, dict):
        raw = {}
    merged = dict(raw)
    merged.update(cfg)
    enabled_set = set(cfg.get("channels") or [])
    detail = []
    for cid, label, key_groups, hint in _CHANNEL_DETAIL_DEFS:
        configured = (not key_groups) or any(
            all(str(merged.get(k) or "").strip() for k in group)
            for group in key_groups)
        enabled = cid in enabled_set or cid == "web"
        if not configured:
            note = hint
        elif enabled:
            note = "已配置好，正在使用" if key_groups else hint + "，正在使用"
        else:
            note = "凭证已填好，还没开启这个通道"
        detail.append({"id": cid, "label": label, "enabled": enabled,
                       "configured": configured, "note": note})
    return detail


def _heartbeat_status():
    """主动心跳状态：与 cli/extra.py 的 system heartbeat 共用 data/system.json。

    heartbeat_enabled 缺省为开启，last_heartbeat 是 "YYYY-MM-DD HH:MM:SS"
    字符串（还没跑过则为空字符串），interval 是检查间隔秒数（30 分钟）。
    """
    data = load_json(DATA_DIR / "system.json", {})
    if not isinstance(data, dict):
        data = {}
    return {
        "enabled": bool(data.get("heartbeat_enabled", True)),
        "last": data.get("last_heartbeat") or "",
        "interval": 1800,
    }


def _market_catalog(query=""):
    """技能/插件市场列表：注册表条目 + 本机已装状态。"""
    from ..core.ecosystem import plugins_registry_data, search_registry
    installed_skills = {name for name, _ in load_ability_texts()}
    installed_plugins = set()
    for entry in plugins_registry_data().get("plugins", []):
        if entry.get("id"):
            installed_plugins.add(entry["id"])
        if entry.get("name"):
            installed_plugins.add(entry["name"])

    def items(kind, installed):
        return [{
            "id": e.get("id", ""),
            "name": e.get("name", ""),
            "description": e.get("description", ""),
            "version": e.get("version", ""),
            "installed": e.get("id") in installed
                         or e.get("name") in installed,
        } for e in search_registry(kind, query)]

    return {
        "ok": True,
        "q": query or "",
        "skills": items("skills", installed_skills),
        "plugins": items("plugins", installed_plugins),
    }


def _market_install(kind, item_id):
    """一键安装市场技能/插件，返回结果 dict（ok 标记成败，人话 message/error）。"""
    kind = {"skill": "skill", "skills": "skill",
            "plugin": "plugin", "plugins": "plugin"}.get(
                str(kind or "").strip().lower())
    item_id = str(item_id or "").strip()
    if not kind:
        return {"ok": False, "error": "要装的是技能还是插件没说清（kind 应为 skill 或 plugin）。"}
    if not item_id:
        return {"ok": False, "error": "没说要装哪一个（缺 id）。"}
    from ..core.ecosystem import (find_registry_entry, install_plugin_entry,
                                  install_skill_entry)
    entry = find_registry_entry(kind + "s", item_id)
    if not entry:
        return {"ok": False, "kind": kind, "id": item_id,
                "error": "市场里没找到这个%s：%s" % (
                    "技能" if kind == "skill" else "插件", item_id)}
    name = entry.get("name") or entry.get("id") or item_id
    try:
        if kind == "skill":
            dest, source = install_skill_entry(entry)
            return {"ok": True, "kind": kind, "id": entry.get("id", item_id),
                    "name": name, "version": entry.get("version", ""),
                    "installed": True, "source": source, "path": str(dest),
                    "message": "技能「%s」装好了（来源：%s），下次对话自动生效。"
                               % (name, source)}
        registered = install_plugin_entry(entry)
        return {"ok": True, "kind": kind, "id": registered.get("id", item_id),
                "name": registered.get("name", name),
                "version": registered.get("version", ""),
                "installed": True, "tools": registered.get("tools", []),
                "message": "插件「%s」装好了，它的工具已经注册，聊天时就能调用。"
                           % registered.get("name", name)}
    except Exception as e:
        return {"ok": False, "kind": kind, "id": entry.get("id", item_id),
                "name": name, "installed": False,
                "error": "安装失败：%s" % e}


def _usage_summary():
    try:
        from ..core.usage import usage_summary
        return usage_summary()
    except Exception:
        return {"calls": 0, "total_tokens": 0, "est_cost_cny": 0}

def _transcribe(body):
    """STT：把 base64 音频转发到 Whisper 兼容接口（stt_base_url 配置）。"""
    import base64
    import urllib.request
    import uuid as _uuid
    cfg = load_config()
    base = (cfg.get("stt_base_url") or "").rstrip("/")
    if not base:
        return {"ok": False, "error": "还没配置语音识别服务。"
                "在 config 里填 stt_base_url（Whisper 兼容接口地址）和 "
                "stt_api_key，或用浏览器自带语音输入按钮。"}
    audio_b64 = str(body.get("audio_base64") or "")
    if not audio_b64:
        return {"ok": False, "error": "没有收到音频。"}
    try:
        audio = base64.b64decode(audio_b64)
    except Exception:
        return {"ok": False, "error": "音频数据看不懂。"}
    boundary = "----olaagent" + _uuid.uuid4().hex
    parts = []
    parts.append(("--" + boundary + "\r\n"
                  'Content-Disposition: form-data; name="model"\r\n\r\n'
                  + (cfg.get("stt_model") or "whisper-1") + "\r\n").encode())
    parts.append(("--" + boundary + "\r\n"
                  'Content-Disposition: form-data; name="file"; '
                  'filename="audio.webm"\r\n'
                  "Content-Type: audio/webm\r\n\r\n").encode()
                 + audio + b"\r\n")
    parts.append(("--" + boundary + "--\r\n").encode())
    headers = {"Content-Type": "multipart/form-data; boundary=" + boundary}
    if cfg.get("stt_api_key"):
        headers["Authorization"] = "Bearer " + cfg["stt_api_key"]
    url = base if base.endswith("/audio/transcriptions") \
        else base + "/audio/transcriptions"
    req = urllib.request.Request(url, data=b"".join(parts),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {"ok": True, "text": data.get("text", "")}
    except Exception as e:
        return {"ok": False, "error": "语音识别失败：%s" % e}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 不往窗口刷日志，更不会记录 Key

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/health":
            self.send_json({"ok": True, "name": load_config()["name"]})
        elif path == "/api/status":
            self.send_json(build_status())
        elif path == "/api/settings":
            self.send_json(public_settings(load_config()))
        elif path == "/api/sessions":
            sessions = load_sessions()
            items = [
                {"id": s["id"], "title": s.get("title", "新对话"),
                 "created_at": s.get("created_at", 0), "count": len(s.get("messages", []))}
                for s in sessions.values()
            ]
            items.sort(key=lambda x: x["created_at"], reverse=True)
            self.send_json({"sessions": items})
        elif path == "/api/session":
            sid = (parse_qs(parsed.query).get("id") or [""])[0]
            sess = load_sessions().get(sid)
            self.send_json({"messages": sess["messages"] if sess else []})
        elif path == "/api/notifications":
            self.send_json({"notifications": load_json(NOTIFICATIONS_FILE, [])})
        elif path == "/api/usage":
            self.send_json(_usage_summary())
        elif path == "/api/reminders":
            self.send_json({"reminders": load_json(REMINDERS_FILE, [])})
        elif path == "/api/learning":
            from ..core import learning
            self.send_json(learning.learning_status())
        elif path == "/api/market":
            query = (parse_qs(parsed.query).get("q") or [""])[0]
            try:
                self.send_json(_market_catalog(query))
            except Exception as e:
                self.send_json({"ok": False, "q": query, "skills": [],
                                "plugins": [],
                                "error": "市场列表读不出来：%s" % e})
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        body = self.read_json()
        if path == "/api/settings":
            cfg = load_config()
            if body.get("name"):
                cfg["name"] = str(body["name"])[:40]
            if body.get("model"):
                cfg["model"] = str(body["model"]).strip()
            if body.get("base_url"):
                cfg["base_url"] = str(body["base_url"]).strip()
            if body.get("api_key"):
                cfg["api_key"] = str(body["api_key"]).strip()
            if body.get("clear_key"):
                cfg["api_key"] = ""
            if body.get("feishu_webhook"):
                cfg["feishu_webhook"] = str(body["feishu_webhook"]).strip()
            if body.get("clear_feishu"):
                cfg["feishu_webhook"] = ""
            if body.get("provider") in [p["id"] for p in PROVIDERS]:
                cfg["provider"] = body["provider"]
            if body.get("channel") in [c["id"] for c in CHANNELS]:
                cfg["channel"] = body["channel"]
            if isinstance(body.get("channels"), list):
                cfg["channels"] = [c for c in body["channels"]
                                   if c in [x["id"] for x in CHANNELS]] or cfg["channels"]
            if body.get("version_channel") in [v["id"] for v in VERSION_CHANNELS]:
                cfg["version_channel"] = body["version_channel"]
            if body.get("feishu_app_id"):
                cfg["feishu_app_id"] = str(body["feishu_app_id"]).strip()
            if body.get("feishu_app_secret"):
                cfg["feishu_app_secret"] = str(body["feishu_app_secret"]).strip()
            with LOCK:
                save_config(cfg)
            self.send_json(public_settings(cfg))
        elif path == "/api/chat":
            message = str(body.get("message", "")).strip()
            image = str(body.get("image", "")).strip() or None
            if not message and not image:
                self.send_json({"status": "error", "reply": "你还没说话呢。", "tool_events": []})
                return
            self.send_json(start_chat(str(body.get("session_id", "")),
                                      message, image=image))
        elif path == "/api/approve":
            self.send_json(resolve_approval(
                str(body.get("approval_id", "")), bool(body.get("approved"))))
        elif path == "/channels/feishu/event":
            from .im import handle_feishu_event
            status, payload = handle_feishu_event(body)
            self.send_json(payload, status)
        elif path == "/api/stt":
            self.send_json(_transcribe(body))
        elif path == "/api/learning/action":
            from ..core import learning
            action = str(body.get("action", ""))
            ident = str(body.get("id", ""))
            message = ""
            with LOCK:
                if action == "toggle":
                    cfg = load_config()
                    cfg["learning"] = not learning.learning_enabled(cfg)
                    save_config(cfg)
                    message = "自主学习已" + ("开启" if cfg["learning"] else "关闭")
                elif action == "undo":
                    entry = learning.undo_learning(ident)
                    message = ("已撤销：" + entry["title"]) if entry else "没找到或已撤销"
                elif action == "approve":
                    skill = learning.approve_skill(ident)
                    message = ("自创技能已批准：" + skill["name"]) if skill else "没找到这个技能"
                elif action == "delete-skill":
                    skill = learning.delete_self_skill(ident)
                    message = ("自创技能已删除：" + skill["name"]) if skill else "没找到这个技能"
                elif action == "consolidate":
                    result = learning.consolidate_memory()
                    message = "记忆整理完成：去重 %d、归档 %d、画像 %d 条" % (
                        result.get("deduped", 0), result.get("archived", 0),
                        len(result.get("profile") or []))
                elif action == "upgrade-check":
                    result = learning.upgrade_check()
                    message = ("有新版 v%s，终端运行 olaagent learn upgrade 一键升级"
                               % result["latest"]) if result.get("has_update") \
                        else ("检查失败：" + result["error"]) if result.get("error") \
                        else "已是最新版本"
            self.send_json({"ok": True, "message": message})
        elif path == "/api/market/install":
            with LOCK:
                self.send_json(_market_install(body.get("kind"),
                                               body.get("id")))
        elif path in ("/api/browser/pause", "/api/browser/resume",
                      "/api/browser/stop"):
            state = load_json(DATA_DIR / "browser_state.json", {})
            if path.endswith("pause"):
                state["paused"] = True
                state["step"] = "已暂停"
            elif path.endswith("resume"):
                state["paused"] = False
                state["step"] = "继续"
            else:
                state["stopped"] = True
                state["step"] = "已停止"
            save_json(DATA_DIR / "browser_state.json", state)
            self.send_json({"ok": True, "browser": state})
        elif path.startswith("/hooks/"):
            name = path[len("/hooks/"):]
            data = load_json(DATA_DIR / "webhooks.json", {"webhooks": [], "events": []})
            known = [h.get("name") for h in data.get("webhooks", [])]
            if name not in known:
                self.send_json({"error": "unknown webhook"}, 404)
                return
            data.setdefault("events", []).append(
                {"name": name, "body": body, "ts": __import__("time").time()})
            save_json(DATA_DIR / "webhooks.json", data)
            self.send_json({"ok": True, "webhook": name})
        elif path == "/api/notifications/read":
            with LOCK:
                notes = load_json(NOTIFICATIONS_FILE, [])
                for n in notes:
                    n["read"] = True
                save_json(NOTIFICATIONS_FILE, notes)
            self.send_json({"ok": True})
        else:
            self.send_json({"error": "not found"}, 404)


def open_app_window(url):
    """优先用 Edge/Chrome 的应用窗口打开（没有地址栏，像桌面软件），不行再退回默认浏览器。"""
    if sys.platform.startswith("win"):
        candidates = [
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        ]
        for exe in candidates:
            if os.path.isfile(exe):
                try:
                    subprocess.Popen([exe, "--app=" + url, "--window-size=980,760"])
                    return
                except Exception:
                    break
    webbrowser.open(url)


def serve():
    ensure_dirs()
    cfg = load_config()
    threading.Thread(target=reminder_worker, daemon=True).start()
    try:
        from .im import start_channel_workers
        start_channel_workers()
    except Exception:
        pass
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = "http://127.0.0.1:%d" % PORT
    print("=" * 46)
    print("  %s 已经醒了" % cfg["name"])
    print("  ola 的窗口马上打开（地址 %s）" % url)
    print("  想让它休息：关掉这个窗口，或者按 Ctrl+C")
    print("=" * 46)
    if not os.environ.get("OLA_NO_BROWSER"):
        threading.Timer(0.8, lambda: open_app_window(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n%s 去休息了，下次见。" % cfg["name"])
