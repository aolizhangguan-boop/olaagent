# -*- coding: utf-8 -*-
"""汇率换算插件：内置静态参考汇率离线可用，可选免费接口查实时汇率。

内置汇率是约数（以 1 美元为基准，约 2025 年水平），只适合日常估算，
不是实时汇率，不能用于交易或结算。live=true 时尝试 Frankfurter
免费接口（无需 Key），失败自动回退内置汇率并注明。
"""
import json
import urllib.request

TOOLS = [{
    "name": "currency_convert",
    "description": "货币换算，如 100 美元换人民币；默认内置参考汇率（非实时），live=true 尝试免费接口查实时汇率",
    "parameters": {"type": "object",
                   "properties": {"amount": {"type": "number"},
                                  "from": {"type": "string"},
                                  "to": {"type": "string"},
                                  "live": {"type": "boolean"}},
                   "required": ["amount", "from", "to"]},
}]

# 1 美元 = 多少该货币（静态参考值，非实时）
RATES = {"USD": 1.0, "CNY": 7.20, "EUR": 0.92, "GBP": 0.79, "JPY": 155.0,
         "HKD": 7.80, "TWD": 32.5, "KRW": 1380.0, "AUD": 1.52, "CAD": 1.36,
         "SGD": 1.34, "THB": 35.5, "VND": 25400.0, "INR": 84.0, "CHF": 0.88,
         "NZD": 1.67, "MYR": 4.70, "PHP": 58.0, "IDR": 15800.0, "RUB": 90.0,
         "AED": 3.67}
NAMES = {"USD": "美元", "CNY": "人民币", "EUR": "欧元", "GBP": "英镑",
         "JPY": "日元", "HKD": "港币", "TWD": "台币", "KRW": "韩元",
         "AUD": "澳元", "CAD": "加元", "SGD": "新加坡元", "THB": "泰铢",
         "VND": "越南盾", "INR": "印度卢比", "CHF": "瑞士法郎",
         "NZD": "新西兰元", "MYR": "马来西亚林吉特", "PHP": "菲律宾比索",
         "IDR": "印尼盾", "RUB": "卢布", "AED": "阿联酋迪拉姆"}
ALIASES = {"美元": "USD", "人民币": "CNY", "元": "CNY", "欧元": "EUR",
           "英镑": "GBP", "日元": "JPY", "港币": "HKD", "港元": "HKD",
           "台币": "TWD", "新台币": "TWD", "韩元": "KRW", "澳元": "AUD",
           "澳大利亚元": "AUD", "加元": "CAD", "加拿大元": "CAD",
           "新加坡元": "SGD", "新币": "SGD", "泰铢": "THB",
           "越南盾": "VND", "卢比": "INR", "印度卢比": "INR",
           "瑞士法郎": "CHF", "新西兰元": "NZD", "林吉特": "MYR",
           "马币": "MYR", "比索": "PHP", "印尼盾": "IDR", "卢布": "RUB",
           "迪拉姆": "AED", "RMB": "CNY"}


def _code(value):
    text = str(value or "").strip()
    if text in ALIASES:
        return ALIASES[text]
    code = text.upper()
    return code if code in RATES else None


def _live_rates():
    req = urllib.request.Request(
        "https://api.frankfurter.app/latest?from=USD",
        headers={"User-Agent": "OlaAgent/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rates = dict(RATES)
    for code, value in (data.get("rates") or {}).items():
        if code in rates and isinstance(value, (int, float)) and value > 0:
            rates[code] = float(value)
    rates["USD"] = 1.0
    return rates, data.get("date", "")


def currency_convert(args, ctx):
    try:
        amount = float(args.get("amount"))
    except (TypeError, ValueError):
        return "请给我要换算的金额（数字）。"
    src = _code(args.get("from"))
    dst = _code(args.get("to"))
    if src is None or dst is None:
        known = "、".join("%s(%s)" % (NAMES[c], c) for c in sorted(RATES))
        return "不认识这个货币。支持：%s" % known
    rates = RATES
    note = "内置参考汇率（非实时，仅供估算）"
    if args.get("live"):
        try:
            rates, date = _live_rates()
            note = "实时汇率（Frankfurter 免费接口，%s）" % (date or "今日")
            if src not in ("USD",) and rates[src] == RATES[src] and src in ("TWD", "VND", "AED", "RUB"):
                note += "；%s 接口不支持，该货币仍用内置参考值" % NAMES[src]
            if dst not in ("USD",) and rates[dst] == RATES[dst] and dst in ("TWD", "VND", "AED", "RUB"):
                note += "；%s 接口不支持，该货币仍用内置参考值" % NAMES[dst]
        except Exception as e:
            note = "联网查实时汇率失败（%s），已回退内置参考汇率（非实时）" % e
    result = amount / rates[src] * rates[dst]
    rate = rates[dst] / rates[src]
    return "%g %s（%s）≈ %s %s（%s），汇率 1 %s ≈ %g %s。%s。" % (
        amount, NAMES[src], src,
        format(round(result, 2), ",.2f"), NAMES[dst], dst,
        src, round(rate, 6), dst, note)


def call_tool(name, args, ctx):
    if name == "currency_convert":
        return currency_convert(args, ctx)
    return "未知工具：%s" % name
