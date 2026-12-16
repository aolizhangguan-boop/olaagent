# -*- coding: utf-8 -*-
"""密码生成插件：用 secrets 安全随机数生成强密码，纯本地不联网。"""
import math
import secrets
import string

TOOLS = [{
    "name": "password_generate",
    "description": "生成安全随机密码，可选长度/符号/易读模式/个数，并估算强度",
    "parameters": {"type": "object",
                   "properties": {"length": {"type": "number"},
                                  "symbols": {"type": "boolean"},
                                  "readable": {"type": "boolean"},
                                  "count": {"type": "number"}},
                   "required": []},
}]

SYMBOLS = "!@#$%^&*()-_=+[]{};:,.<>?"
# 易读模式去掉易混淆字符（0/O、1/l/I），辅音元音交替好读
CONSONANTS = "bcdfghjkmnpqrstvwxz"
VOWELS = "aeiou"


def _clamp(value, default, low, high):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _one(length, symbols, readable):
    if readable:
        tail = 2 if symbols else 1  # 末尾数字(+符号)
        core_len = max(2, length - tail)
        chars = []
        for i in range(core_len):
            pool = CONSONANTS if i % 2 == 0 else VOWELS
            chars.append(secrets.choice(pool))
        if chars:
            chars[0] = chars[0].upper()
        pwd = "".join(chars) + secrets.choice(string.digits)
        if symbols:
            pwd += secrets.choice(SYMBOLS)
        pool_size = (len(CONSONANTS) + len(VOWELS)) / 2
        entropy = core_len * math.log2(pool_size) + math.log2(10)
        if symbols:
            entropy += math.log2(len(SYMBOLS))
        return pwd, entropy
    classes = [string.ascii_lowercase, string.ascii_uppercase, string.digits]
    if symbols:
        classes.append(SYMBOLS)
    pool = "".join(classes)
    while True:  # 保证每类字符至少出现一个
        pwd = "".join(secrets.choice(pool) for _ in range(length))
        if all(any(c in cls for c in pwd) for cls in classes):
            break
    return pwd, length * math.log2(len(pool))


def password_generate(args, ctx):
    length = _clamp(args.get("length"), 16, 4, 128)
    count = _clamp(args.get("count"), 1, 1, 20)
    symbols = args.get("symbols", True) is not False
    readable = bool(args.get("readable"))
    lines = []
    entropy = 0
    for _ in range(count):
        pwd, entropy = _one(length, symbols, readable)
        lines.append(pwd)
    level = ("很强" if entropy >= 100 else "强" if entropy >= 75
             else "中等" if entropy >= 50 else "偏弱，建议加长")
    mode = "易读模式" if readable else ("含符号" if symbols else "不含符号")
    return ("生成 %d 个密码（长度 %d，%s，估算强度约 %d 位熵，%s）：\n%s\n"
            "提醒：每个账号用不同密码，存进密码管理器，不要发给别人或截图保存。"
            % (count, length, mode, round(entropy), level, "\n".join(lines)))


def call_tool(name, args, ctx):
    if name == "password_generate":
        return password_generate(args, ctx)
    return "未知工具：%s" % name
