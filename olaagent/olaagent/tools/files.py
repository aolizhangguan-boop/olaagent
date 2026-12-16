# -*- coding: utf-8 -*-
"""文件工具：只能在 workspace 沙箱里列/读/写，防路径穿越。"""
from ..core.config import WORKSPACE


def sandbox_path(rel):
    """把相对路径解析进 workspace 沙箱，防路径穿越。返回 Path 或 None。"""
    if rel is None or str(rel).strip() == "":
        rel = "."
    rel = str(rel).replace("\\", "/")
    candidate = (WORKSPACE / rel).resolve()
    root = WORKSPACE.resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


BLOCKED = "已拦截：这个路径在智能体的 workspace 文件夹之外，出于安全不能访问。"


def tool_list_files(args):
    p = sandbox_path(args.get("path", "."))
    if p is None:
        return BLOCKED
    if not p.exists():
        return "文件夹不存在：%s" % args.get("path", ".")
    if p.is_file():
        return "这是一个文件：%s（%d 字节）" % (p.name, p.stat().st_size)
    items = []
    for child in sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower())):
        kind = "文件夹" if child.is_dir() else "文件"
        size = "" if child.is_dir() else "，%d 字节" % child.stat().st_size
        items.append("- [%s] %s%s" % (kind, child.name, size))
    return "\n".join(items) if items else "（空文件夹）"


def tool_read_file(args):
    p = sandbox_path(args.get("path", ""))
    if p is None:
        return BLOCKED
    if not p.exists() or not p.is_file():
        return "文件不存在：%s" % args.get("path", "")
    data = p.read_bytes()[:200000]
    return data.decode("utf-8", errors="replace")


def tool_write_file(args):
    p = sandbox_path(args.get("path", ""))
    if p is None:
        return BLOCKED
    content = str(args.get("content", ""))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return "已写入文件 %s（%d 个字符）" % (args.get("path", ""), len(content))
