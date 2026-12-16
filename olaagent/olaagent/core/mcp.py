# -*- coding: utf-8 -*-
"""MCP（Model Context Protocol）客户端与服务端，纯标准库。

客户端：连接 stdio MCP server（子进程 JSON-RPC）或 HTTP MCP endpoint，
把外部工具注册进 agent 工具表（名字 mcp__<server>__<tool>）。
服务端：mcp serve 把 olaagent 自己的工具以 MCP stdio 协议暴露出去。
配置存在 config.json 的 mcp_servers 字段：
  {"name": {"command": ["npx", "-y", "..."], "env": {}}}
  {"name": {"url": "https://.../mcp"}}
工具清单缓存 data/mcp_tools.json，mcp add/tools/probe 时刷新。
"""
import json
import os
import subprocess
import sys
import threading
import urllib.request

from .config import (DATA_DIR, VERSION, load_config, load_json,
                     save_config, save_json)

MCP_TOOLS_CACHE = DATA_DIR / "mcp_tools.json"
PROTOCOL_VERSION = "2024-11-05"


def get_servers(cfg=None):
    cfg = cfg or load_config()
    servers = cfg.get("mcp_servers") or {}
    return servers if isinstance(servers, dict) else {}


def save_servers(servers):
    cfg = load_config()
    cfg["mcp_servers"] = servers
    save_config(cfg)


class MCPError(Exception):
    pass


class StdioMCPClient:
    def __init__(self, name, spec, timeout=20):
        self.name = name
        self.spec = spec
        self.timeout = timeout
        self.proc = None
        self._id = 0
        self._lock = threading.Lock()

    def start(self):
        command = self.spec.get("command") or []
        if isinstance(command, str):
            command = command.split()
        if not command:
            raise MCPError("MCP server %s 没有 command" % self.name)
        env = dict(os.environ)
        env.update({str(k): str(v) for k, v in (self.spec.get("env") or {}).items()})
        try:
            self.proc = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8")
        except Exception as e:
            raise MCPError("启动 MCP server %s 失败：%s" % (self.name, e))
        result = self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "olaagent", "version": VERSION},
        })
        self.notify("notifications/initialized", {})
        return result

    def _send(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method, params=None):
        with self._lock:
            self._id += 1
            rid = self._id
            self._send({"jsonrpc": "2.0", "id": rid, "method": method,
                        "params": params or {}})
            result = {}

            def reader():
                while True:
                    line = self.proc.stdout.readline()
                    if not line:
                        result["error"] = "MCP server %s 已退出" % self.name
                        return
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except Exception:
                        continue
                    if msg.get("id") == rid:
                        result["msg"] = msg
                        return
            t = threading.Thread(target=reader, daemon=True)
            t.start()
            t.join(self.timeout)
            if "msg" not in result:
                raise MCPError(result.get("error") or
                               "MCP server %s 响应超时（%s）" % (self.name, method))
            msg = result["msg"]
            if "error" in msg:
                raise MCPError("MCP 错误：%s" % json.dumps(msg["error"], ensure_ascii=False))
            return msg.get("result") or {}

    def list_tools(self):
        result = self.request("tools/list", {})
        return result.get("tools") or []

    def call_tool(self, tool, arguments):
        return self.request("tools/call", {"name": tool, "arguments": arguments or {}})

    def close(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None


class HttpMCPClient:
    def __init__(self, name, spec, timeout=20):
        self.name = name
        self.url = spec.get("url") or ""
        self.timeout = timeout
        self._id = 0

    def start(self):
        return self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "olaagent", "version": VERSION}})

    def request(self, method, params=None):
        self._id += 1
        payload = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method,
                              "params": params or {}}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        for k, v in (self.spec_headers or {}).items():
            headers[k] = v
        req = urllib.request.Request(self.url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                text = resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            raise MCPError("连接 MCP %s 失败：%s" % (self.name, e))
        # 兼容 SSE 格式：取最后一条 data: 行
        if "data:" in text and not text.lstrip().startswith("{"):
            lines = [l[5:].strip() for l in text.splitlines() if l.startswith("data:")]
            text = lines[-1] if lines else text
        try:
            msg = json.loads(text)
        except Exception:
            raise MCPError("MCP %s 返回看不懂：%s" % (self.name, text[:300]))
        if "error" in msg:
            raise MCPError("MCP 错误：%s" % json.dumps(msg["error"], ensure_ascii=False))
        return msg.get("result") or {}

    spec_headers = {}

    def list_tools(self):
        return self.request("tools/list", {}).get("tools") or []

    def call_tool(self, tool, arguments):
        return self.request("tools/call", {"name": tool, "arguments": arguments or {}})

    def close(self):
        pass


def connect(name, spec=None):
    servers = get_servers()
    spec = spec if spec is not None else servers.get(name)
    if not spec:
        raise MCPError("没有这个 MCP server：%s（先运行 olaagent mcp add）" % name)
    if spec.get("url"):
        client = HttpMCPClient(name, spec)
        client.spec_headers = spec.get("headers") or {}
    else:
        client = StdioMCPClient(name, spec)
    client.start()
    return client


def refresh_tools_cache(name=None):
    """连接 server 拉工具清单并缓存，返回 {server: [tools]}。"""
    cache = load_json(MCP_TOOLS_CACHE, {})
    servers = get_servers()
    names = [name] if name else list(servers.keys())
    for n in names:
        client = connect(n)
        try:
            cache[n] = client.list_tools()
        finally:
            client.close()
    save_json(MCP_TOOLS_CACHE, cache)
    return cache


def cached_tools():
    cache = load_json(MCP_TOOLS_CACHE, {})
    return cache if isinstance(cache, dict) else {}


def mcp_tool_definitions():
    """把缓存的 MCP 工具转成大脑可调用的工具定义。"""
    defs = []
    for server, tools in cached_tools().items():
        for tool in tools or []:
            schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
            defs.append({"type": "function", "function": {
                "name": "mcp__%s__%s" % (server, tool.get("name", "")),
                "description": "[MCP %s] %s" % (server, tool.get("description", "")),
                "parameters": schema,
            }})
    return defs


def format_call_result(result):
    if isinstance(result, dict):
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        if parts:
            return "\n".join(parts)
        if "structuredContent" in result:
            return json.dumps(result["structuredContent"], ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def call_mcp_tool(full_name, args):
    """执行 mcp__<server>__<tool> 形式的工具，返回文本结果。"""
    rest = full_name[len("mcp__"):]
    if "__" not in rest:
        return "MCP 工具名不对：%s" % full_name
    server, tool = rest.split("__", 1)
    try:
        client = connect(server)
        try:
            result = client.call_tool(tool, args)
        finally:
            client.close()
        return format_call_result(result)
    except MCPError as e:
        return str(e)


# ---------- MCP 服务端：把 olaagent 工具暴露给外部客户端 ----------
def serve_mcp(stdin=None, stdout=None):
    from ..tools.registry import execute_tool, tool_definitions
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    cfg = load_config()
    own_tools = []
    for d in tool_definitions(cfg):
        f = d["function"]
        own_tools.append({"name": f["name"], "description": f["description"],
                          "inputSchema": f["parameters"]})

    def send(obj):
        stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        stdout.flush()

    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        method = msg.get("method", "")
        rid = msg.get("id")
        params = msg.get("params") or {}
        if rid is None:
            continue  # 通知不用回复
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "olaagent", "version": VERSION},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": own_tools}
            elif method == "tools/call":
                text = execute_tool(params.get("name", ""),
                                    params.get("arguments") or {}, load_config())
                result = {"content": [{"type": "text", "text": str(text)}],
                          "isError": False}
            else:
                send({"jsonrpc": "2.0", "id": rid,
                      "error": {"code": -32601, "message": "method not found: %s" % method}})
                continue
            send({"jsonrpc": "2.0", "id": rid, "result": result})
        except Exception as e:
            send({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32603, "message": str(e)}})
    return 0
