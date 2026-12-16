#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地 mock MCP server（stdio JSON-RPC），供测试 add/tools/call/agent 链路。"""
import json
import sys

TOOLS = [
    {"name": "echo_text", "description": "把输入原样返回",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "add_numbers", "description": "两个数相加",
     "inputSchema": {"type": "object",
                     "properties": {"a": {"type": "number"},
                                    "b": {"type": "number"}},
                     "required": ["a", "b"]}},
]


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") is None:
            continue
        method = msg.get("method") or ""
        params = msg.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05",
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "mock-mcp", "version": "1.0.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name") or ""
            args = params.get("arguments") or {}
            if name == "echo_text":
                text = "echo:" + str(args.get("text") or "")
            elif name == "add_numbers":
                text = str(float(args.get("a") or 0) + float(args.get("b") or 0))
            else:
                text = "unknown tool"
            result = {"content": [{"type": "text", "text": text}],
                      "isError": False}
        else:
            sys.stdout.write(json.dumps({
                "jsonrpc": "2.0", "id": msg["id"],
                "error": {"code": -32601, "message": "method not found"}}) + "\n")
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps(
            {"jsonrpc": "2.0", "id": msg["id"], "result": result},
            ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
