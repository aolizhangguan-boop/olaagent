#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""olaagent 端到端测试：mock 一个 OpenAI 兼容大脑，验证完整链路。"""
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

_here = Path(__file__).resolve().parent.parent
SRC = _here if (_here / "agent.py").exists() else _here / "olaagent"
MOCK_PORT = 18099
APP_PORT = 18765
BASE = "http://127.0.0.1:%d" % APP_PORT
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" | " + str(extra)[:300]) if extra and not cond else ""))
    return cond


def tool_call(cid, name, args):
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


class MockBrain(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        msgs = body["messages"]
        tool_results = [m["content"] for m in msgs if m["role"] == "tool"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        if tool_results:
            msg = {"role": "assistant", "content": "完成。工具结果：" + " | ".join(tool_results)}
        elif "写文件测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "write_file", {"path": "hello.txt", "content": "你好，我是 ola。"}),
                tool_call("c2", "remember", {"content": "用户测试时说他喜欢喝咖啡"}),
            ]}
        elif "危险命令测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "run_command", {"command": "shutdown /s"})]}
        elif "命令测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "run_command", {"command": "echo hello-ola"})]}
        elif "穿越测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "../memory.md"})]}
        elif "提醒测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "create_reminder", {"text": "喝水", "delay_minutes": 0.02})]}
        elif "时间测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                tool_call("c1", "get_current_time", {})]}
        else:
            msg = {"role": "assistant", "content": "你好，我是 ola，测试大脑收到。"}
        payload = json.dumps({"choices": [{"message": msg}]}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def http(path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw.strip().startswith("{") else raw


def start_app(home):
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_PORT=str(APP_PORT), OLA_NO_BROWSER="1")
    proc = subprocess.Popen([sys.executable, str(home / "agent.py")],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(50):
        try:
            if http("/api/health").get("ok"):
                return proc
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("app did not start: " + (proc.stdout.read() if proc.stdout else ""))


def main():
    mock = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), MockBrain)
    threading.Thread(target=mock.serve_forever, daemon=True).start()

    home = Path(tempfile.mkdtemp(prefix="olaagent-test-")) / "olaagent"
    shutil.copytree(SRC, home)
    proc = start_app(home)
    try:
        page = http("/")
        check("页面冒烟：标题 olaagent + 新版 logo + 控制台蓝光强调", "olaagent" in page and "data:image/png;base64" in page and "#22d3ee" in page and "marketTabWorkshop" in page)
        check("页面无绿色系配色", "green" not in page.lower() and "#2e7d32" not in page)

        s = http("/api/settings")
        check("默认名字是 ola", s["name"] == "ola", s)
        check("未填 Key 时 has_key=false", s["has_key"] is False)

        r = http("/api/chat", {"message": "你好"})
        check("没填 Key 时中文引导去设置", r["status"] == "need_setup" and "设置" in r["reply"], r)

        s = http("/api/settings", {"api_key": "test-key-abcdef123456",
                                   "base_url": "http://127.0.0.1:%d/v1" % MOCK_PORT,
                                   "model": "deepseek-chat"})
        check("设置保存 + Key 掩码", s["has_key"] and s["api_key_masked"] == "****3456", s)
        check("设置接口不回明文 Key", "test-key-abcdef123456" not in json.dumps(s))
        s2 = http("/api/settings", {"model": "deepseek-chat"})
        check("留空保存不清除已有 Key", s2["has_key"] is True)

        r = http("/api/chat", {"message": "你好，你是谁？"})
        sid = r["session_id"]
        check("普通聊天", r["status"] == "done" and "ola" in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "写文件测试"})
        hello = home / "workspace" / "hello.txt"
        check("工具写文件", hello.exists() and "你好" in hello.read_text(encoding="utf-8"), r)
        check("remember 写长期记忆", "喜欢喝咖啡" in (home / "memory.md").read_text(encoding="utf-8"))
        check("工具结果回喂模型", "已写入文件" in r["reply"] and "长期记忆" in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "命令测试"})
        check("高自由普通命令直接执行不弹窗",
              r["status"] == "done" and "hello-ola" in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "危险命令测试"})
        check("危险命令先弹窗确认（pending）",
              r["status"] == "pending_approval" and r["command"] == "shutdown /s", r)
        r = http("/api/approve", {"approval_id": r["approval_id"], "approved": False})
        check("拒绝后不执行且拒绝结果回喂", "拒绝" in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "穿越测试"})
        check("路径穿越被沙箱拦截", "拦截" in r["reply"] and "长期记忆" not in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "时间测试"})
        check("获取当前时间工具", "星期" in r["reply"], r)

        r = http("/api/chat", {"session_id": sid, "message": "提醒测试"})
        check("提醒创建", "提醒已创建" in r["reply"], r)
        fired = False
        for _ in range(40):
            notes = http("/api/notifications")["notifications"]
            if any(n["text"] == "喝水" for n in notes):
                fired = True
                break
            time.sleep(0.5)
        check("提醒到点生成通知", fired)

        sessions = http("/api/sessions")["sessions"]
        check("会话列表持久化", any(x["id"] == sid for x in sessions), sessions)
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    # 重启后会话还在
    proc = start_app(home)
    try:
        sessions = http("/api/sessions")["sessions"]
        check("重启后会话不丢", len(sessions) >= 1 and sessions[0]["count"] >= 4, sessions)
        msgs = http("/api/session?id=" + sessions[0]["id"])["messages"]
        check("重启后能读回历史消息", len(msgs) >= 4, len(msgs))
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        mock.shutdown()
        shutil.rmtree(home.parent, ignore_errors=True)

    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    if failed:
        print("失败项：", failed)
        sys.exit(1)


if __name__ == "__main__":
    main()
