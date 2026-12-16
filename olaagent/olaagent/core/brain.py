# -*- coding: utf-8 -*-
"""大脑调用：按服务商协议发请求，统一返回 OpenAI 风格消息。

协议：openai/ollama 走 /chat/completions；anthropic 走原生
/v1/messages；gemini 走原生 :generateContent；cloud（Bedrock/Vertex）
需云厂商签名/OAuth，原生直连未内置，给出诚实中文说明。
出错时抛 LLMError（中文说明）。主模型失败按备用链切换（可跨服务商）。
"""
import json
import os
import urllib.error
import urllib.request

from ..tools.registry import tool_definitions
from .errors import friendly_http, friendly_network


class LLMError(Exception):
    pass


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


def _post_json(url, payload, headers):
    headers = dict(headers)
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(friendly_http(e.code)
                       + ("（原始信息：%s）" % body[:200] if body else ""))
    except urllib.error.URLError as e:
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


# ---------- OpenAI 兼容（含 Ollama /v1） ----------
def _call_openai(cfg, messages):
    base = (cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "tools": tool_definitions(cfg),
        "tool_choice": "auto",
        "temperature": 0.7,
    }
    headers = {}
    key = _api_key_for(cfg)
    if key:
        headers["Authorization"] = "Bearer " + key
    data = _post_json(url, payload, headers)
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
    payload = {
        "model": cfg.get("model") or "claude-sonnet-4-5",
        "max_tokens": 4096,
        "messages": converted,
        "tools": tools,
        "temperature": 0.7,
    }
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
    data = _post_json(url, build_anthropic_payload(cfg, messages), headers)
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
        "generationConfig": {"temperature": 0.7},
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
    data = _post_json(url, build_gemini_payload(cfg, messages), headers)
    usage = data.get("usageMetadata") or {}
    _record(cfg, {"prompt_tokens": usage.get("promptTokenCount", 0),
                  "completion_tokens": usage.get("candidatesTokenCount", 0)})
    if not data.get("candidates"):
        raise LLMError("大脑返回的内容看不懂：%s"
                       % json.dumps(data, ensure_ascii=False)[:500])
    return parse_gemini_response(data)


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
    chain = [primary] + _fallback_configs(cfg)
    last_error = None
    for attempt in chain:
        try:
            return _call_once(attempt, messages)
        except LLMError as e:
            last_error = e
            continue
    if len(chain) > 1:
        raise LLMError("主模型和 %d 个备用模型都失败了。最后的错误：%s"
                       % (len(chain) - 1, last_error))
    raise last_error
