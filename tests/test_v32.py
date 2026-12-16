#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v12.16.0.1 测试：51 家模型服务商/协议/向导搜索/备用链 + 自主学习双版。
运行：python3 tests/test_v32.py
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
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
PORT = 18096
BASE = "http://127.0.0.1:%d" % PORT
RESULTS = []
STATE = {"anthropic": [], "gemini": [], "openai_models": [], "headers": []}


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        payload = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.endswith("/models"):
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
        STATE["headers"].append((self.path, dict(self.headers)))
        if self.path.endswith("/v1/messages"):
            STATE["anthropic"].append(body)
            msgs = body.get("messages") or []
            has_tool_result = any(
                isinstance(m.get("content"), list) and
                any(b.get("type") == "tool_result" for b in m["content"])
                for m in msgs)
            if has_tool_result:
                self._send({"content": [{"type": "text",
                                         "text": "Claude 完成。"}],
                            "usage": {"input_tokens": 10,
                                      "output_tokens": 5}})
            else:
                self._send({"content": [
                    {"type": "text", "text": "我来查时间。"},
                    {"type": "tool_use", "id": "toolu_1",
                     "name": "get_current_time", "input": {}}],
                    "usage": {"input_tokens": 10, "output_tokens": 5}})
        elif ":generateContent" in self.path:
            STATE["gemini"].append(body)
            contents = body.get("contents") or []
            has_resp = any(
                any("functionResponse" in p for p in c.get("parts") or [])
                for c in contents)
            if has_resp:
                self._send({"candidates": [{"content": {"parts": [
                    {"text": "Gemini 完成。"}]}}],
                    "usageMetadata": {"promptTokenCount": 10,
                                      "candidatesTokenCount": 5}})
            else:
                self._send({"candidates": [{"content": {"parts": [
                    {"functionCall": {"name": "get_current_time",
                                      "args": {}}}]}}],
                    "usageMetadata": {"promptTokenCount": 10,
                                      "candidatesTokenCount": 5}})
        elif "/chat/completions" in self.path:
            model = body.get("model") or ""
            STATE["openai_models"].append(model)
            if model == "fail-model":
                self._send({"error": "boom"}, code=500)
                return
            msgs = body.get("messages") or []
            tool_results = [m for m in msgs if m.get("role") == "tool"]
            last_user = [m.get("content") for m in msgs
                         if m.get("role") == "user"]
            last_user = str(last_user[-1]) if last_user else ""
            if tool_results:
                msg = {"role": "assistant",
                       "content": "完成。工具结果：" +
                       str(tool_results[-1].get("content"))[:80]}
            elif "查时间" in last_user:
                msg = {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "type": "function", "function": {
                        "name": "get_current_time", "arguments": "{}"}}]}
            else:
                msg = {"role": "assistant", "content": "好的，记住了。"}
            self._send({"choices": [{"message": msg}],
                        "usage": {"prompt_tokens": 10,
                                  "completion_tokens": 5,
                                  "total_tokens": 15}})
        else:
            self._send({"ok": True})


def make_home(tmp, name, cfg_extra=None):
    home = Path(tmp) / name / "app"
    (home / "data").mkdir(parents=True)
    (home / "abilities").mkdir()
    (home / "workspace").mkdir()
    shutil.copy(ROOT / "olaagent" / "providers.json", home / "providers.json")
    (home / "VERSION").write_text("12.16.0.1\n", encoding="utf-8")
    (home / "memory.md").write_text(
        "# 长期记忆\n- 主人喜欢浅蓝色\n- 主人喜欢浅蓝色\n"
        "- [2020-01-01] 过期琐事一条\n", encoding="utf-8")
    (home / "identity.md").write_text("# 我是谁\n", encoding="utf-8")
    (home / "owner.md").write_text("# 主人\n", encoding="utf-8")
    cfg = {"name": "ola", "provider": "custom", "model": "mock-model",
           "base_url": BASE + "/v1", "api_key": "mock-key",
           "channel": "web", "channels": ["web", "terminal"],
           "version_channel": "stable", "learning": True}
    cfg.update(cfg_extra or {})
    (home / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    return home


def run_py(home, args, stdin="", env_extra=None):
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_NO_BROWSER="1",
               PYTHONIOENCODING="utf-8")
    env.update(env_extra or {})
    proc = subprocess.run(
        [sys.executable, str(ROOT / "olaagent" / "agent.py")] + args,
        input=stdin, capture_output=True, text=True, env=env, timeout=60,
        cwd=str(ROOT / "olaagent"))
    return proc.returncode, proc.stdout + proc.stderr


def run_node(home, args, stdin="", env_extra=None):
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_NO_BROWSER="1")
    env.update(env_extra or {})
    proc = subprocess.run(
        ["node", str(ROOT / "node" / "agent.js")] + args,
        input=stdin, capture_output=True, text=True, env=env, timeout=60)
    return proc.returncode, proc.stdout + proc.stderr


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def main():
    data = json.loads((ROOT / "olaagent" / "providers.json")
                      .read_text(encoding="utf-8"))
    provs = data["providers"]
    check("服务商总数>=40", len(provs) >= 40, len(provs))
    ids = [p["id"] for p in provs]
    check("服务商 id 唯一", len(ids) == len(set(ids)))
    required = ("id", "label", "group", "base_url", "default_model",
                "models", "need_key", "env_key", "protocol", "key_url")
    bad = []
    for p in provs:
        if any(k not in p for k in required):
            bad.append(p["id"] + ":缺字段")
        if p["protocol"] not in ("openai", "anthropic", "gemini",
                                 "ollama", "cloud"):
            bad.append(p["id"] + ":协议")
        if p["id"] != "custom":
            url = urlparse(p["base_url"].replace("{resource}", "x"))
            if url.scheme not in ("http", "https") or not url.netloc:
                bad.append(p["id"] + ":URL")
            if not p["models"] or p["default_model"] != p["models"][0]:
                bad.append(p["id"] + ":模型")
        if p["need_key"] and not p["env_key"]:
            bad.append(p["id"] + ":env")
    check("注册表逐家字段/URL/协议合法", not bad, bad)
    groups = {}
    for p in provs:
        groups[p["group"]] = groups.get(p["group"], 0) + 1
    check("分组齐全", all(groups.get(g, 0) >= 3 for g in
                          ("国内", "国际", "本地/自托管", "云平台")), groups)
    check("前13序号兼容(custom=12,ollama=13)",
          ids[11] == "custom" and ids[12] == "ollama", ids[:13])
    # 技能/插件注册表完整性
    skills = read_json(ROOT / "registry" / "skills.json", {})
    skill_items = skills.get("skills") or skills.get("items") or []
    if isinstance(skills, list):
        skill_items = skills
    check("技能总数>=100", len(skill_items) >= 100, len(skill_items))
    missing = [e.get("id") for e in skill_items
               if not (ROOT / e.get("path", "")).exists()]
    check("技能注册表文件齐全", not missing, missing[:5])
    plugins = read_json(ROOT / "registry" / "plugins.json", {})
    plugin_items = plugins.get("plugins") or plugins.get("items") or []
    if isinstance(plugins, list):
        plugin_items = plugins
    check("插件总数>=30", len(plugin_items) >= 30, len(plugin_items))

    mock = ThreadingHTTPServer(("127.0.0.1", PORT), Mock)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix="olaagent-v32-")
    try:
        home = make_home(tmp, "claude", {
            "provider": "claude", "model": "claude-sonnet-4-5",
            "base_url": BASE})
        rc, out = run_py(home, ["agent", "-m", "查时间"])
        check("Python Claude 原生协议+工具回环",
              rc == 0 and "Claude 完成" in out, out)
        payload = STATE["anthropic"][0] if STATE["anthropic"] else {}
        check("Anthropic payload 格式(system/tools/input_schema)",
              "system" in payload and payload.get("tools") and
              "input_schema" in payload["tools"][0], list(payload.keys()))
        headers = [h for path, h in STATE["headers"]
                   if path.endswith("/v1/messages")]
        check("Anthropic 鉴权头 x-api-key",
              headers and headers[0].get("X-Api-Key") == "mock-key",
              headers[:1])

        if shutil.which("node"):
            home = make_home(tmp, "gemini", {
                "provider": "gemini", "model": "gemini-2.5-flash",
                "base_url": BASE + "/v1beta"})
            rc, out = run_node(home, ["agent", "-m", "查时间"])
            check("Node Gemini 原生协议+工具回环",
                  rc == 0 and "Gemini 完成" in out, out)
            payload = STATE["gemini"][0] if STATE["gemini"] else {}
            decl = ((payload.get("tools") or [{}])[0]
                    .get("functionDeclarations") or [{}])[0]
            check("Gemini payload 格式(functionDeclarations/大写type)",
                  decl.get("parameters", {}).get("type") == "OBJECT",
                  decl)

        home = make_home(tmp, "fallback", {
            "provider": "deepseek", "model": "fail-model",
            "base_url": BASE + "/v1"})
        (home / "data" / "models.json").write_text(json.dumps(
            {"fallbacks": ["groq:mock-model"], "aliases": {}}),
            encoding="utf-8")
        reg = read_json(home / "providers.json", {})
        for p in reg["providers"]:
            if p["id"] == "groq":
                p["base_url"] = BASE + "/v1"
        (home / "providers.json").write_text(
            json.dumps(reg, ensure_ascii=False), encoding="utf-8")
        STATE["openai_models"] = []
        rc, out = run_py(home, ["agent", "-m", "你好世界呀"],
                         env_extra={"GROQ_API_KEY": "groq-mock-key"})
        check("跨服务商备用链切换",
              rc == 0 and STATE["openai_models"][:2] ==
              ["fail-model", "mock-model"], (out, STATE["openai_models"]))

        home = make_home(tmp, "wizard-py")
        stdin = "\n".join(["groq", "1", "fake-groq-key", "n",
                           "1,2", "1", ""]) + "\n"
        rc, out = run_py(home, ["setup"], stdin=stdin)
        cfg = read_json(home / "config.json", {})
        check("Python 向导关键词搜索选 Groq",
              rc == 0 and cfg.get("provider") == "groq" and
              "找到" in out, (out, cfg.get("provider")))
        if shutil.which("node"):
            home = make_home(tmp, "wizard-node")
            stdin = "\n".join(["混元", "1", "fake-key", "n",
                               "1,2", "1", ""]) + "\n"
            rc, out = run_node(home, ["setup"], stdin=stdin)
            cfg = read_json(home / "config.json", {})
            check("Node 向导关键词搜索选混元",
                  rc == 0 and cfg.get("provider") == "tencent",
                  (out, cfg.get("provider")))

        home = make_home(tmp, "models")
        rc, out = run_py(home, ["models", "list"])
        check("models 分组展示51家",
              "【国内】" in out and "【国际】" in out and
              "【本地/自托管】" in out and "51 家" in out, out[:200])
        rc, out = run_py(home, ["config", "set", "provider=cerebras"])
        cfg = read_json(home / "config.json", {})
        check("config set provider 同步接口/模型",
              cfg.get("base_url") == "https://api.cerebras.ai/v1" and
              cfg.get("model") == "llama-3.3-70b", cfg)

        home = make_home(tmp, "learn")
        for i in range(3):
            rc, out = run_py(home, ["agent", "-m",
                                    "帮我查时间并汇报第%d次" % (i + 1)])
        exp = read_json(home / "data" / "experience" / "experience.json", [])
        check("任务后自动写经验", len(exp) >= 3 and
              exp[0].get("tools") == ["get_current_time"], exp[:1])
        skills = read_json(home / "data" / "learning" /
                           "self-skills.json", {}).get("skills", [])
        check("重复流程生成自创技能(待批准)",
              len(skills) == 1 and skills[0]["status"] == "pending", skills)
        skill_file = home / skills[0]["path"] if skills else home / "none"
        check("自创技能 SKILL.md 落盘",
              skill_file.exists() and
              "触发场景" in skill_file.read_text(encoding="utf-8"))
        rc, out = run_py(home, ["skills", "list"])
        check("skills list 标注自创待批准", "自创，待批准" in out, out)
        rc, out = run_py(home, ["learn", "approve", skills[0]["name"]])
        check("批准自创技能", rc == 0 and "已批准" in out, out)
        rc, out = run_py(home, ["agent", "-m",
                                "不对，以后汇报时间应该用中文格式"])
        lessons = read_json(home / "data" / "experience" /
                            "lessons.json", [])
        check("纠错记入教训库", len(lessons) == 1, lessons)
        rc, out = run_py(home, ["memory", "search", "查时间"])
        check("memory search 能搜经验", "[经验 " in out, out)
        rc, out = run_py(home, ["learn", "review"])
        check("learn review 看成果", "经验" in out and "教训" in out, out)
        log = read_json(home / "data" / "learning" / "log.json", [])
        lesson_log = [i for i in log if i["kind"] == "lesson"]
        rc, out = run_py(home, ["learn", "forget", lesson_log[0]["id"]])
        lessons = read_json(home / "data" / "experience" /
                            "lessons.json", [])
        check("撤销学习成果生效", rc == 0 and len(lessons) == 0, out)
        rc, out = run_py(home, ["learn", "consolidate"])
        owner = (home / "owner.md").read_text(encoding="utf-8")
        memory = (home / "memory.md").read_text(encoding="utf-8")
        check("记忆整理去重+归档+画像",
              memory.count("喜欢浅蓝色") == 1 and
              "过期琐事" not in memory and "自动画像" in owner and
              "喜欢浅蓝色" in owner, (memory, owner))
        archive = list((home / "data" / "learning" / "archive").glob("*.md"))
        check("过期记忆归档不删除",
              archive and "过期琐事" in
              archive[0].read_text(encoding="utf-8"))
        rc, out = run_py(home, ["learn", "off"])
        before = len(read_json(home / "data" / "experience" /
                               "experience.json", []))
        rc, out = run_py(home, ["agent", "-m", "帮我查时间再汇报一次"])
        after = len(read_json(home / "data" / "experience" /
                              "experience.json", []))
        check("学习关闭后不写经验", before == after, (before, after))
        if shutil.which("node"):
            rc, out = run_node(home, ["learn", "status"])
            check("Node 读共用学习数据",
                  "经验库" in out and "自创技能：1 个" in out, out)
            rc, out = run_node(home, ["learn", "on"])
            rc, out = run_node(home, ["agent", "-m", "帮我查时间汇报"])
            exp = read_json(home / "data" / "experience" /
                            "experience.json", [])
            check("Node 任务后写经验", len(exp) == after + 1,
                  (len(exp), after))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        mock.shutdown()

    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    if failed:
        print("失败：", "、".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
