# -*- coding: utf-8 -*-
"""大脑调用：向 OpenAI 兼容接口（DeepSeek/通义/Kimi/智谱/Ollama 等）发请求，
带工具定义，返回大脑的回复消息。出错时抛 LLMError（中文说明）。
"""
import json
import urllib.error
import urllib.request

from ..tools.registry import tool_definitions
from .errors import friendly_http, friendly_network


class LLMError(Exception):
    pass


def _call_once(cfg, messages):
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
        raise LLMError(friendly_http(e.code) + ("（原始信息：%s）" % body[:200] if body else ""))
    except urllib.error.URLError as e:
        raise LLMError(friendly_network(e.reason))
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


def _models_data():
    from .config import DATA_DIR, load_json
    return load_json(DATA_DIR / "models.json", {"fallbacks": [], "aliases": {}})


def resolve_model_name(name):
    """别名解析：models aliases set 快 deepseek-chat 后，model=快 也能用。"""
    aliases = _models_data().get("aliases") or {}
    return aliases.get(name, name)


def _fallback_configs(cfg):
    """备用链：每项可以是「模型名」或「服务商id:模型名」。"""
    from .config import provider_by_id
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
