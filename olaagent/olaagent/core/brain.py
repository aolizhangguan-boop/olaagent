# -*- coding: utf-8 -*-
"""大脑调用：按服务商协议发请求，统一返回 OpenAI 风格消息；支持真流式。

协议：openai/ollama 走 /chat/completions；anthropic 走原生
/v1/messages；gemini 走原生 :generateContent；cloud（Bedrock/Vertex）
需云厂商签名/OAuth，原生直连未内置，给出诚实中文说明。
出错时抛 LLMError（中文说明）。主模型失败按备用链切换（可跨服务商）。
"""
import json
import os
import socket
import urllib.error
import urllib.request

from ..tools.registry import tool_definitions
from .errors import friendly_http, friendly_network


class LLMError(Exception):
    pass


class LLMCancelled(LLMError):
    """主人点了停止：立即中断生成，不走备用模型链。"""
    pass


def _check_cancel(cfg):
    fn = (cfg or {}).get("_should_cancel")
    if callable(fn) and fn():
        raise LLMCancelled("已停止")


def provider_protocol(cfg):
    from .config import provider_by_id
    prov = provider_by_id(cfg.get("provider") or "deepseek")
    if prov.get("id") == (cfg.get("provider") or "deepseek"):
        return prov.get("protocol") or "openai"
    return "openai"


def _api_key_for(cfg):
    """当前服务商的 Key：配置里填的优先，其次环境变量。"""
    if cfg.get("api_key"):
        return cfg["api_key"]
    from .config import provider_by_id, provider_env_key
    return provider_env_key(provider_by_id(cfg.get("provider") or ""))


def _model_timeout(cfg, stream=False):
    from .config import MODEL_STREAM_IDLE_SECONDS, MODEL_TIMEOUT_SECONDS
    key = "model_stream_idle_seconds" if stream else "model_timeout_seconds"
    try:
        return max(5, float((cfg or {}).get(key) or
                            (MODEL_STREAM_IDLE_SECONDS if stream
                             else MODEL_TIMEOUT_SECONDS)))
    except Exception:
        return MODEL_STREAM_IDLE_SECONDS if stream else MODEL_TIMEOUT_SECONDS


def _post_json(url, payload, headers, cfg=None):
    headers = dict(headers)
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=_model_timeout(cfg)) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(friendly_http(e.code)
                       + ("（原始信息：%s）" % body[:200] if body else ""))
    except (socket.timeout, TimeoutError):
        raise LLMError("模型超过 %d 秒没响应，已停止等待（不长等）。"
                       "检查网络或换个模型再试。" % _model_timeout(cfg))
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
            raise LLMError("模型超过 %d 秒没响应，已停止等待（不长等）。"
                           "检查网络或换个模型再试。" % _model_timeout(cfg))
        raise LLMError(friendly_network(e.reason))
    except LLMError:
        raise
    except Exception as e:
        raise LLMError("调用大脑时出错：%s" % e)


def _record(cfg, usage):
    try:
        from .usage import record_usage
        record_usage(cfg, usage)
    except Exception:
        pass



def _iter_sse_json(url, payload, headers, should_cancel=None, cfg=None):
    """POST 后逐行读 SSE，yield JSON 对象；非 SSE 的 JSON 也兼容。"""
    headers = dict(headers)
    headers["Content-Type"] = "application/json"
    headers["Accept"] = "text/event-stream"
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=_model_timeout(cfg, stream=True)) as resp:
            for raw in resp:
                if callable(should_cancel) and should_cancel():
                    raise LLMCancelled("已停止")
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":") or line.startswith("event:"):
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                if line == "[DONE]":
                    break
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(friendly_http(e.code)
                       + ("（原始信息：%s）" % body[:200] if body else ""))
    except (socket.timeout, TimeoutError):
        raise LLMError("模型超过 %d 秒没新数据，像是卡住了，已停止等待。"
                       "点发送重试，或换个模型。" % _model_timeout(cfg, stream=True))
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
            raise LLMError("模型超过 %d 秒没新数据，像是卡住了，已停止等待。"
                           "点发送重试，或换个模型。"
                           % _model_timeout(cfg, stream=True))
        raise LLMError(friendly_network(e.reason))
    except LLMError:
        raise
    except Exception as e:
        raise LLMError("调用大脑时出错：%s" % e)


THINKING_LEVELS = ("off", "low", "medium", "high", "auto")


def thinking_level(cfg):
    level = str((cfg or {}).get("thinking") or "auto").strip().lower()
    return level if level in THINKING_LEVELS else "auto"


def thinking_params(cfg):
    """thinking 档位 -> 温度/输出上限/推理强度（各协议按需取用）。"""
    return {
        "off": {"temperature": 0.7, "max_tokens": 2048, "effort": None},
        "low": {"temperature": 0.5, "max_tokens": 4096, "effort": "low"},
        "medium": {"temperature": 0.4, "max_tokens": 8192, "effort": "medium"},
        "high": {"temperature": 0.2, "max_tokens": 16384, "effort": "high"},
        "auto": {"temperature": 0.3, "max_tokens": 8192, "effort": "medium"},
    }[thinking_level(cfg)]


# ---------- OpenAI 兼容（含 Ollama /v1） ----------
def _call_openai(cfg, messages):
    base = (cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "temperature": thinking_params(cfg)["temperature"],
    }
    _tools = tool_definitions(cfg)
    if _tools:  # 简单问答不带工具定义，首字更快
        payload["tools"] = _tools
        payload["tool_choice"] = "auto"
    _effort = thinking_params(cfg)["effort"]
    if _effort:
        payload["reasoning_effort"] = _effort
    headers = {}
    key = _api_key_for(cfg)
    if key:
        headers["Authorization"] = "Bearer " + key
    data = _post_json(url, payload, headers, cfg)
    _record(cfg, data.get("usage"))
    try:
        return data["choices"][0]["message"]
    except Exception:
        raise LLMError("大脑返回的内容看不懂：%s"
                       % json.dumps(data, ensure_ascii=False)[:500])


# ---------- Anthropic 原生 Messages 协议 ----------
def _anthropic_content(content):
    """OpenAI content（字符串或 parts）转 Anthropic content blocks。"""
    if isinstance(content, str):
        return content
    blocks = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text":
            blocks.append({"type": "text", "text": part.get("text", "")})
        elif part.get("type") == "image_url":
            url = (part.get("image_url") or {}).get("url", "")
            if url.startswith("data:") and ";base64," in url:
                media, b64 = url[5:].split(";base64,", 1)
                blocks.append({"type": "image", "source": {
                    "type": "base64", "media_type": media or "image/png",
                    "data": b64}})
            elif url:
                blocks.append({"type": "image",
                               "source": {"type": "url", "url": url}})
    return blocks or ""


def build_anthropic_payload(cfg, messages):
    system_parts, converted = [], []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            if isinstance(msg.get("content"), str):
                system_parts.append(msg["content"])
            continue
        if role == "tool":
            converted.append({"role": "user", "content": [{
                "type": "tool_result",
                "tool_use_id": msg.get("tool_call_id") or "call_0",
                "content": str(msg.get("content") or "")}]})
            continue
        if role == "assistant" and msg.get("tool_calls"):
            blocks = []
            if msg.get("content"):
                blocks.append({"type": "text", "text": str(msg["content"])})
            for tc in msg["tool_calls"]:
                func = tc.get("function") or {}
                try:
                    args = json.loads(func.get("arguments") or "{}")
                except Exception:
                    args = {}
                blocks.append({"type": "tool_use", "id": tc.get("id") or "call_0",
                               "name": func.get("name", ""), "input": args})
            converted.append({"role": "assistant", "content": blocks})
            continue
        converted.append({
            "role": "assistant" if role == "assistant" else "user",
            "content": _anthropic_content(msg.get("content"))})
    tools = []
    for tool in tool_definitions(cfg):
        func = tool.get("function") or {}
        tools.append({"name": func.get("name", ""),
                      "description": func.get("description", ""),
                      "input_schema": func.get("parameters")
                      or {"type": "object", "properties": {}}})
    _think = thinking_params(cfg)
    payload = {
        "model": cfg.get("model") or "claude-sonnet-4-5",
        "max_tokens": _think["max_tokens"],
        "messages": converted,
        "tools": tools,
        "temperature": _think["temperature"],
    }
    if _think["effort"] in ("medium", "high"):
        payload["thinking"] = {
            "type": "enabled",
            "budget_tokens": 4096 if _think["effort"] == "medium" else 10240,
        }
        payload["temperature"] = 1.0  # Anthropic 开 thinking 时要求温度 1
    if system_parts:
        payload["system"] = "\n".join(system_parts)
    return payload


def parse_anthropic_response(data):
    texts, tool_calls = [], []
    for block in data.get("content") or []:
        if block.get("type") == "text":
            texts.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            tool_calls.append({
                "id": block.get("id") or "call_0", "type": "function",
                "function": {"name": block.get("name", ""),
                             "arguments": json.dumps(
                                 block.get("input") or {},
                                 ensure_ascii=False)}})
    message = {"role": "assistant", "content": "".join(texts)}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _call_anthropic(cfg, messages):
    base = (cfg.get("base_url") or "https://api.anthropic.com").rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    url = base + "/v1/messages"
    headers = {"x-api-key": _api_key_for(cfg),
               "anthropic-version": "2023-06-01"}
    data = _post_json(url, build_anthropic_payload(cfg, messages), headers, cfg)
    usage = data.get("usage") or {}
    _record(cfg, {"prompt_tokens": usage.get("input_tokens", 0),
                  "completion_tokens": usage.get("output_tokens", 0)})
    if not data.get("content"):
        raise LLMError("大脑返回的内容看不懂：%s"
                       % json.dumps(data, ensure_ascii=False)[:500])
    return parse_anthropic_response(data)


# ---------- Gemini 原生 generateContent 协议 ----------
def _gemini_parts(content):
    if isinstance(content, str):
        return [{"text": content}]
    parts = []
    for part in content or []:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text":
            parts.append({"text": part.get("text", "")})
        elif part.get("type") == "image_url":
            url = (part.get("image_url") or {}).get("url", "")
            if url.startswith("data:") and ";base64," in url:
                media, b64 = url[5:].split(";base64,", 1)
                parts.append({"inlineData": {
                    "mimeType": media or "image/png", "data": b64}})
            elif url:
                parts.append({"text": "[图片链接：%s]" % url})
    return parts or [{"text": ""}]


def _gemini_schema(schema):
    """Gemini functionDeclarations 不接受部分 JSON Schema 字段，降级清理。"""
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    out = {}
    for key, value in schema.items():
        if key in ("additionalProperties", "$schema", "default", "examples"):
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {k: _gemini_schema(v) for k, v in value.items()}
        elif key == "items":
            out[key] = _gemini_schema(value)
        elif key == "type" and isinstance(value, str):
            out[key] = value.upper()
        else:
            out[key] = value
    return out


def build_gemini_payload(cfg, messages):
    system_parts, contents = [], []
    # tool 结果需要函数名：从前文 assistant tool_calls 里按 id 对照
    call_names = {}
    for msg in messages:
        for tc in msg.get("tool_calls") or []:
            call_names[tc.get("id")] = (tc.get("function") or {}).get("name", "")
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            if isinstance(msg.get("content"), str):
                system_parts.append(msg["content"])
            continue
        if role == "tool":
            name = call_names.get(msg.get("tool_call_id")) or "tool"
            contents.append({"role": "user", "parts": [{
                "functionResponse": {
                    "name": name,
                    "response": {"result": str(msg.get("content") or "")}}}]})
            continue
        if role == "assistant" and msg.get("tool_calls"):
            parts = []
            if msg.get("content"):
                parts.append({"text": str(msg["content"])})
            for tc in msg["tool_calls"]:
                func = tc.get("function") or {}
                try:
                    args = json.loads(func.get("arguments") or "{}")
                except Exception:
                    args = {}
                parts.append({"functionCall": {
                    "name": func.get("name", ""), "args": args}})
            contents.append({"role": "model", "parts": parts})
            continue
        contents.append({
            "role": "model" if role == "assistant" else "user",
            "parts": _gemini_parts(msg.get("content"))})
    declarations = []
    for tool in tool_definitions(cfg):
        func = tool.get("function") or {}
        declarations.append({
            "name": func.get("name", ""),
            "description": func.get("description", ""),
            "parameters": _gemini_schema(func.get("parameters"))})
    payload = {
        "contents": contents,
        "tools": [{"functionDeclarations": declarations}],
        "generationConfig": {
            "temperature": thinking_params(cfg)["temperature"],
            "maxOutputTokens": thinking_params(cfg)["max_tokens"],
        },
    }
    if system_parts:
        payload["systemInstruction"] = {
            "parts": [{"text": "\n".join(system_parts)}]}
    return payload


def parse_gemini_response(data):
    texts, tool_calls = [], []
    candidates = data.get("candidates") or []
    parts = []
    if candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
    for i, part in enumerate(parts):
        if "text" in part:
            texts.append(part.get("text", ""))
        elif "functionCall" in part:
            call = part.get("functionCall") or {}
            tool_calls.append({
                "id": "call_%d" % i, "type": "function",
                "function": {"name": call.get("name", ""),
                             "arguments": json.dumps(
                                 call.get("args") or {},
                                 ensure_ascii=False)}})
    message = {"role": "assistant", "content": "".join(texts)}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _call_gemini(cfg, messages):
    base = (cfg.get("base_url")
            or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    if base.endswith("/openai"):
        base = base[:-7]
    model = cfg.get("model") or "gemini-2.5-flash"
    url = "%s/models/%s:generateContent" % (base, model)
    headers = {"x-goog-api-key": _api_key_for(cfg)}
    data = _post_json(url, build_gemini_payload(cfg, messages), headers, cfg)
    usage = data.get("usageMetadata") or {}
    _record(cfg, {"prompt_tokens": usage.get("promptTokenCount", 0),
                  "completion_tokens": usage.get("candidatesTokenCount", 0)})
    if not data.get("candidates"):
        raise LLMError("大脑返回的内容看不懂：%s"
                       % json.dumps(data, ensure_ascii=False)[:500])
    return parse_gemini_response(data)



# ---------- 真流式（客户端逐字输出；工具调用照常累积） ----------
def _call_openai_stream(cfg, messages, on_delta):
    base = (cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "temperature": thinking_params(cfg)["temperature"],
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    _tools = tool_definitions(cfg)
    if _tools:
        payload["tools"] = _tools
        payload["tool_choice"] = "auto"
    headers = {}
    key = _api_key_for(cfg)
    if key:
        headers["Authorization"] = "Bearer " + key
    content_parts, tool_calls, usage = [], {}, None
    saw_chunk = False
    for data in _iter_sse_json(url, payload, headers, cfg.get("_should_cancel"), cfg):
        saw_chunk = True
        if data.get("usage"):
            usage = data["usage"]
        choices = data.get("choices") or []
        if not choices:
            # 有些兼容服务商忽略 stream 直接回完整 JSON。
            try:
                msg = choices[0]["message"]
            except Exception:
                msg = None
            if msg:
                if msg.get("content"):
                    on_delta(msg["content"])
                return msg
            continue
        delta = choices[0].get("delta") or choices[0].get("message") or {}
        think = delta.get("reasoning_content") or delta.get("reasoning") or ""
        if think:
            try:
                on_delta(think, "reasoning")
            except TypeError:
                pass
        text = delta.get("content") or ""
        if text:
            content_parts.append(text)
            on_delta(text)
        for tc in delta.get("tool_calls") or []:
            idx = tc.get("index", len(tool_calls))
            current = tool_calls.setdefault(idx, {
                "id": tc.get("id") or "call_%s" % idx,
                "type": "function",
                "function": {"name": "", "arguments": ""},
            })
            if tc.get("id"):
                current["id"] = tc["id"]
            func = tc.get("function") or {}
            if func.get("name"):
                current["function"]["name"] += func["name"]
            if func.get("arguments"):
                current["function"]["arguments"] += func["arguments"]
    if not saw_chunk:
        raise LLMError("大脑流式接口没有返回内容。")
    _record(cfg, usage)
    message = {"role": "assistant", "content": "".join(content_parts)}
    if tool_calls:
        message["tool_calls"] = [tool_calls[k] for k in sorted(tool_calls)]
    return message


def _call_anthropic_stream(cfg, messages, on_delta):
    base = (cfg.get("base_url") or "https://api.anthropic.com").rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    payload = build_anthropic_payload(cfg, messages)
    payload["stream"] = True
    headers = {"x-api-key": _api_key_for(cfg),
               "anthropic-version": "2023-06-01"}
    content_parts, blocks, usage = [], {}, {}
    saw_chunk = False
    for data in _iter_sse_json(base + "/v1/messages", payload, headers, cfg.get("_should_cancel"), cfg):
        saw_chunk = True
        kind = data.get("type")
        if kind == "message_start":
            usage.update((data.get("message") or {}).get("usage") or {})
        elif kind == "content_block_start":
            block = data.get("content_block") or {}
            blocks[data.get("index", len(blocks))] = {
                "type": block.get("type"), "id": block.get("id"),
                "name": block.get("name", ""), "text": block.get("text", ""),
                "arguments": "",
            }
            if block.get("type") == "text" and block.get("text"):
                content_parts.append(block["text"])
                on_delta(block["text"])
        elif kind == "content_block_delta":
            idx = data.get("index", 0)
            block = blocks.setdefault(idx, {"type": "text", "text": "",
                                            "arguments": ""})
            delta = data.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                block["text"] = block.get("text", "") + delta["text"]
                content_parts.append(delta["text"])
                on_delta(delta["text"])
            elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                try:
                    on_delta(delta["thinking"], "reasoning")
                except TypeError:
                    pass
            elif delta.get("type") == "input_json_delta":
                block["arguments"] = block.get("arguments", "") + \
                    str(delta.get("partial_json") or "")
        elif kind == "message_delta":
            usage.update(data.get("usage") or {})
        elif kind == "error":
            raise LLMError("大脑流式接口出错：%s" % json.dumps(
                data.get("error") or data, ensure_ascii=False)[:300])
    if not saw_chunk:
        raise LLMError("大脑流式接口没有返回内容。")
    _record(cfg, {"prompt_tokens": usage.get("input_tokens", 0),
                  "completion_tokens": usage.get("output_tokens", 0)})
    message = {"role": "assistant", "content": "".join(content_parts)}
    tool_calls = []
    for idx in sorted(blocks):
        block = blocks[idx]
        if block.get("type") == "tool_use":
            tool_calls.append({
                "id": block.get("id") or "call_%s" % idx,
                "type": "function",
                "function": {"name": block.get("name", ""),
                             "arguments": block.get("arguments") or "{}"},
            })
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _call_gemini_stream(cfg, messages, on_delta):
    base = (cfg.get("base_url")
            or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    if base.endswith("/openai"):
        base = base[:-7]
    model = cfg.get("model") or "gemini-2.5-flash"
    url = "%s/models/%s:streamGenerateContent?alt=sse" % (base, model)
    headers = {"x-goog-api-key": _api_key_for(cfg)}
    content_parts, tool_calls, usage = [], [], {}
    saw_chunk = False
    for data in _iter_sse_json(url, build_gemini_payload(cfg, messages), headers, cfg.get("_should_cancel"), cfg):
        saw_chunk = True
        usage = data.get("usageMetadata") or usage
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts")
                 if candidates else []) or []
        for part in parts:
            if part.get("text") and part.get("thought"):
                try:
                    on_delta(part["text"], "reasoning")
                except TypeError:
                    pass
            elif part.get("text"):
                content_parts.append(part["text"])
                on_delta(part["text"])
            elif part.get("functionCall"):
                call = part["functionCall"] or {}
                tool_calls.append({
                    "id": "call_%d" % len(tool_calls), "type": "function",
                    "function": {"name": call.get("name", ""),
                                 "arguments": json.dumps(
                                     call.get("args") or {},
                                     ensure_ascii=False)}})
    if not saw_chunk:
        raise LLMError("大脑流式接口没有返回内容。")
    _record(cfg, {"prompt_tokens": usage.get("promptTokenCount", 0),
                  "completion_tokens": usage.get("candidatesTokenCount", 0)})
    message = {"role": "assistant", "content": "".join(content_parts)}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _call_once_stream(cfg, messages, on_delta):
    protocol = provider_protocol(cfg)
    if protocol == "anthropic":
        return _call_anthropic_stream(cfg, messages, on_delta)
    if protocol == "gemini":
        return _call_gemini_stream(cfg, messages, on_delta)
    if protocol == "cloud":
        return _call_once(cfg, messages)
    return _call_openai_stream(cfg, messages, on_delta)


def _call_once(cfg, messages):
    protocol = provider_protocol(cfg)
    if protocol == "anthropic":
        return _call_anthropic(cfg, messages)
    if protocol == "gemini":
        return _call_gemini(cfg, messages)
    if protocol == "cloud":
        from .config import provider_by_id
        prov = provider_by_id(cfg.get("provider") or "")
        raise LLMError(
            "%s 需要云厂商的签名/OAuth 凭证，原生直连还没内置。"
            "解决办法：改用它的 OpenAI 兼容网关（如 OpenRouter），"
            "或在 setup 里选「OpenAI 兼容自定义」填兼容端点。"
            % (prov.get("label") or cfg.get("provider")))
    return _call_openai(cfg, messages)


def _models_data():
    from .config import DATA_DIR, load_json
    return load_json(DATA_DIR / "models.json", {"fallbacks": [], "aliases": {}})


def resolve_model_name(name):
    """别名解析：models aliases set 快 deepseek-chat 后，model=快 也能用。"""
    aliases = _models_data().get("aliases") or {}
    return aliases.get(name, name)


def _fallback_configs(cfg):
    """备用链：每项可以是「模型名」或「服务商id:模型名」（可跨服务商）。

    跨服务商时 Key 优先用该服务商的环境变量，没有才沿用主 Key
    （同一把聚合 Key 如 OpenRouter 时方便）。"""
    from .config import provider_by_id, provider_env_key
    out = []
    for item in _models_data().get("fallbacks") or []:
        item = str(item).strip()
        if not item:
            continue
        alt = dict(cfg)
        if ":" in item and not item.startswith("http"):
            pid, model = item.split(":", 1)
            prov = provider_by_id(pid)
            if prov["id"] == pid:
                alt["provider"] = pid
                if prov["base_url"]:
                    alt["base_url"] = prov["base_url"]
                env_key = provider_env_key(prov)
                if env_key:
                    alt["api_key"] = env_key
                alt["model"] = resolve_model_name(model)
                out.append(alt)
                continue
        alt["model"] = resolve_model_name(item)
        out.append(alt)
    return out


def call_llm(cfg, messages):
    """主模型失败时按备用链逐个切换（fallbacks），全部失败才报错。"""
    primary = dict(cfg)
    primary["model"] = resolve_model_name(cfg.get("model") or "")
    if not primary.get("api_key"):
        primary["api_key"] = _api_key_for(primary)
    from .config import MODEL_MAX_ATTEMPTS
    chain = ([primary] + _fallback_configs(cfg))[:MODEL_MAX_ATTEMPTS]
    last_error = None
    for attempt in chain:
        _check_cancel(attempt)
        try:
            return _call_once(attempt, messages)
        except LLMCancelled:
            raise
        except LLMError as e:
            last_error = e
            continue
    if len(chain) > 1:
        raise LLMError("主模型和 %d 个备用模型都失败了。最后的错误：%s"
                       % (len(chain) - 1, last_error))
    raise last_error


def call_llm_stream(cfg, messages, on_delta):
    """真流式调用：on_delta(text) 逐段回调；备用链只在尚未输出时切换。"""
    primary = dict(cfg)
    primary["model"] = resolve_model_name(cfg.get("model") or "")
    if not primary.get("api_key"):
        primary["api_key"] = _api_key_for(primary)
    from .config import MODEL_MAX_ATTEMPTS
    chain = ([primary] + _fallback_configs(cfg))[:MODEL_MAX_ATTEMPTS]
    last_error = None
    for attempt in chain:
        emitted = {"value": False}

        def _emit(text, kind="content", _emitted=emitted):
            if text:
                if kind != "reasoning":
                    _emitted["value"] = True
                try:
                    on_delta(text, kind)
                except TypeError:
                    if kind != "reasoning":
                        on_delta(text)

        _check_cancel(attempt)
        try:
            return _call_once_stream(attempt, messages, _emit)
        except LLMCancelled:
            raise
        except LLMError as e:
            last_error = e
            if emitted["value"]:
                raise
            continue
    if len(chain) > 1:
        raise LLMError("主模型和 %d 个备用模型都失败了。最后的错误：%s"
                       % (len(chain) - 1, last_error))
    raise last_error
