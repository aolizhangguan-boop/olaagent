#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令全集 + MCP 双版测试：Python 与 Node 跑同一套命令，mock 大脑 + mock MCP。

运行：python3 tests/test_commands.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOCK_PORT = 18097
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:500]) if extra and not cond else ""))
    return cond


class MockBrain(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        payload = json.dumps({"data": [{"id": "mock-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        body = json.loads(self.rfile.read(
            int(self.headers["Content-Length"])).decode())
        msgs = body["messages"]
        tool_results = [m["content"] for m in msgs if m["role"] == "tool"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        if tool_results:
            msg = {"role": "assistant",
                   "content": "完成。工具结果：" + " | ".join(tool_results)}
        elif "MCPTEST" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": "m1", "type": "function", "function": {
                    "name": "mcp__mock__echo_text",
                    "arguments": json.dumps({"text": "hello-mcp"})}}]}
        else:
            msg = {"role": "assistant", "content": "你好，mock 大脑收到。"}
        payload = json.dumps({"choices": [{"message": msg}]},
                             ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_cli(runtime, args, env, inp=None, timeout=60):
    if runtime == "python":
        cmd = [sys.executable, str(ROOT / "olaagent" / "agent.py")] + args
    else:
        cmd = ["node", str(ROOT / "node" / "agent.js")] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, input=inp,
                          env=env, timeout=timeout, cwd=str(ROOT))
    return proc.returncode, proc.stdout + proc.stderr


def http_json(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode())


def test_runtime(runtime, port):
    home = Path(tempfile.mkdtemp(prefix="olaagent-test-"))
    env = dict(os.environ)
    env.update({"OLA_AGENT_HOME": str(home), "OLA_PORT": str(port),
                "OLA_NO_BROWSER": "1", "PYTHONIOENCODING": "utf-8"})
    tag = runtime

    def run(args, inp=None):
        return run_cli(runtime, args, env, inp=inp)

    def expect(name, args, needle=None, rc=0, inp=None):
        code, out = run(args, inp=inp)
        ok = code == rc and (needle is None or needle in out)
        return check("%s %s" % (tag, name), ok, "rc=%s out=%s" % (code, out))

    # 配置到 mock 大脑
    expect("config set provider", ["config", "set", "provider=custom"])
    expect("config set base_url",
           ["config", "set", "base_url=http://127.0.0.1:%d/v1" % MOCK_PORT])
    expect("config set model", ["config", "set", "model=mock-model"])
    expect("config set api_key", ["config", "set", "api_key=test-key-1234"])
    expect("config get model", ["config", "get", "model"], "mock-model")
    expect("config get api_key 掩码", ["config", "get", "api_key"], "****1234")
    expect("config schema", ["config", "schema"], "provider")
    expect("config validate", ["config", "validate"], "通过")
    expect("config file", ["config", "file"], "config.json")
    expect("config patch", ["config", "patch", '{"name":"ola"}'], "已更新")
    expect("config unset", ["config", "unset", "feishu_webhook"])
    expect("doctor --fix", ["doctor", "--fix"])
    expect("doctor --lint", ["doctor", "--lint"])
    expect("update status", ["update", "status"], "当前版本")
    expect("update --dry-run", ["update", "--dry-run"], "最新")
    expect("update --channel beta", ["update", "--channel", "beta"])
    expect("update --channel stable", ["update", "--channel", "stable"])

    # 模型/通道/智能体
    expect("models list", ["models", "list"], "DeepSeek")
    expect("models status", ["models", "status"], "mock-model")
    expect("models set", ["models", "set", "mock-model"])
    expect("models fallbacks add", ["models", "fallbacks", "add", "mock-2"])
    expect("models fallbacks", ["models", "fallbacks"], "mock-2")
    expect("models fallbacks remove",
           ["models", "fallbacks", "remove", "mock-2"])
    expect("models aliases set",
           ["models", "aliases", "set", "快", "mock-model"])
    expect("models aliases", ["models", "aliases"], "mock-model")
    expect("models auth", ["models", "auth"], "鉴权")
    expect("models scan", ["models", "scan"], "服务商清单")
    expect("channels list", ["channels", "list"], "网页")
    expect("channels add", ["channels", "add", "feishu_webhook"])
    expect("channels remove", ["channels", "remove", "feishu_webhook"])
    expect("channels capabilities", ["channels", "capabilities"], "聊天")
    expect("channels resolve", ["channels", "resolve", "web"], "web")
    expect("channels dead-letters", ["channels", "dead-letters"])
    expect("channels logout", ["channels", "logout", "feishu_bot"])
    expect("agents list", ["agents", "list"], "main")
    code, out = run(["agents", "add", "助手二号"])
    check(tag + " agents add", code == 0 and "助手二号" in out, out)
    expect("agents bindings", ["agents", "bindings"])

    # 记忆/会话/一句话
    expect("agent -m", ["agent", "-m", "你好"], "mock 大脑")
    expect("agent --json", ["agent", "-m", "你好", "--json"], "reply")
    expect("infer", ["infer", "介绍你自己"], "mock 大脑")
    expect("message send", ["message", "send", "你好"], "mock 大脑")
    expect("message list", ["message", "list"])
    expect("memory status", ["memory", "status"], "长期记忆")
    expect("memory index", ["memory", "index"])
    expect("sessions list", ["sessions", "list"])
    expect("sessions tail", ["sessions", "tail"])
    expect("transcripts list", ["transcripts", "list"])
    expect("resume 列表", ["resume"])

    # 自动化
    code, out = run(["cron", "add", "--every", "60", "--text", "喝水"])
    check(tag + " cron add", code == 0 and "喝水" in out, out)
    expect("cron list", ["cron", "list"], "喝水")
    expect("cron status", ["cron", "status"], "定时任务")
    cron_file = home / "data" / "cron.json"
    job_id = json.loads(cron_file.read_text(encoding="utf-8"))["jobs"][0]["id"]
    expect("cron run", ["cron", "run", job_id], "已运行")
    expect("cron runs", ["cron", "runs"])
    expect("cron disable", ["cron", "disable", job_id])
    expect("cron enable", ["cron", "enable", job_id])
    expect("cron edit", ["cron", "edit", job_id, "--text", "喝水休息"])
    expect("automations list", ["automations", "list"], "喝水休息")
    expect("cron rm", ["cron", "rm", job_id])
    expect("hooks add", ["hooks", "add", "startup", "echo hi"])
    expect("hooks list", ["hooks", "list"], "startup")
    hooks = json.loads((home / "data" / "hooks.json").read_text(
        encoding="utf-8"))["hooks"]
    expect("hooks remove", ["hooks", "remove", hooks[0]["id"]])
    expect("webhooks add", ["webhooks", "add", "testhook"], "/hooks/testhook")
    expect("webhooks list", ["webhooks", "list"], "testhook")

    # 技能/插件
    expect("skills list", ["skills", "list"])
    expect("skills library", ["skills", "library"], "每日简报")
    expect("skills search", ["skills", "search", "写作"], "写作助手")
    expect("skills install", ["skills", "install", "写作助手"])
    expect("skills info", ["skills", "info", "写作助手"])
    expect("skills check", ["skills", "check", "写作助手"], "通过")
    expect("skills verify", ["skills", "verify", "写作助手"])
    expect("skills update", ["skills", "update"])
    expect("plugins init", ["plugins", "init", "demo-plugin"])
    expect("plugins list", ["plugins", "list"], "demo-plugin")
    expect("plugins inspect", ["plugins", "inspect", "demo-plugin"])
    expect("plugins search", ["plugins", "search", "demo"], "demo-plugin")
    expect("plugins disable", ["plugins", "disable", "demo-plugin"])
    expect("plugins enable", ["plugins", "enable", "demo-plugin"])
    expect("plugins update", ["plugins", "update", "demo-plugin"])
    expect("plugins doctor", ["plugins", "doctor"])
    expect("plugins uninstall", ["plugins", "uninstall", "demo-plugin"])

    # 安全/其它
    expect("security audit", ["security", "audit"], "安全审计", rc=1)  # testhook 未设 token，审计应报注意
    expect("approvals get", ["approvals", "get"], "confirm")
    expect("approvals allowlist add",
           ["approvals", "allowlist", "add", "echo"])
    expect("approvals allowlist remove",
           ["approvals", "allowlist", "remove", "echo"])
    expect("exec-policy", ["exec-policy"], "confirm")
    expect("sandbox list", ["sandbox", "list"], "workspace")
    expect("sandbox explain", ["sandbox", "explain"])
    expect("sandbox recreate", ["sandbox", "recreate"])
    expect("secrets audit", ["secrets", "audit"], "密钥审计")
    expect("secrets reload", ["secrets", "reload"])
    expect("browser status", ["browser", "status"], "127.0.0.1")
    expect("docs", ["docs"])
    expect("completion bash", ["completion", "bash"], "olaagent")
    expect("completion powershell", ["completion", "powershell"], "olaagent")
    expect("storage status", ["storage", "status"], "存储")
    expect("users list", ["users", "list"])
    expect("directory list", ["directory", "list"])
    expect("nodes list", ["nodes", "list"], "local")
    expect("node list", ["node", "list"])
    expect("devices list", ["devices", "list"], "local")
    expect("pairing list", ["pairing", "list"])
    expect("qr", ["qr"], "配对码")
    expect("system heartbeat", ["system", "heartbeat", "last"], "心跳")
    expect("system event", ["system", "event", "测试事件"])
    expect("system presence", ["system", "presence"])
    expect("attach", ["attach"], "mcp serve")
    expect("connect", ["connect"], "仪表盘")
    expect("triage", ["triage"], "诊断包")
    expect("gateway discover", ["gateway", "discover"], "仪表盘")
    expect("gateway auth-token", ["gateway", "auth-token"], "令牌")
    expect("gateway usage-cost", ["gateway", "usage-cost"], "用量")

    # 备份/迁移
    expect("backup create", ["backup", "create"], "备份已创建")
    backups = list((home / "workspace").glob("olaagent-backup-*.zip"))
    check(tag + " backup 文件存在", bool(backups), str(home))
    if backups:
        expect("backup verify", ["backup", "verify", str(backups[0])], "完好")
    expect("migrate list", ["migrate", "list"], "markdown")
    md = home / "import.md"
    md.write_text("- 导入的记忆：喜欢喝咖啡\n", encoding="utf-8")
    expect("migrate plan md", ["migrate", "plan", str(md)], "计划")
    expect("migrate apply md", ["migrate", "apply", str(md)], "已导入")
    expect("memory search", ["memory", "search", "咖啡"], "咖啡")
    expect("memory forget", ["memory", "forget", "咖啡"])
    js = home / "import.json"
    js.write_text(json.dumps({"model": "mock-model"}), encoding="utf-8")
    expect("migrate apply json", ["migrate", "apply", str(js)])

    # MCP 客户端全链路
    mock = str(ROOT / "tests" / "mock_mcp_server.py")
    expect("mcp add", ["mcp", "add", "mock", sys.executable, mock],
           "echo_text")
    expect("mcp list", ["mcp", "list"], "mock")
    expect("mcp show", ["mcp", "show", "mock"], "mock")
    expect("mcp probe", ["mcp", "probe", "mock"], "echo_text")
    expect("mcp tools", ["mcp", "tools"], "echo_text")
    expect("mcp call", ["mcp", "call", "mock", "echo_text",
                        '{"text":"hi"}'], "echo:hi")
    expect("agent 调 MCP 工具", ["agent", "-m", "MCPTEST"], "echo:hello-mcp")
    expect("mcp remove", ["mcp", "remove", "mock"])

    # MCP 服务端
    requests = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                    "params": {}}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "get_current_time",
                               "arguments": {}}}),
    ]) + "\n"
    code, out = run(["mcp", "serve"], inp=requests)
    check(tag + " mcp serve initialize/tools/call",
          "olaagent" in out and "get_current_time" in out
          and '"id": 3' in out.replace('"id":3', '"id": 3'), out[:600])

    # 服务全流程
    expect("gateway start", ["gateway", "start"], "仪表盘")
    expect("gateway start 重复", ["gateway", "start"], "已经在运行")
    expect("gateway status", ["gateway", "status"], "运行中")
    expect("status --json", ["status", "--json"], '"runtime"')
    expect("health", ["health"], "正常")
    expect("gateway health", ["gateway", "health"], "正常")
    expect("gateway call health", ["gateway", "call", "health"], "true")
    expect("dashboard --no-open", ["dashboard", "--no-open"], "仪表盘")
    expect("logs", ["logs"])
    expect("logs --json", ["logs", "--json"], "log_file")
    try:
        status_code, payload = http_json(
            "http://127.0.0.1:%d/api/status" % port)
        check(tag + " /api/status 仪表盘数据",
              status_code == 200 and payload.get("runtime") == runtime
              and "memory_count" in payload and "abilities" in payload
              and "reminders" in payload and "health" in payload,
              str(payload)[:400])
        status_code, payload = http_json(
            "http://127.0.0.1:%d/hooks/testhook" % port, {"x": 1})
        check(tag + " webhook POST", status_code == 200, str(payload))
    except Exception as e:
        check(tag + " /api/status 仪表盘数据", False, e)
    expect("gateway restart", ["gateway", "restart"], "仪表盘")
    expect("gateway stop", ["gateway", "stop"], "已停止")
    expect("webhooks remove", ["webhooks", "remove", "testhook"])

    # 全局选项与专属命令不存在
    expect("-V", ["-V"], "olaagent v")
    expect("--profile", ["--profile", "test1", "config", "get", "name"])
    expect("--dev version", ["--dev", "version"], "olaagent v")
    expect("--log-level", ["--log-level", "debug", "version"], "olaagent v")
    expect("--no-color", ["--no-color", "version"], "olaagent v")
    for exclusive in ["abilities", "reminders", "english", "logo",
                      "runtime", "desktop"]:
        code, out = run([exclusive])
        check(tag + " 无专属命令 " + exclusive, code != 0,
              "rc=%s" % code)
    code, out = run(["help"])
    tops = ("onboard setup configure config doctor update backup reset "
            "uninstall migrate tui chat terminal agent resume message "
            "dashboard attach gateway daemon start status health logs "
            "system triage channels pairing devices qr nodes node "
            "directory models agents memory sessions infer cron "
            "automations hooks webhooks skills plugins mcp security "
            "approvals exec-policy sandbox secrets browser docs "
            "completion connect storage transcripts users usage version help")
    missing = [t for t in tops.split() if t not in out]
    check(tag + " help 含全部顶层命令", not missing, "缺 " + ",".join(missing))

    shutil.rmtree(home, ignore_errors=True)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), MockBrain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test_runtime("python", 18765)
    if shutil.which("node"):
        test_runtime("node", 18766)
    else:
        print("跳过 Node 版（本机没有 node）")
    passed = sum(1 for _, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
