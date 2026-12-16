#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12.16.0.11 性能优化测试：状态轻量/缓存、审计限范围、分页、gzip、前端节流。"""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:300]) if extra and not cond else ""))
    return cond


html = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")
node = (ROOT / "node/agent.js").read_text(encoding="utf-8")
web = (ROOT / "olaagent/olaagent/channels/web.py").read_text(encoding="utf-8")

# 前端：初始化懒加载/并行，旧版开局连发约 9 请求
init = html[html.index("(async function init()"):]
check("初始化不再开局拉市场/状态/用量",
      "loadSessions(); loadMarket()" not in init
      and "loadStatus();\n  loadUsage();" not in init
      and "requestIdleCallback" in init)
check("会话/模型并行加载", "const modelsReady = loadModels()" in init)
check("轮询降频+不可见暂停",
      "setInterval(checkNotify, 15000)" in html
      and "document.hidden" in html
      and 'api("/api/status?lite=1")' in html
      and "setInterval(pollBrowser, 5000)" in html)
check("流式 delta 节流渲染", "paintDelta" in html
      and "now - lastPaint < 80" in html)
check("思考追加合并到下一帧", "_paintQueued" in html)
check("进度计划签名不变不重建", "planEl.dataset.sig" in html)
check("i18n 预排序+缓存+无中文跳过",
      "_i18nEntries" in html and "_i18nCache" in html
      and "Object.keys(pack).sort" not in html)
check("MutationObserver 批处理", "_i18nQueue" in html)
check("能力库分页渲染 24/页",
      "MARKET_PAGE = 24" in html and "items.slice(0, marketShown)" in html
      and "加载更多" in html)
check("长会话分页+加载更早",
      "&limit=60" in html and "loadEarlierMessages" in html
      and "DocumentFragment" in html)
check("离屏内容跳过渲染", "content-visibility:auto" in html)
check("动画走 transform/opacity",
      "@keyframes rpSlide{0%{transform:translateX(-100%)}" in html
      and "left:-38%" not in html)
check("会话列表在飞去重", "_sessionsInFlight" in html)

# 后端结构：双版一致
for label, src in [("Python", web), ("Node", node)]:
    check(f"{label} 状态 lite 模式", "lite" in src and "browser" in src)
    check(f"{label} 首页 gzip+ETag",
          ("gzip" in src and "ETag" in src))
    check(f"{label} 会话分页参数", "has_more" in src and "before" in src)
check("Node 审计限范围+缓存",
      "skillSecurityAudit(force)" in node and "_auditCache" in node
      and 'findEcosystemDir("skills-library")' in node)
check("Node JSON mtime 缓存", "_jsonCache" in node)

# 后端真跑（临时 home）：耗时与缓存、分页、gzip
home = Path(tempfile.mkdtemp(prefix="ola-perf-"))
env = dict(os.environ, OLA_AGENT_HOME=str(home),
           OLA_USER_HOME=str(home), OLA_NO_BROWSER="1")
code = r'''
import gzip, json, sys, threading, time, urllib.request
sys.path.insert(0, "olaagent")
from olaagent.channels.web import Handler, build_status
from olaagent.core.config import DATA_DIR, load_json, save_json
from olaagent.core.security import skill_security_audit
from http.server import ThreadingHTTPServer

t = time.perf_counter(); full = build_status()
first_ms = (time.perf_counter() - t) * 1000
t = time.perf_counter(); build_status()
cached_ms = (time.perf_counter() - t) * 1000
t = time.perf_counter(); lite = build_status(lite=True)
lite_ms = (time.perf_counter() - t) * 1000
print("FULL_MS %.1f CACHED_MS %.1f LITE_MS %.1f" % (first_ms, cached_ms, lite_ms))
assert full["ok"] and lite.get("lite") and "security" not in lite
assert cached_ms < 50, cached_ms
audit = skill_security_audit()
print("AUDIT_SCANNED", audit["scanned"])
assert audit["scanned"] < 600, audit["scanned"]  # 不再扫整个仓库上千文件
# load_json 缓存失效：写后读到新值
f = DATA_DIR / "perf.json"
save_json(f, {"n": 1}); assert load_json(f, {})["n"] == 1
save_json(f, {"n": 2}); assert load_json(f, {})["n"] == 2
# 会话分页 + gzip/ETag 真 HTTP
msgs = [{"role": "user", "content": "m%d" % i} for i in range(150)]
save_json(DATA_DIR / "sessions.json",
          {"s1": {"id": "s1", "title": "t", "messages": msgs}})
srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
def get(path, headers=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                 headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, dict(r.headers), r.read()
st, hd, body = get("/api/session?id=s1&limit=60")
d = json.loads(body)
assert d["total"] == 150 and d["start"] == 90 and d["has_more"]
assert len(d["messages"]) == 60 and d["messages"][0]["content"] == "m90"
st, hd, body = get("/api/session?id=s1&limit=60&before=90")
d = json.loads(body)
assert d["start"] == 30 and d["messages"][0]["content"] == "m30"
st, hd, body = get("/api/status?lite=1")
assert json.loads(body).get("lite") is True
st, hd, raw = get("/")
st2, hd2, gz = get("/", {"Accept-Encoding": "gzip"})
assert hd2.get("Content-Encoding") == "gzip"
assert gzip.decompress(gz) == raw and len(gz) < len(raw) * 0.6
print("HTML_RAW %d HTML_GZIP %d" % (len(raw), len(gz)))
req = urllib.request.Request("http://127.0.0.1:%d/" % port,
                             headers={"If-None-Match": hd["ETag"]})
try:
    urllib.request.urlopen(req, timeout=10)
    raise AssertionError("expected 304")
except urllib.error.HTTPError as e:
    assert e.code == 304, e.code
srv.shutdown()
print("PY_PERF_OK")
'''
out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                     capture_output=True, text=True, timeout=120)
print(out.stdout.strip())
check("Python 状态缓存/lite/审计限范围/分页/gzip/ETag 真跑",
      "PY_PERF_OK" in out.stdout, out.stdout + out.stderr)

# Node 真跑：状态缓存与审计范围
ncode = r'''
const m = require("./node/agent.js");
let t = Date.now(); const full = m.buildStatus();
const first = Date.now() - t;
t = Date.now(); m.buildStatus();
const cached = Date.now() - t;
const lite = m.buildStatus(true);
const audit = m.skillSecurityAudit();
console.log("NODE_FULL_MS", first, "CACHED_MS", cached,
            "AUDIT_SCANNED", audit.scanned);
if (!full.ok || !lite.lite || lite.security) process.exit(2);
if (cached >= 50 || audit.scanned >= 600) process.exit(3);
console.log("NODE_PERF_OK");
'''
out = subprocess.run(["node", "-e", ncode], cwd=ROOT, env=env,
                     capture_output=True, text=True, timeout=120)
print(out.stdout.strip())
check("Node 状态缓存/lite/审计限范围真跑",
      "NODE_PERF_OK" in out.stdout, out.stdout + out.stderr)

failed = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
sys.exit(1 if failed else 0)
