#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.3 客户端+六项差距测试（Python 真实现 + UI/Electron/logo 结构）。

覆盖：配置加密、工具策略、安全审计、会话、子代理/目标/路由、自动化、
记忆检索、真流式、飞书/Telegram/Discord mock、Web API 契约、新 logo。
Node 镜像由 tests/test_node.js 与 test_commands.py 双版覆盖。
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:500]) if extra and not cond else ""))
    return cond


class MockServer(BaseHTTPRequestHandler):
    """mock 大脑 SSE + 通道 API + watcher URL。"""
    requests = []
    page = "version-1"

    def log_message(self, *args):
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        MockServer.requests.append(("GET", self.path, {}))
        if self.path == "/page":
            body = MockServer.page.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/botTEST/getUpdates"):
            self._json({"ok": True, "result": [{
                "update_id": 7,
                "message": {"message_id": 3, "chat": {"id": 42, "type": "private"},
                            "text": "你好 Telegram"}}]})
        elif self.path.startswith("/botTEST/getMe"):
            self._json({"ok": True, "result": {"username": "ola_test_bot"}})
        else:
            self._json({"data": [{"id": "mock-model"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode()) if raw else {}
        except Exception:
            body = {"_raw": raw[:200].decode("utf-8", "replace")}
        MockServer.requests.append(("POST", self.path, body))
        if self.path.endswith("/chat/completions"):
            chunks = [
                {"choices": [{"delta": {"content": "流式"}}]},
                {"choices": [{"delta": {"content": "你好"}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 3, "completion_tokens": 2,
                           "total_tokens": 5}},
            ]
            payload = "".join("data: %s\n\n" % json.dumps(c, ensure_ascii=False)
                              for c in chunks) + "data: [DONE]\n\n"
            data = payload.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif "tenant_access_token" in self.path:
            self._json({"code": 0, "tenant_access_token": "tenant-test",
                        "expire": 7200})
        elif "/im/v1/images" in self.path or "/im/v1/files" in self.path:
            self._json({"code": 0, "data": {"image_key": "img-test",
                                            "file_key": "file-test"}})
        elif "/im/v1/messages" in self.path:
            self._json({"code": 0, "data": {"message_id": "om-test"}})
        elif self.path.startswith("/botTEST/"):
            self._json({"ok": True, "result": {"message_id": 9}})
        else:
            self._json({"ok": True})


SNIPPET = r"""
import json, os, sys, time
sys.path.insert(0, __ROOT__)
out = {}
from olaagent.core.config import (load_config, save_config, encrypt_secret,
    decrypt_secret, public_settings, save_tool_policy, tool_decision,
    config_secret_status, CONFIG_FILE, DATA_DIR, APP_HOME, ensure_dirs)
ensure_dirs()
cfg = load_config()
cfg.update({"provider": "custom", "model": "mock-model",
            "base_url": os.environ["MOCK_BASE"] + "/v1",
            "api_key": "test-secret-value-1234",
            "telegram_bot_token": "TEST",
            "feishu_app_id": "cli-test", "feishu_app_secret": "feishu-secret",
            "channels": ["web", "terminal", "telegram", "feishu_bot", "discord"],
            "discord_bot_token": "discord-test",
            "discord_bot_user_id": "999"})
save_config(cfg)
raw = CONFIG_FILE.read_text(encoding="utf-8")
out["encrypted_on_disk"] = "enc:v2:" in raw and "test-secret-value" not in raw
out["decrypt_roundtrip"] = decrypt_secret(encrypt_secret("hello")) == "hello"
out["loaded_key_ok"] = load_config()["api_key"] == "test-secret-value-1234"
out["public_masked"] = public_settings(load_config())["api_key_masked"]
out["secret_status"] = config_secret_status()
# 明文旧配置迁移
plain = json.loads(raw); plain["api_key"] = "plain-old-key"
CONFIG_FILE.write_text(json.dumps(plain), encoding="utf-8")
out["plain_readable"] = load_config()["api_key"] == "plain-old-key"
save_config(load_config())
out["plain_migrated"] = "plain-old-key" not in CONFIG_FILE.read_text(encoding="utf-8")
# 工具策略
save_tool_policy({"mouse_click": "deny", "browser_*": "ask",
                  "run_command": "allow"})
cfg = load_config()
out["policy_deny"] = tool_decision("mouse_click", {}, cfg)
out["policy_wildcard_ask"] = tool_decision("browser_click", {}, cfg)
out["policy_allow_dangerous"] = tool_decision(
    "run_command", {"command": "shutdown /s"}, cfg)
from olaagent.tools.registry import tool_definitions
out["deny_hidden"] = "mouse_click" not in [
    t["function"]["name"] for t in tool_definitions(cfg)]
save_tool_policy({})
from olaagent.core.security import security_audit
audit = security_audit(cfg)
out["audit"] = {"ok": audit["ok"], "labels": [c["label"] for c in audit["checks"]]}
# 会话
from olaagent.core.sessions import (create_session, rename_session,
    delete_session, list_sessions, save_session_message)
sess = create_session("咖啡计划")
save_session_message(sess["id"], "user", "我想喝手冲咖啡")
out["session_search"] = [s["title"] for s in list_sessions("手冲")]
rename_session(sess["id"], "咖啡新标题")
save_session_message(sess["id"], "user", "第二句")
out["session_renamed_kept"] = list_sessions("咖啡新标题")[0]["title"]
out["session_delete"] = delete_session(sess["id"])
# 子代理/目标/路由
from olaagent.core.tasks import (spawn_subagent, wait_subagent, create_goal,
    update_goal, list_goals, route_agent, cancel_subagent)
goal = create_goal("学会做手冲咖啡", notes="每天练")
def runner(task, on_event):
    on_event({"type": "delta", "text": "正在"})
    time.sleep(0.05)
    on_event({"type": "delta", "text": "完成"})
    return {"status": "done", "reply": "子代理完成", "tool_events": []}
sub = spawn_subagent("整理咖啡笔记", goal_id=goal["id"], runner=runner)
done = wait_subagent(sub["id"], timeout=10)
out["subagent"] = [done["status"], done["progress"], done["result"]]
out["goal_after_sub"] = list_goals()[0]["status"]
out["route_at"] = route_agent("telegram", "42", "@ola 你好")
# agents.json 绑定
from olaagent.core.config import save_json
save_json(DATA_DIR / "agents.json", {"agents": [
    {"id": "main", "name": "ola", "bindings": []},
    {"id": "helper", "name": "助手", "bindings": ["telegram:42"]}]})
out["route_binding"] = route_agent("telegram", "42", "干活")
slow = spawn_subagent("慢任务", runner=lambda task, on_event: (
    time.sleep(2), {"status": "done", "reply": "慢", "tool_events": []})[1])
cancel_subagent(slow["id"])
out["subagent_cancel"] = wait_subagent(slow["id"], timeout=10)["status"]
# 自动化
from datetime import datetime
from olaagent.core.automation import (cron_matches, next_cron_run, add_watcher,
    check_watcher, list_watchers, handle_webhook, trigger_hooks, run_action)
out["cron_match"] = cron_matches("0 9 * * 1-5", datetime(2026, 12, 16, 9, 0))
out["cron_next"] = next_cron_run("*/15 * * * *", datetime(2026, 12, 16, 9, 7)).strftime("%H:%M")
out["cron_sunday7"] = cron_matches("0 9 * * 7", datetime(2026, 12, 20, 9, 0))
watch_file = APP_HOME / "watch.txt"; watch_file.write_text("v1", encoding="utf-8")
watcher = add_watcher("测试文件", "file", str(watch_file),
                      action_type="notify", action="文件变了 {{target}}",
                      interval_seconds=5)
out["watcher_baseline"] = check_watcher(dict(watcher), force=True)
watch_file.write_text("v2", encoding="utf-8")
current = [w for w in list_watchers() if w["id"] == watcher["id"]][0]
changed = check_watcher(dict(current), force=True)
out["watcher_changed"] = bool(changed and changed["ok"])
save_json(DATA_DIR / "webhooks.json", {"webhooks": [{
    "name": "ci", "token": "tok123", "action_type": "notify",
    "action": "构建 {{status}}"}], "events": []})
out["webhook_bad_token"] = handle_webhook("ci", {"status": "ok"}, {})[0]
out["webhook_ok"] = handle_webhook(
    "ci", {"status": "成功"}, {"x-ola-token": "tok123"})[0]
save_json(DATA_DIR / "hooks.json", {"hooks": [{
    "id": "h1", "event": "startup", "action": "command: echo hook-ok"}]})
out["hook"] = trigger_hooks("startup", {})
out["dangerous_action"] = run_action("command", "shutdown /s", source="test")
# 记忆检索
(APP_HOME / "memory.md").write_text(
    "# 长期记忆\n- 主人喜欢手冲咖啡和浅蓝色\n- 主人在学英语\n", encoding="utf-8")
from olaagent.core.memory_search import (search_memory, append_daily_note,
    list_daily_notes, organize_memory)
append_daily_note("今天练习手冲咖啡拉花")
results = search_memory("手冲咖啡")
out["memory_top"] = results[0]["text"] if results else ""
out["memory_sources"] = sorted({r["source"] for r in results})
out["daily_notes"] = len(list_daily_notes())
out["organize_docs"] = organize_memory()["documents"]
# 真流式
from olaagent.core.brain import call_llm_stream
deltas = []
reply = call_llm_stream(load_config(),
                        [{"role": "user", "content": "你好"}], deltas.append)
out["stream_deltas"] = deltas
out["stream_reply"] = reply.get("content") if isinstance(reply, dict) else str(reply)
# 通道 mock
os.environ["OLA_FEISHU_API"] = os.environ["MOCK_BASE"]
os.environ["OLA_TELEGRAM_API"] = os.environ["MOCK_BASE"] + "/botTEST"
from olaagent.channels import im
cfg = load_config()
out["feishu_card"] = im.feishu_send_card(cfg, "oc_test", "你好", buttons=[
    [{"text": "确认", "value": {"ola_action": "ok"}}]])
img = APP_HOME / "pic.png"; img.write_bytes(b"\x89PNG-test")
out["feishu_image"] = im.feishu_send_image(cfg, "oc_test", str(img))
out["aes256_vector"] = im._aes256_decrypt_block(
    bytes.fromhex("8ea2b7ca516745bfeafc49904b496089"),
    im._aes256_round_keys(bytes(range(32)))).hex()
out["aes256_vector"] = im._aes256_decrypt_block(
    bytes.fromhex("8ea2b7ca516745bfeafc49904b496089"),
    im._aes256_round_keys(bytes(range(32)))).hex()
out["feishu_event_challenge"] = im.handle_feishu_event(
    {"type": "url_verification", "challenge": "abc123"})
out["telegram_poll"] = im.telegram_poll_once(cfg, timeout=0)
sent = []
out["discord_handle"] = im.handle_discord_message(cfg, {
    "id": "m1", "channel_id": "c1", "guild_id": "g1",
    "author": {"id": "u1", "bot": False},
    "content": "<@999> 你好 Discord",
    "mentions": [{"id": "999"}]}, send=sent.append)
out["discord_sent"] = sent
out["discord_intents"] = im.discord_identify_payload(cfg)["d"]["intents"]
# Web API 契约（直接调 Handler 依赖的函数 + 路由存在性）
from olaagent.channels.web import _models_payload, _tasks_status
out["models_count"] = len(_models_payload()["providers"])
out["tasks_keys"] = sorted(_tasks_status().keys())
print(json.dumps(out, ensure_ascii=False))
"""


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockServer)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = Path(tempfile.mkdtemp(prefix="ola-client-gaps-"))
    home, user = base / "app", base / "user"
    (home / "workspace").mkdir(parents=True)
    (user / "Desktop").mkdir(parents=True)
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_USER_HOME=str(user),
               OLA_NO_BROWSER="1", OLA_MACHINE_SECRET="test-machine-secret",
               MOCK_BASE="http://127.0.0.1:%d" % port,
               PYTHONIOENCODING="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", SNIPPET.replace("__ROOT__", repr(str(ROOT / "olaagent")))],
        env=env, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-3000:])
        check("Python 片段运行", False)
        return finish()
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    check("配置凭证加密落盘不露明文", out["encrypted_on_disk"])
    check("加密往返", out["decrypt_roundtrip"] and out["loaded_key_ok"])
    check("public_settings 掩码", out["public_masked"] == "****1234",
          out["public_masked"])
    check("明文旧配置可读并迁移", out["plain_readable"] and out["plain_migrated"])
    check("工具策略 deny/通配 ask", out["policy_deny"] == "deny"
          and out["policy_wildcard_ask"] == "confirm")
    check("工具策略 allow 不能绕过危险底线",
          out["policy_allow_dangerous"] == "confirm")
    check("deny 工具不告诉大脑", out["deny_hidden"])
    check("安全审计真检查", any("加密" in x for x in out["audit"]["labels"])
          and any("工具策略" in x for x in out["audit"]["labels"]), out["audit"])
    check("会话搜索/重命名保留/删除", out["session_search"] == ["咖啡计划"]
          and out["session_renamed_kept"] == "咖啡新标题"
          and out["session_delete"])
    check("子代理后台完成+进度", out["subagent"][0] == "done"
          and out["subagent"][1] == 100 and "完成" in out["subagent"][2],
          out["subagent"])
    check("子代理完成回写目标", out["goal_after_sub"] == "done")
    check("多智能体 @路由与绑定路由", out["route_at"][0] == "main"
          and out["route_binding"][0] == "helper", out)
    check("子代理可取消", out["subagent_cancel"] in ("cancelled", "cancelling"),
          out["subagent_cancel"])
    check("cron 表达式匹配/next/周日7", out["cron_match"]
          and out["cron_next"] == "09:15" and out["cron_sunday7"], out)
    check("watcher 基线后变化触发", out["watcher_baseline"] is None
          and out["watcher_changed"])
    check("webhook token 校验与触发", out["webhook_bad_token"] == 403
          and out["webhook_ok"] == 200)
    check("hooks command 触发", out["hook"] and out["hook"][0]["ok"], out["hook"])
    check("自动化危险命令拒绝+告警", not out["dangerous_action"]["ok"])
    check("记忆混合检索命中", "手冲咖啡" in out["memory_top"], out["memory_top"])
    check("每日笔记与分层整理", out["daily_notes"] >= 1
          and out["organize_docs"] >= 2)
    check("真流式逐段 delta", out["stream_deltas"] == ["流式", "你好"]
          and "流式你好" in out["stream_reply"], out)
    check("飞书卡片/图片 mock", out["feishu_card"].get("code") == 0
          and out["feishu_image"].get("code") == 0, out)
    check("飞书 AES-256 解密测试向量",
          out["aes256_vector"] == "00112233445566778899aabbccddeeff")
    check("飞书 url_verification", out["feishu_event_challenge"][1].get(
        "challenge") == "abc123")
    check("Telegram 长轮询处理", out["telegram_poll"] == 1)
    check("Discord 网关消息处理+intents", out["discord_handle"]
          and out["discord_sent"] and out["discord_intents"] == 37377, out)
    check("模型列表与任务汇总", out["models_count"] >= 50
          and "subagents" in out["tasks_keys"])
    paths = [p for _, p, _ in MockServer.requests]
    check("通道请求真发出", any("/im/v1/messages" in p for p in paths)
          and any("sendMessage" in p for p in paths), paths)

    # UI / Electron / logo 结构
    html = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")
    for needle in ("/api/sessions", "/api/chat/stream", "/api/models",
                   "/api/tasks", "/api/memory/search", "/api/update/apply",
                   "olaDesktop", "data-theme"):
        check("UI 含 " + needle, needle in html)
    check("UI 无绿色品牌色", "#22c55e" not in html and "green" not in html.lower())
    main_js = (ROOT / "desktop/main.js").read_text(encoding="utf-8")
    preload = (ROOT / "desktop/preload.js").read_text(encoding="utf-8")
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))
    check("Electron 快捷键/自启/窗口记忆", "globalShortcut" in main_js
          and "setLoginItemSettings" in main_js and "window" in main_js)
    check("Electron preload 白名单", "contextBridge" in preload
          and "olaDesktop" in preload)
    check("Electron NSIS+portable", package["build"]["win"]["target"][0]["target"] == "nsis"
          and package["build"]["win"]["target"][1]["target"] == "portable")
    for rel in ("desktop/assets/icon.png", "desktop/assets/icon.ico",
                "olaagent/logo.ico", "olaagent/olaagent/ui/logo.png",
                "olaagent/olaagent/ui/logo-256.png"):
        data = (ROOT / rel).read_bytes()
        decoded = base64.b64decode((ROOT / (rel + ".b64")).read_text())
        check("logo b64 一致 " + rel, data == decoded and len(data) > 1000)
    logo256 = (ROOT / "olaagent/olaagent/ui/logo-256.png").read_bytes()
    check("UI favicon/header 为新 logo", base64.b64encode(logo256).decode() in html)
    check("品牌文案不再猫头鹰", "猫头鹰" not in html and "猫头鹰" not in main_js
          and "猫头鹰" not in package["description"])
    # 12.16.0.4 控制台 UI：侧边栏导航/顶部细栏/悬浮输入卡/文档流
    for needle in ('id="sidebar"', 'id="topbar"', 'id="workspacePath"',
                   'id="connDot"', 'id="versionBadge"', 'id="freedomSelect"',
                   "默认（完全访问）", 'id="thinkingSelect"', 'id="modelSelect"',
                   "navAutomation", "navMarket", "owner-bar", "tool-card",
                   "msg-head", "--bg-side:#f4f2ec"):
        check("控制台 UI 含 " + needle, needle in html)
    import re as _re
    _ids = _re.findall(r'id="([^"]+)"', html)
    check("UI 无重复 id", len(_ids) == len(set(_ids)),
          [i for i in set(_ids) if _ids.count(i) > 1])
    check("UI 默认黑客黑", "ola_theme_migrated" in html and "_t='dark'" in html)
    # 市场页：能力扩展/技能库/我的本事页签 + 分类 chips + 精选/热门 + 卸载
    for needle in ("marketTabWorkshop", "我的本事", "marketChips",
                   "MARKET_FEATURED", "精选", "热门", "查看全部",
                   "/api/market/uninstall", "marketCategory", "电脑操控"):
        check("市场页含 " + needle, needle in html)
    server.shutdown()
    return finish()


def finish():
    failed = [name for name, ok in RESULTS if not ok]
    print("\n%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    if failed:
        print("失败：" + "、".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
