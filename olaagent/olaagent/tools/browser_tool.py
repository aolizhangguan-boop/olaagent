# -*- coding: utf-8 -*-
"""浏览器操作工具：用 CDP 协议驱动系统 Edge/Chrome，零第三方依赖。

- 纯标准库：socket 实现最小 WebSocket 客户端（握手、masked 发送、
  分片/大帧解析、ping/pong），http 拉 /json 拿 webSocketDebuggerUrl。
- 默认打开可见窗口（用户能看到 ola 的光标在页面上移动/点击/打字），
  环境变量 OLA_BROWSER_HEADLESS=1 时才无头；OLA_BROWSER_EXE 可指定浏览器路径。
- 页面注入光标覆盖层（CURSOR_JS）：蓝色箭头 + 「🦉 ola」标签，
  平滑移动、点击涟漪、操作前高亮目标元素并停留约 600ms。
- 敏感点击（提交/支付/删除等）不直接执行，返回以「需要确认：」开头的
  字符串，由上层 loop 走确认流程；带 confirmed=true 才真正执行。
- 当前步骤状态写入 data/browser_state.json 供仪表盘读取；
  browser_stop/pause/resume 提供停止与暂停标志。
所有 tool_browser_*(args) 返回字符串，异常转中文说明，不抛异常。
"""
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

# ---------------------------------------------------------------- 光标注入
CURSOR_JS = r"""
(function () {
  if (window.__olaAgentReady) return true;
  window.__olaAgentReady = true;
  var style = document.createElement('style');
  style.id = 'ola-agent-cursor-style';
  style.textContent =
    '#ola-agent-cursor{position:fixed;left:40px;top:40px;z-index:2147483647;' +
    'pointer-events:none;transition:left .45s cubic-bezier(.25,.8,.35,1),' +
    'top .45s cubic-bezier(.25,.8,.35,1);filter:drop-shadow(0 2px 4px rgba(0,0,0,.35));}' +
    '#ola-agent-cursor .ola-label{display:inline-block;margin-left:14px;margin-top:16px;' +
    'background:#4aa8e8;color:#fff;font:12px/1.4 sans-serif;padding:1px 8px;' +
    'border-radius:9px;white-space:nowrap;}' +
    '.ola-ripple{position:fixed;z-index:2147483646;pointer-events:none;' +
    'border:3px solid #4aa8e8;border-radius:50%;width:14px;height:14px;' +
    'margin:-7px 0 0 -7px;animation:ola-ripple-anim .6s ease-out forwards;}' +
    '@keyframes ola-ripple-anim{from{transform:scale(.4);opacity:.95}' +
    'to{transform:scale(3.2);opacity:0}}' +
    '.ola-highlight{outline:3px solid #7ec3f2 !important;outline-offset:2px;' +
    'box-shadow:0 0 0 5px rgba(126,195,242,.35) !important;}' +
    '#ola-agent-tip{position:fixed;z-index:2147483647;pointer-events:none;' +
    'background:#2b7fc4;color:#fff;font:13px/1.5 sans-serif;padding:2px 10px;' +
    'border-radius:6px;display:none;}';
  (document.head || document.documentElement).appendChild(style);
  var cur = document.createElement('div');
  cur.id = 'ola-agent-cursor';
  cur.innerHTML =
    '<svg width="26" height="26" viewBox="0 0 24 24">' +
    '<path d="M4 2 L20 12 L12.5 13.5 L16 21 L13 22.5 L9.5 15 L4 19 Z" ' +
    'fill="#2b7fc4" stroke="#ffffff" stroke-width="1.6"/></svg>' +
    '<span class="ola-label">\uD83E\uDD89 ola</span>';
  var tip = document.createElement('div');
  tip.id = 'ola-agent-tip';
  (document.body || document.documentElement).appendChild(cur);
  (document.body || document.documentElement).appendChild(tip);
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  window.__olaSleep = sleep;
  window.__olaMove = async function (x, y) {
    cur.style.left = x + 'px'; cur.style.top = y + 'px';
    await sleep(480);
  };
  window.__olaRipple = function (x, y) {
    var r = document.createElement('div');
    r.className = 'ola-ripple';
    r.style.left = x + 'px'; r.style.top = y + 'px';
    (document.body || document.documentElement).appendChild(r);
    setTimeout(function () { r.remove(); }, 700);
  };
  var highlighted = null;
  window.__olaHighlight = function (el, label) {
    if (highlighted) highlighted.classList.remove('ola-highlight');
    highlighted = el;
    if (el) el.classList.add('ola-highlight');
    if (el && label) {
      var rect = el.getBoundingClientRect();
      tip.textContent = label;
      tip.style.display = 'block';
      tip.style.left = Math.max(4, rect.left) + 'px';
      tip.style.top = Math.max(4, rect.top - 30) + 'px';
    } else { tip.style.display = 'none'; }
  };
  window.__olaClearHighlight = function () {
    if (highlighted) highlighted.classList.remove('ola-highlight');
    highlighted = null; tip.style.display = 'none';
  };
  window.__olaDescribe = function (el) {
    var rect = el.getBoundingClientRect();
    return {
      text: (el.innerText || el.value || el.getAttribute('aria-label') || '')
        .trim().slice(0, 120),
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      id: el.id || '', name: el.getAttribute('name') || '',
      aria: el.getAttribute('aria-label') || '',
      title: el.getAttribute('title') || '',
      placeholder: el.getAttribute('placeholder') || '',
      x: Math.round(rect.left + rect.width / 2),
      y: Math.round(rect.top + rect.height / 2)
    };
  };
  window.__olaFind = function (selector, text) {
    if (selector) {
      try { var bySel = document.querySelector(selector); if (bySel) return bySel; }
      catch (e) { return null; }
      if (!text) return null;
    }
    if (text) {
      var want = String(text).trim();
      var cands = document.querySelectorAll(
        'a,button,input,textarea,select,label,[role="button"],[onclick]');
      var i, el, t;
      for (i = 0; i < cands.length; i++) {
        el = cands[i];
        t = (el.innerText || el.value || el.getAttribute('aria-label') ||
             el.getAttribute('placeholder') || '').trim();
        if (t === want) return el;
      }
      for (i = 0; i < cands.length; i++) {
        el = cands[i];
        t = (el.innerText || el.value || el.getAttribute('aria-label') ||
             el.getAttribute('placeholder') || '').trim();
        if (t && t.indexOf(want) >= 0) return el;
      }
      var all = document.querySelectorAll('div,span,li,td,p,h1,h2,h3');
      var best = null;
      for (i = 0; i < all.length; i++) {
        el = all[i];
        t = (el.innerText || '').trim();
        if (t === want && (!best || el.children.length < best.children.length)) best = el;
      }
      return best;
    }
    return null;
  };
  window.__olaType = async function (el, value) {
    el.focus();
    var proto = el.tagName === 'TEXTAREA'
      ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    var setter = Object.getOwnPropertyDescriptor(proto, 'value');
    function setVal(v) {
      if (setter && setter.set) setter.set.call(el, v); else el.value = v;
    }
    setVal('');
    el.dispatchEvent(new Event('input', { bubbles: true }));
    var chars = Array.from(String(value));
    var gap = chars.length > 120 ? 8 : 45;
    var cur2 = '';
    for (var i = 0; i < chars.length; i++) {
      cur2 += chars[i];
      setVal(cur2);
      el.dispatchEvent(new InputEvent('input',
        { bubbles: true, data: chars[i], inputType: 'insertText' }));
      await sleep(gap);
    }
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return window.__olaDescribe(el);
  };
  return true;
})()
"""

SENSITIVE_KEYWORDS = [
    "提交", "支付", "付款", "删除", "确认订单", "确认支付", "下单", "购买",
    "转账", "提现", "注销", "清空",
    "submit", "pay", "payment", "delete", "checkout", "place order",
    "confirm order", "buy now", "remove account",
]

NO_BROWSER_MSG = (
    "未找到浏览器：没有检测到 Microsoft Edge 或 Google Chrome。"
    "请先安装 Edge 或 Chrome（Windows 通常自带 Edge），"
    "或设置环境变量 OLA_BROWSER_EXE 指向浏览器程序路径后重试。"
)

# ---------------------------------------------------------------- 路径/状态
_lock = threading.RLock()
_session = {"proc": None, "client": None, "port": None,
            "user_data_dir": None, "url": "", "title": ""}
_state = {"step": "完成", "detail": "尚未开始", "running": False,
          "url": "", "paused": False, "stopped": False, "updated_at": ""}
_flags = {"paused": False, "stopped": False}
_last_app_home = [None]


def _app_home(args=None):
    if args:
        home = args.get("app_home") or args.get("_app_home")
        if home:
            _last_app_home[0] = Path(str(home))
            return _last_app_home[0]
    env = os.environ.get("OLA_AGENT_HOME")
    if env:
        return Path(env)
    if _last_app_home[0]:
        return _last_app_home[0]
    try:
        from ..core.config import APP_HOME
        return Path(APP_HOME)
    except Exception:
        return Path(__file__).resolve().parents[2]


def _data_dir(args=None):
    if args and not (args.get("app_home") or args.get("_app_home")) \
            and not os.environ.get("OLA_AGENT_HOME"):
        try:
            from ..core.config import DATA_DIR
            return Path(DATA_DIR)
        except Exception:
            pass
    return _app_home(args) / "data"


def _workspace_dir(args=None):
    if args and not (args.get("app_home") or args.get("_app_home")) \
            and not os.environ.get("OLA_AGENT_HOME"):
        try:
            from ..core.config import WORKSPACE
            return Path(WORKSPACE)
        except Exception:
            pass
    return _app_home(args) / "workspace"


def _set_state(step, detail="", args=None):
    _state.update({
        "step": step, "detail": detail,
        "running": _session.get("proc") is not None
                   and _session["proc"].poll() is None,
        "url": _session.get("url", ""),
        "paused": _flags["paused"], "stopped": _flags["stopped"],
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    try:
        data_dir = _data_dir(args)
        data_dir.mkdir(parents=True, exist_ok=True)
        target = data_dir / "browser_state.json"
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(target)
    except Exception:
        pass
    return dict(_state)


def browser_status(args=None):
    """返回当前步骤状态 dict：step/running/url/paused/stopped。"""
    _state["running"] = _session.get("proc") is not None \
        and _session["proc"].poll() is None
    _state["url"] = _session.get("url", "")
    _state["paused"] = _flags["paused"]
    _state["stopped"] = _flags["stopped"]
    return dict(_state)


def browser_stop(args=None):
    _flags["stopped"] = True
    return _set_state("已停止", "用户停止了浏览器操作", args)


def browser_pause(args=None):
    _flags["paused"] = True
    return _set_state("等待", "已暂停", args)


def browser_resume(args=None):
    _flags["paused"] = False
    _flags["stopped"] = False
    return _set_state("完成", "已恢复，可继续操作", args)


def _flag_block():
    if _flags["stopped"]:
        return "已停止：浏览器操作已被停止，恢复后（browser_resume）再继续。"
    if _flags["paused"]:
        return "已暂停：浏览器操作已暂停，恢复后（browser_resume）再继续。"
    return None


# ---------------------------------------------------------------- 找浏览器
def find_browser():
    """找到系统 Edge/Chrome 可执行文件路径，找不到返回 None。

    环境变量 OLA_BROWSER_EXE 一旦设置就以它为准（不存在则视为未找到）。
    """
    env = os.environ.get("OLA_BROWSER_EXE")
    if env:
        return env if os.path.isfile(env) else None
    candidates = []
    if sys.platform.startswith("win"):
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("LOCALAPPDATA", "")]
        rels = [r"Microsoft\Edge\Application\msedge.exe",
                r"Google\Chrome\Application\chrome.exe",
                r"Chromium\Application\chrome.exe"]
        for root in roots:
            if root:
                candidates += [os.path.join(root, r) for r in rels]
    elif sys.platform == "darwin":
        candidates = [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome",
                 "google-chrome-stable", "chromium", "chromium-browser",
                 "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


# ---------------------------------------------------------------- CDP 客户端
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class CdpClient:
    """最小 WebSocket + CDP 客户端（纯标准库），可单独 import 使用。"""

    def __init__(self, ws_url, timeout=30):
        self.ws_url = ws_url
        self.timeout = timeout
        self._id = 0
        self._buf = b""
        parsed = urlparse(ws_url)
        if parsed.scheme not in ("ws", "wss"):
            raise ValueError("不是 ws 地址：%s" % ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        if parsed.scheme == "wss":
            import ssl
            self.sock = ssl.create_default_context().wrap_socket(
                self.sock, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key))
        self.sock.sendall(req.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("浏览器连接被关闭（握手失败）")
            resp += chunk
        head, _, rest = resp.partition(b"\r\n\r\n")
        if b" 101" not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("WebSocket 握手失败：%s"
                                  % head.split(b"\r\n", 1)[0].decode("utf-8", "replace"))
        expect = base64.b64encode(
            hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        if expect.encode("ascii") not in head:
            raise ConnectionError("WebSocket 握手校验失败")
        self._buf = rest

    # ---- 帧收发 ----
    def _send_frame(self, opcode, payload):
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            header = struct.pack("!BB", 0x80 | opcode, 0x80 | length)
        elif length < 65536:
            header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, length)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, length)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def _recv_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("浏览器连接已断开")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _recv_message(self):
        """收一条完整消息，处理分片、大帧、ping/pong、close。"""
        payload = b""
        msg_opcode = None
        while True:
            b0, b1 = self._recv_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            data = self._recv_exact(length) if length else b""
            if mask:
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
            if opcode == 0x9:      # ping -> pong
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:      # pong
                continue
            if opcode == 0x8:      # close
                raise ConnectionError("浏览器关闭了连接")
            if opcode in (0x1, 0x2):
                msg_opcode = opcode
                payload = data
            elif opcode == 0x0:    # continuation
                payload += data
            if fin:
                return payload.decode("utf-8", "replace")

    def call(self, method, params=None, timeout=None):
        """发一条 CDP 请求并等对应 id 的响应（事件消息跳过）。"""
        self._id += 1
        msg_id = self._id
        if timeout:
            self.sock.settimeout(timeout)
        try:
            self._send_frame(0x1, json.dumps(
                {"id": msg_id, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(self._recv_message())
                if msg.get("id") != msg_id:
                    continue
                if "error" in msg:
                    raise RuntimeError("CDP %s 出错：%s" % (method, msg["error"]))
                return msg.get("result") or {}
        finally:
            if timeout:
                self.sock.settimeout(self.timeout)

    def evaluate(self, expression, timeout=None):
        """Runtime.evaluate（awaitPromise + returnByValue），返回 JS 值。"""
        result = self.call("Runtime.evaluate", {
            "expression": expression, "returnByValue": True,
            "awaitPromise": True,
        }, timeout=timeout)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            text = (detail.get("exception") or {}).get("description") \
                or detail.get("text") or "页面脚本出错"
            raise RuntimeError("页面脚本出错：%s" % str(text)[:300])
        return (result.get("result") or {}).get("value")

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 会话管理
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _session_alive():
    proc = _session.get("proc")
    return proc is not None and proc.poll() is None \
        and _session.get("client") is not None


def _ensure_browser(args=None):
    """确保单例浏览器已启动并连上 CDP；失败抛 RuntimeError（中文）。"""
    if _session_alive():
        return _session["client"]
    exe = find_browser()
    if not exe:
        raise RuntimeError(NO_BROWSER_MSG)
    port = _free_port()
    user_data_dir = tempfile.mkdtemp(prefix="olaagent-browser-")
    cmd = [exe,
           "--remote-debugging-address=127.0.0.1",
           "--remote-debugging-port=%d" % port,
           "--user-data-dir=%s" % user_data_dir,
           "--no-first-run", "--no-default-browser-check",
           "--window-size=1280,900", "about:blank"]
    if os.environ.get("OLA_BROWSER_HEADLESS") == "1":
        cmd.insert(1, "--headless=new")
        cmd.insert(2, "--disable-gpu")
    if os.environ.get("OLA_BROWSER_NO_SANDBOX") == "1" or (
            hasattr(os, "geteuid") and os.geteuid() == 0):
        cmd.insert(1, "--no-sandbox")
        cmd.insert(2, "--disable-dev-shm-usage")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except Exception as e:
        shutil.rmtree(user_data_dir, ignore_errors=True)
        raise RuntimeError("启动浏览器失败：%s" % e)
    ws_url = None
    deadline = time.time() + 20
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/list" % port, timeout=2) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
            for target in targets:
                if target.get("type") == "page" \
                        and target.get("webSocketDebuggerUrl"):
                    ws_url = target["webSocketDebuggerUrl"]
                    break
            if ws_url:
                break
        except Exception:
            time.sleep(0.3)
    if not ws_url:
        try:
            proc.terminate()
        except Exception:
            pass
        shutil.rmtree(user_data_dir, ignore_errors=True)
        raise RuntimeError("浏览器启动了但连不上调试端口，请关掉浏览器重试，"
                           "或检查 Edge/Chrome 是否能正常打开。")
    client = CdpClient(ws_url)
    _session.update({"proc": proc, "client": client, "port": port,
                     "user_data_dir": user_data_dir})
    for method, params in (
            ("Page.enable", {}), ("Runtime.enable", {}),
            ("Page.addScriptToEvaluateOnNewDocument", {"source": CURSOR_JS})):
        try:
            client.call(method, params)
        except Exception:
            pass
    return client


def _inject_cursor(client):
    try:
        client.evaluate(CURSOR_JS)
    except Exception:
        pass


def _highlight_pause():
    try:
        ms = int(os.environ.get("OLA_BROWSER_HIGHLIGHT_MS", "600"))
    except ValueError:
        ms = 600
    if ms > 0:
        time.sleep(ms / 1000.0)


def _locate(client, selector, text):
    """滚动到元素并返回其描述 dict；找不到返回 None。"""
    expr = (
        "/*ola:locate*/(async()=>{const el=window.__olaFind(%s,%s);"
        "if(!el)return null;"
        "el.scrollIntoView({behavior:'smooth',block:'center'});"
        "await window.__olaSleep(380);"
        "return window.__olaDescribe(el);})()"
        % (json.dumps(selector or ""), json.dumps(text or "")))
    return client.evaluate(expr)


def _show_target(client, info, label):
    """光标平滑移动到目标 + 高亮描边 + 标签，然后停留约 600ms。"""
    expr = (
        "/*ola:highlight*/(async()=>{const el=window.__olaFind(%s,%s);"
        "if(el)window.__olaHighlight(el,%s);"
        "await window.__olaMove(%d,%d);return true;})()"
        % (json.dumps(info.get("_selector", "")),
           json.dumps(info.get("_text", "")),
           json.dumps(label), int(info.get("x", 0)), int(info.get("y", 0))))
    try:
        client.evaluate(expr)
    except Exception:
        pass
    _highlight_pause()


def _is_sensitive(*parts):
    haystack = " ".join(str(p or "") for p in parts).lower()
    return any(kw.lower() in haystack for kw in SENSITIVE_KEYWORDS)


def _summary(client):
    info = client.evaluate(
        "/*ola:summary*/(()=>({title:document.title,url:location.href,"
        "text:(document.body?document.body.innerText:'').slice(0,2000)}))()") or {}
    _session["url"] = info.get("url", _session.get("url", ""))
    _session["title"] = info.get("title", "")
    return info


# ---------------------------------------------------------------- 工具函数
def tool_browser_open(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    url = str(args.get("url", "")).strip()
    if not re.match(r"^(https?|file|data):", url) and url != "about:blank":
        return "网址不对：请给 http/https 开头的完整网址（也支持 file:/data:）。"
    with _lock:
        try:
            _set_state("打开页面", url, args)
            client = _ensure_browser(args)
            result = client.call("Page.navigate", {"url": url})
            if result.get("errorText"):
                _set_state("完成", "打开失败", args)
                return "打开页面失败：%s（%s）" % (url, result["errorText"])
            _session["url"] = url
            deadline = time.time() + 12
            while time.time() < deadline:
                try:
                    state = client.evaluate(
                        "/*ola:ready*/document.readyState")
                except Exception:
                    state = None
                if state in ("complete", "interactive"):
                    break
                time.sleep(0.3)
            _inject_cursor(client)
            info = _summary(client)
            _set_state("完成", "已打开 %s" % (info.get("title") or url), args)
            text = (info.get("text") or "").strip()
            return "已打开：%s\nURL：%s\n正文摘要：\n%s" % (
                info.get("title") or "（无标题）",
                info.get("url") or url,
                text[:2000] if text else "（页面没有可读文本）")
        except Exception as e:
            _set_state("完成", "打开失败：%s" % e, args)
            return str(e) if isinstance(e, RuntimeError) else "打开页面失败：%s" % e


def tool_browser_click(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    selector = str(args.get("selector", "")).strip()
    text = str(args.get("text", "")).strip()
    if not selector and not text:
        return "请告诉我要点击什么：给 text（按钮/链接上的文字）或 selector（CSS 选择器）。"
    confirmed = args.get("confirmed") is True or str(
        args.get("confirmed", "")).lower() in ("true", "1", "yes")
    with _lock:
        try:
            client = _ensure_browser(args)
            _inject_cursor(client)
            info = _locate(client, selector, text)
            if not info:
                return "没找到要点击的元素：%s。可以用 browser_extract 先看看页面上有什么。" \
                    % (text or selector)
            info["_selector"], info["_text"] = selector, text
            label = info.get("text") or text or selector
            _set_state("点击", label, args)
            _show_target(client, info, "点击 " + label)
            if not confirmed and _is_sensitive(
                    label, info.get("aria"), info.get("title"),
                    info.get("name"), info.get("id"), info.get("type"),
                    text, selector):
                _set_state("等待", "敏感操作需要确认：%s" % label, args)
                return ("需要确认：即将点击「%s」，这看起来是敏感操作"
                        "（提交/支付/删除等），已暂停没有执行。"
                        "请向用户确认，同意后带 confirmed=true 重新调用 "
                        "browser_click。" % label)
            expr = (
                "/*ola:click*/(()=>{const el=window.__olaFind(%s,%s);"
                "if(!el)return null;"
                "window.__olaRipple(%d,%d);el.focus&&el.focus();el.click();"
                "window.__olaClearHighlight();"
                "return window.__olaDescribe(el);})()"
                % (json.dumps(selector), json.dumps(text),
                   int(info.get("x", 0)), int(info.get("y", 0))))
            client.evaluate(expr)
            time.sleep(0.6)
            _inject_cursor(client)
            summary = _summary(client)
            _set_state("完成", "已点击 %s" % label, args)
            return "已点击「%s」。当前页面：%s（%s）" % (
                label, summary.get("title") or "（无标题）",
                summary.get("url") or _session.get("url", ""))
        except Exception as e:
            _set_state("完成", "点击失败：%s" % e, args)
            return str(e) if isinstance(e, RuntimeError) else "点击失败：%s" % e


def tool_browser_type(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    selector = str(args.get("selector", "")).strip()
    text = str(args.get("text", "")).strip()
    value = args.get("value")
    if value is None:
        value = args.get("content", "")
    value = str(value)
    if not selector and not text:
        return "请告诉我要往哪个输入框打字：给 selector（CSS 选择器）或 text（占位文字/标签）。"
    with _lock:
        try:
            client = _ensure_browser(args)
            _inject_cursor(client)
            info = _locate(client, selector, text)
            if not info:
                return "没找到输入框：%s。" % (selector or text)
            info["_selector"], info["_text"] = selector, text
            label = info.get("placeholder") or info.get("text") or selector or text
            _set_state("输入", label, args)
            _show_target(client, info, "输入到 " + str(label))
            expr = (
                "/*ola:type*/(async()=>{const el=window.__olaFind(%s,%s);"
                "if(!el)return null;"
                "const r=await window.__olaType(el,%s);"
                "window.__olaClearHighlight();return r;})()"
                % (json.dumps(selector), json.dumps(text), json.dumps(value)))
            timeout = 30 + len(value) * 0.06
            client.evaluate(expr, timeout=timeout)
            _set_state("完成", "已输入到 %s" % label, args)
            return "已在「%s」逐字输入：%s" % (label, value[:100])
        except Exception as e:
            _set_state("完成", "输入失败：%s" % e, args)
            return str(e) if isinstance(e, RuntimeError) else "输入失败：%s" % e


# 旧名字兼容（填表 = 逐字输入）
tool_browser_fill = tool_browser_type


def tool_browser_scroll(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    selector = str(args.get("selector", "")).strip()
    text = str(args.get("text", "")).strip()
    direction = str(args.get("direction", "down")).strip().lower()
    try:
        amount = int(args.get("amount") or 600)
    except (TypeError, ValueError):
        amount = 600
    with _lock:
        try:
            client = _ensure_browser(args)
            _inject_cursor(client)
            _set_state("滚动", selector or text or direction, args)
            if selector or text:
                info = _locate(client, selector, text)
                if not info:
                    return "没找到要滚动到的元素：%s。" % (selector or text)
                info["_selector"], info["_text"] = selector, text
                _show_target(client, info, "滚动到这里")
                client.evaluate(
                    "/*ola:scroll*/(()=>{const el=window.__olaFind(%s,%s);"
                    "if(el)el.scrollIntoView({behavior:'smooth',block:'center'});"
                    "window.__olaClearHighlight();return true;})()"
                    % (json.dumps(selector), json.dumps(text)))
                _set_state("完成", "已滚动到 %s" % (selector or text), args)
                return "已平滑滚动到「%s」。" % (info.get("text") or selector or text)
            dx, dy = {"down": (0, amount), "up": (0, -amount),
                      "right": (amount, 0), "left": (-amount, 0)}.get(
                          direction, (0, amount))
            if direction in ("top", "bottom"):
                expr = ("/*ola:scroll*/window.scrollTo({top:%s,"
                        "behavior:'smooth'});true"
                        % ("0" if direction == "top"
                           else "document.body.scrollHeight"))
            else:
                expr = ("/*ola:scroll*/window.scrollBy({left:%d,top:%d,"
                        "behavior:'smooth'});true" % (dx, dy))
            client.evaluate(expr)
            time.sleep(0.5)
            _set_state("完成", "已滚动", args)
            return "已向%s平滑滚动%s。" % (
                {"down": "下", "up": "上", "left": "左", "right": "右",
                 "top": "页面顶部", "bottom": "页面底部"}.get(direction, "下"),
                "" if direction in ("top", "bottom") else " %d 像素" % amount)
        except Exception as e:
            _set_state("完成", "滚动失败：%s" % e, args)
            return str(e) if isinstance(e, RuntimeError) else "滚动失败：%s" % e


def tool_browser_extract(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    selector = str(args.get("selector", "")).strip()
    with _lock:
        try:
            client = _ensure_browser(args)
            _inject_cursor(client)
            if selector:
                text = client.evaluate(
                    "/*ola:extract*/(()=>{const el=document.querySelector(%s);"
                    "return el?(el.innerText||el.textContent||'').trim():null;})()"
                    % json.dumps(selector))
                if text is None:
                    return "没找到元素：%s。" % selector
            else:
                info = _summary(client)
                text = info.get("text") or ""
                return "标题：%s\nURL：%s\n%s" % (
                    info.get("title") or "（无标题）", info.get("url") or "",
                    (text.strip()[:8000] or "（页面没有可读文本）"))
            return str(text)[:8000] or "（该元素没有文本）"
        except Exception as e:
            return str(e) if isinstance(e, RuntimeError) else "提取文本失败：%s" % e


def tool_browser_wait(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    selector = str(args.get("selector", "")).strip()
    text = str(args.get("text", "")).strip()
    with _lock:
        try:
            if selector or text:
                client = _ensure_browser(args)
                _inject_cursor(client)
                try:
                    timeout = float(args.get("timeout") or 10)
                except (TypeError, ValueError):
                    timeout = 10
                timeout = max(0.5, min(timeout, 60))
                _set_state("等待", selector or text, args)
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if _flags["stopped"]:
                        return "已停止：等待被停止。"
                    found = client.evaluate(
                        "/*ola:wait-check*/!!window.__olaFind(%s,%s)"
                        % (json.dumps(selector), json.dumps(text)))
                    if found:
                        _set_state("完成", "元素已出现", args)
                        return "已等到元素出现：%s。" % (selector or text)
                    time.sleep(0.3)
                _set_state("完成", "等待超时", args)
                return "等了 %g 秒，元素还没出现：%s。" % (timeout, selector or text)
            try:
                seconds = float(args.get("seconds") or 1)
            except (TypeError, ValueError):
                seconds = 1
            seconds = max(0, min(seconds, 60))
            _set_state("等待", "%g 秒" % seconds, args)
            deadline = time.time() + seconds
            while time.time() < deadline:
                if _flags["stopped"]:
                    return "已停止：等待被停止。"
                time.sleep(min(0.2, max(0, deadline - time.time())))
            _set_state("完成", "等待结束", args)
            return "已等待 %g 秒。" % seconds
        except Exception as e:
            return str(e) if isinstance(e, RuntimeError) else "等待失败：%s" % e


def tool_browser_screenshot(args):
    args = args or {}
    blocked = _flag_block()
    if blocked:
        return blocked
    with _lock:
        try:
            client = _ensure_browser(args)
            _inject_cursor(client)
            result = client.call("Page.captureScreenshot",
                                 {"format": "png", "captureBeyondViewport": False})
            data = result.get("data") or ""
            if not data:
                return "截图失败：浏览器没有返回图片数据。"
            shot_dir = _workspace_dir(args) / "screenshots"
            shot_dir.mkdir(parents=True, exist_ok=True)
            name = str(args.get("filename") or "").strip()
            name = re.sub(r"[^\w.\-]", "_", Path(name).name) if name else ""
            if not name:
                name = "shot-%s.png" % time.strftime("%Y%m%d-%H%M%S")
                if (shot_dir / name).exists():
                    name = "shot-%s-%03d.png" % (
                        time.strftime("%Y%m%d-%H%M%S"),
                        int(time.time() * 1000) % 1000)
            elif not name.lower().endswith(".png"):
                name += ".png"
            target = shot_dir / name
            target.write_bytes(base64.b64decode(data))
            _set_state("完成", "已截图 %s" % name, args)
            return "已截图保存到 workspace/screenshots/%s（%s）" % (name, target)
        except Exception as e:
            return str(e) if isinstance(e, RuntimeError) else "截图失败：%s" % e


def tool_browser_close(args):
    args = args or {}
    with _lock:
        proc, client = _session.get("proc"), _session.get("client")
        if proc is None and client is None:
            _set_state("完成", "浏览器未在运行", args)
            return "浏览器未在运行，不用关闭。"
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if _session.get("user_data_dir"):
            shutil.rmtree(_session["user_data_dir"], ignore_errors=True)
        _session.update({"proc": None, "client": None, "port": None,
                         "user_data_dir": None, "url": "", "title": ""})
        _set_state("完成", "浏览器已关闭", args)
        return "已关闭浏览器。"


def tool_browser_status(args):
    return json.dumps(browser_status(args or {}), ensure_ascii=False)


def tool_browser_stop(args):
    browser_stop(args or {})
    return "已停止浏览器操作（浏览器窗口保持打开，恢复后可继续）。"


def tool_browser_pause(args):
    browser_pause(args or {})
    return "已暂停浏览器操作。"


def tool_browser_resume(args):
    browser_resume(args or {})
    return "已恢复浏览器操作。"
