# -*- coding: utf-8 -*-
"""大脑调用：向 OpenAI 兼容接口（DeepSeek/通义/Kimi/智谱/Ollama 等）发请求，
带工具定义，返回大脑的回复消息。出错时抛 LLMError（中文说明）。
"""
import json
import urllib.error
import urllib.request

from ..tools.registry import tool_definitions


class LLMError(Exception):
    pass


def call_llm(cfg, messages):
    base = (cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "tools": tool_definitions(cfg),
        "tool_choice": "auto",
        "temperature": 0.7,
    }
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        if e.code in (401, 403):
            raise LLMError("API Key 好像不对（服务器返回 %d）。请运行 olaagent setup 或到设置页检查 Key 有没有粘贴完整。" % e.code)
        if e.code == 402:
            raise LLMError("大脑服务商账户余额不足，请充值后再试。")
        raise LLMError("大脑接口返回错误 %d：%s" % (e.code, body))
    except urllib.error.URLError as e:
        raise LLMError("连不上大脑接口（%s）。请检查电脑网络，或设置页里的接口地址。" % e.reason)
    except Exception as e:
        raise LLMError("调用大脑时出错：%s" % e)
    try:
        from .usage import record_usage
        record_usage(cfg, data.get("usage"))
    except Exception:
        pass
    try:
        return data["choices"][0]["message"]
    except Exception:
        raise LLMError("大脑返回的内容看不懂：%s" % json.dumps(data, ensure_ascii=False)[:500])
