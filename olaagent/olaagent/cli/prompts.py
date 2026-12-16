# -*- coding: utf-8 -*-
"""终端提问小工具：普通输入、掩码输入、数字菜单。"""
import getpass
import sys


def _ask(prompt):
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _ask_secret(prompt):
    # 真终端里掩码输入；管道/脚本输入时退回普通读取，方便自动化
    if sys.stdin is not None and sys.stdin.isatty():
        try:
            return getpass.getpass(prompt).strip()
        except Exception:
            pass
    return _ask(prompt)


def _choose(title, labels, default=1):
    """数字菜单，输错重选，回车用默认。返回 0 起的下标。"""
    print(title)
    for i, label in enumerate(labels, 1):
        mark = "（默认）" if i == default else ""
        print("  %d. %s%s" % (i, label, mark))
    while True:
        raw = _ask("请输入数字（回车选 %d）：" % default)
        if raw == "":
            return default - 1
        if raw.isdigit() and 1 <= int(raw) <= len(labels):
            return int(raw) - 1
        print("  没看懂，请输入 1 到 %d 之间的数字。" % len(labels))
