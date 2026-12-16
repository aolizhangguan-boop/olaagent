# -*- coding: utf-8 -*-
"""用量统计：每次大脑调用记录 token/模型/估算费用到 data/usage.json。

费用是按公开价目粗估（人民币/百万 token），只作参考，不是账单。
"""
import time

from .config import DATA_DIR, load_json, save_json

USAGE_FILE = DATA_DIR / "usage.json"

# 粗估价目（元/百万 token，输入/输出），未知模型按 2/8 估
PRICES = {
    "deepseek-chat": (2.0, 8.0),
    "deepseek-reasoner": (4.0, 16.0),
    "qwen-plus": (0.8, 2.0),
    "qwen-max": (2.4, 9.6),
    "qwen-turbo": (0.3, 0.6),
    "moonshot-v1-8k": (12.0, 12.0),
    "moonshot-v1-32k": (24.0, 24.0),
    "glm-4-flash": (0.0, 0.0),
    "glm-4-plus": (50.0, 50.0),
    "glm-4-air": (0.5, 0.5),
    "glm-4.5": (0.8, 2.0),
    "qwen3-coder-plus": (4.0, 16.0),
    "kimi-k2-0711-preview": (4.0, 16.0),
    "gpt-4o-mini": (1.1, 4.3),
    "gpt-4o": (18.0, 72.0),
    "gpt-4.1-mini": (2.9, 11.5),
    "claude-sonnet-4-5": (21.6, 108.0),
    "claude-3-5-haiku-latest": (5.8, 28.8),
    "gemini-2.5-flash": (2.2, 18.0),
    "gemini-2.5-pro": (9.0, 72.0),
    "deepseek-ai/DeepSeek-V3": (2.0, 8.0),
    "Qwen/Qwen2.5-72B-Instruct": (4.1, 4.1),
    "doubao-1-5-pro-32k-250115": (0.8, 2.0),
    "doubao-1-5-lite-32k-250115": (0.3, 0.6),
    "ernie-4.5-turbo-128k": (0.8, 3.2),
    "ernie-4.0-8k": (4.0, 12.0),
}


def _registry_prices():
    """注册表里各服务商默认模型的粗估价（元/百万 token）。"""
    try:
        from .config import PROVIDERS
        out = {}
        for prov in PROVIDERS:
            price = prov.get("price_cny_per_1m")
            if price and len(price) == 2:
                for model in prov.get("models") or []:
                    out.setdefault(model, (float(price[0]), float(price[1])))
        return out
    except Exception:
        return {}


def estimate_cost(model, prompt_tokens, completion_tokens):
    price_in, price_out = PRICES.get(model) or _registry_prices().get(
        model, (2.0, 8.0))
    return round(prompt_tokens / 1e6 * price_in
                 + completion_tokens / 1e6 * price_out, 6)


def record_usage(cfg, usage):
    if not isinstance(usage, dict):
        return None
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or (prompt + completion))
    if not total:
        return None
    entry = {
        "ts": time.time(),
        "provider": cfg.get("provider", ""),
        "model": cfg.get("model", ""),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "est_cost_cny": estimate_cost(cfg.get("model", ""), prompt, completion),
    }
    data = load_json(USAGE_FILE, {"entries": []})
    data.setdefault("entries", []).append(entry)
    data["entries"] = data["entries"][-2000:]
    save_json(USAGE_FILE, data)
    return entry


def usage_summary():
    data = load_json(USAGE_FILE, {"entries": []})
    entries = data.get("entries") or []
    by_model = {}
    for e in entries:
        m = by_model.setdefault(e.get("model", ""), {
            "calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "total_tokens": 0, "est_cost_cny": 0.0})
        m["calls"] += 1
        m["prompt_tokens"] += e.get("prompt_tokens", 0)
        m["completion_tokens"] += e.get("completion_tokens", 0)
        m["total_tokens"] += e.get("total_tokens", 0)
        m["est_cost_cny"] = round(
            m["est_cost_cny"] + e.get("est_cost_cny", 0), 6)
    return {
        "calls": len(entries),
        "prompt_tokens": sum(e.get("prompt_tokens", 0) for e in entries),
        "completion_tokens": sum(e.get("completion_tokens", 0)
                                 for e in entries),
        "total_tokens": sum(e.get("total_tokens", 0) for e in entries),
        "est_cost_cny": round(sum(e.get("est_cost_cny", 0)
                                  for e in entries), 6),
        "by_model": by_model,
        "recent": entries[-10:],
        "daily": _daily_series(entries),
    }


def _daily_series(entries, days=7):
    """近 N 天每天 token/费用，给仪表盘画图。"""
    import datetime
    today = datetime.date.today()
    buckets = {}
    for i in range(days - 1, -1, -1):
        day = today - datetime.timedelta(days=i)
        buckets[day.isoformat()] = {"date": day.isoformat(), "calls": 0,
                                    "total_tokens": 0, "est_cost_cny": 0.0}
    for e in entries:
        try:
            day = datetime.date.fromtimestamp(e.get("ts", 0)).isoformat()
        except Exception:
            continue
        if day in buckets:
            b = buckets[day]
            b["calls"] += 1
            b["total_tokens"] += e.get("total_tokens", 0)
            b["est_cost_cny"] = round(b["est_cost_cny"] + e.get("est_cost_cny", 0), 6)
    return list(buckets.values())
