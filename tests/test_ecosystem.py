#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""技能与插件生态测试：注册表完整性 + Python/Node 双版命令 + mock 大脑调插件工具。

运行：python3 tests/test_ecosystem.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOCK_PORT = 18098
RESULTS = []
LAST_TOOLS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


class MockBrain(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(
            int(self.headers["Content-Length"])).decode())
        LAST_TOOLS.clear()
        LAST_TOOLS.extend(t["function"]["name"]
                          for t in body.get("tools") or [])
        msgs = body["messages"]
        tool_results = [m["content"] for m in msgs if m["role"] == "tool"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        if tool_results:
            msg = {"role": "assistant",
                   "content": "完成。工具结果：" + " | ".join(tool_results)}
        elif "CALCTEST" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "calculator",
                    "arguments": json.dumps(
                        {"expression": "(128+64)*1.13"})}}]}
        elif "TODOTEST" in last_user:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function", "function": {
                    "name": "todo_add",
                    "arguments": json.dumps({"text": "交水电费"},
                                            ensure_ascii=False)}}]}
        else:
            msg = {"role": "assistant", "content": "你好，mock 大脑收到。"}
        payload = json.dumps({"choices": [{"message": msg}]},
                             ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run_cli(runtime, args, env):
    cmd = ([sys.executable, str(ROOT / "olaagent" / "agent.py")]
           if runtime == "python"
           else ["node", str(ROOT / "node" / "agent.js")]) + args
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env,
                          timeout=60, cwd=str(ROOT))
    return proc.returncode, proc.stdout + proc.stderr


def test_registry_integrity():
    skills = json.loads((ROOT / "registry" / "skills.json")
                        .read_text(encoding="utf-8"))["skills"]
    plugins = json.loads((ROOT / "registry" / "plugins.json")
                         .read_text(encoding="utf-8"))["plugins"]
    check("registry 技能数量 >= 20", len(skills) >= 20, len(skills))
    check("registry 插件数量 >= 6", len(plugins) >= 6, len(plugins))
    ids = [s["id"] for s in skills]
    check("registry 技能 id 不重复", len(ids) == len(set(ids)))
    for s in skills:
        path = ROOT / s["path"]
        ok = path.is_file()
        text = path.read_text(encoding="utf-8") if ok else ""
        sections = all(k in text for k in
                       ("## 说明", "## 触发场景", "## 步骤", "## 示例", "## 注意"))
        check("技能文件完整 %s" % s["id"],
              ok and sections and text.startswith("# " + s["name"])
              and len(text) > 500, s["path"])
    for p in plugins:
        pdir = ROOT / p["path"]
        manifest = json.loads((pdir / "manifest.json")
                              .read_text(encoding="utf-8"))
        py_text = (pdir / "plugin.py").read_text(encoding="utf-8")
        js_text = (pdir / "plugin.js").read_text(encoding="utf-8")
        tools = [t["name"] for t in manifest["tools"]]
        ok = (manifest["id"] == p["id"] and tools == p["tools"]
              and all(t in py_text and t in js_text for t in tools)
              and (pdir / "README.md").is_file()
              and set(p["files"]) == {f.name for f in pdir.iterdir()
                                      if f.is_file()})
        check("插件完整 %s" % p["id"], ok, p["path"])


def test_runtime(runtime, home, env):
    tag = runtime

    def run(args):
        return run_cli(runtime, args, env)

    def expect(name, args, needle=None, rc=0):
        code, out = run(args)
        return check("%s %s" % (tag, name),
                     code == rc and (needle is None or needle in out),
                     "rc=%s out=%s" % (code, out))

    expect("config mock 大脑", ["config", "set", "provider=custom"])
    expect("config base_url",
           ["config", "set", "base_url=http://127.0.0.1:%d/v1" % MOCK_PORT])
    expect("config model", ["config", "set", "model=mock-model"])
    expect("config api_key", ["config", "set", "api_key=test-key"])

    # 技能市场
    expect("skills library", ["skills", "library"], "英语陪练")
    expect("skills search 英语", ["skills", "search", "英语"], "english-coach")
    expect("skills search 标签", ["skills", "search", "记账"], "bookkeeping")
    expect("skills install 中文名", ["skills", "install", "英语陪练"], "已安装")
    check(tag + " 技能文件落到 abilities",
          (home / "abilities" / "英语陪练.md").is_file())
    expect("skills install id", ["skills", "install", "travel-planner"], "旅行规划")
    expect("skills list", ["skills", "list"], "英语陪练")
    expect("skills info", ["skills", "info", "英语陪练"], "触发场景")
    expect("skills check", ["skills", "check", "英语陪练"], "通过")
    expect("skills install dry-run",
           ["skills", "install", "记账", "--dry-run"], "将从技能市场安装")
    expect("skills update", ["skills", "update"], "更新")
    expect("skills remove", ["skills", "remove", "旅行规划"], "已卸载")
    expect("skills install 不存在", ["skills", "install", "不存在的技能xyz"], rc=1)

    # 插件市场
    expect("plugins search 全部", ["plugins", "search"], "weather_query")
    expect("plugins search 天气", ["plugins", "search", "天气"], "weather")
    expect("plugins install calculator",
           ["plugins", "install", "calculator"], "工具：calculator")
    expect("plugins install 中文名", ["plugins", "install", "待办清单"], "todo_add")
    expect("plugins install 其余", ["plugins", "install", "notes"])
    expect("plugins install pomodoro", ["plugins", "install", "pomodoro"])
    expect("plugins install unit", ["plugins", "install", "unit-converter"])
    expect("plugins install weather", ["plugins", "install", "weather"])
    expect("plugins list", ["plugins", "list"], "计算器")
    expect("plugins tools", ["plugins", "tools"], "unit_convert")
    expect("plugins doctor", ["plugins", "doctor"], "[好]")
    expect("plugins inspect", ["plugins", "inspect", "calculator"], "manifest")

    # mock 大脑调用插件工具
    expect("agent 调计算器插件", ["agent", "-m", "CALCTEST 算一下"], "216.96")
    check(tag + " 大脑工具表含插件工具",
          "calculator" in LAST_TOOLS and "todo_add" in LAST_TOOLS,
          LAST_TOOLS)
    expect("agent 调待办插件", ["agent", "-m", "TODOTEST 记一下"], "交水电费")
    todos = json.loads((home / "data" / "plugin-data" / "todo" / "todos.json")
                       .read_text(encoding="utf-8"))
    check(tag + " 待办数据落盘", any(t["text"] == "交水电费" for t in todos))

    # 关闭插件后工具下线
    expect("plugins disable", ["plugins", "disable", "calculator"], "已关闭")
    expect("plugins tools 无计算器", ["plugins", "tools"])
    code, out = run(["plugins", "tools"])
    check(tag + " 关闭后工具下线", "calculator：" not in out, out)
    expect("agent 普通对话", ["agent", "-m", "你好"], "mock 大脑")
    check(tag + " 关闭后大脑工具表无计算器",
          "calculator" not in LAST_TOOLS, LAST_TOOLS)
    expect("plugins enable", ["plugins", "enable", "calculator"], "已开启")
    expect("plugins update", ["plugins", "update", "calculator"], "更新")
    expect("plugins init 脚手架", ["plugins", "init", "my-demo"], "已创建")
    expect("plugins doctor 含脚手架", ["plugins", "doctor"], "my-demo")
    expect("plugins uninstall", ["plugins", "uninstall", "my-demo"], "已卸载")


def main():
    test_registry_integrity()
    server = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), MockBrain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    homes = {}
    for runtime in ("python", "node"):
        home = Path(tempfile.mkdtemp(prefix="olaagent-eco-%s-" % runtime))
        homes[runtime] = home
        env = dict(os.environ)
        env.update({"OLA_AGENT_HOME": str(home), "OLA_NO_BROWSER": "1",
                    "PYTHONIOENCODING": "utf-8"})
        test_runtime(runtime, home, env)

    # 跨运行时共享：Python 装的插件/技能，Node 在同一 home 能看到并调用
    env = dict(os.environ)
    env.update({"OLA_AGENT_HOME": str(homes["python"]),
                "OLA_NO_BROWSER": "1", "PYTHONIOENCODING": "utf-8"})
    code, out = run_cli("node", ["plugins", "list"], env)
    check("跨运行时 Node 看到 Python 装的插件",
          code == 0 and "计算器" in out, out)
    code, out = run_cli("node", ["agent", "-m", "CALCTEST 再算"], env)
    check("跨运行时 Node 调插件工具", code == 0 and "216.96" in out, out)
    code, out = run_cli("python", ["skills", "list"], env)
    check("跨运行时技能共享", code == 0 and "英语陪练" in out, out)

    server.shutdown()
    passed = sum(1 for _, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
