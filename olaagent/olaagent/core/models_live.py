# -*- coding: utf-8 -*-
"""真实模型列表检测：用什么服务商就问它自己有什么模型，不写死。

- OpenAI 兼容：GET {base}/v1/models（base 已带 /v1 则 {base}/models），Bearer Key。
- Claude（anthropic）：GET {base}/v1/models，x-api-key + anthropic-version。
- Gemini：GET {base}/models?key=...，只留支持 generateContent 的。
- Ollama：GET {host}/api/tags（本地已装模型）。
拉不到（断网/接口不支持）才回退 providers.json 预置清单并标注 source=preset；
Key 无效（401/403）明确标 key_invalid，引导用户重填（不带空格）。
结果缓存到 data/models-cache.json（6 小时），refresh=True 强制重拉。
"""
import hashlib
import json
import re
import time
import urllib.error
import urllib.request

from .config import DATA_DIR, load_json, provider_by_id, save_json

CACHE_TTL = 6 * 3600


def clean_key(key):
    """Key 里混进的空格/换行全去掉（复制粘贴最常见的坑）。"""
    return re.sub(r"\s+", "", str(key or ""))


def _cache_key(provider_id, base_url, api_key):
    raw = "%s|%s|%s" % (provider_id, base_url,
                         hashlib.sha256(clean_key(api_key).encode()).hexdigest()[:12])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _models_url(protocol, base_url, api_key):
    base = (base_url or "").rstrip("/")
    if protocol == "ollama":
        host = base[:-3] if base.endswith("/v1") else base
        return host + "/api/tags", {}
    if protocol == "anthropic":
        url = base + "/models" if base.endswith("/v1") else base + "/v1/models"
        return url, {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    if protocol == "gemini":
        return base + "/models?key=" + api_key, {}
    url = base + "/models" if base.endswith("/v1") else base + "/v1/models"
    headers = {"Authorization": "Bearer " + api_key} if api_key else {}
    return url, headers


def _parse_models(protocol, data):
    models = []
    if protocol == "ollama":
        for item in (data or {}).get("models") or []:
            name = item.get("name") or item.get("model")
            if name:
                models.append(name)
        return models
    if protocol == "gemini":
        for item in (data or {}).get("models") or []:
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            name = str(item.get("name") or "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            if name:
                models.append(name)
        return models
    for item in (data or {}).get("data") or []:
        name = item.get("id") if isinstance(item, dict) else str(item)
        if name:
            models.append(name)
    return models


def fetch_live_models(provider_id, base_url="", api_key="", refresh=False,
                      timeout=12, opener=None):
    """返回 {ok, provider, models, source: live|cache|preset,
    key_invalid, error}。opener 供测试注入 mock。"""
    prov = provider_by_id(provider_id)
    pid = prov["id"]
    base = (base_url or prov.get("base_url") or "").strip()
    key = clean_key(api_key)
    preset = list(prov.get("models") or [])
    result = {"ok": False, "provider": pid, "provider_label": prov.get("label", pid),
              "models": preset, "source": "preset", "key_invalid": False,
              "error": ""}
    if prov.get("need_key") and not key:
        result["error"] = "还没填 %s 的 API Key，填好后我去问它真实有什么模型。" % prov.get("label", pid)
        return result
    if not base:
        result["error"] = "接口地址是空的，填好接口地址再检测模型。"
        return result
    cache_file = DATA_DIR / "models-cache.json"
    cache = load_json(cache_file, {})
    if not isinstance(cache, dict):
        cache = {}
    ck = _cache_key(pid, base, key)
    if not refresh:
        hit = cache.get(ck) or {}
        if hit.get("models") and time.time() - hit.get("at", 0) < CACHE_TTL:
            result.update(ok=True, models=list(hit["models"]), source="cache")
            return result
    protocol = prov.get("protocol") or "openai"
    url, headers = _models_url(protocol, base, key)
    headers = dict(headers, **{"User-Agent": "olaagent/1.0",
                               "Accept": "application/json"})
    try:
        req = urllib.request.Request(url, headers=headers)
        open_fn = opener or urllib.request.urlopen
        with open_fn(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            result["key_invalid"] = True
            result["error"] = (
                "%s 说这个 Key 无效（HTTP %s）。请重新复制一遍 Key 粘贴，"
                "注意不要带空格、不要漏字符，确认是这个服务商的 Key。"
                % (prov.get("label", pid), e.code))
        else:
            result["error"] = "检测模型失败（HTTP %s），先用预置清单。" % e.code
        return result
    except Exception as e:
        result["error"] = "连不上 %s 检测模型（%s），先用预置清单。" % (
            prov.get("label", pid), getattr(e, "reason", e))
        return result
    models = _parse_models(protocol, data)
    if not models:
        result["error"] = "%s 没返回模型列表，先用预置清单。" % prov.get("label", pid)
        return result
    # 当前/默认模型排前面，其余保持服务商返回顺序
    default = prov.get("default_model") or ""
    if default in models:
        models.remove(default)
        models.insert(0, default)
    cache[ck] = {"provider": pid, "models": models, "at": int(time.time())}
    try:
        save_json(cache_file, cache)
    except Exception:
        pass
    result.update(ok=True, models=models, source="live", error="")
    return result


def validate_api_key(provider_id, base_url="", api_key="", opener=None):
    """保存前真验证：返回 (状态, 说明)。
    状态 ok=可用 / invalid=Key 无效必须重填 / unknown=连不上无法判断。"""
    prov = provider_by_id(provider_id)
    if not prov.get("need_key"):
        return "ok", ""
    if not clean_key(api_key):
        return "invalid", "API Key 是空的，请粘贴 %s 的 Key（不要带空格）。" % prov.get("label")
    got = fetch_live_models(provider_id, base_url, api_key, refresh=True,
                            opener=opener)
    if got["key_invalid"]:
        return "invalid", got["error"]
    if got["ok"]:
        return "ok", "Key 验证通过，检测到 %d 个模型。" % len(got["models"])
    return "unknown", got["error"]
