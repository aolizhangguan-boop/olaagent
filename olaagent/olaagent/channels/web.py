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
    }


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
            from ..core.config import DATA_DIR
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
