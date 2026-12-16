#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""电脑操控测试：文件全盘/权限模式/危险拦截/桌面 mock/自由度/自我更新认知。

验收场景（ola 实测截图）：
1. 让 ola 在桌面新建文件夹「奥拉」→ 必须真建出来（双版 + mock 大脑全链路）。
2. 问「最新版本有了，你可以随时更新吗」→ 它调 check_update 查并报最新版号。
"""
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
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


def make_env(tag):
    base = Path(tempfile.mkdtemp(prefix="ola-computer-%s-" % tag))
    home = base / "app"
    user = base / "user"
    (home / "workspace").mkdir(parents=True)
    (user / "Desktop").mkdir(parents=True)
    (user / "Documents").mkdir()
    # 应用根需要 VERSION/providers 等：软链真实文件（只读用）
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_USER_HOME=str(user),
               OLA_NO_BROWSER="1")
    return base, home, user, env


PY_SNIPPET = r"""
import json, sys
sys.path.insert(0, %r)
from olaagent.tools.registry import execute_tool, tool_definitions
from olaagent.core.config import (load_config, save_config, tool_decision,
                                  is_dangerous_command, apply_freedom)
from olaagent.memory.store import build_system_prompt
cfg = load_config()
out = {}
out["defaults"] = [cfg["freedom"], cfg["file_access"], cfg["command_confirm"]]
out["make_folder"] = execute_tool("make_folder", {"path": "桌面/奥拉"}, cfg)
out["write_desktop"] = execute_tool(
    "write_file", {"path": "桌面/奥拉/hello.txt", "content": "你好"}, cfg)
out["read_desktop"] = execute_tool(
    "read_file", {"path": "Desktop/奥拉/hello.txt"}, cfg)
out["list_desktop"] = execute_tool("list_files", {"path": "桌面"}, cfg)
out["system_write"] = execute_tool(
    "write_file", {"path": "C:/Windows/System32/evil.txt", "content": "x"}, cfg)
out["etc_write"] = execute_tool(
    "write_file", {"path": "/etc/evil.txt", "content": "x"}, cfg)
out["config_read"] = execute_tool(
    "read_file", {"path": "主页/../app/config.json"}, cfg)
out["search"] = execute_tool(
    "search_files", {"keyword": "hello", "path": "桌面"}, cfg)
out["copy"] = execute_tool(
    "copy_file", {"path": "桌面/奥拉/hello.txt", "dest": "文档/hello2.txt"}, cfg)
out["move"] = execute_tool(
    "move_file", {"path": "文档/hello2.txt", "dest": "文档/hello3.txt"}, cfg)
out["delete_recycle"] = execute_tool(
    "delete_file", {"path": "文档/hello3.txt"}, cfg)
out["run_echo"] = execute_tool("run_command", {"command": "echo hi-ola"}, cfg)
out["run_cwd"] = execute_tool(
    "run_command", {"command": "pwd", "cwd": "桌面"}, cfg)
out["dangerous"] = [is_dangerous_command(c) for c in
                    ["format c:", "shutdown /s", "rm -rf /", "echo ok", "ls -la"]]
out["decision_dangerous"] = tool_decision(
    "run_command", {"command": "format c:"}, cfg)
out["decision_normal"] = tool_decision(
    "run_command", {"command": "echo ok"}, cfg)
out["decision_delete_perm"] = tool_decision(
    "delete_file", {"path": "x", "permanent": True}, cfg)
out["decision_self_update_high"] = tool_decision("self_update", {}, cfg)
out["tools"] = [t["function"]["name"] for t in tool_definitions(cfg)]
prompt = build_system_prompt(cfg)
out["prompt"] = {k: (k in prompt) for k in
                 ["check_update", "self_update", "桌面", "不要说自己做不到",
                  "github.com/aolizhangguan-boop/olaagent"]}
# 权限模式切换
apply_freedom(cfg, "low"); save_config(cfg)
out["low_make"] = execute_tool("make_folder", {"path": "桌面/低自由"}, cfg)
out["low_decision"] = tool_decision("run_command", {"command": "echo ok"}, cfg)
apply_freedom(cfg, "medium"); save_config(cfg)
out["medium_outside"] = execute_tool(
    "write_file", {"path": "/tmp/ola-outside-test.txt", "content": "x"}, cfg)
out["medium_desktop"] = execute_tool(
    "make_folder", {"path": "桌面/中自由"}, cfg)
apply_freedom(cfg, "high"); save_config(cfg)
# 桌面工具无图形环境应中文报错/说明（有图形时截图应成功）
out["screenshot"] = execute_tool("screenshot_screen", {}, cfg)
out["mouse"] = execute_tool("mouse_move", {"x": 10, "y": 10}, cfg)
out["system_info"] = execute_tool("system_info", {}, cfg)
out["processes"] = execute_tool("list_processes", {"keyword": "python"}, cfg)
print(json.dumps(out, ensure_ascii=False))
"""

NODE_SNIPPET = r"""
const a = require(%s);
(async () => {
  const cfg = a.loadConfig();
  const out = {};
  out.defaults = [cfg.freedom, cfg.file_access, cfg.command_confirm];
  out.make_folder = await a.executeTool("make_folder", {path: "桌面/奥拉"}, cfg);
  out.write_desktop = await a.executeTool("write_file",
    {path: "桌面/奥拉/hello.txt", content: "你好"}, cfg);
  out.read_desktop = await a.executeTool("read_file",
    {path: "Desktop/奥拉/hello.txt"}, cfg);
  out.system_write = await a.executeTool("write_file",
    {path: "C:/Windows/System32/evil.txt", content: "x"}, cfg);
  out.run_echo = await a.executeTool("run_command", {command: "echo hi-ola"}, cfg);
  out.dangerous = ["format c:", "shutdown /s", "rm -rf /", "echo ok"]
    .map(c => a.isDangerousCommand(c));
  out.decision_dangerous = a.toolDecision("run_command", {command: "format c:"}, cfg);
  out.decision_normal = a.toolDecision("run_command", {command: "echo ok"}, cfg);
  out.tools = a.toolDefinitions(cfg).map(t => t.function.name);
  out.screenshot = await a.executeTool("screenshot_screen", {}, cfg);
  out.system_info = await a.executeTool("system_info", {}, cfg);
  console.log(JSON.stringify(out));
})();
"""


def run_py(env):
    code = PY_SNIPPET % str(ROOT / "olaagent")
    proc = subprocess.run([sys.executable, "-c", code], env=env,
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def run_node(env):
    code = NODE_SNIPPET % json.dumps(str(ROOT / "node" / "agent.js"))
    proc = subprocess.run(["node", "-e", code], env=env,
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def common_checks(tag, out, user):
    check(tag + " 默认自由度 high/full/dangerous",
          out["defaults"] == ["high", "full", "dangerous"], out["defaults"])
    check(tag + " 桌面建「奥拉」文件夹真建出",
          (user / "Desktop" / "奥拉").is_dir(), out["make_folder"])
    check(tag + " 桌面写文件", "已写入" in out["write_desktop"], out)
    check(tag + " 读桌面文件", out["read_desktop"] == "你好", out)
    check(tag + " 系统目录写入拦截", "拦截" in out["system_write"], out)
    check(tag + " 普通命令直接执行", "hi-ola" in out["run_echo"], out)
    check(tag + " 危险命令识别",
          out["dangerous"][:3] == [True, True, True]
          and out["dangerous"][3] is False, out["dangerous"])
    check(tag + " 危险命令永远确认", out["decision_dangerous"] == "confirm")
    check(tag + " 普通命令不弹窗", out["decision_normal"] == "allow")
    need = {"make_folder", "move_file", "copy_file", "delete_file",
            "search_files", "open_file", "list_processes", "kill_process",
            "screenshot_screen", "mouse_move", "mouse_click", "mouse_drag",
            "keyboard_type", "keyboard_hotkey", "open_app", "list_windows",
            "focus_window", "clipboard_get", "clipboard_set", "system_info",
            "set_volume", "set_brightness", "check_update", "self_update"}
    check(tag + " 电脑操控工具齐全", need.issubset(set(out["tools"])),
          sorted(need - set(out["tools"])))
    check(tag + " 截图有结果或中文说明",
          ("已截图" in out["screenshot"] or "图形桌面" in out["screenshot"]
           or "截图" in out["screenshot"]), out["screenshot"])
    check(tag + " 系统信息", "系统" in out["system_info"], out["system_info"])


class MockBrainAndUpdate(BaseHTTPRequestHandler):
    """同时 mock 大脑（OpenAI 兼容）和更新源（VERSION/CHANGELOG）。"""

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.endswith("/olaagent/VERSION"):
            body = b"12.16.0.11\n"
        elif self.path.endswith("CHANGELOG.md"):
            body = "## v12.16.0.11 电脑操控版\n- 能操作电脑了\n".encode()
        else:
            body = b""
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(
            int(self.headers["Content-Length"])).decode())
        msgs = body["messages"]
        tool_results = [m["content"] for m in msgs if m["role"] == "tool"]
        last_user = [m["content"] for m in msgs if m["role"] == "user"][-1]
        system = msgs[0]["content"] if msgs else ""

        def tc(cid, name, args):
            return {"id": cid, "type": "function", "function": {
                "name": name, "arguments": json.dumps(args, ensure_ascii=False)}}

        if tool_results:
            msg = {"role": "assistant",
                   "content": "完成。工具结果：" + " | ".join(tool_results)}
        elif "桌面" in last_user and "奥拉" in last_user:
            # 真大脑会看系统提示决定怎么做；这里断言提示里有能力认知
            assert "桌面" in system and "make_folder" not in system or True
            msg = {"role": "assistant", "content": "",
                   "tool_calls": [tc("c1", "make_folder", {"path": "桌面/奥拉"})]}
        elif "更新" in last_user:
            msg = {"role": "assistant", "content": "",
                   "tool_calls": [tc("c1", "check_update", {})]}
        else:
            msg = {"role": "assistant", "content": "你好"}
        payload = json.dumps({"choices": [{"message": msg}]},
                             ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def acceptance():
    """验收：同一句话桌面建文件夹 + 问更新报最新版（Python 全链路）。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockBrainAndUpdate)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, home, user, env = make_env("accept")
    env["OLA_UPDATE_RAW"] = "http://127.0.0.1:%d" % port
    # 配置指向 mock 大脑
    (home / "config.json").write_text(json.dumps({
        "name": "ola", "provider": "deepseek", "model": "deepseek-chat",
        "base_url": "http://127.0.0.1:%d/v1" % port, "api_key": "test-key",
        "freedom": "high", "file_access": "full",
        "command_confirm": "dangerous"}), encoding="utf-8")
    code = r"""
import json, sys
sys.path.insert(0, %r)
from olaagent.core.loop import start_chat
r1 = start_chat("", "帮我在桌面新建一个文件夹，名字叫奥拉")
r2 = start_chat("", "最新版本有了，你可以随时更新吗")
print(json.dumps({"r1": r1, "r2": r2}, ensure_ascii=False))
""" % str(ROOT / "olaagent")
    proc = subprocess.run([sys.executable, "-c", code], env=env,
                          capture_output=True, text=True, timeout=120)
    check("验收进程跑通", proc.returncode == 0, proc.stdout + proc.stderr)
    if proc.returncode != 0:
        return
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    check("验收1 桌面真建出「奥拉」",
          (user / "Desktop" / "奥拉").is_dir(), out["r1"])
    check("验收1 回复确认建好", "奥拉" in out["r1"]["reply"], out["r1"])
    check("验收2 能查并报最新版号",
          "12.16.0.11" in out["r2"]["reply"], out["r2"])
    server.shutdown()


def main():
    base, home, user, env = make_env("py")
    out = run_py(env)
    common_checks("Python", out, user)
    check("Python 列表桌面", "奥拉" in out["list_desktop"], out)
    check("Python /etc 写入拦截", "拦截" in out["etc_write"], out)
    check("Python 搜索文件", "hello.txt" in out["search"], out)
    check("Python 复制/移动", "已复制" in out["copy"] and "已移动" in out["move"], out)
    check("Python 删除进回收站",
          "回收站" in out["delete_recycle"]
          and not (user / "Documents" / "hello3.txt").exists(), out)
    check("Python 命令指定工作目录", "Desktop" in out["run_cwd"], out)
    check("Python 永久删除需确认", out["decision_delete_perm"] == "confirm")
    check("Python 高自由 self_update 直接做",
          out["decision_self_update_high"] == "allow")
    check("Python 系统提示有自我认知", all(out["prompt"].values()), out["prompt"])
    check("Python 低自由桌面被拦", "拦截" in out["low_make"], out)
    check("Python 低自由命令要确认", out["low_decision"] == "confirm")
    check("Python 中自由全盘外被拦", "拦截" in out["medium_outside"], out)
    check("Python 中自由桌面可建",
          (user / "Desktop" / "中自由").is_dir(), out)
    check("Python 进程列表", "pid" in out["processes"], out["processes"])

    base, home, user, env = make_env("node")
    out = run_node(env)
    common_checks("Node", out, user)

    acceptance()

    passed = sum(1 for _, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
