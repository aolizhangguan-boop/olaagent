#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12 项追加功能双版测试：通道/浏览器工具/自启/用量/备份/语音/看图/
多智能体/心跳/市场。mock 大脑+飞书+Telegram+STT。
运行：python3 tests/test_features.py
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 18096
RESULTS = []
STATE = {"telegram_sent": [], "feishu_sent": [], "telegram_updates": []}


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:500]) if extra and not cond else ""))
    return cond


class MockAll(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if "/getUpdates" in self.path:
            updates = STATE["telegram_updates"]
            STATE["telegram_updates"] = []
            self._json({"ok": True, "result": updates})
        elif self.path.endswith("/models"):
            self._json({"data": [{"id": "mock-model"}]})
        else:
            self._json({"ok": True})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if "/chat/completions" in self.path:
            body = json.loads(raw.decode())
            msgs = body["messages"]
            tool_results = [m["content"] for m in msgs
                            if m["role"] == "tool"]
            last_user = [m["content"] for m in msgs
                         if m["role"] == "user"][-1]
            saw_image = isinstance(last_user, list) and any(
                part.get("type") == "image_url" for part in last_user)
            text = last_user if isinstance(last_user, str) else ""
            if tool_results:
                msg = {"role": "assistant",
                       "content": "完成。工具结果：" + " | ".join(tool_results)}
            elif saw_image:
                msg = {"role": "assistant", "content": "我看到图片了。"}
            elif "BROWSERTEST" in text:
                msg = {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "b1", "type": "function", "function": {
                        "name": "browser_open",
                        "arguments": json.dumps(
                            {"url": "http://127.0.0.1:%d/page" % PORT})}}]}
            else:
                msg = {"role": "assistant", "content": "你好，mock 大脑收到。"}
            self._json({"choices": [{"message": msg}],
                        "usage": {"prompt_tokens": 100,
                                  "completion_tokens": 50,
                                  "total_tokens": 150}})
        elif "tenant_access_token" in self.path:
            self._json({"code": 0, "tenant_access_token": "mock-token"})
        elif "/im/v1/messages" in self.path:
            STATE["feishu_sent"].append(json.loads(raw.decode()))
            self._json({"code": 0, "data": {"message_id": "om_mock"}})
        elif "/sendMessage" in self.path:
            STATE["telegram_sent"].append(json.loads(raw.decode()))
            self._json({"ok": True, "result": {}})
        elif "/audio/transcriptions" in self.path:
            self._json({"text": "语音识别结果"})
        else:
            self._json({"ok": True})


def run_cli(runtime, args, env, inp=None, timeout=60):
    cmd = ([sys.executable, str(ROOT / "olaagent" / "agent.py")]
           if runtime == "python"
           else ["node", str(ROOT / "node" / "agent.js")]) + args
    proc = subprocess.run(cmd, capture_output=True, text=True, input=inp,
                          env=env, timeout=timeout, cwd=str(ROOT))
    return proc.returncode, proc.stdout + proc.stderr


def http_json(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode())


def test_runtime(runtime, svc_port):
    home = Path(tempfile.mkdtemp(prefix="olaagent-feat-"))
    fake_home = Path(tempfile.mkdtemp(prefix="olaagent-home-"))
    env = dict(os.environ)
    env.update({
        "OLA_AGENT_HOME": str(home), "OLA_PORT": str(svc_port),
        "OLA_NO_BROWSER": "1", "HOME": str(fake_home),
        "OLA_FEISHU_API": "http://127.0.0.1:%d" % PORT,
        "OLA_TELEGRAM_API": "http://127.0.0.1:%d/telegram" % PORT,
        "PYTHONIOENCODING": "utf-8",
    })
    tag = runtime

    def run(args, inp=None):
        return run_cli(runtime, args, env, inp=inp)

    def expect(name, args, needle=None, rc=0, inp=None):
        code, out = run(args, inp=inp)
        return check("%s %s" % (tag, name),
                     code == rc and (needle is None or needle in out),
                     "rc=%s out=%s" % (code, out))

    for key, value in [("provider", "custom"),
                       ("base_url", "http://127.0.0.1:%d/v1" % PORT),
                       ("model", "mock-model"), ("api_key", "test-key")]:
        run(["config", "set", "%s=%s" % (key, value)])
    run(["doctor", "--fix"])

    # 用量统计
    expect("agent 聊天产生用量", ["agent", "-m", "你好"], "mock 大脑")
    expect("usage 命令", ["usage"], "150")
    expect("usage --json", ["usage", "--json"], "total_tokens")
    expect("gateway usage-cost", ["gateway", "usage-cost"], "用量")

    # 看图：非多模态提示 + 多模态传图
    img = home / "pic.png"
    img.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
        "Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="))
    expect("看图非多模态中文提示",
           ["agent", "-m", "看图", "--image", str(img)], "不支持看图")
    run(["config", "set", "model=qwen-vl-plus"])
    expect("看图多模态传图",
           ["agent", "-m", "看图", "--image", str(img)], "看到图片")
    run(["config", "set", "model=mock-model"])

    # 浏览器工具（无浏览器时中文报错，有则真打开）
    expect("browser status", ["browser", "status"], "浏览器")
    code, out = run(["browser", "doctor"])
    check(tag + " browser doctor 输出", "浏览器自动化" in out, out)
    code, out = run(["agent", "-m", "BROWSERTEST"])
    check(tag + " 大脑调浏览器工具",
          "工具结果" in out or "浏览器" in out or "Chrome" in out
          or "Edge" in out, out)

    # 通道能力与登录
    expect("channels capabilities", ["channels", "capabilities"], "Telegram")
    expect("channels add telegram", ["channels", "add", "telegram"])
    expect("channels login telegram", ["channels", "login", "telegram"],
           "Telegram",
           inp="123456789:AAEmocktokenmocktokenmocktoken12\n\ny\n")
    expect("channels add discord", ["channels", "add", "discord"])
    expect("channels login discord 网关",
           ["channels", "login", "discord"], "Gateway",
           inp="MTIzNDU2Nzg5MDEyMzQ1Njc4OTA.Gabcde."
               "mocktokenmocktokenmocktoken123456\n\n\ny\n")
    run(["config", "set", "feishu_app_id=mock-app"])
    run(["config", "set", "feishu_app_secret=mock-secret"])
    run(["channels", "add", "feishu_bot"])

    # 心跳
    (home / "HEARTBEAT.md").write_text("- 检查今日计划\n", encoding="utf-8")
    expect("system heartbeat run", ["system", "heartbeat", "run"], "心跳")
    expect("system heartbeat last", ["system", "heartbeat", "last"], "心跳")

    # 多智能体隔离
    code, out = run(["agents", "add", "二号助手"])
    check(tag + " agents add 隔离目录", "隔离目录" in out, out)
    agents = json.loads((home / "data" / "agents.json").read_text(
        encoding="utf-8"))["agents"]
    aid = [a for a in agents if a["name"] == "二号助手"][0]["id"]
    agent_home = home / "profiles" / ("agent-" + aid)
    check(tag + " 隔离目录文件齐",
          (agent_home / "memory.md").exists()
          and (agent_home / "config.json").exists(), str(agent_home))
    (agent_home / "memory.md").write_text(
        "# 长期记忆\n\n- 二号专属记忆XYZ\n", encoding="utf-8")
    expect("--agent 记忆隔离命中",
           ["--agent", aid, "memory", "search", "XYZ"], "XYZ")
    code, out = run(["memory", "search", "XYZ"])
    check(tag + " 主记忆不串", "没找到" in out, out)
    expect("agents bind", ["agents", "bind", aid, "telegram"])
    expect("agents delete", ["agents", "delete", aid])

    # 市场 dry-run
    expect("skills install github dry-run",
           ["skills", "install", "github:someone/skills/写作.md",
            "--dry-run"], "raw.githubusercontent.com")
    expect("plugins install npm dry-run",
           ["plugins", "install", "npm:olaagent-plugin-demo", "--dry-run"],
           "npm")
    expect("plugins install github dry-run",
           ["plugins", "install", "github:someone/plugin", "--dry-run"],
           "codeload.github.com")

    # 备份恢复
    expect("backup create", ["backup", "create"], "备份已创建")
    backup = sorted((home / "workspace").glob("olaagent-backup-*.zip"))[-1]
    expect("backup verify", ["backup", "verify", str(backup)], "完好")
    expect("backup restore", ["backup", "restore", str(backup)], "恢复")

    # 开机自启（Linux systemd user）
    if sys.platform.startswith("linux"):
        expect("gateway install 自启", ["gateway", "install"], "systemd")
        unit = fake_home / ".config" / "systemd" / "user" / "olaagent.service"
        check(tag + " systemd unit 在位", unit.exists(), str(unit))
        expect("gateway uninstall 自启", ["gateway", "uninstall"])
        check(tag + " systemd unit 已移除", not unit.exists(), str(unit))

    # 服务：飞书事件 + Telegram 轮询 + STT + 用量接口
    STATE["telegram_updates"] = [{
        "update_id": 1,
        "message": {"text": "你好 telegram", "chat": {"id": 42}}}]
    STATE["telegram_sent"] = []
    STATE["feishu_sent"] = []
    run(["config", "set",
         "stt_base_url=http://127.0.0.1:%d/v1" % PORT])
    expect("gateway start", ["gateway", "start"], "仪表盘")
    try:
        code, payload = http_json(
            "http://127.0.0.1:%d/channels/feishu/event" % svc_port,
            {"type": "url_verification", "challenge": "abc123"})
        check(tag + " 飞书挑战", payload.get("challenge") == "abc123",
              str(payload))
        code, payload = http_json(
            "http://127.0.0.1:%d/channels/feishu/event" % svc_port,
            {"header": {"event_type": "im.message.receive_v1"},
             "event": {"message": {
                 "chat_id": "oc_mock", "message_type": "text",
                 "content": json.dumps({"text": "你好飞书"})}}})
        check(tag + " 飞书消息处理+回复",
              payload.get("ok") and STATE["feishu_sent"], str(payload))
        code, payload = http_json(
            "http://127.0.0.1:%d/api/stt" % svc_port,
            {"audio_base64": base64.b64encode(b"fake-audio").decode()})
        check(tag + " STT 接口", payload.get("text") == "语音识别结果",
              str(payload))
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/usage" % svc_port,
                timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        check(tag + " /api/usage", payload.get("total_tokens", 0) >= 150,
              str(payload)[:300])
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/status" % svc_port,
                timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        check(tag + " /api/status 含 usage/browser",
              "usage" in payload and "browser" in payload,
              str(payload)[:300])
        # Telegram 轮询（服务后台 worker）
        for _ in range(30):
            if STATE["telegram_sent"]:
                break
            time.sleep(0.5)
        check(tag + " Telegram 长轮询收发",
              bool(STATE["telegram_sent"])
              and STATE["telegram_sent"][0].get("chat_id") == 42,
              str(STATE["telegram_sent"]))
    finally:
        run(["gateway", "stop"])

    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(fake_home, ignore_errors=True)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), MockAll)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test_runtime("python", 18767)
    if shutil.which("node"):
        test_runtime("node", 18768)
    passed = sum(1 for _, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
