# -*- coding: utf-8 -*-
"""重型版测试：子代理编排/自动化/安全/语义记忆/搜索/模型路由/会话。"""
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "olaagent"))
os.environ["OLA_AGENT_HOME"] = tempfile.mkdtemp(prefix="ola-heavy-")
os.environ["OLA_USER_HOME"] = tempfile.mkdtemp(prefix="ola-heavy-user-")

from olaagent.core.automation import (  # noqa: E402
    add_watcher, alert_failure, check_stream_job, check_watcher, cron_due)
from olaagent.core.brain import thinking_params  # noqa: E402
from olaagent.core.config import (  # noqa: E402
    command_decision, egress_allowed, grant_exec_approval, load_config,
    save_config, save_tool_policy, tool_policy_for)
from olaagent.core.loop import effective_config  # noqa: E402
from olaagent.core.memory_search import (  # noqa: E402
    append_daily_note, embed_text, search_memory)
from olaagent.core.security import skill_security_audit  # noqa: E402
from olaagent.core.sessions import (  # noqa: E402
    archive_session, create_session, list_sessions, save_session_message,
    search_sessions, session_groups, set_session_group)
from olaagent.core.tasks import (  # noqa: E402
    board_summary, collect_subagents, save_agent_config, spawn_subagent,
    wait_subagent)
from olaagent.core.vault import vault_list, vault_set  # noqa: E402
from olaagent.tools.registry import tool_definitions  # noqa: E402
from olaagent.tools.web import parse_duckduckgo_html, web_search  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, detail)


# 子代理可见/隐藏/模型/thinking/collect/看板
a = spawn_subagent("任务A", title="A", visibility="hidden",
                   model="qwen-max", thinking="high",
                   runner=lambda task, on_event: "结果A")
b = spawn_subagent("任务B", title="B",
                   runner=lambda task, on_event: "结果B")
wait_subagent(a["id"], 5)
wait_subagent(b["id"], 5)
collect = collect_subagents([a["id"], b["id"]])
check("子代理 collect 汇总", collect["done"] == 2
      and "结果A" in collect["summary"] and "结果B" in collect["summary"])
from olaagent.core.tasks import list_subagents  # noqa: E402
hidden = list_subagents(visibility="hidden")
check("子代理隐藏+模型覆盖记录", hidden and hidden[0]["model"] == "qwen-max"
      and hidden[0]["thinking"] == "high")
check("看板五列", set(board_summary()) == {
    "queued", "running", "done", "failed", "cancelled"}
    and len(board_summary()["done"]) >= 2)

# 会话分组/归档/跨会话搜索
s1 = create_session("英语课", group="学习")
save_session_message(s1["id"], "user", "今天学 patience 耐心")
s2 = create_session("工作")
save_session_message(s2["id"], "user", "patience 在工作里也重要")
set_session_group(s2["id"], "工作组")
archive_session(s2["id"], True)
check("会话分组", any(g["name"] == "学习" for g in session_groups()))
check("归档过滤", all(not s["archived"]
                       for s in list_sessions(archived=False)))
hits = search_sessions("patience")
check("跨会话搜索含归档", len(hits) == 2
      and any(h["archived"] for h in hits))

# 自动化：时区/at/every/stream/条件/去重/pacing/告警重试
job = {"expression": "0 9 * * *", "timezone": "Asia/Shanghai",
       "last_run_minute": ""}
# 2026-12-16 09:00 上海 = 01:00 UTC
ts = datetime(2026, 12, 16, 1, 0).timestamp() \
    if time.timezone == 0 else None
# 用固定 UTC 时间戳构造：2026-12-16T01:00:00Z
import calendar  # noqa: E402
ts = calendar.timegm((2026, 12, 16, 1, 0, 0, 0, 0, 0))
check("cron 时区", cron_due(job, now=ts) is True, str(cron_due(job, now=ts)))
check("at ISO 一次性", cron_due(
    {"at": "2020-01-01T00:00:00+00:00", "last_run": None}, now=ts))
check("every_seconds", cron_due(
    {"every_seconds": 30, "last_run": ts - 31}, now=ts))
stream_file = Path(os.environ["OLA_AGENT_HOME"]) / "stream.txt"
stream_file.write_text("v1", encoding="utf-8")
sjob = {"id": "s1", "text": "stream", "trigger_type": "stream",
        "stream": {"type": "file", "target": str(stream_file)},
        "action_type": "notify", "action": "变化了", "last_hash": "",
        "last_checked": 0, "interval_seconds": 1}
check("stream 首次建基线不触发", check_stream_job(sjob, force=True) is None)
stream_file.write_text("v2 重要", encoding="utf-8")
sjob["condition_regex"] = "重要"
record = check_stream_job(sjob, force=True)
check("stream 变化+条件触发", record and record["ok"], str(record))
watch_file = Path(os.environ["OLA_AGENT_HOME"]) / "watch.txt"
watch_file.write_text("hello", encoding="utf-8")
watcher = add_watcher("w", "file", str(watch_file), interval_seconds=5,
                      condition_regex="world", dedupe_window_seconds=3600)
check_watcher(dict(watcher), force=True)
from olaagent.core.automation import list_watchers  # noqa: E402
watcher = list_watchers()[0]
base_interval = watcher["current_interval_seconds"]
watch_file.write_text("hello again", encoding="utf-8")
result = check_watcher(dict(watcher), force=True)
check("watcher 条件不满足不触发", result is None)
watcher = list_watchers()[0]
check("watcher 自适应 pacing 拉长",
      watcher["current_interval_seconds"] > base_interval,
      str(watcher["current_interval_seconds"]))
attempts = {"n": 0}


def flaky_sender(channel, text):
    attempts["n"] += 1
    if attempts["n"] < 2:
        raise RuntimeError("投递失败")


alert_failure("测试", "详情", "feishu_webhook", retries=3,
              sender=flaky_sender, sleep=lambda _s: None)
check("告警投递重试", attempts["n"] == 2)

# 安全：保险箱引用/allow-once/always/出网/按agent策略/技能审计
vault_set("mykey", "sk-heavy-secret-9999")
cfg = load_config()
cfg["api_key"] = "secret://mykey"
save_config(cfg)
raw = (Path(os.environ["OLA_AGENT_HOME"]) / "config.json").read_text()
check("保险箱引用不落明文", "secret://mykey" in raw
      and "sk-heavy-secret" not in raw)
check("保险箱运行时解密", load_config()["api_key"] == "sk-heavy-secret-9999")
check("保险箱掩码列表", vault_list()[0]["masked"] == "****9999")
cfg = load_config()
cfg["command_confirm"] = "always"
grant_exec_approval("echo hi", "once")
check("allow-once 放行一次", command_decision("echo hi", cfg) == "allow")
check("allow-once 用完恢复确认", command_decision("echo hi", cfg) == "confirm")
grant_exec_approval("git status", "always")
check("allow-always 白名单", command_decision("git status", cfg) == "allow")
check("危险命令不能预批准", grant_exec_approval("shutdown now", "always") is False)
cfg["egress_mode"] = "allowlist"
cfg["egress_allowlist"] = ["example.com", "*.bing.com"]
check("出网 allowlist 放行子域", egress_allowed("https://www.bing.com/x", cfg)[0])
check("出网 allowlist 拦截", not egress_allowed("https://evil.test/x", cfg)[0])
save_tool_policy({"mouse_click": "deny"}, agent_id="worker")
check("按 agent 工具策略", tool_policy_for("mouse_click", "worker") == "deny"
      and tool_policy_for("mouse_click", "main") != "deny")
audit = skill_security_audit()
check("技能安全审计可运行", "scanned" in audit and "items" in audit)

# 语义记忆：同义词+向量
append_daily_note("ola 喜欢浅蓝色")
hits = search_memory("他的偏好颜色")
check("语义记忆同义词命中", bool(hits), str(hits))
check("向量嵌入维度", len(embed_text("电脑")) == 256)

# 模型路由/thinking
save_agent_config("worker", model="qwen-max", thinking="high",
                  provider="qwen")
eff = effective_config("worker")
check("按 agent 模型路由", eff["model"] == "qwen-max"
      and eff["thinking"] == "high")
eff = effective_config("worker", model_override="deepseek-reasoner",
                       thinking_override="low")
check("子代理模型覆盖优先", eff["model"] == "deepseek-reasoner"
      and eff["thinking"] == "low")
check("thinking 档位参数", thinking_params({"thinking": "high"})["effort"] == "high")

# 搜索解析 + 工具注册
html = ("<a rel=\"nofollow\" href=\"//duckduckgo.com/l/?uddg="
        "https%3A%2F%2Fexample.com\" class='result-link'>Example</a>"
        "<td class='result-snippet'>hello</td>")
check("DDG 免费源解析", parse_duckduckgo_html(html)[0]["url"]
      == "https://example.com")
try:
    web_search("x", cfg={"search_provider": "brave", "search_api_key": ""})
    check("搜索无Key中文说明", False)
except RuntimeError as e:
    check("搜索无Key中文说明", "duckduckgo" in str(e))
names = {t["function"]["name"] for t in tool_definitions(load_config())}
check("重型工具注册", {"web_search", "web_fetch", "generate_image",
                       "text_to_speech", "send_voice_message",
                       "read_document", "write_document",
                       "collect_subagents", "search_sessions"} <= names,
      str(sorted(names)))

# 媒体/文档/通道深度 mock
from olaagent.tools.documents import read_docx, read_xlsx, write_docx, write_xlsx  # noqa: E402
doc_dir = Path(os.environ["OLA_AGENT_HOME"]) / "docs"
doc_dir.mkdir(exist_ok=True)
write_docx(doc_dir / "a.docx", "# 标题\n你好 ola")
check("docx 往返", "你好 ola" in read_docx(doc_dir / "a.docx"))
write_xlsx(doc_dir / "a.xlsx", [["名字", "分数"], ["ola", 100]])
_xlsx = str(read_xlsx(doc_dir / "a.xlsx"))
check("xlsx 往返", "ola" in _xlsx and "100" in _xlsx)
from olaagent.tools import media  # noqa: E402
import base64 as _b64  # noqa: E402
media._post_json = lambda url, payload, headers=None, timeout=120: {
    "data": [{"b64_json": _b64.b64encode(b"PNGDATA").decode()}]}
out = media.tool_generate_image(
    {"prompt": "浅蓝小女孩"}, cfg={"api_key": "k", "base_url": "https://x.test/v1",
                                   "file_access": "full"})
check("图像生成 mock 保存", "已生成图片" in out or "images" in out, out)
from olaagent.channels import im  # noqa: E402
calls = []
im._request_json = lambda method, url, payload=None, headers=None, timeout=30: \
    calls.append((method, url)) or {"code": 0}
im.feishu_tenant_token = lambda cfg, force=False: "tok"
im.feishu_pin_message({}, "om_1")
im.feishu_add_reaction({}, "om_1", "THUMBSUP")
im.feishu_list_chat_members({}, "oc_1")
check("飞书 pin/reaction/members 路径",
      any("/im/v1/pins" in u for _m, u in calls)
      and any("/reactions" in u for _m, u in calls)
      and any("/members" in u for _m, u in calls), str(calls))

print("\n%d/%d 通过" % (passed, passed + failed))
sys.exit(1 if failed else 0)
