# -*- coding: utf-8 -*-
"""浏览器工具测试：mock CDP WebSocket server（纯标准库）+ 无浏览器路径。

本机没有 Edge/Chrome 时：用 mock CDP 验证 WS 客户端（握手/masked 发送/
分片与大帧解析）、光标注入脚本发送、敏感操作拦截、截图落盘、状态文件。
本机有浏览器时：额外真开 data URL 本地测试页验证注入/点击/输入/截图链路
（测试里强制 OLA_BROWSER_HEADLESS=1，避免弹窗）。
运行：python3 -m unittest tests.test_browser_tool  或直接 python3 本文件。
"""
import base64
import hashlib
import importlib.util
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "olaagent" / "olaagent" / "tools" / "browser_tool.py"

spec = importlib.util.spec_from_file_location("browser_tool", MODULE_PATH)
bt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bt)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")


class MockCdpServer:
    """最小 mock CDP websocket server：握手 + 帧解析 + 按标记回响应。"""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.received = []          # 收到的 CDP 消息 dict 列表
        self._conn = None
        self._thread = threading.Thread(target=self._serve, daemon=True)

    @property
    def ws_url(self):
        return "ws://127.0.0.1:%d/devtools/page/mock" % self.port

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        for s in (self._conn, self.sock):
            try:
                if s:
                    s.close()
            except Exception:
                pass

    # ---- 帧 ----
    @staticmethod
    def _recv_exact(conn, buf, n):
        while len(buf) < n:
            chunk = conn.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            buf += chunk
        return buf[:n], buf[n:]

    @classmethod
    def _recv_frame(cls, conn, buf):
        head, buf = cls._recv_exact(conn, buf, 2)
        fin = bool(head[0] & 0x80)
        opcode = head[0] & 0x0F
        masked = bool(head[1] & 0x80)
        length = head[1] & 0x7F
        if length == 126:
            raw, buf = cls._recv_exact(conn, buf, 2)
            length = struct.unpack("!H", raw)[0]
        elif length == 127:
            raw, buf = cls._recv_exact(conn, buf, 8)
            length = struct.unpack("!Q", raw)[0]
        mask = None
        if masked:
            mask, buf = cls._recv_exact(conn, buf, 4)
        payload, buf = cls._recv_exact(conn, buf, length) if length else (b"", buf)
        if mask:
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        assert masked or opcode == 0x8, "客户端帧必须 masked"
        return fin, opcode, payload, buf

    @staticmethod
    def _send_frame(conn, opcode, payload, fin=True):
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        first = (0x80 if fin else 0x00) | opcode
        length = len(payload)
        if length < 126:
            header = struct.pack("!BB", first, length)
        elif length < 65536:
            header = struct.pack("!BBH", first, 126, length)
        else:
            header = struct.pack("!BBQ", first, 127, length)
        conn.sendall(header + payload)

    def _serve(self):
        try:
            conn, _ = self.sock.accept()
            self._conn = conn
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, _, buf = data.partition(b"\r\n\r\n")
            key = ""
            for line in head.decode("utf-8", "replace").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\n"
                          "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                          "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
            fragments = b""
            while True:
                fin, opcode, payload, buf = self._recv_frame(conn, buf)
                if opcode == 0x8:
                    return
                if opcode == 0x9:
                    self._send_frame(conn, 0xA, payload)
                    continue
                if opcode in (0x1, 0x2):
                    fragments = payload
                elif opcode == 0x0:
                    fragments += payload
                if not fin:
                    continue
                msg = json.loads(fragments.decode("utf-8"))
                fragments = b""
                self.received.append(msg)
                self._respond(conn, msg)
        except Exception:
            return

    def _respond(self, conn, msg):
        method = msg.get("method", "")
        params = msg.get("params") or {}
        expr = params.get("expression", "")
        if method == "Page.navigate":
            result = {"frameId": "mock-frame"}
        elif method == "Page.captureScreenshot":
            result = {"data": base64.b64encode(TINY_PNG).decode()}
        elif method == "Runtime.evaluate":
            result = {"result": {"type": "object", "value": self._eval_value(expr)}}
        else:
            result = {}
        payload = json.dumps({"id": msg["id"], "result": result})
        # 故意把一条大响应拆成两个分片帧，验证客户端分片重组
        if "ola:extract" in expr and len(payload) > 200:
            cut = len(payload) // 2
            self._send_frame(conn, 0x1, payload[:cut], fin=False)
            self._send_frame(conn, 0x0, payload[cut:], fin=True)
        else:
            self._send_frame(conn, 0x1, payload)

    @staticmethod
    def _eval_value(expr):
        if expr == bt.CURSOR_JS:
            return True
        if "ola:ready" in expr:
            return "complete"
        if "ola:summary" in expr:
            return {"title": "示例页", "url": "https://example.com/",
                    "text": "你好，这是示例页面正文。"}
        if "ola:locate" in expr:
            if "支付" in expr or "pay" in expr:
                return {"text": "提交支付", "tag": "button", "type": "submit",
                        "id": "pay-btn", "name": "", "aria": "", "title": "",
                        "placeholder": "", "x": 200, "y": 150}
            if "#name" in expr:
                return {"text": "", "tag": "input", "type": "text", "id": "name",
                        "name": "", "aria": "", "title": "",
                        "placeholder": "请输入名字", "x": 180, "y": 120}
            return {"text": "登录", "tag": "button", "type": "", "id": "login",
                    "name": "", "aria": "", "title": "", "placeholder": "",
                    "x": 100, "y": 80}
        if "ola:extract" in expr:
            return "提取到的长文本。" * 600      # >126 字节，验证大帧
        if "ola:wait-check" in expr:
            return True
        return True

    def expressions(self):
        return [(m.get("params") or {}).get("expression", "")
                for m in self.received if m.get("method") == "Runtime.evaluate"]


class FakeProc:
    def __init__(self):
        self._alive = True

    def poll(self):
        return None if self._alive else 0

    def terminate(self):
        self._alive = False

    def wait(self, timeout=None):
        self._alive = False
        return 0

    def kill(self):
        self._alive = False


class BrowserToolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ola-browser-home-")
        cls._saved_env = {k: os.environ.get(k) for k in
                          ("OLA_AGENT_HOME", "OLA_BROWSER_EXE",
                           "OLA_BROWSER_HIGHLIGHT_MS", "OLA_BROWSER_HEADLESS")}
        os.environ["OLA_AGENT_HOME"] = cls.tmp
        os.environ["OLA_BROWSER_HIGHLIGHT_MS"] = "0"
        os.environ.pop("OLA_BROWSER_EXE", None)

    @classmethod
    def tearDownClass(cls):
        try:
            bt.tool_browser_close({})
        except Exception:
            pass
        for key, value in cls._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_cursor_js_contents(self):
        self.assertIn("ola-agent-cursor", bt.CURSOR_JS)
        self.assertIn("ola-ripple", bt.CURSOR_JS)
        self.assertIn("@keyframes ola-ripple-anim", bt.CURSOR_JS)
        self.assertIn("pointer-events:none", bt.CURSOR_JS.replace(" ", ""))
        self.assertIn("ola", bt.CURSOR_JS)
        self.assertIn("2147483647", bt.CURSOR_JS)
        self.assertIn("transition:left", bt.CURSOR_JS.replace(" ", ""))

    def test_no_browser_chinese_error(self):
        os.environ["OLA_BROWSER_EXE"] = "/nonexistent/msedge.exe"
        try:
            self.assertIsNone(bt.find_browser())
            out = bt.tool_browser_open({"url": "https://example.com/"})
            self.assertIn("未找到浏览器", out)
            self.assertIn("Edge", out)
            self.assertIn("Chrome", out)
        finally:
            os.environ.pop("OLA_BROWSER_EXE", None)

    def test_mock_cdp_full_flow(self):
        server = MockCdpServer().start()
        try:
            client = bt.CdpClient(server.ws_url, timeout=10)
            # 直接验证 CDP 请求/响应
            nav = client.call("Page.navigate", {"url": "https://example.com/"})
            self.assertEqual(nav.get("frameId"), "mock-frame")
            # 注入 mock 会话（假进程），走完整工具链路
            bt._session.update({"proc": FakeProc(), "client": client,
                                "port": server.port, "user_data_dir": None,
                                "url": "", "title": ""})
            bt.browser_resume({})

            out = bt.tool_browser_open({"url": "https://example.com/"})
            self.assertIn("示例页", out)
            self.assertIn("示例页面正文", out)
            # 光标注入脚本确实被发送
            self.assertIn(bt.CURSOR_JS, server.expressions())
            # 状态文件
            state_file = Path(self.tmp) / "data" / "browser_state.json"
            self.assertTrue(state_file.exists())
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(state["step"], "完成")
            self.assertTrue(state["running"])
            status = bt.browser_status()
            self.assertTrue(status["running"])
            self.assertIn("example.com", status["url"])

            # 普通点击：高亮在点击之前
            before = len(server.expressions())
            out = bt.tool_browser_click({"text": "登录"})
            self.assertIn("已点击", out)
            new_exprs = server.expressions()[before:]
            hl = [i for i, e in enumerate(new_exprs) if "ola:highlight" in e]
            ck = [i for i, e in enumerate(new_exprs) if "ola:click" in e]
            self.assertTrue(hl and ck and hl[0] < ck[0])

            # 敏感点击：未确认不执行
            clicks_before = sum(1 for e in server.expressions() if "ola:click" in e)
            out = bt.tool_browser_click({"text": "提交支付"})
            self.assertTrue(out.startswith("需要确认："), out)
            clicks_after = sum(1 for e in server.expressions() if "ola:click" in e)
            self.assertEqual(clicks_before, clicks_after)
            # 确认后执行
            out = bt.tool_browser_click({"text": "提交支付", "confirmed": True})
            self.assertIn("已点击", out)
            self.assertEqual(
                sum(1 for e in server.expressions() if "ola:click" in e),
                clicks_after + 1)

            # 逐字输入
            out = bt.tool_browser_type({"selector": "#name", "value": "ola"})
            self.assertIn("逐字输入", out)
            self.assertTrue(any("ola:type" in e and '"ola"' in e
                                for e in server.expressions()))
            # fill 别名
            out = bt.tool_browser_fill({"selector": "#name", "value": "hi"})
            self.assertIn("逐字输入", out)

            # 提取（大帧 + 分片响应）
            out = bt.tool_browser_extract({"selector": "#main"})
            self.assertIn("提取到的长文本", out)
            self.assertGreater(len(out), 1000)

            # 滚动 / 等待
            self.assertIn("滚动", bt.tool_browser_scroll({"direction": "down", "amount": 300}))
            self.assertIn("已等待", bt.tool_browser_wait({"seconds": 0.01}))
            self.assertIn("已等到", bt.tool_browser_wait({"selector": "#login"}))

            # 截图落盘
            out = bt.tool_browser_screenshot({})
            self.assertIn("workspace/screenshots/", out)
            shots = list((Path(self.tmp) / "workspace" / "screenshots").glob("*.png"))
            self.assertTrue(shots)
            self.assertEqual(shots[0].read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

            # 暂停 / 停止标志
            bt.browser_pause({})
            self.assertIn("已暂停", bt.tool_browser_click({"text": "登录"}))
            bt.browser_resume({})
            bt.browser_stop({})
            self.assertIn("已停止", bt.tool_browser_open({"url": "https://example.com/"}))
            self.assertEqual(bt.browser_status()["step"], "已停止")
            bt.browser_resume({})

            # 关闭
            self.assertIn("已关闭浏览器", bt.tool_browser_close({}))
            self.assertFalse(bt.browser_status()["running"])
        finally:
            server.stop()

    def test_real_browser_if_available(self):
        exe = bt.find_browser()
        if not exe:
            self.skipTest("本机无 Edge/Chrome，跳过真浏览器验证（已用 mock CDP 覆盖）")
        os.environ["OLA_BROWSER_HEADLESS"] = "1"
        bt.browser_resume({})
        html = ("data:text/html;charset=utf-8,"
                "<title>本地测试页</title><h1>你好</h1>"
                "<input id='name' placeholder='请输入名字'>"
                "<button id='login' onclick=\"document.title='已点登录'\">登录</button>"
                "<button id='pay'>提交支付</button>")
        try:
            out = bt.tool_browser_open({"url": html})
            self.assertIn("本地测试页", out)
            self.assertIn("逐字输入",
                          bt.tool_browser_type({"selector": "#name", "value": "ola"}))
            # 光标元素真的注入了
            client = bt._session["client"]
            self.assertTrue(client.evaluate(
                "!!document.getElementById('ola-agent-cursor')"))
            self.assertEqual(client.evaluate(
                "document.getElementById('name').value"), "ola")
            # 敏感拦截（真页面）
            out = bt.tool_browser_click({"text": "提交支付"})
            self.assertTrue(out.startswith("需要确认："), out)
            self.assertIn("已点击", bt.tool_browser_click({"text": "登录"}))
            self.assertIn("workspace/screenshots/", bt.tool_browser_screenshot({}))
        finally:
            bt.tool_browser_close({})
            os.environ.pop("OLA_BROWSER_HEADLESS", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
