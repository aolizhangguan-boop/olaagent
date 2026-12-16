#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.1.2 对话慢+工作慢：意图直达/瘦身/快速模型/并行/必回话测试。"""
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


def main():
    base = Path(tempfile.mkdtemp(prefix="ola-fast-"))
    home = base / "app"
    (home / "workspace").mkdir(parents=True)
    (home / "data").mkdir(parents=True)
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    code = r'''
import sys, json, time
sys.path.insert(0, ".")
from olaagent.core.config import load_config, save_config
cfg = load_config(); cfg["api_key"] = "sk-test"
cfg["model"] = "deepseek-reasoner"; cfg["freedom_migrated"] = True
save_config(cfg)
from olaagent.core import loop
from olaagent.core.fastpath import (classify, estimate_tokens, trim_history,
                                     trim_tool_result)
from olaagent.memory.store import build_system_prompt
from olaagent.tools.registry import tool_definitions
out = {}
out["chat_no_tools"] = classify("你好")["tools"] == []
out["channel_subset"] = classify("帮我修飞书通道")["precheck"][0] == "channel_status"
out["unknown_action_full"] = classify("帮我处理一下这个")["tools"] is None
full = build_system_prompt(cfg)
slim = build_system_prompt(cfg, task_text="你好")
out["slim_much_smaller"] = len(slim) < len(full) * 0.4
out["slim_keeps_hard_rule"] = "禁止声称" in slim and "make_folder" in slim
tools_all = json.dumps(tool_definitions(cfg), ensure_ascii=False)
c2 = dict(cfg); c2["_tool_names"] = classify("帮我修飞书通道")["tools"]
out["tools_subset_small"] = len(tool_definitions(c2)) <= 6
out["metrics"] = {"sys_full_tok": estimate_tokens(full),
                  "sys_slim_tok": estimate_tokens(slim),
                  "tools_all_tok": estimate_tokens(tools_all)}
hist = [{"role": "user", "content": "x" * 3000} for _ in range(30)]
trimmed = trim_history(hist)
out["history_trimmed"] = len(trimmed) == 13 and \
    sum(len(m["content"]) for m in trimmed) < 12000
out["result_trimmed"] = len(trim_tool_result("y" * 20000)) < 4500

seen = {}
def fake_fast(cfg, messages, on_delta):
    seen["model"] = cfg.get("model"); seen["tools"] = cfg.get("_tool_names")
    return {"role": "assistant", "content": "你好呀"}
loop.call_llm_stream = fake_fast
r = loop.start_chat("s1", "你好", on_event=lambda e: None)
out["chat_fast_model"] = seen["model"] == "deepseek-chat"
out["chat_tools_empty"] = seen["tools"] == []
r = loop.start_chat("s2", "帮我深度分析这个复杂问题", on_event=lambda e: None)
out["deep_keeps_reasoner"] = seen["model"] == "deepseek-reasoner"

# 通道预检注入 + 模型无输出必回话
calls = {"n": 0}
def fake_channel(cfg, messages, on_delta):
    calls["n"] += 1
    seen["precheck"] = any("系统已预检 channel_status" in str(m.get("content"))
                           for m in messages)
    return {"role": "assistant", "content": ""}
loop.call_llm_stream = fake_channel
r = loop.start_chat("s3", "帮我修飞书通道，它不回复", on_event=lambda e: None)
out["precheck_injected"] = seen.get("precheck") is True
out["empty_reply_assembled"] = "已执行" in r["reply"] and "channel_status" in r["reply"]

# 并行只读工具 + 失败快速换路
def fake_parallel(cfg, messages, on_delta):
    if not any(m.get("role") == "tool" for m in messages):
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "a", "type": "function", "function":
             {"name": "get_current_time", "arguments": "{}"}},
            {"id": "b", "type": "function", "function":
             {"name": "system_info", "arguments": "{}"}}]}
    return {"role": "assistant", "content": "都查好了"}
loop.call_llm_stream = fake_parallel
r = loop.start_chat("s4", "查一下系统信息", on_event=lambda e: None)
out["parallel_done"] = r["reply"] == "都查好了" and \
    {e["tool"] for e in r["tool_events"]} >= {"get_current_time", "system_info"}
state = {"task_text": "x", "tool_failures": {"web_search": 2},
         "tool_signatures": {}, "cfg": {}}
out["fail_fast_block"] = "快速换路" in loop._governance_block(
    state, "web_search", {"query": "a"})
print(json.dumps(out, ensure_ascii=False))
'''
    env = dict(os.environ, OLA_AGENT_HOME=str(home), PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, "-c", code],
                          cwd=str(ROOT / "olaagent"), env=env,
                          capture_output=True, text=True, timeout=120)
    lines = [json.loads(x) for x in proc.stdout.strip().splitlines()
             if x.startswith("{")]
    out = lines[-1] if lines else {}
    if not out:
        print(proc.stdout[-2000:]); print(proc.stderr[-2000:])
    for name, key in [
            ("简单问答不带工具", "chat_no_tools"),
            ("通道意图预检channel_status", "channel_subset"),
            ("未知行动任务全量工具不缩水", "unknown_action_full"),
            ("系统提示瘦身>60%", "slim_much_smaller"),
            ("瘦身保留硬规则", "slim_keeps_hard_rule"),
            ("工具子集个位数", "tools_subset_small"),
            ("历史裁剪+摘要", "history_trimmed"),
            ("工具结果精简", "result_trimmed"),
            ("对话切快速模型", "chat_fast_model"),
            ("简单问答工具为空", "chat_tools_empty"),
            ("深度任务保留reasoner", "deep_keeps_reasoner"),
            ("预检结果注入", "precheck_injected"),
            ("无输出拼装必回话", "empty_reply_assembled"),
            ("只读工具并行完成", "parallel_done"),
            ("失败2次快速换路", "fail_fast_block")]:
        check(name, out.get(key), proc.stdout + proc.stderr)
    print("METRICS", json.dumps(out.get("metrics") or {}))
    failed = [n for n, ok in RESULTS if not ok]
    print("RESULT %d/%d" % (len(RESULTS) - len(failed), len(RESULTS)))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
