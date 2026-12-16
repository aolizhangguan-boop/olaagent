#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.11 干活效率 + 停止真停 + 关闭/重启 + 更新进度镜像测试。

真机缺陷：修飞书通道 34 分钟没好（反复 dir/findstr 翻 config）、
红色停止按钮停不下来、没有关闭 Agent 指令、update 无输出像卡死。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:500]) if extra and not cond else ""))
    return cond


def make_env(tag):
    base = Path(tempfile.mkdtemp(prefix="ola-eff-%s-" % tag))
    home = base / "app"
    (home / "workspace").mkdir(parents=True)
    (home / "data").mkdir(parents=True)
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    return base, home


def py_run(home, code, extra_env=None):
    env = dict(os.environ, OLA_AGENT_HOME=str(home), PYTHONIOENCODING="utf-8")
    env.pop("OLA_UPDATE_RAW", None); env.pop("OLA_UPDATE_ZIP", None)
    env.update(extra_env or {})
    proc = subprocess.run([sys.executable, "-c", code],
                          cwd=str(ROOT / "olaagent"), env=env,
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        print(proc.stdout[-2000:]); print(proc.stderr[-2000:])
    return proc


def last_json(proc):
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    return lines[-1] if lines else {}


SETUP = '''
import sys, json; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config
cfg = load_config(); cfg["api_key"] = "sk-test"; cfg["freedom_migrated"] = True
save_config(cfg)
from olaagent.core import loop
'''


def test_channel_governance():
    base, home = make_env("chan")
    proc = py_run(home, SETUP + '''
calls = {"n": 0, "tools": []}
def fake(cfg, messages, on_delta):
    calls["n"] += 1
    if calls["n"] == 1:
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "run_command",
             "arguments": json.dumps({"command": "dir /b %USERPROFILE% & findstr /i config"})}}]}
    if calls["n"] == 2:
        # 收到治理拦截后改用专用工具
        last = messages[-1]["content"]
        calls["tools"].append("blocked" if "效率治理" in last else "not-blocked")
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c2", "type": "function", "function": {"name": "channel_status",
             "arguments": "{}"}}]}
    return {"role": "assistant", "content": "飞书状态查好了"}
loop.call_llm_stream = fake
events = []
r = loop.start_chat("s1", "帮我修飞书通道，它不回复", on_event=events.append)
prog = [e for e in events if e.get("type") == "progress"]
print(json.dumps({
  "blocked_first": calls["tools"] == ["blocked"],
  "reply_ok": "查好了" in r["reply"],
  "no_run_command_executed": all(
      "效率治理" in e["summary"] for e in r["tool_events"]
      if e["tool"] == "run_command"),
  "budget_in_progress": all("budget_ms" in e and e["max_steps"] == 25
                            for e in prog),
  "session_in_progress": all(e.get("session_id") == "s1" for e in prog),
}))
''')
    out = last_json(proc)
    for name, key in [("通道任务翻config被拦", "blocked_first"),
                      ("拦截后改专用工具完成", "reply_ok"),
                      ("run_command未真执行", "no_run_command_executed"),
                      ("进度带预算25步", "budget_in_progress"),
                      ("进度带session_id", "session_in_progress")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def test_explore_limit_and_budget():
    base, home = make_env("budget")
    proc = py_run(home, SETUP + '''
# 连续探索超 3 次拦截
state = {"task_text": "整理文件", "explore_streak": 3,
         "tool_signatures": {}, "cfg": {}}
block = loop._governance_block(state, "run_command", {"command": "dir /b"})
# 超步数预算暂停汇报
calls = {"n": 0}
def fake(cfg, messages, on_delta):
    calls["n"] += 1
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c%d" % calls["n"], "type": "function", "function": {
            "name": "get_current_time", "arguments": "{}"}}]}
loop.call_llm_stream = fake
orig = loop.effective_config
def small_cfg(*a, **k):
    c = orig(*a, **k); c["task_max_steps"] = 3; return c
loop.effective_config = small_cfg
r = loop.start_chat("s2", "一直干活", on_event=lambda e: None)
print(json.dumps({
  "explore_blocked": "效率治理" in block,
  "budget_pause": r["reply"].startswith("先暂停汇报"),
  "budget_asks_continue": "继续" in r["reply"] and "停止" in r["reply"],
  "steps_capped": calls["n"] <= 4,
}))
''')
    out = last_json(proc)
    for name, key in [("连续探索超限拦截", "explore_blocked"),
                      ("超预算暂停汇报", "budget_pause"),
                      ("暂停问继续/停止", "budget_asks_continue"),
                      ("步数真封顶", "steps_capped")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def test_long_command_cancel():
    base, home = make_env("cancel")
    proc = py_run(home, SETUP + '''
import threading, time
calls = {"n": 0}
def fake(cfg, messages, on_delta):
    calls["n"] += 1
    if calls["n"] == 1:
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "run_command",
             "arguments": json.dumps({
                 "command": sys.executable + " -c \\"import time; time.sleep(30)\\"",
                 "timeout": 60})}}]}
    return {"role": "assistant", "content": "新消息回复"}
loop.call_llm_stream = fake
result = {}
t0 = time.time()
t = threading.Thread(target=lambda: result.update(
    loop.start_chat("sess-long", "跑个长命令", on_event=lambda e: None)))
t.start(); time.sleep(1.0)
# session_id 写错也要停（旧版打空停不下来）
cancelled = loop.cancel_chat("wrong-id")
t.join(timeout=8)
elapsed = time.time() - t0
r2 = loop.start_chat("sess-long", "新消息", on_event=lambda e: None)
r3 = loop.start_chat("sess-long", "/stop", on_event=lambda e: None)
print(json.dumps({
  "cancelled": cancelled,
  "stopped_fast": not t.is_alive() and elapsed < 6,
  "stopped_reply": "已停止" in result.get("reply", ""),
  "next_ok": r2.get("reply") == "新消息回复",
  "slash_stop": "没有正在运行" in r3.get("reply", ""),
  "not_running": not loop.chat_running("sess-long"),
}))
''')
    out = last_json(proc)
    for name, key in [("长命令取消命中", "cancelled"),
                      ("长命令秒停杀进程树", "stopped_fast"),
                      ("停止回复", "stopped_reply"),
                      ("取消后立即发新消息", "next_ok"),
                      ("/stop 指令", "slash_stop"),
                      ("运行状态已清", "not_running")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def test_updater_mirror():
    base, home = make_env("upd")
    proc = py_run(home, '''
import sys, json, socket; sys.path.insert(0, ".")
import urllib.request
from olaagent.core import updater
progress = []
class Resp:
    def __init__(self, body): self._b = body
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self, n=-1):
        if n and n > 0:
            chunk, self._b = self._b[:n], self._b[n:]
            return chunk
        return self._b
    @property
    def headers(self): return {"Content-Length": "0"}
def fake_open(req, timeout=None):
    url = req.full_url
    if "raw.githubusercontent" in url and "gh-proxy" not in url:
        raise socket.timeout("slow")
    if url.endswith("/olaagent/VERSION"):
        return Resp(b"99.1.0.1\\n")
    if url.endswith("CHANGELOG.md"):
        return Resp("## v99\\n- 新东西\\n".encode())
    raise AssertionError(url)
urllib.request.urlopen = fake_open
info = updater.check_update(on_progress=progress.append)
# 全部断网：明确报错 + 手动命令
def dead_open(req, timeout=None):
    raise socket.timeout("dead")
urllib.request.urlopen = dead_open
progress2 = []
info2 = updater.check_update(on_progress=progress2.append)
print(json.dumps({
  "mirror_fallback": info["latest"] == "99.1.0.1" and info["has_update"],
  "progress_shown": len(progress) >= 2,
  "offline_error": bool(info2["error"]) and "手动更新" in info2["error"],
  "offline_progress": len(progress2) >= 3,
}))
''')
    out = last_json(proc)
    for name, key in [("更新切国内镜像", "mirror_fallback"),
                      ("更新全程进度输出", "progress_shown"),
                      ("断网明确报错给手动命令", "offline_error"),
                      ("断网也逐源报进度", "offline_progress")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def test_cli_stop_restart_and_ui():
    html = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")
    check("顶栏关闭Agent按钮", "shutdownAgentBtn" in html and "关闭 Agent" in html)
    check("顶栏重启按钮", "restartAgentBtn" in html)
    check("已关闭页+重新开启指引", "agentClosed" in html
          and "olaagent gateway start" in html)
    check("进度卡住提示", "卡住了" in html and "60000" in html)
    check("进度显示预算", "budget_ms" in html and "预算" in html)
    extra = (ROOT / "olaagent/olaagent/cli/extra.py").read_text(encoding="utf-8")
    check("CLI stop/restart 分发", '"stop", "restart"' in extra
          and 'cmd == "stop"' in extra and 'cmd == "restart"' in extra)
    node = (ROOT / "node/agent.js").read_text(encoding="utf-8")
    check("Node stop/restart+关闭接口", 'case "stop"' in node
          and "/api/agent/shutdown" in node and "killProcessTree" in node)
    check("Node 治理+预算", "governanceBlock" in node
          and "finalizeBudgetPause" in node)
    check("Node 更新镜像", "RAW_MIRRORS" in node and "gh-proxy" in node)


def test_node_long_cancel():
    base, home = make_env("node")
    env = dict(os.environ, OLA_AGENT_HOME=str(home))
    code = """
const a = require(%s);
(async () => {
  const cfg = { _should_cancel: () => cancelled,
    _register_proc: p => procs.add(p),
    _unregister_proc: p => procs.delete(p) };
  let cancelled = false; const procs = new Set();
  const t0 = Date.now();
  const p = a.executeTool("run_command",
    { command: process.execPath + " -e \\"setTimeout(()=>{},30000)\\"",
      timeout: 60 }, cfg);
  setTimeout(() => { cancelled = true;
    for (const proc of procs) a.killProcessTree(proc); }, 800);
  const result = await p;
  const state = { task_text: "修飞书通道", explore_streak: 0,
    tool_signatures: {}, cfg: {} };
  const block = a.governanceBlock(state, "run_command",
    { command: "dir /b & findstr config" });
  console.log(JSON.stringify({
    stopped_fast: Date.now() - t0 < 6000,
    stopped_text: result.includes("停止"),
    channel_blocked: block.includes("效率治理"),
    slash_exports: typeof a.scheduleShutdown === "function" &&
      typeof a.checkUpdate === "function",
  }));
})();
""" % json.dumps(str(ROOT / "node" / "agent.js"))
    proc = subprocess.run(["node", "-e", code], env=env,
                          capture_output=True, text=True, timeout=60)
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[-1] if lines else {}
    for name, key in [("Node 长命令秒停", "stopped_fast"),
                      ("Node 停止文案", "stopped_text"),
                      ("Node 通道治理拦截", "channel_blocked"),
                      ("Node 关闭/更新导出", "slash_exports")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


if __name__ == "__main__":
    test_channel_governance()
    test_explore_limit_and_budget()
    test_long_command_cancel()
    test_updater_mirror()
    test_cli_stop_restart_and_ui()
    test_node_long_cancel()
    failed = [n for n, ok in RESULTS if not ok]
    print("%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    sys.exit(1 if failed else 0)
