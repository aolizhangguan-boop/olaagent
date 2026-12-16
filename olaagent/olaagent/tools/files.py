# -*- coding: utf-8 -*-
"""文件工具：能操作主人整台电脑的文件（按 file_access 权限模式）。

权限模式（config 的 file_access，setup 向导/仪表盘「电脑」页可改）：
- sandbox：只能碰 workspace 文件夹（最保守）；
- home：用户目录以内（桌面/文档/下载…），默认；
- full：全盘任意位置。
任何模式下，写入/删除系统目录（Windows、System32、Program Files、
/etc、/usr 等）和 olaagent 自己的 config.json 都拦截并说明原因。

路径写法（大脑和主人都能用）：
- 相对路径（hello.txt、notes/a.md）→ workspace 里（兼容旧版）；
- 中文/英文别名：桌面/奥拉、Desktop/奥拉、文档、下载、主页、~；
- 绝对路径：C:\\Users\\ola\\Desktop\\奥拉、/home/ola/Desktop、任意盘符。
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..core.config import (APP_HOME, USER_HOME, WORKSPACE, file_access_mode,
                           load_config)

# 别名 → 用户目录下的真实文件夹名（Windows/macOS/Linux 通用名）
_ALIASES = {
    "桌面": "Desktop", "desktop": "Desktop",
    "文档": "Documents", "documents": "Documents", "我的文档": "Documents",
    "下载": "Downloads", "downloads": "Downloads",
    "图片": "Pictures", "pictures": "Pictures",
    "音乐": "Music", "music": "Music",
    "视频": "Videos", "videos": "Videos", "movies": "Movies",
    "主页": "", "主目录": "", "home": "", "~": "",
    "workspace": None,  # 特殊：智能体自己的 workspace
}

# 系统目录：写入/删除/移入永远拦截（读取按权限模式走）。
_PROTECTED_WRITE = [
    r"^[a-z]:/windows(/|$)", r"^[a-z]:/program files( \(x86\))?(/|$)",
    r"^[a-z]:/programdata(/|$)", r"^[a-z]:/system volume information(/|$)",
    r"^/(etc|usr|bin|sbin|boot|sys|proc|dev|system|library)(/|$)",
    r"^/applications(/|$)",
]
# 主人自己的敏感目录：写入/删除拦截（防误删密钥），读取也拦截私钥文件。
_SENSITIVE_DIRS = (".ssh", ".aws", ".gnupg")
_PRIVATE_KEY_NAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"}


def _norm(p):
    return str(p).replace("\\", "/").rstrip("/").lower()


def _is_within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except Exception:
        return False


def _protected_reason(path, write):
    """系统目录/敏感位置拦截原因；不拦截返回空字符串。"""
    text = _norm(path)
    if write and any(re.search(p, text) for p in _PROTECTED_WRITE):
        return ("已拦截：%s 是系统目录，往里面写/删东西可能弄坏电脑，"
                "我不能动它。换个位置（比如桌面或文档）我就帮你弄。" % path)
    parts = [seg for seg in text.split("/") if seg]
    if any(seg in _SENSITIVE_DIRS for seg in parts):
        if write:
            return ("已拦截：%s 里放着你的密钥，我不能改动或删除里面的东西。"
                    % path)
        if Path(path).name.lower() in _PRIVATE_KEY_NAMES:
            return "已拦截：这是私钥文件，出于安全我不能读取它。"
    try:
        if Path(path).resolve() == (APP_HOME / "config.json").resolve():
            return ("已拦截：config.json 里存着你的 API Key，"
                    "不能用文件工具读写。改配置请用设置页或 olaagent config。")
    except Exception:
        pass
    return ""


def resolve_path(raw, write=False, cfg=None):
    """把大脑给的路径解析成真实 Path，并按权限模式把关。

    返回 (Path, "") 或 (None, 拦截说明)。
    """
    cfg = cfg if cfg is not None else load_config()
    mode = file_access_mode(cfg)
    text = "" if raw is None else str(raw).strip()
    if not text:
        text = "."
    # 环境变量展开（%USERPROFILE% / $HOME），再统一斜杠
    expanded = os.path.expandvars(text)
    slashed = expanded.replace("\\", "/")

    candidate = None
    explicit_outside = False  # 是否明确指向 workspace 之外（别名/绝对路径）
    first, _, rest = slashed.partition("/")
    alias_key = first.lower()
    if slashed in ("~",) or slashed.startswith("~/"):
        candidate = USER_HOME / slashed[2:] if len(slashed) > 1 else USER_HOME
        explicit_outside = True
    elif alias_key in _ALIASES and (rest or slashed.lower() in _ALIASES):
        target = _ALIASES[alias_key]
        if target is None:
            candidate = WORKSPACE / rest if rest else WORKSPACE
        else:
            base = USER_HOME / target if target else USER_HOME
            candidate = base / rest if rest else base
            explicit_outside = True
    elif re.match(r"^[a-zA-Z]:/", slashed) or slashed.startswith("//"):
        if not sys.platform.startswith("win"):
            # 非 Windows 上也先按 Windows 路径规则把关（系统目录照样拦）
            reason = _protected_reason(slashed, write)
            if reason:
                return None, reason
            return None, ("这是 Windows 路径（%s），当前电脑不是 Windows，"
                          "没法操作它。给我这台电脑上的路径就行。" % slashed)
        candidate = Path(slashed)  # Windows 盘符 / UNC
        explicit_outside = True
    elif Path(slashed).is_absolute():
        candidate = Path(slashed)
        explicit_outside = True
    else:
        # 相对路径：一律在 workspace 里（兼容旧版，防 ../ 穿越）
        candidate = WORKSPACE / slashed

    try:
        resolved = candidate.resolve()
    except Exception:
        resolved = Path(os.path.abspath(str(candidate)))

    if not explicit_outside:
        if not _is_within(resolved, WORKSPACE):
            return None, ("已拦截：相对路径只能在 workspace 里，"
                          "想操作桌面等位置请写「桌面/名字」或完整路径。")
    elif mode == "sandbox" and not _is_within(resolved, WORKSPACE):
        return None, ("已拦截：当前文件权限是「只在 workspace 里」，"
                      "不能访问 %s。想让我操作桌面等位置，"
                      "在仪表盘「电脑」页把权限改成「我的用户目录」，"
                      "或运行 olaagent config set file_access=home。" % resolved)
    elif mode == "home" and not (_is_within(resolved, USER_HOME)
                                  or _is_within(resolved, WORKSPACE)):
        return None, ("已拦截：当前文件权限是「我的用户目录」，"
                      "%s 在你的用户目录之外。确实要操作全盘，"
                      "在仪表盘「电脑」页把权限改成「全盘」，"
                      "或运行 olaagent config set file_access=full。" % resolved)

    reason = _protected_reason(resolved, write)
    if reason:
        return None, reason
    return resolved, ""


def sandbox_path(rel):
    """旧接口保留：相对路径解析进 workspace，越界返回 None。"""
    p, _ = resolve_path(rel, write=False, cfg={"file_access": "sandbox"})
    return p


BLOCKED = "已拦截：这个路径在智能体的 workspace 文件夹之外，出于安全不能访问。"


def _log(tool, summary, ok=True):
    try:
        from ..core.activity import log_computer_action
        log_computer_action(tool, summary, ok)
    except Exception:
        pass


def _fmt_size(n):
    for unit in ("字节", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%s %s" % (round(n, 1) if unit != "字节" else n, unit)
        n = n / 1024.0
    return "%s GB" % round(n, 1)


def tool_list_files(args, cfg=None):
    p, err = resolve_path(args.get("path", "."), cfg=cfg)
    if p is None:
        return err
    if not p.exists():
        return "文件夹不存在：%s" % p
    if p.is_file():
        return "这是一个文件：%s（%s）" % (p, _fmt_size(p.stat().st_size))
    items = []
    try:
        children = sorted(p.iterdir(),
                          key=lambda x: (x.is_file(), x.name.lower()))
    except PermissionError:
        return "没有权限打开这个文件夹：%s" % p
    for child in children[:200]:
        kind = "文件夹" if child.is_dir() else "文件"
        size = "" if child.is_dir() else "，%s" % _fmt_size(child.stat().st_size)
        items.append("- [%s] %s%s" % (kind, child.name, size))
    head = "%s 里有 %d 项：\n" % (p, len(children))
    return head + ("\n".join(items) if items else "（空文件夹）")


def tool_read_file(args, cfg=None):
    p, err = resolve_path(args.get("path", ""), cfg=cfg)
    if p is None:
        return err
    if not p.exists() or not p.is_file():
        return "文件不存在：%s" % p
    data = p.read_bytes()[:200000]
    return data.decode("utf-8", errors="replace")


def tool_write_file(args, cfg=None):
    p, err = resolve_path(args.get("path", ""), write=True, cfg=cfg)
    if p is None:
        return err
    content = str(args.get("content", ""))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    _log("write_file", "写入文件 %s" % p)
    return "已写入文件 %s（%d 个字符）" % (p, len(content))


def tool_make_folder(args, cfg=None):
    p, err = resolve_path(args.get("path", ""), write=True, cfg=cfg)
    if p is None:
        return err
    if p.exists():
        if p.is_dir():
            return "文件夹已经在了：%s" % p
        return "这个位置已经有一个同名文件，不能建文件夹：%s" % p
    p.mkdir(parents=True, exist_ok=True)
    _log("make_folder", "新建文件夹 %s" % p)
    return "已建好文件夹：%s" % p


def _dest_path(args, cfg):
    raw = args.get("dest") or args.get("destination") or args.get("to") or ""
    return resolve_path(raw, write=True, cfg=cfg)


def tool_move_file(args, cfg=None):
    src, err = resolve_path(args.get("path", ""), write=True, cfg=cfg)
    if src is None:
        return err
    dest, err = _dest_path(args, cfg)
    if dest is None:
        return err
    if not src.exists():
        return "要移动的东西不存在：%s" % src
    if dest.is_dir():
        dest = dest / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    _log("move_file", "移动 %s → %s" % (src, dest))
    return "已移动：%s → %s" % (src, dest)


def tool_copy_file(args, cfg=None):
    src, err = resolve_path(args.get("path", ""), cfg=cfg)
    if src is None:
        return err
    dest, err = _dest_path(args, cfg)
    if dest is None:
        return err
    if not src.exists():
        return "要复制的东西不存在：%s" % src
    if dest.is_dir():
        dest = dest / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(str(src), str(dest), dirs_exist_ok=True)
    else:
        shutil.copy2(str(src), str(dest))
    _log("copy_file", "复制 %s → %s" % (src, dest))
    return "已复制：%s → %s" % (src, dest)


def _send_to_recycle_bin(p):
    """把文件/文件夹送进回收站（可恢复）。成功返回 True。"""
    if sys.platform.startswith("win"):
        # PowerShell + Microsoft.VisualBasic 文件系统回收站 API，零依赖
        script = (
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            "[Microsoft.VisualBasic.FileIO.FileSystem]::Delete%s"
            "('%s','OnlyErrorDialogs','SendToRecycleBin')"
            % ("Directory" if p.is_dir() else "File",
               str(p).replace("'", "''")))
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, timeout=30)
        return proc.returncode == 0
    if sys.platform == "darwin":
        script = 'tell application "Finder" to delete POSIX file "%s"' % (
            str(p).replace('"', '\\"'))
        proc = subprocess.run(["osascript", "-e", script],
                              capture_output=True, timeout=30)
        return proc.returncode == 0
    # Linux：优先 gio trash，其次 trash-cli，最后移到 ~/.local/share/Trash
    for cmd in (["gio", "trash", str(p)], ["trash-put", str(p)]):
        try:
            if subprocess.run(cmd, capture_output=True,
                              timeout=30).returncode == 0:
                return True
        except Exception:
            continue
    trash = Path.home() / ".local" / "share" / "Trash" / "files"
    try:
        trash.mkdir(parents=True, exist_ok=True)
        dest = trash / p.name
        if dest.exists():
            dest = trash / ("%s-%d%s" % (p.stem, int(time.time()), p.suffix))
        shutil.move(str(p), str(dest))
        return True
    except Exception:
        return False


def tool_delete_file(args, cfg=None):
    p, err = resolve_path(args.get("path", ""), write=True, cfg=cfg)
    if p is None:
        return err
    if not p.exists():
        return "要删除的东西不存在：%s" % p
    if args.get("permanent"):
        if p.is_dir():
            shutil.rmtree(str(p))
        else:
            p.unlink()
        _log("delete_file", "永久删除 %s" % p)
        return "已永久删除：%s（主人已确认，找不回来了）" % p
    if _send_to_recycle_bin(p):
        _log("delete_file", "删除到回收站 %s" % p)
        return "已把 %s 放进回收站，后悔了还能在回收站里恢复。" % p
    return ("没能放进回收站，所以我没有删除 %s。"
            "你可以让我永久删除（我会先请你确认），或自己手动删。" % p)


def tool_search_files(args, cfg=None):
    root, err = resolve_path(args.get("path") or "主页", cfg=cfg)
    if root is None:
        return err
    keyword = str(args.get("keyword") or args.get("query") or "").strip()
    content_kw = str(args.get("content") or "").strip()
    if not keyword and not content_kw:
        return "没说要搜什么。给 keyword（文件名关键词）或 content（文件内容关键词）。"
    if not root.exists():
        return "搜索范围不存在：%s" % root
    hits = []
    scanned = 0
    skip_dirs = {".git", "node_modules", "__pycache__", "AppData"}
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for name in filenames:
            scanned += 1
            if scanned > 20000:
                break
            full = Path(dirpath) / name
            if keyword and keyword.lower() not in name.lower():
                continue
            if content_kw:
                try:
                    if full.stat().st_size > 2000000:
                        continue
                    text = full.read_bytes().decode("utf-8", errors="ignore")
                except Exception:
                    continue
                if content_kw.lower() not in text.lower():
                    continue
            hits.append(str(full))
            if len(hits) >= 50:
                break
        if len(hits) >= 50 or scanned > 20000:
            break
    _log("search_files", "在 %s 搜「%s」找到 %d 个"
         % (root, keyword or content_kw, len(hits)))
    if not hits:
        return "在 %s 里没搜到符合「%s」的文件（扫了 %d 个文件）。" % (
            root, keyword or content_kw, scanned)
    return "找到 %d 个：\n%s" % (len(hits), "\n".join("- " + h for h in hits))


def tool_open_file(args, cfg=None):
    p, err = resolve_path(args.get("path", ""), cfg=cfg)
    if p is None:
        return err
    if not p.exists():
        return "要打开的东西不存在：%s，不会去桌面上瞎找图标。" % p
    try:
        from ..core.takeover import paused_message, set_takeover_step
        paused = paused_message()
        if paused:
            return paused
        set_takeover_step("按路径直达打开：%s" % p)
    except Exception:
        pass
    try:
        if sys.platform.startswith("win") and p.is_dir():
            subprocess.Popen(["explorer.exe", str(p)])
        elif sys.platform.startswith("win"):
            os.startfile(str(p))  # noqa: S606 Windows 默认程序打开
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as e:
        return "打开失败：%s（%s）。可能是没有图形界面，或没装能打开它的程序。" % (p, e)
    _log("open_file", "打开 %s" % p)
    return "已按路径直达打开：%s" % p
