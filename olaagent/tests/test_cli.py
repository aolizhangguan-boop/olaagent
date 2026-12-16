#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""olaagent v3 CLI 测试：配置向导 / 命令 / 终端聊天，mock 大脑。"""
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
MOCK_PORT = 18098
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


class MockBrain(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # doctor --net / 向导测连接打 /models
        payload = json.dumps({"data": [{"id": "mock-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        msgs = body["messages"]
        tool_results = [m["content"] for m in msgs if m["role"] == "tool"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        if tool_results:
            msg = {"role": "assistant", "content": "完成。工具结果：" + " | ".join(tool_results)}
        elif "命令测试" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "run_command",
                    "arguments": json.dumps({"command": "echo hello-ola"})}}]}
        else:
            msg = {"role": "assistant", "content": "你好，我是 ola，终端测试大脑收到。"}
        payload = json.dumps({"choices": [{"message": msg}]}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def fresh_home():
    home = Path(tempfile.mkdtemp(prefix="olaagent-cli-")) / "olaagent"
    shutil.copytree(SRC, home, ignore=shutil.ignore_patterns(
        "__pycache__", "config.json", "data"))
    return home


def run_cli(home, args, stdin="", port="18766"):
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_PORT=port,
               OLA_NO_BROWSER="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(home / "agent.py")] + args,
                          input=stdin, capture_output=True, text=True,
                          env=env, timeout=60)
    return proc.returncode, proc.stdout + proc.stderr


def read_config(home):
    return json.loads((home / "config.json").read_text(encoding="utf-8"))


def main():
    mock = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), MockBrain)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    homes = []
    try:
        # ---- 场景 1：向导选 DeepSeek（含输错重选、飞书机器人通道） ----
        home = fresh_home(); homes.append(home)
        stdin = "\n".join([
            "99",           # 输错，应提示重选
            "1",            # DeepSeek
            "2",            # deepseek-reasoner
            "fake-key-abcdef",
            "n",            # 不测连接
            "1,2,4",        # 网页 + 终端 + 飞书机器人
            "cli-app-id",
            "cli-app-secret",
            "1",            # 稳定版
            "",             # 名字默认 ola
        ]) + "\n"
        rc, out = run_cli(home, ["setup"], stdin)
        cfg = read_config(home)
        check("向导输错可重选", "没看懂" in out or "没找到" in out, out)
        check("向导 DeepSeek 落盘", rc == 0 and cfg["provider"] == "deepseek"
              and cfg["model"] == "deepseek-reasoner"
              and cfg["base_url"] == "https://api.deepseek.com"
              and cfg["api_key"].startswith("enc:v2:")
              and "fake-key-abcdef" not in json.dumps(cfg), cfg)
        check("向导通道/版本/名字落盘", cfg["channels"] == ["web", "terminal", "feishu_bot"]
              and cfg["channel"] == "web" and cfg["version_channel"] == "stable"
              and cfg["name"] == "ola", cfg)
        check("向导飞书凭证落盘且输出不露 Secret",
              cfg["feishu_app_id"] == "cli-app-id"
              and cfg["feishu_app_secret"].startswith("enc:v2:")
              and "cli-app-secret" not in json.dumps(cfg)
              and "cli-app-secret" not in out and "fake-key-abcdef" not in out, out)
        check("向导摘要与下一步命令", "配置好了" in out and "olaagent start" in out
              and "olaagent chat" in out, out)

        # ---- 命令输出（场景 1 的家） ----
        rc, out = run_cli(home, ["models"])
        check("models 列服务商与模型", rc == 0 and "DeepSeek" in out and "qwen-plus" in out
              and "glm-4-flash" in out and "llama3.1" in out and "当前" in out, out)
        rc, out = run_cli(home, ["channels"])
        check("channels 列状态", rc == 0 and "[开] 网页窗口" in out
              and "Telegram" in out and "主通道" in out, out)
        rc, out = run_cli(home, ["config"])
        check("config 掩码不露明文", rc == 0 and "****cdef" in out
              and "fake-key-abcdef" not in out and "cli-app-secret" not in out, out)
        rc, out = run_cli(home, ["config", "set", "model=deepseek-chat",
                                 "version_channel=beta"])
        cfg = read_config(home)
        check("config set 生效", rc == 0 and cfg["model"] == "deepseek-chat"
              and cfg["version_channel"] == "beta", out)
        rc, out = run_cli(home, ["config", "set", "provider=nope"])
        check("config set 非法服务商被拒", rc == 1 and "服务商只能选" in out, out)
        rc, out = run_cli(home, ["doctor"])
        check("doctor 自检通过", rc == 0 and "Python 版本" in out and "API Key 已填" in out
              and "本事文件夹" in out and "一切正常" in out, out)
        rc, out = run_cli(home, ["version"])
        check("version 输出", rc == 0 and "olaagent v12.16.0.10" in out, out)
        rc, out = run_cli(home, ["--help"])
        check("--help 中文帮助", rc == 0 and "setup" in out and "配置向导" in out
              and "doctor" in out, out)
        rc, out = run_cli(home, ["update"])
        check("update 真更新输出", rc == 0 and "最新" in out
              and ("已经是最新版" in out or "现在更新" in out
                   or "先不更新" in out), out)
        rc, out = run_cli(home, ["不存在的命令"])
        check("未知命令报错", rc == 1 and "不认识这个命令" in out, out)

        # ---- 场景 2：自定义服务商 + 终端聊天（含命令确认批准/拒绝） ----
        home2 = fresh_home(); homes.append(home2)
        stdin = "\n".join([
            "12",                                   # OpenAI 兼容自定义
            "http://127.0.0.1:%d/v1" % MOCK_PORT,
            "mock-model",
            "fake-custom-key",
            "y",                                    # 当场测连接（mock /models）
            "2",                                    # 只选终端聊天
            "2",                                    # 尝鲜版
            "ola",                                  # 名字
            "3",                                    # 低自由（命令先确认）
        ]) + "\n"
        rc, out = run_cli(home2, ["setup"], stdin)
        cfg = read_config(home2)
        check("向导自定义服务商落盘", rc == 0 and cfg["provider"] == "custom"
              and cfg["model"] == "mock-model"
              and cfg["base_url"].endswith("/v1")
              and cfg["channels"] == ["terminal"]
              and cfg["version_channel"] == "beta"
              and cfg["freedom"] == "low" and cfg["file_access"] == "sandbox", cfg)
        check("向导当场测连接成功", "连接成功" in out, out)

        rc, out = run_cli(home2, ["doctor", "--net"])
        check("doctor --net 测大脑接口", rc == 0 and "网络测试大脑接口" in out
              and "连接成功" in out, out)

        rc, out = run_cli(home2, ["chat"], "你好\n命令测试\ny\n退出\n")
        check("终端聊天普通一轮", "终端测试大脑收到" in out, out)
        check("终端聊天命令 y 确认后执行", "想运行命令" in out and "hello-ola" in out, out)
        rc, out = run_cli(home2, ["chat"], "命令测试\nn\n退出\n")
        check("终端聊天命令拒绝不执行", "拒绝" in out
              and "工具结果：你拒绝了这个操作" in out, out)

        # ---- 场景 3：Ollama 跳过 Key ----
        home3 = fresh_home(); homes.append(home3)
        stdin = "\n".join([
            "13",       # Ollama 本地
            "2",        # qwen2.5
            "1,3",      # 网页 + 飞书 webhook
            "",         # webhook 地址跳过
            "1",        # 稳定版
            "",         # 名字默认
            "",         # 自由度默认高
        ]) + "\n"
        rc, out = run_cli(home3, ["setup"], stdin)
        cfg = read_config(home3)
        check("向导 Ollama 跳过 Key", rc == 0 and cfg["provider"] == "ollama"
              and cfg["model"] == "qwen2.5" and cfg["api_key"] == ""
              and "不需要 Key，跳过" in out, out)
        rc, out = run_cli(home3, ["doctor"])
        check("doctor Ollama 不要求 Key", "本地大脑，不需要 Key" in out, out)

        # ---- start 子命令冒烟 ----
        env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_PORT="18767",
                   OLA_NO_BROWSER="1")
        proc = subprocess.Popen([sys.executable, str(home / "agent.py"), "start"],
                                env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        try:
            ok = False
            for _ in range(50):
                try:
                    with urllib.request.urlopen(
                            "http://127.0.0.1:18767/api/health", timeout=2) as r:
                        ok = json.loads(r.read().decode()).get("name") == "ola"
                    break
                except Exception:
                    time.sleep(0.2)
            check("start 子命令启动本地服务", ok)
            with urllib.request.urlopen(
                    "http://127.0.0.1:18767/api/settings", timeout=2) as r:
                s = json.loads(r.read().decode())
            check("网页设置接口含服务商/版本通道", s.get("provider") == "deepseek"
                  and s.get("provider_label") == "DeepSeek"
                  and s.get("version_channel") == "beta"
                  and "fake-key-abcdef" not in json.dumps(s), s)
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    finally:
        mock.shutdown()
        for h in homes:
            shutil.rmtree(h.parent, ignore_errors=True)

    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    if failed:
        print("失败项：", failed)
        sys.exit(1)


if __name__ == "__main__":
    main()
