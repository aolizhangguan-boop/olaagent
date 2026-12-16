#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.6 回归测试：Key 重启不丢 + 能力训练包 + 通道别名 + 停止按钮。

真机缺陷：
1. 重启 olaagent 服务后让重填模型 Key。根因：enc:v1 派生依赖
   机器标识+主机名+用户名+用户目录，启动上下文不同就解不开误判没填；
   且解密失败后普通保存会把密文覆盖成空，Key 永久丢失。
2. 飞书填错：凭证填到 feishu 名下，真正生效的 feishu_bot 没配置。
3. 运行中发不出消息、找不到关停：需要停止按钮真取消。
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
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


def make_env(tag):
    base = Path(tempfile.mkdtemp(prefix="ola-keyfix-%s-" % tag))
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
    env.pop("OLA_MACHINE_SECRET", None)
    env.update(extra_env or {})
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=str(ROOT / "olaagent"),
        env=env, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:])
    return proc


def test_key_restart():
    base, home = make_env("py")
    user_a, user_b = base / "userA", base / "userB"
    user_a.mkdir(); user_b.mkdir()
    proc = py_run(home, """
import sys; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config, CONFIG_FILE
cfg = load_config(); cfg["api_key"] = "sk-test-1234567890"
cfg["freedom_migrated"] = True; save_config(cfg)
print("enc:v2:" in CONFIG_FILE.read_text(encoding="utf-8"))
""", {"HOME": str(user_a), "USER": "alice"})
    check("Key 以 enc:v2 落盘", "True" in proc.stdout, proc.stdout)
    # 模拟重启：不同用户/目录上下文（管理员 vs 普通、gateway vs 前台）
    proc = py_run(home, """
import sys, json; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config, CONFIG_FILE
cfg = load_config()
print(json.dumps({"key_ok": cfg["api_key"] == "sk-test-1234567890"}))
cfg["api_key"] = ""; save_config(cfg)  # 普通保存不能误删密文
print(json.dumps({"preserved": "enc:v2:" in CONFIG_FILE.read_text(encoding="utf-8"),
                  "reload_ok": load_config()["api_key"] == "sk-test-1234567890"}))
cfg = load_config(); cfg["api_key"] = ""
save_config(cfg, explicit_clear=["api_key"])
print(json.dumps({"cleared": load_config()["api_key"] == ""}))
""", {"HOME": str(user_b), "USER": "bob", "USERNAME": "bob"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    check("重启换身份 Key 仍在", lines and lines[0]["key_ok"], proc.stdout)
    check("普通保存不误删密文", len(lines) > 1 and lines[1]["preserved"]
          and lines[1]["reload_ok"], proc.stdout)
    check("显式清除才真删", len(lines) > 2 and lines[2]["cleared"],
          proc.stdout)


def test_legacy_v1_recovery():
    base, home = make_env("legacy")
    user = base / "userA"; user.mkdir()
    proc = py_run(home, """
import sys, json, platform, base64, hashlib, hmac, secrets
sys.path.insert(0, ".")
from olaagent.core import config as C
# 旧代码在机器标识读不到时加密的 v1 密文
identity = "|".join([platform.node(), "alice", %r])
master = hashlib.pbkdf2_hmac("sha256",
    ("olaagent-secret-v1|" + identity).encode(),
    b"olaagent-config-v1", 120000, dklen=32)
enc = hmac.new(master, b"enc", hashlib.sha256).digest()
mac = hmac.new(master, b"mac", hashlib.sha256).digest()
nonce = secrets.token_bytes(16)
plain = b"sk-legacy-9999"
stream, ctr = b"", 0
while len(stream) < len(plain):
    stream += hmac.new(enc, nonce + ctr.to_bytes(4, "big"),
                       hashlib.sha256).digest(); ctr += 1
ct = bytes(a ^ b for a, b in zip(plain, stream))
tag = hmac.new(mac, nonce + ct, hashlib.sha256).digest()
legacy = "enc:v1:" + ":".join(base64.b64encode(x).decode()
                              for x in (nonce, ct, tag))
cfg = dict(C.DEFAULT_CONFIG)
cfg["api_key"] = legacy; cfg["freedom_migrated"] = True
C.CONFIG_FILE.write_text(json.dumps(cfg), encoding="utf-8")
loaded = C.load_config()
print(json.dumps({"recovered": loaded["api_key"] == "sk-legacy-9999",
                  "migrated": "enc:v2:" in C.CONFIG_FILE.read_text(encoding="utf-8")}))
""" % str(user), {"HOME": str(user), "USER": "alice"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    check("旧 v1 密文多候选恢复并迁移 v2",
          lines and lines[0]["recovered"] and lines[0]["migrated"],
          proc.stdout + proc.stderr)


def test_channel_and_harness():
    base, home = make_env("chan")
    user = base / "user"; user.mkdir()
    proc = py_run(home, """
import sys, json; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config
from olaagent.core.channel_config import configure_channel
out = {}
# 先存一份正确的飞书配置
cfg = load_config()
cfg.update({"feishu_app_id": "cli_old12345678",
            "feishu_app_secret": "oldsecret1234567890",
            "freedom_migrated": True})
save_config(cfg)
# 格式填错：拦下且旧配置不动
r = configure_channel("feishu", {"feishu_app_id": "wrong-id",
                                 "feishu_app_secret": "x"},
                      verifier=lambda c, cand: (True, "ok"))
out["format_blocked"] = (not r["ok"]) and r["rolled_back"]
out["old_kept_after_format"] = load_config()["feishu_app_id"] == "cli_old12345678"
# 真验证失败：回滚不覆盖
r = configure_channel("feishu_bot",
                      {"feishu_app_id": "cli_new12345678",
                       "feishu_app_secret": "newsecret1234567890"},
                      verifier=lambda c, cand: (False, "凭证不对"))
out["verify_rollback"] = (not r["ok"]) and r["rolled_back"]
out["old_kept_after_verify"] = load_config()["feishu_app_id"] == "cli_old12345678"
# 别名 feishu + 验证通过：保存并开启 feishu_bot
r = configure_channel("feishu",
                      {"feishu_app_id": "cli_new12345678",
                       "feishu_app_secret": "newsecret1234567890"},
                      verifier=lambda c, cand: (True, "令牌有效"))
cfg = load_config()
out["alias_saved"] = r["ok"] and cfg["feishu_app_id"] == "cli_new12345678"
out["bot_enabled"] = "feishu_bot" in cfg["channels"]
out["masked"] = any("****" in m for m in r["masked"])
# 工具参数纠错
from olaagent.tools.registry import validate_tool_args
out["arg_error"] = "缺少必填参数" in validate_tool_args("make_folder", {}, cfg)
out["arg_ok"] = validate_tool_args("make_folder", {"path": "桌面/奥拉"}, cfg) == ""
out["arg_type"] = "类型不对" in validate_tool_args(
    "make_folder", {"path": 123}, cfg)
# 教训相关注入
from olaagent.core.learning import record_lesson, relevant_lessons_text
record_lesson("配置飞书通道时 App ID 填错了，下次先核对 cli_ 开头")
out["lesson_injected"] = "cli_" in relevant_lessons_text("帮我填飞书通道")
# 模型建议
from olaagent.core.config import model_advice
out["advice_chat"] = model_advice({"model": "deepseek-chat"})["level"] == "聊天型"
out["advice_work"] = model_advice({"model": "deepseek-reasoner"})["level"] == "干活型"
# 系统提示干活规矩
from olaagent.memory.store import build_system_prompt
prompt = build_system_prompt(cfg)
out["prompt_rules"] = all(k in prompt for k in
    ("先计划后执行", "configure_channel", "不许编造成功", "feishu_bot"))
print(json.dumps(out))
""", {"HOME": str(user), "USER": "alice"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[0] if lines else {}
    for name, key in [
            ("通道格式填错被拦", "format_blocked"),
            ("格式错旧配置不动", "old_kept_after_format"),
            ("真验证失败回滚", "verify_rollback"),
            ("验证失败旧配置不动", "old_kept_after_verify"),
            ("别名 feishu 保存到 feishu_bot", "alias_saved"),
            ("feishu_bot 自动开启", "bot_enabled"),
            ("掩码确认", "masked"),
            ("工具缺参纠错喂回", "arg_error"),
            ("工具参数正确放行", "arg_ok"),
            ("工具类型错纠错", "arg_type"),
            ("相关教训注入", "lesson_injected"),
            ("模型建议聊天型", "advice_chat"),
            ("模型建议干活型", "advice_work"),
            ("系统提示干活规矩", "prompt_rules")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def test_misplaced_migration():
    base, home = make_env("misplaced")
    user = base / "user"; user.mkdir()
    (home / "config.json").write_text(json.dumps({
        "name": "ola", "channels": ["web", "feishu"], "channel": "feishu",
        "freedom_migrated": True,
        "feishu": {"app_id": "cli_misplaced123",
                   "app_secret": "misplacedsecret12345"},
    }), encoding="utf-8")
    proc = py_run(home, """
import sys, json; sys.path.insert(0, ".")
from olaagent.core.config import load_config
cfg = load_config()
print(json.dumps({
  "id_migrated": cfg["feishu_app_id"] == "cli_misplaced123",
  "channels_normalized": "feishu_bot" in cfg["channels"]
      and "feishu" not in cfg["channels"],
  "channel_normalized": cfg["channel"] == "feishu_bot"}))
from olaagent.channels.im import channel_doctor
rows = channel_doctor(cfg)
print(json.dumps({"doctor_alias": any(r[0] == "channel_alias" for r in rows)}))
""", {"HOME": str(user), "USER": "alice"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = {}
    for line in lines:
        out.update(line)
    check("错位飞书凭证自动迁移", out.get("id_migrated"),
          proc.stdout + proc.stderr)
    check("通道名归一", out.get("channels_normalized")
          and out.get("channel_normalized"), proc.stdout)
    check("doctor 检测错位提示", out.get("doctor_alias"), proc.stdout)


def test_cancel():
    base, home = make_env("cancel")
    user = base / "user"; user.mkdir()
    proc = py_run(home, """
import sys, json, threading, time; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config
cfg = load_config(); cfg["api_key"] = "sk-test"; cfg["freedom_migrated"] = True
save_config(cfg)
from olaagent.core import loop
from olaagent.core.brain import LLMCancelled
calls = {"n": 0}
def fake_stream(cfg, messages, on_delta):
    calls["n"] += 1
    if calls["n"] == 1:
        for _ in range(200):
            if cfg.get("_should_cancel") and cfg["_should_cancel"]():
                raise LLMCancelled("已停止")
            time.sleep(0.02)
        return {"role": "assistant", "content": "不该到这里"}
    return {"role": "assistant", "content": "新消息回复"}
loop.call_llm_stream = fake_stream
result = {}
t = threading.Thread(target=lambda: result.update(
    loop.start_chat("sess1", "干个大活", on_event=lambda e: None)))
t.start(); time.sleep(0.3)
cancelled = loop.cancel_chat("sess1")
t.join(timeout=10)
out = {"cancelled": cancelled,
       "stopped_reply": "已停止" in result.get("reply", ""),
       "not_running": not loop.chat_running("sess1")}
r2 = loop.start_chat("sess1", "新消息", on_event=lambda e: None)
out["next_message_ok"] = r2.get("reply") == "新消息回复"
print(json.dumps(out))
""", {"HOME": str(user), "USER": "alice"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[0] if lines else {}
    check("停止按钮真取消生成", out.get("cancelled") and out.get("stopped_reply"),
          proc.stdout + proc.stderr)
    check("取消后立即能发新消息", out.get("next_message_ok")
          and out.get("not_running"), proc.stdout)


def test_progress():
    base, home = make_env("progress")
    user = base / "user"; user.mkdir()
    (user / "Desktop").mkdir()
    proc = py_run(home, """
import sys, json; sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config
cfg = load_config(); cfg["api_key"] = "sk-test"; cfg["freedom_migrated"] = True
save_config(cfg)
from olaagent.core import loop
calls = {"n": 0}
def fake_stream(cfg, messages, on_delta):
    calls["n"] += 1
    if calls["n"] == 1:
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {
                "name": "make_folder",
                "arguments": json.dumps({"path": "workspace/progress-test"})}},
            {"id": "c2", "type": "function", "function": {
                "name": "list_files",
                "arguments": json.dumps({"path": "workspace"})}}]}
    on_delta("都做好了")
    return {"role": "assistant", "content": "都做好了"}
loop.call_llm_stream = fake_stream
events = []
r = loop.start_chat("prog1", "建文件夹再看看", on_event=events.append)
prog = [e for e in events if e.get("type") == "progress"]
phases = [e["phase"] for e in prog]
plan_states = [tuple(i["status"] for i in e["plan"]) for e in prog if e["plan"]]
print(json.dumps({
  "reply_ok": r["reply"] == "都做好了",
  "phases": phases,
  "has_thinking": "thinking" in phases,
  "has_waiting": "waiting_model" in phases,
  "has_tool": "tool" in phases,
  "has_organizing": "organizing" in phases,
  "ends_done": phases[-1] == "done",
  "plan_two_items": any(len(e["plan"]) == 2 for e in prog),
  "plan_all_done": plan_states[-1] == ("done", "done"),
  "step_and_elapsed": all("step" in e and "elapsed_ms" in e for e in prog),
  "tool_label": any("make_folder" in e["label"] for e in prog),
}))
""", {"HOME": str(user), "USER": "alice"})
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[0] if lines else {}
    for name, key in [("进度-回复正常", "reply_ok"),
                      ("进度-思考阶段", "has_thinking"),
                      ("进度-等待模型", "has_waiting"),
                      ("进度-调用工具", "has_tool"),
                      ("进度-整理回复", "has_organizing"),
                      ("进度-完成收尾", "ends_done"),
                      ("进度-计划两项", "plan_two_items"),
                      ("进度-计划逐项打勾", "plan_all_done"),
                      ("进度-步数与已用时", "step_and_elapsed"),
                      ("进度-工具名标签", "tool_label")]:
        check(name, out.get(key), proc.stdout + proc.stderr)
    html = (ROOT / "olaagent" / "olaagent" / "ui" / "index.html").read_text(
        encoding="utf-8")
    check("前端进度条接事件流",
          all(k in html for k in ("runProgress", "rpFill", "rpPlan",
                                  'ev.type === "progress"', "showProgress")))


def test_update_preserves():
    sys.path.insert(0, str(ROOT / "olaagent"))
    os.environ.setdefault("OLA_AGENT_HOME", str(ROOT / "olaagent"))
    from olaagent.core.updater import PRESERVE, PRESERVE_DIRS
    check("update 保留 config 与 data（含安装密钥）",
          "config.json" in PRESERVE and "data" in PRESERVE_DIRS)


def test_node_mirror():
    base, home = make_env("node")
    user = base / "user"; user.mkdir()
    env = dict(os.environ, OLA_AGENT_HOME=str(home), HOME=str(user),
               USER="alice")
    env.pop("OLA_MACHINE_SECRET", None)
    script = """
const a = require(%r);
(async () => {
  const out = {};
  let cfg = a.loadConfig();
  cfg.api_key = "sk-node-123456"; cfg.freedom_migrated = true;
  a.saveConfig(cfg);
  out.key_saved = a.loadConfig().api_key === "sk-node-123456";
  cfg = a.loadConfig(); cfg.api_key = ""; a.saveConfig(cfg);
  out.preserved = a.loadConfig().api_key === "sk-node-123456";
  cfg = a.loadConfig();
  cfg.feishu_app_id = "cli_old12345678";
  cfg.feishu_app_secret = "oldsecret1234567890";
  a.saveConfig(cfg);
  let r = await a.configureChannel("feishu",
    { feishu_app_id: "bad", feishu_app_secret: "x" },
    { verifier: async () => [true, "ok"] });
  out.format_blocked = !r.ok && r.rolled_back &&
    a.loadConfig().feishu_app_id === "cli_old12345678";
  r = await a.configureChannel("feishu_bot",
    { feishu_app_id: "cli_new12345678",
      feishu_app_secret: "newsecret1234567890" },
    { verifier: async () => [false, "凭证不对"] });
  out.verify_rollback = !r.ok &&
    a.loadConfig().feishu_app_id === "cli_old12345678";
  r = await a.configureChannel("feishu",
    { feishu_app_id: "cli_new12345678",
      feishu_app_secret: "newsecret1234567890" },
    { verifier: async () => [true, "令牌有效"] });
  out.alias_saved = r.ok &&
    a.loadConfig().feishu_app_id === "cli_new12345678" &&
    a.loadConfig().channels.includes("feishu_bot");
  out.arg_error = a.validateToolArgs("make_folder", {}, a.loadConfig())
    .includes("缺少必填参数");
  a.recordLesson ? null : null;
  out.advice = a.modelAdvice({ model: "deepseek-chat" }).level === "聊天型";
  out.alias = a.normalizeChannelId("feishu") === "feishu_bot";
  out.cancel_no_run = a.cancelChat("nope") === false;
  // 进度事件真流：本地假模型 SSE 先发工具调用、再发最终回复
  const http = require("http");
  let hits = 0;
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", c => body += c);
    req.on("end", () => {
      hits += 1;
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      if (hits === 1) {
        res.end("data: " + JSON.stringify({ choices: [{ delta: {
          tool_calls: [{ index: 0, id: "c1", type: "function",
            function: { name: "make_folder",
              arguments: JSON.stringify({ path: "workspace/node-progress" }) } }] },
          finish_reason: "tool_calls" }] }) + "\\n\\ndata: [DONE]\\n\\n");
      } else {
        res.end("data: " + JSON.stringify({ choices: [{ delta: {
          content: "做好了" }, finish_reason: "stop" }] }) +
          "\\n\\ndata: [DONE]\\n\\n");
      }
    });
  });
  await new Promise(r => server.listen(0, "127.0.0.1", r));
  cfg = a.loadConfig();
  cfg.base_url = "http://127.0.0.1:" + server.address().port + "/v1";
  cfg.api_key = "sk-node-test";
  a.saveConfig(cfg);
  const events = [];
  const result = await a.startChat("nodeprog", "建个文件夹", null,
    { onEvent: ev => events.push(ev) });
  server.close();
  const prog = events.filter(e => e.type === "progress");
  const phases = prog.map(e => e.phase);
  out.progress_reply = result.reply === "做好了";
  out.progress_phases = phases.includes("thinking") &&
    phases.includes("waiting_model") && phases.includes("tool") &&
    phases[phases.length - 1] === "done";
  out.progress_plan = prog.some(e => e.plan_total === 1) &&
    prog[prog.length - 1].plan[0].status === "done";
  console.log(JSON.stringify(out));
})();
""" % str(ROOT / "node" / "agent.js")
    proc = subprocess.run(["node", "-e", script], env=env,
                          capture_output=True, text=True, timeout=120)
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[0] if lines else {}
    for name, key in [("Node Key 保存", "key_saved"),
                      ("Node 保存不误删", "preserved"),
                      ("Node 通道格式拦截回滚", "format_blocked"),
                      ("Node 真验证失败回滚", "verify_rollback"),
                      ("Node 别名保存", "alias_saved"),
                      ("Node 参数纠错", "arg_error"),
                      ("Node 模型建议", "advice"),
                      ("Node 别名归一", "alias"),
                      ("Node 取消接口", "cancel_no_run"),
                      ("Node 进度回复", "progress_reply"),
                      ("Node 进度阶段流", "progress_phases"),
                      ("Node 进度计划打勾", "progress_plan")]:
        check(name, out.get(key), proc.stdout + proc.stderr)


def main():
    test_key_restart()
    test_legacy_v1_recovery()
    test_channel_and_harness()
    test_misplaced_migration()
    test_cancel()
    test_progress()
    test_update_preserves()
    test_node_mirror()
    passed = sum(1 for _n, ok in RESULTS if ok)
    print("\n%d/%d 通过" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
