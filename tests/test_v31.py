#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.1 完善双版测试：通道收发/配对/体检、13 家服务商、备用链+别名、
真更新（检查/dry-run/覆盖保留数据）、doctor --fix、日志轮转、市场 API。
mock 服务器本地起，Python 与 Node 各跑一遍关键路径。
运行：python3 tests/test_v31.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 18097
BASE = "http://127.0.0.1:%d" % PORT
RESULTS = []
STATE = {"webhooks": [], "telegram_sent": [], "telegram_updates": [],
         "feishu_sent": [], "brain_models": []}


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


def update_zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("olaagent-main/olaagent/VERSION", "9.9.9\n")
        z.writestr("olaagent-main/olaagent/newfile-v31.txt", "新文件\n")
        z.writestr("olaagent-main/olaagent/memory.md", "不该覆盖的记忆\n")
        z.writestr("olaagent-main/olaagent/config.json", "{}\n")
        z.writestr("olaagent-main/README.md", "# 新版 README\n")
    return buf.getvalue()


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200, raw=None, ctype="application/json"):
        payload = raw if raw is not None else json.dumps(
            obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.endswith("/olaagent/VERSION"):
            self._send(None, raw=b"9.9.9\n", ctype="text/plain")
        elif self.path.endswith("/olaagent/CHANGELOG.md"):
            self._send(None, raw="## v9.9.9\n- 测试新版说明\n".encode(),
                       ctype="text/plain")
        elif self.path == "/update.zip":
            self._send(None, raw=update_zip_bytes(), ctype="application/zip")
        elif "/getUpdates" in self.path:
            updates = STATE["telegram_updates"]
            STATE["telegram_updates"] = []
            self._send({"ok": True, "result": updates})
        elif "/getMe" in self.path:
            self._send({"ok": True, "result": {"username": "ola_test_bot"}})
        elif self.path.endswith("/models"):
            self._send({"data": [{"id": "mock-model"}]})
        else:
            self._send({"ok": True})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode() or "{}")
        except Exception:
            body = {}
        if "/chat/completions" in self.path:
            STATE["brain_models"].append(body.get("model"))
            if body.get("model") == "fail-model":
                self._send({"error": "boom"}, code=500)
            else:
                self._send({"choices": [{"message": {
                    "role": "assistant", "content": "备用模型回复成功。"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                              "total_tokens": 15}})
        elif "/sendMessage" in self.path:
            STATE["telegram_sent"].append(body)
            self._send({"ok": True, "result": {}})
        elif "tenant_access_token" in self.path:
            self._send({"tenant_access_token": "mock-token", "code": 0})
        elif "/im/v1/messages" in self.path:
            STATE["feishu_sent"].append(body)
            self._send({"code": 0, "data": {}})
        elif "/webhook/" in self.path:
            STATE["webhooks"].append((self.path, body))
            self._send({"errcode": 0, "errmsg": "ok", "code": 0})
        else:
            self._send({"ok": True})


def make_home(tmp, name):
    home = Path(tmp) / name / "app"
    (home / "data").mkdir(parents=True)
    (home / "abilities").mkdir()
    (home / "workspace").mkdir()
    (home / "VERSION").write_text("3.1.0\n", encoding="utf-8")
    (home / "memory.md").write_text("# 长期记忆\n- 我的宝贵记忆\n", encoding="utf-8")
    (home / "identity.md").write_text("# 我是谁\n", encoding="utf-8")
    (home / "owner.md").write_text("# 主人\n", encoding="utf-8")
    cfg = {
        "name": "ola", "provider": "deepseek", "model": "fail-model",
        "base_url": BASE + "/brain", "api_key": "mock-key",
        "channel": "web",
        "channels": ["web", "terminal", "feishu_webhook", "feishu_bot",
                     "telegram", "discord", "wecom", "dingtalk"],
        "version_channel": "stable",
        "feishu_webhook": BASE + "/webhook/feishu",
        "feishu_app_id": "cli_mock", "feishu_app_secret": "mock-secret",
        "feishu_verification_token": "vtok",
        "telegram_bot_token": "mock-token",
        "telegram_allowed_chats": ["111"],
        "discord_webhook": BASE + "/webhook/discord",
        "wecom_webhook": BASE + "/webhook/wecom",
        "dingtalk_webhook": BASE + "/webhook/dingtalk?access_token=x",
        "dingtalk_secret": "SECmock",
    }
    (home / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (home / "data" / "models.json").write_text(json.dumps(
        {"fallbacks": ["快"], "aliases": {"快": "ok-model"}}), encoding="utf-8")
    return home


def env_for(home, port):
    env = dict(os.environ)
    env.update({
        "OLA_AGENT_HOME": str(home),
        "OLA_PORT": str(port),
        "OLA_TELEGRAM_API": BASE + "/telegram",
        "OLA_FEISHU_API": BASE + "/feishu",
        "OLA_UPDATE_RAW": BASE + "/raw",
        "OLA_UPDATE_ZIP": BASE + "/update.zip",
        "OLA_NO_BROWSER": "1",
    })
    return env


def run_py(home, args, port, inp=None):
    return subprocess.run(
        [sys.executable, str(ROOT / "olaagent" / "agent.py")] + args,
        capture_output=True, text=True, env=env_for(home, port),
        input=inp, timeout=60)


def run_node(home, args, port, inp=None):
    return subprocess.run(
        ["node", str(ROOT / "node" / "agent.js")] + args,
        capture_output=True, text=True, env=env_for(home, port),
        input=inp, timeout=60)


def suite(label, runner, home, port):
    # 服务商扩容
    r = runner(home, ["models", "list"], port)
    for pid in ("openai", "claude", "gemini", "openrouter", "siliconflow",
                "volcengine", "baidu", "ollama"):
        check("%s 服务商含 %s" % (label, pid), pid in r.stdout, r.stdout[-300:])
    # models scan 探测（当前+ollama，ollama 未启动应人话报错不崩）
    r = runner(home, ["models", "scan"], port)
    check("%s models scan 探测" % label,
          "服务商清单" in r.stdout and "探测连通性" in r.stdout, r.stdout)
    # 备用链+别名：主模型 500，自动切 ok-model
    STATE["brain_models"] = []
    r = runner(home, ["agent", "-m", "你好"], port)
    check("%s 备用链切换成功" % label, "备用模型回复成功" in r.stdout,
          r.stdout + r.stderr)
    check("%s 备用链顺序 fail->ok" % label,
          STATE["brain_models"][:2] == ["fail-model", "ok-model"],
          STATE["brain_models"])
    # channels doctor --test 真发
    STATE["webhooks"] = []
    r = runner(home, ["channels", "doctor", "--test"], port)
    check("%s channels doctor --test" % label,
          "通道体检" in r.stdout and "Telegram" in r.stdout, r.stdout)
    hooks = [p for p, _ in STATE["webhooks"]]
    check("%s webhook 四通道真发" % label,
          all(any(name in p for p in hooks)
              for name in ("feishu", "discord", "wecom", "dingtalk")), hooks)
    ding = [p for p in hooks if "dingtalk" in p]
    check("%s 钉钉加签" % label,
          ding and "sign=" in ding[0] and "timestamp=" in ding[0], ding)
    # message send --channel
    STATE["webhooks"] = []
    r = runner(home, ["message", "send", "群消息测试", "--channel", "wecom"], port)
    check("%s message send wecom" % label,
          any("wecom" in p for p, _ in STATE["webhooks"]), r.stdout)
    # channels add 向导（管道输入）
    r = runner(home, ["channels", "add", "wecom", "--wizard"], port,
               inp=BASE + "/webhook/wecom2\nn\n")
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    check("%s channels add 向导保存" % label,
          cfg.get("wecom_webhook", "").startswith("enc:v1:"), r.stdout)
    # telegram 配对批准
    (home / "data" / "telegram_pairing.json").write_text(
        json.dumps({"pending": {"654321": 222}}), encoding="utf-8")
    r = runner(home, ["channels", "pair", "telegram", "654321"], port)
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    check("%s telegram 配对批准" % label,
          "配对成功" in r.stdout and "222" in cfg.get("telegram_allowed_chats", []),
          r.stdout)
    # update 检查 + dry-run + 真更新保留数据
    r = runner(home, ["update", "status"], port)
    check("%s update status 查新版" % label,
          "9.9.9" in r.stdout and "有新版" in r.stdout, r.stdout)
    r = runner(home, ["update", "--dry-run"], port)
    check("%s update dry-run" % label,
          "dry-run" in r.stdout and "保留" in r.stdout, r.stdout)
    check("%s dry-run 不改文件" % label,
          not (home / "newfile-v31.txt").exists())
    r = runner(home, ["update", "--yes"], port)
    check("%s update 一键更新" % label, "更新完成" in r.stdout, r.stdout + r.stderr)
    check("%s 更新写入新文件" % label, (home / "newfile-v31.txt").exists())
    check("%s 更新保留记忆" % label,
          "我的宝贵记忆" in (home / "memory.md").read_text(encoding="utf-8"))
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    check("%s 更新保留配置（密文）" % label,
          cfg.get("api_key", "").startswith("enc:v1:")
          and "mock-key" not in json.dumps(cfg))
    # doctor --fix 修非法配置
    cfg["provider"] = "不存在的服务商"
    cfg["channels"] = ["web", "假通道"]
    cfg["model"] = ""
    (home / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    r = runner(home, ["doctor", "--fix"], port)
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    check("%s doctor --fix 修配置" % label,
          cfg.get("provider") == "deepseek" and "假通道" not in cfg["channels"]
          and cfg.get("model"), r.stdout)
    # 市场/状态 API（起服务）
    proc = subprocess.Popen(
        ([sys.executable, str(ROOT / "olaagent" / "agent.py"), "start"]
         if label == "Python" else
         ["node", str(ROOT / "node" / "agent.js"), "start"]),
        env=env_for(home, port), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    try:
        status = None
        for _ in range(40):
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:%d/api/status" % port, timeout=2) as resp:
                    status = json.loads(resp.read().decode())
                break
            except Exception:
                time.sleep(0.3)
        check("%s /api/status 通道卡+心跳" % label,
              status and len(status.get("channels_detail", [])) == 10
              and "heartbeat" in status, status)
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/market?q=" % port, timeout=5) as resp:
            market = json.loads(resp.read().decode())
        check("%s /api/market 技能>=30 插件>=10" % label,
              market.get("ok") and len(market.get("skills", [])) >= 30
              and len(market.get("plugins", [])) >= 10,
              (len(market.get("skills", [])), len(market.get("plugins", []))))
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/market/install" % port,
            data=json.dumps({"kind": "plugin", "id": "calculator"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            installed = json.loads(resp.read().decode())
        check("%s /api/market/install 插件" % label,
              installed.get("ok") and installed.get("installed"), installed)
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/api/usage" % port, timeout=5) as resp:
            usage = json.loads(resp.read().decode())
        check("%s /api/usage 每日序列" % label,
              isinstance(usage.get("daily"), list) and len(usage["daily"]) == 7,
              usage)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Mock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix="ola-v31-")
    try:
        py_home = make_home(tmp, "py")
        suite("Python", run_py, py_home, 18098)
        node_home = make_home(tmp, "node")
        suite("Node", run_node, node_home, 18099)

        # Python 专属：飞书事件回调 + Telegram 白名单轮询
        home = make_home(tmp, "py2")
        script = (
            "import json,sys;"
            "sys.path.insert(0, %r);"
            "from olaagent.channels.im import handle_feishu_event, telegram_poll_once;"
            "print(handle_feishu_event({'type':'url_verification','token':'vtok','challenge':'abc'}));"
            "print(handle_feishu_event({'header':{'event_type':'im.message.receive_v1'},"
            "'event':{'message':{'chat_id':'oc_1','content':json.dumps({'text':'你好'})}}}));"
            "print('poll', telegram_poll_once(timeout=0))"
        ) % str(ROOT / "olaagent")
        STATE["telegram_updates"] = [
            {"update_id": 1, "message": {"text": "/start", "chat": {"id": 999}}},
            {"update_id": 2, "message": {"text": "干活", "chat": {"id": 999}}},
            {"update_id": 3, "message": {"text": "你好", "chat": {"id": 111}}},
        ]
        STATE["telegram_sent"] = []
        STATE["feishu_sent"] = []
        r = subprocess.run([sys.executable, "-c", script],
                           capture_output=True, text=True,
                           env=env_for(home, 18100), timeout=60)
        check("Python 飞书事件挑战+回复",
              "abc" in r.stdout and len(STATE["feishu_sent"]) == 1,
              r.stdout + r.stderr)
        sent_texts = [m.get("text", "") for m in STATE["telegram_sent"]]
        check("Python Telegram 未配对拦截+配对码",
              any("配对" in t for t in sent_texts), sent_texts)
        check("Python Telegram 白名单正常回复",
              any("备用模型回复成功" in t for t in sent_texts), sent_texts)

        # 日志轮转（Python gateway.log_line）
        home2 = make_home(tmp, "py3")
        script = (
            "import sys; sys.path.insert(0, %r);"
            "from olaagent.cli.gateway import log_line, LOG_FILE;"
            "LOG_FILE.parent.mkdir(parents=True, exist_ok=True);"
            "LOG_FILE.write_bytes(b'x' * (3*1024*1024));"
            "print(log_line('info', '轮转测试'));"
            "print(log_line('debug', '不该出现'))"
        ) % str(ROOT / "olaagent")
        env = env_for(home2, 18101)
        env["OLA_LOG_LEVEL"] = "info"
        r = subprocess.run([sys.executable, "-c", script],
                           capture_output=True, text=True, env=env, timeout=60)
        log_dir = home2 / "data" / "logs"
        check("Python 日志轮转+分级",
              (log_dir / "olaagent.log.1").exists()
              and "轮转测试" in (log_dir / "olaagent.log").read_text(encoding="utf-8")
              and "不该出现" not in (log_dir / "olaagent.log").read_text(encoding="utf-8"),
              r.stdout + r.stderr)
    finally:
        server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for _, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
