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

from ..abilities.loader import ability_names
from ..core.config import (APP_HOME, CHANNELS, CONFIG_FILE, DATA_DIR, HOST, LOCK,
                           NOTIFICATIONS_FILE, PORT, PROVIDERS,
                           REMINDERS_FILE, VERSION, VERSION_CHANNELS,
                           channel_label, ensure_dirs, load_config, load_json,
                           provider_by_id, public_settings, save_config,
                           save_json, version_channel_label)
from ..memory.store import read_text_file
from ..core.loop import cancel_chat, resolve_approval, start_chat
from ..core.sessions import list_sessions, load_sessions
from ..scheduler.reminders import reminder_worker
from ..ui.page import HTML_PAGE



_STATUS_CACHE = {"at": 0.0, "data": None}
_STATUS_TTL = 3.0  # 全量状态短缓存：轮询/连点不重复聚合


def build_status(refresh_update=True, lite=False):
    """仪表盘状态概览：模型/通道/版本、记忆条数、本事、提醒、会话、健康。

    lite=True 只回浏览器/心跳/版本（前端高频轮询用），不做全量聚合；
    全量结果缓存 3 秒。旧版每 3 秒全量聚合含全库安全审计，实测约 940ms。
    """
    import copy
    import time as _time
    if lite:
        cfg = load_config()
        return {
            "ok": True, "lite": True, "name": cfg["name"],
            "version": VERSION, "runtime": "python",
            "browser": load_json(DATA_DIR / "browser_state.json",
                                 {"running": False, "step": "空闲", "url": ""}),
            "heartbeat": _heartbeat_status(),
        }
    now = _time.time()
    if _STATUS_CACHE["data"] is not None \
            and now - _STATUS_CACHE["at"] < _STATUS_TTL:
        return copy.deepcopy(_STATUS_CACHE["data"])
    cfg = load_config()
    prov = provider_by_id(cfg.get("provider", "deepseek"))
    memory_text = read_text_file("memory.md")
    memory_count = sum(1 for line in memory_text.splitlines()
                       if line.strip().startswith("- "))
    abilities = ability_names()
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
    result = {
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
        "computer": _computer_status(cfg),
        "update": _update_status(refresh=refresh_update),
        "tasks": _tasks_status(),
        "automation": _automation_status(),
        "security": _security_status(cfg),
    }
    _STATUS_CACHE["at"] = now
    _STATUS_CACHE["data"] = copy.deepcopy(result)
    return result


def _computer_status(cfg):
    from ..core.activity import recent_computer_actions
    from ..core.config import (USER_HOME, WORKSPACE, command_confirm_mode,
                               file_access_mode, freedom_mode)
    shot = load_json(DATA_DIR / "last_screenshot.json", {})
    try:
        from ..core.takeover import takeover_state
        takeover = takeover_state()
    except Exception:
        takeover = {}
    try:
        from ..tools.desktop import mouse_position
        pos = mouse_position()
        if pos:
            takeover["mouse"] = pos
    except Exception:
        pass
    return {
        "freedom": freedom_mode(cfg),
        "file_access": file_access_mode(cfg),
        "command_confirm": command_confirm_mode(cfg),
        "user_home": str(USER_HOME),
        "workspace": str(WORKSPACE),
        "actions": recent_computer_actions(50),
        "last_screenshot": shot if isinstance(shot, dict) else {},
        "takeover": takeover,
    }


def _update_status(refresh=True):
    """当前版本 + 新版提示（结果缓存 6 小时，过期后台刷新不阻塞页面）。"""
    import time as _time
    cache_file = DATA_DIR / "update_check.json"
    cache = load_json(cache_file, {})
    if not isinstance(cache, dict):
        cache = {}
    fresh = _time.time() - float(cache.get("checked_at") or 0) < 6 * 3600
    if refresh and not fresh:
        def _refresh():
            try:
                from ..core.updater import check_update
                result = check_update(timeout=10)
                result["checked_at"] = _time.time()
                save_json(cache_file, result)
            except Exception:
                pass
        threading.Thread(target=_refresh, daemon=True).start()
    return {
        "current": VERSION,
        "latest": cache.get("latest") or "",
        "has_update": bool(cache.get("has_update")),
        "notes": cache.get("notes") or "",
        "error": cache.get("error") or "",
        "checked_at": cache.get("checked_at") or 0,
        "repo": "https://github.com/aolizhangguan-boop/olaagent",
    }


def _tasks_status():
    try:
        from ..core.tasks import tasks_summary
        summary = tasks_summary()
        try:
            from ..core.loop import pending_questions
            summary["questions"] = pending_questions()
        except Exception:
            summary["questions"] = []
        return summary
    except Exception as e:
        return {"ok": False, "subagents": [], "goals": [], "agents": [],
                "error": str(e)}


def _automation_status():
    try:
        from ..core.automation import automation_summary
        return automation_summary()
    except Exception as e:
        return {"cron": [], "watchers": [], "webhooks": [], "hooks": {},
                "runs": [], "error": str(e)}


def _security_status(cfg):
    try:
        from ..core.security import security_audit
        return security_audit(cfg)
    except Exception as e:
        return {"ok": False, "checks": [], "error": str(e)}


def _models_payload(cfg=None):
    cfg = cfg or load_config()
    prov = provider_by_id(cfg.get("provider"))
    from ..core.config import mask_secret
    fallbacks = []
    try:
        from ..core.brain import load_fallbacks
        fallbacks = load_fallbacks()
    except Exception:
        fallbacks = []
    return {
        "ok": True,
        "current": {
            "provider": prov["id"], "provider_label": prov["label"],
            "model": cfg.get("model", ""), "base_url": cfg.get("base_url", ""),
            "has_key": bool(cfg.get("api_key")),
            "api_key_masked": mask_secret(cfg.get("api_key") or ""),
            "need_key": bool(prov.get("need_key")),
        },
        "providers": [{
            "id": item["id"], "label": item["label"],
            "group": item.get("group", ""), "base_url": item.get("base_url", ""),
            "need_key": bool(item.get("need_key")),
            "models": item.get("models", []),
            "default_model": item.get("default_model", ""),
        } for item in PROVIDERS],
        "fallbacks": fallbacks,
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
     "还没填 Discord webhook 或 Bot Token；Bot Token 可长连接接收，webhook 可发送"),
    ("wecom", "企业微信",
     [("wecom_webhook",), ("wecom_corp_id", "wecom_corp_secret")],
     "还没填企业微信群 webhook，填了 ola 就能往群里发消息"),
    ("dingtalk", "钉钉",
     [("dingtalk_webhook",), ("dingtalk_app_key", "dingtalk_app_secret")],
     "还没填钉钉群 webhook，填了 ola 就能往群里发消息"),
    ("whatsapp", "WhatsApp", [("whatsapp_token",)],
     "WhatsApp 需 Business 账号、号码与模板审核；替代方案：飞书/企业微信/Telegram"),
    ("wechat", "微信", [("wechat_app_id", "wechat_app_secret")],
     "个人微信无官方机器人接口；替代方案：飞书/企业微信/Telegram"),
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
    installed_skills = set(ability_names())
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
            "author": e.get("author", ""),
            "tags": e.get("tags") or [],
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


def _market_uninstall(kind, item_id):
    """卸载市场技能/插件，返回结果 dict。"""
    kind = {"skill": "skill", "skills": "skill",
            "plugin": "plugin", "plugins": "plugin"}.get(
                str(kind or "").strip().lower())
    item_id = str(item_id or "").strip()
    if not kind or not item_id:
        return {"ok": False, "error": "要卸的是技能还是插件没说清（kind/id）。"}
    from ..core.ecosystem import (find_registry_entry,
                                  uninstall_plugin_entry,
                                  uninstall_skill_entry)
    entry = find_registry_entry(kind + "s", item_id)
    if not entry:
        return {"ok": False, "kind": kind, "id": item_id,
                "error": "市场里没找到这个%s：%s" % (
                    "技能" if kind == "skill" else "插件", item_id)}
    name = entry.get("name") or entry.get("id") or item_id
    try:
        removed = (uninstall_skill_entry(entry) if kind == "skill"
                   else uninstall_plugin_entry(entry))
        return {"ok": True, "kind": kind, "id": entry.get("id", item_id),
                "name": name, "installed": False,
                "message": ("「%s」卸载好了。" % name) if removed
                           else "「%s」本来就没装。" % name}
    except Exception as e:
        return {"ok": False, "kind": kind, "id": entry.get("id", item_id),
                "name": name, "error": "卸载失败：%s" % e}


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


def _automation_action(body):
    """自动任务页真操作：cron 增删启停、提醒增删、watcher 删除。"""
    import time as _time
    import uuid as _uuid
    from ..core.automation import (CRON_FILE, parse_cron_expression,
                                   remove_watcher)
    action = str(body.get("action") or "")
    ident = str(body.get("id") or "")
    try:
        with LOCK:
            if action.startswith("cron-"):
                data = load_json(CRON_FILE, {"jobs": [], "runs": []})
                if not isinstance(data, dict):
                    data = {"jobs": [], "runs": []}
                jobs = data.setdefault("jobs", [])
                if action == "cron-create":
                    text = str(body.get("text") or "").strip()
                    if not text:
                        return {"ok": False, "error": "任务内容不能为空"}
                    expr = str(body.get("expr") or "").strip() or None
                    if expr:
                        parse_cron_expression(expr)
                    every = body.get("every_minutes")
                    at = str(body.get("at") or "").strip() or None
                    if not expr and not every and not at:
                        return {"ok": False, "error": "要填 cron 表达式、间隔分钟或每天时间"}
                    message = str(body.get("message") or "").strip() or None
                    job = {"id": _uuid.uuid4().hex[:8], "text": text,
                           "expr": expr, "expression": expr,
                           "every_minutes": float(every) if every else None,
                           "at": at, "message": message,
                           "action_type": "message" if message else "notify",
                           "action": message or text, "enabled": True,
                           "created_at": _time.time(), "last_run": None}
                    jobs.append(job)
                    save_json(CRON_FILE, data)
                    return {"ok": True, "job": job, "message": "定时任务已添加"}
                job = next((j for j in jobs if str(j.get("id")) == ident), None)
                if not job:
                    return {"ok": False, "error": "没找到这个定时任务"}
                if action == "cron-toggle":
                    job["enabled"] = bool(body.get("enabled", not job.get("enabled")))
                    save_json(CRON_FILE, data)
                    return {"ok": True, "job": job,
                            "message": "已开启" if job["enabled"] else "已关闭"}
                if action == "cron-delete":
                    data["jobs"] = [j for j in jobs if str(j.get("id")) != ident]
                    save_json(CRON_FILE, data)
                    return {"ok": True, "message": "定时任务已删除"}
            if action == "watcher-delete":
                ok = remove_watcher(ident)
                return {"ok": bool(ok),
                        "message": "监听已删除" if ok else "没找到这个监听"}
            if action.startswith("reminder-"):
                reminders = load_json(REMINDERS_FILE, [])
                if not isinstance(reminders, list):
                    reminders = []
                if action == "reminder-create":
                    text = str(body.get("text") or "").strip()
                    due = float(body.get("due_at") or 0)
                    if not text or not due:
                        return {"ok": False, "error": "提醒内容和时间都要填"}
                    item = {"id": _uuid.uuid4().hex[:8], "text": text,
                            "due_at": due, "fired": False,
                            "created_at": _time.time()}
                    reminders.append(item)
                    save_json(REMINDERS_FILE, reminders)
                    return {"ok": True, "reminder": item, "message": "提醒已添加"}
                if action == "reminder-delete":
                    before = len(reminders)
                    reminders = [r for r in reminders
                                 if str(r.get("id")) != ident]
                    save_json(REMINDERS_FILE, reminders)
                    return {"ok": len(reminders) != before,
                            "message": "提醒已删除" if len(reminders) != before
                            else "没找到这个提醒"}
        return {"ok": False, "error": "未知自动任务动作"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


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


    def _stream_chat(self, path, body):
        """NDJSON 真流式：delta/tool/approval/done/error 逐行推送。"""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def emit(event):
            try:
                self.wfile.write((json.dumps(event, ensure_ascii=False)
                                  + "\n").encode("utf-8"))
                self.wfile.flush()
            except Exception:
                pass

        try:
            if path == "/api/chat/stream":
                message = str(body.get("message", "")).strip()
                image = str(body.get("image", "")).strip() or None
                if not message and not image:
                    emit({"type": "error", "reply": "你还没说话呢。"})
                    return
                result = start_chat(str(body.get("session_id", "")),
                                    message, image=image, on_event=emit)
            else:
                result = resolve_approval(
                    str(body.get("approval_id", "")),
                    bool(body.get("approved")), on_event=emit,
                    scope=str(body.get("scope") or "once"))
            if result.get("status") == "approval":
                emit({"type": "approval",
                      "approval_id": result.get("approval_id", ""),
                      "command": result.get("command", ""),
                      "session_id": result.get("session_id", ""),
                      "tool_events": result.get("tool_events", [])})
            elif result.get("status") == "error":
                emit({"type": "error", "reply": result.get("reply", ""),
                      "session_id": result.get("session_id", "")})
            else:
                emit({"type": "done", "status": result.get("status", "ok"),
                      "session_id": result.get("session_id", ""),
                      "reply": result.get("reply", ""),
                      "tool_events": result.get("tool_events", [])})
        except Exception as e:
            emit({"type": "error", "reply": "流式对话失败：%s" % e})

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            # 291KB 单文件：gzip + ETag，刷新/重开不重复全量传输与解析
            import gzip as _gzip
            import hashlib as _hashlib
            raw = HTML_PAGE.encode("utf-8")
            etag = '"%s"' % _hashlib.sha256(raw).hexdigest()[:16]
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            body = raw
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            if "gzip" in (self.headers.get("Accept-Encoding") or ""):
                body = _gzip.compress(raw, compresslevel=6)
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/health":
            self.send_json({"ok": True, "name": load_config()["name"]})
        elif path == "/api/status":
            lite = (parse_qs(parsed.query).get("lite") or [""])[0] \
                in ("1", "true")
            self.send_json(build_status(lite=lite))
        elif path == "/api/settings":
            self.send_json(public_settings(load_config()))
        elif path == "/api/sessions":
            qs = parse_qs(parsed.query)
            query = (qs.get("q") or [""])[0]
            group = (qs.get("group") or [None])[0]
            archived_raw = (qs.get("archived") or [""])[0]
            archived = None if archived_raw in ("", "all") else \
                archived_raw in ("1", "true", "yes")
            from ..core.sessions import search_sessions, session_groups
            self.send_json({
                "ok": True,
                "sessions": list_sessions(query, group=group,
                                          archived=archived),
                "groups": session_groups(),
                "search_hits": search_sessions(query) if query else [],
            })
        elif path == "/api/models":
            self.send_json(_models_payload())
        elif path == "/api/tasks":
            summary = _tasks_status()
            summary["automations"] = _automation_status()
            summary["ok"] = True
            summary["tasks"] = dict(summary)
            self.send_json(summary)
        elif path == "/api/memory/search":
            query = (parse_qs(parsed.query).get("q") or [""])[0]
            from ..core.memory_search import search_memory
            self.send_json({"ok": True, "results": search_memory(query)})
        elif path == "/api/session":
            qs = parse_qs(parsed.query)
            sid = (qs.get("id") or [""])[0]
            sess = load_sessions().get(sid)
            messages = sess["messages"] if sess else []
            total = len(messages)
            # 长会话分页：默认只回最近 60 条，before 为已加载的最早下标
            try:
                limit = max(1, min(200, int((qs.get("limit") or [60])[0])))
            except Exception:
                limit = 60
            try:
                before = int((qs.get("before") or [total])[0])
            except Exception:
                before = total
            before = max(0, min(total, before))
            start = max(0, before - limit)
            self.send_json({"messages": messages[start:before],
                            "total": total, "start": start,
                            "has_more": start > 0})
        elif path == "/api/notifications":
            self.send_json({"notifications": load_json(NOTIFICATIONS_FILE, [])})
        elif path == "/api/usage":
            self.send_json(_usage_summary())
        elif path == "/api/reminders":
            self.send_json({"reminders": load_json(REMINDERS_FILE, [])})
        elif path == "/api/automation":
            payload = _automation_status()
            payload["ok"] = "error" not in payload
            payload["reminders"] = load_json(REMINDERS_FILE, [])
            self.send_json(payload)
        elif path == "/api/learning":
            from ..core import learning
            self.send_json(learning.learning_status())
        elif path == "/api/computer":
            self.send_json({"ok": True, "computer": _computer_status(load_config()),
                            "update": _update_status(), "version": VERSION})
        elif path == "/api/computer/screenshot":
            import base64 as _b64
            import time as _time
            query = parse_qs(parsed.query)
            if (query.get("refresh") or [""])[0] in ("1", "true"):
                shot0 = load_json(DATA_DIR / "last_screenshot.json", {})
                last_ts = float(shot0.get("ts") or 0) if isinstance(shot0, dict) else 0
                if _time.time() - last_ts > 1.0:
                    try:
                        from ..tools.desktop import capture_screen
                        capture_screen(max_width=1280, live=True)
                    except Exception:
                        pass
            shot = load_json(DATA_DIR / "last_screenshot.json", {})
            shot_path = str(shot.get("path") or "") if isinstance(shot, dict) else ""
            data_url = ""
            try:
                from pathlib import Path as _P
                from ..core.config import WORKSPACE as _WS
                sp = _P(shot_path)
                if shot_path and sp.exists() and str(sp.resolve()).startswith(
                        str(_WS.resolve())):
                    data_url = "data:image/png;base64," + _b64.b64encode(
                        sp.read_bytes()).decode()
            except Exception:
                data_url = ""
            try:
                from ..core.takeover import takeover_state
                takeover = takeover_state()
            except Exception:
                takeover = {}
            self.send_json({"ok": bool(data_url), "data_url": data_url,
                            "path": shot_path, "takeover": takeover,
                            "width": shot.get("width") if isinstance(shot, dict) else 0,
                            "height": shot.get("height") if isinstance(shot, dict) else 0,
                            "screen": shot.get("screen") if isinstance(shot, dict) else {}})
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
            # 通道凭证防错：填了通道字段先做格式校验，错了整单不保存、
            # 旧配置不动，并把正确格式告诉前端（防飞书填错类问题）。
            try:
                from ..core.channel_config import (CHANNEL_FIELDS,
                                                   validate_channel_fields)
                for _channel, _fields in CHANNEL_FIELDS.items():
                    _values = {k: body[k] for k, _l, _s, _r in _fields
                               if body.get(k)}
                    if _values:
                        _errors, _merged = validate_channel_fields(
                            _channel, _values, cfg)
                        # 只拦本次填的字段的格式错误，不因旧配置缺字段拦保存
                        _errors = [e for e in _errors if "还没填" not in e]
                        if _errors:
                            self.send_json({"ok": False, "error":
                                            "通道凭证格式不对，没有保存："
                                            + "；".join(_errors)})
                            return
            except Exception:
                pass
            if body.get("name"):
                cfg["name"] = str(body["name"])[:40]
            if body.get("model"):
                cfg["model"] = str(body["model"]).strip()
            if body.get("base_url"):
                cfg["base_url"] = str(body["base_url"]).strip()
            explicit_clear = []
            key_warning = ""
            if body.get("api_key"):
                from ..core.models_live import clean_key, validate_api_key
                new_key = clean_key(body["api_key"])
                v_provider = body.get("provider") or cfg.get("provider")
                v_base = body.get("base_url") or cfg.get("base_url", "")
                status, note = validate_api_key(v_provider, v_base, new_key)
                if status == "invalid":
                    self.send_json({"ok": False, "key_invalid": True,
                                    "error": note + "没有保存，请重填。"})
                    return
                if status == "unknown":
                    key_warning = note
                cfg["api_key"] = new_key
            if body.get("clear_key"):
                cfg["api_key"] = ""
                explicit_clear.append("api_key")
            if body.get("feishu_webhook"):
                cfg["feishu_webhook"] = str(body["feishu_webhook"]).strip()
            if body.get("clear_feishu"):
                cfg["feishu_webhook"] = ""
                explicit_clear.append("feishu_webhook")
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
            # 客户端完整设置：自由度/语音/主题/桌面/通道凭证（只写不回显明文）
            if body.get("freedom") in ("high", "medium", "low"):
                from ..core.config import apply_freedom
                apply_freedom(cfg, body["freedom"])
            if body.get("file_access") in ("sandbox", "home", "full"):
                cfg["file_access"] = body["file_access"]
                cfg["freedom_migrated"] = True  # 用户主动选择，不被迁移覆盖
            if body.get("command_confirm") in ("always", "dangerous", "never"):
                cfg["command_confirm"] = body["command_confirm"]
            if body.get("theme") in ("light", "dark", "system"):
                cfg["theme"] = body["theme"]
                cfg["theme_migrated"] = True  # 用户手动选择，迁移不再覆盖
            for key in ("tts_provider", "stt_base_url", "stt_model", "language",
                        "desktop_hotkey", "telegram_bot_token",
                        "discord_bot_token", "discord_webhook",
                        "wecom_webhook", "dingtalk_webhook",
                        "dingtalk_secret", "feishu_verification_token",
                        "feishu_encrypt_key"):
                if body.get(key):
                    cfg[key] = str(body[key]).strip()
            if body.get("stt_api_key"):
                cfg["stt_api_key"] = str(body["stt_api_key"]).strip()
            if isinstance(body.get("desktop_autostart"), bool):
                cfg["desktop_autostart"] = body["desktop_autostart"]
            if isinstance(body.get("close_to_tray"), bool):
                cfg["close_to_tray"] = body["close_to_tray"]
            # 重型版设置：thinking/搜索/图像/TTS/出网（密钥只写不回显）
            if body.get("thinking") in ("off", "low", "medium", "high", "auto"):
                cfg["thinking"] = body["thinking"]
            if isinstance(body.get("fast_model_routing"), bool):
                cfg["fast_model_routing"] = body["fast_model_routing"]
            if isinstance(body.get("fast_model"), str):
                cfg["fast_model"] = body["fast_model"].strip()[:80]
            if body.get("search_provider") in (
                    "duckduckgo", "brave", "tavily", "serpapi", "custom"):
                cfg["search_provider"] = body["search_provider"]
            for key in ("search_base_url", "image_base_url", "image_model",
                        "image_size", "tts_base_url", "tts_model", "tts_voice"):
                if body.get(key):
                    cfg[key] = str(body[key]).strip()
            for key in ("search_api_key", "image_api_key", "tts_api_key"):
                if body.get(key):
                    cfg[key] = str(body[key]).strip()
            if body.get("egress_mode") in ("off", "allowlist"):
                cfg["egress_mode"] = body["egress_mode"]
            if isinstance(body.get("egress_allowlist"), list):
                cfg["egress_allowlist"] = [
                    str(x).strip() for x in body["egress_allowlist"] if str(x).strip()]
            if isinstance(body.get("heavy_preset"), bool):
                cfg["heavy_preset"] = body["heavy_preset"]
            if body.get("fallback_model") is not None:
                fallback = str(body.get("fallback_model") or "").strip()
                if fallback:
                    if ":" in fallback:
                        f_provider, f_model = fallback.split(":", 1)
                    else:
                        f_provider, f_model = cfg.get("provider", ""), fallback
                    f_prov = provider_by_id(f_provider)
                    save_json(DATA_DIR / "models.json", {"fallbacks": [{
                        "provider": f_prov["id"], "model": f_model.strip(),
                        "base_url": f_prov.get("base_url", ""),
                        "api_key": cfg.get("api_key", "")
                        if f_prov["id"] == cfg.get("provider") else "",
                    }]})
                else:
                    save_json(DATA_DIR / "models.json", {"fallbacks": []})
            with LOCK:
                save_config(cfg, explicit_clear=explicit_clear)
            payload = public_settings(cfg)
            if key_warning:
                payload["warning"] = key_warning
            self.send_json(payload)
        elif path == "/api/sessions/action":
            from ..core.sessions import (archive_session, create_session,
                                         delete_session, pin_session,
                                         rename_session, session_groups,
                                         set_session_group)
            action = str(body.get("action") or "")
            sid = str(body.get("id") or "")
            if action == "create":
                sess = create_session(str(body.get("title") or "新对话"),
                                      group=str(body.get("group") or ""))
                self.send_json({"ok": True, "session": {
                    "id": sess["id"], "title": sess["title"],
                    "created_at": sess["created_at"],
                    "updated_at": sess["updated_at"], "count": 0,
                    "preview": ""}, "sessions": list_sessions()})
            elif action == "rename":
                sess = rename_session(sid, str(body.get("title") or ""))
                self.send_json({"ok": bool(sess),
                                "message": "已重命名" if sess else "没找到这个对话",
                                "sessions": list_sessions()})
            elif action == "delete":
                ok = delete_session(sid)
                self.send_json({"ok": ok,
                                "message": "已删除" if ok else "没找到这个对话",
                                "sessions": list_sessions(),
                                "groups": session_groups()})
            elif action in ("group", "archive", "unarchive", "pin", "unpin"):
                if action == "group":
                    sess = set_session_group(sid, str(body.get("group") or ""))
                    message = "已移动到分组" if sess else "没找到这个对话"
                elif action in ("archive", "unarchive"):
                    sess = archive_session(sid, action == "archive")
                    message = "已归档" if action == "archive" else "已取消归档"
                else:
                    sess = pin_session(sid, action == "pin")
                    message = "已置顶" if action == "pin" else "已取消置顶"
                self.send_json({"ok": bool(sess),
                                "message": message if sess else "没找到这个对话",
                                "sessions": list_sessions(archived=None),
                                "groups": session_groups()})
            else:
                self.send_json({"ok": False, "error": "未知会话动作"}, 400)
        elif path == "/api/tasks/action":
            from ..core.tasks import (cancel_subagent, collect_subagents,
                                      create_goal, delete_goal,
                                      spawn_subagent, update_goal)
            action = str(body.get("action") or "")
            try:
                if action == "spawn":
                    item = spawn_subagent(
                        str(body.get("task") or body.get("message") or ""),
                        title=str(body.get("title") or ""),
                        agent_id=str(body.get("agent_id") or "main"),
                        goal_id=str(body.get("goal_id") or ""),
                        visibility=str(body.get("visibility") or "visible"),
                        model=str(body.get("model") or ""),
                        provider=str(body.get("provider") or ""),
                        thinking=str(body.get("thinking") or ""))
                    result = {"ok": True, "subagent": item,
                              "message": "子代理已在后台开始干活"}
                elif action == "collect":
                    collect = collect_subagents(body.get("ids") or None)
                    result = {"ok": True, "collect": collect,
                              "message": collect["summary"]}
                elif action == "cancel":
                    item = cancel_subagent(str(body.get("id") or ""))
                    result = {"ok": bool(item), "subagent": item,
                              "message": "已请求取消" if item else "没找到子代理"}
                elif action == "goal-create":
                    item = create_goal(str(body.get("title") or ""),
                                       str(body.get("note") or body.get("notes") or ""))
                    result = {"ok": True, "goal": item, "message": "目标已创建"}
                elif action == "goal-update":
                    item = update_goal(
                        str(body.get("id") or ""),
                        title=body.get("title"), status=body.get("status"),
                        progress=body.get("progress"), notes=body.get("note") or body.get("notes"))
                    result = {"ok": bool(item), "goal": item,
                              "message": "目标已更新" if item else "没找到目标"}
                elif action == "goal-delete":
                    ok = delete_goal(str(body.get("id") or ""))
                    result = {"ok": ok,
                              "message": "目标已删除" if ok else "没找到目标"}
                else:
                    result = {"ok": False, "error": "未知任务动作"}
            except Exception as e:
                result = {"ok": False, "error": str(e)}
            summary = _tasks_status()
            result.update({"subagents": summary.get("subagents", []),
                           "goals": summary.get("goals", []),
                           "board": summary.get("board", {}),
                           "questions": summary.get("questions", []),
                           "tasks": summary,
                           "automations": _automation_status()})
            self.send_json(result, 200 if result.get("ok") else 400)
        elif path == "/api/chat/cancel":
            from ..core.tasks import cancel_subagent, list_subagents
            session_id = str(body.get("session_id", ""))
            cancelled = cancel_chat(session_id)
            sub_cancelled = 0
            for task in list_subagents(50):
                if task.get("status") in ("queued", "running", "cancelling"):
                    cancel_subagent(task["id"])
                    sub_cancelled += 1
            self.send_json({"ok": True, "cancelled": cancelled,
                            "subagents_cancelled": sub_cancelled,
                            "message": "已停止" if cancelled or sub_cancelled
                            else "没有正在运行的对话"})
        elif path in ("/api/agent/shutdown", "/api/agent/restart"):
            from ..core.service_control import (schedule_restart,
                                                schedule_shutdown)
            if path.endswith("shutdown"):
                ok = schedule_shutdown()
                self.send_json({"ok": ok, "action": "shutdown",
                                "message": "Agent 正在关闭。重新开启："
                                           "终端运行 olaagent gateway start，"
                                           "或双击「启动」。" if ok else
                                           "关闭失败：服务不在运行状态。"})
            else:
                ok = schedule_restart()
                self.send_json({"ok": ok, "action": "restart",
                                "message": "Agent 正在重启，几秒后自动回来。"
                                           if ok else
                                           "重启失败：请在终端运行 "
                                           "olaagent restart。"})
        elif path in ("/api/chat/stream", "/api/approve/stream"):
            self._stream_chat(path, body)
        elif path == "/api/update/apply":
            from ..core.updater import self_update
            result = self_update()
            self.send_json({"ok": bool(result.get("ok")),
                            "message": result.get("message", ""),
                            "error": result.get("error", ""),
                            "update": _update_status()})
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
                str(body.get("approval_id", "")),
                bool(body.get("approved", body.get("approve"))),
                scope=str(body.get("scope") or "once")))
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
        elif path == "/api/computer":
            from ..core.config import apply_freedom
            cfg = load_config()
            action = str(body.get("action") or "")
            if action in ("pause", "resume", "stop"):
                from ..core.takeover import (pause_takeover, resume_takeover,
                                             stop_takeover)
                state = {"pause": pause_takeover, "resume": resume_takeover,
                         "stop": stop_takeover}[action]()
                self.send_json({"ok": True, "computer": _computer_status(cfg),
                                "takeover": state,
                                "message": state.get("step", "")})
                return
            if body.get("freedom") in ("high", "medium", "low"):
                apply_freedom(cfg, body["freedom"])
            if body.get("file_access") in ("sandbox", "home", "full"):
                cfg["file_access"] = body["file_access"]
                cfg["freedom_migrated"] = True  # 用户主动选择，不被迁移覆盖
            if body.get("command_confirm") in ("always", "dangerous", "never"):
                cfg["command_confirm"] = body["command_confirm"]
            with LOCK:
                save_config(cfg)
            self.send_json({"ok": True, "computer": _computer_status(cfg),
                            "message": "电脑操控权限已更新：自由度 %s，文件权限 %s，确认策略 %s"
                                       % (cfg.get("freedom"), cfg.get("file_access"),
                                          cfg.get("command_confirm"))})
        elif path == "/api/update/check":
            from ..core.updater import check_update
            result = check_update(timeout=15)
            import time as _time
            result["checked_at"] = _time.time()
            save_json(DATA_DIR / "update_check.json", result)
            self.send_json({"ok": True, "update": _update_status()})
        elif path == "/api/models/live":
            from ..core.models_live import clean_key, fetch_live_models
            cfg = load_config()
            pid = body.get("provider") or cfg.get("provider")
            key = clean_key(body.get("api_key")) or (
                cfg.get("api_key", "") if pid == cfg.get("provider") else "")
            self.send_json(fetch_live_models(
                pid, body.get("base_url") or "", key,
                refresh=bool(body.get("refresh"))))
        elif path == "/api/market/install":
            with LOCK:
                self.send_json(_market_install(body.get("kind"),
                                               body.get("id")))
        elif path == "/api/market/uninstall":
            with LOCK:
                self.send_json(_market_uninstall(body.get("kind"),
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
            from ..core.automation import handle_webhook
            name = path[len("/hooks/"):]
            status, payload = handle_webhook(name, body, dict(self.headers))
            self.send_json(payload, status)
        elif path == "/api/automation/action":
            self.send_json(_automation_action(body))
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
    try:
        from ..core.service_control import set_server
        set_server(server)
    except Exception:
        pass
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
