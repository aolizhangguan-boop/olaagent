# -*- coding: utf-8 -*-
"""真更新机制（版本号按日期：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增）；兼容旧 3.x 与 12.16.0.x 比对，数值逐段比较）：从 GitHub 仓库检查新版本并一键更新。

- 检查：拉取仓库 VERSION 文件比对版本，CHANGELOG 摘最新一段说明。
- 更新：下载仓库 zip，覆盖程序文件；用户数据（config.json / memory.md /
  owner.md / identity.md / abilities/ / data/ / workspace/）一律保留不覆盖。
- 环境变量可覆盖源（测试 mock / 镜像）：
  OLA_UPDATE_RAW（raw 基地址）、OLA_UPDATE_ZIP（zip 下载地址）
"""
import io
import os
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

from .config import APP_HOME, VERSION
from .errors import friendly_network

DEFAULT_RAW = "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main"
DEFAULT_ZIP = "https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main"
# 国内镜像（GitHub 直连慢/不通时自动切换；实测 gh-proxy 与 jsDelivr 可拉取）
RAW_MIRRORS = [
    DEFAULT_RAW,
    "https://gh-proxy.com/https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main",
    "https://cdn.jsdelivr.net/gh/aolizhangguan-boop/olaagent@main",
]
ZIP_MIRRORS = [
    DEFAULT_ZIP,
    "https://gh-proxy.com/https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main",
    "https://gh-proxy.com/https://github.com/aolizhangguan-boop/olaagent/archive/refs/heads/main.zip",
]
MANUAL_UPDATE_HINT = (
    "手动更新办法：PowerShell 运行 "
    "irm https://gh-proxy.com/https://raw.githubusercontent.com/"
    "aolizhangguan-boop/olaagent/main/install.ps1 | iex"
    "（国内镜像一行安装，配置/记忆保留），或到 "
    "https://github.com/aolizhangguan-boop/olaagent 下载 zip 覆盖程序文件。")

# 更新时绝不覆盖的用户数据（相对应用根目录）
PRESERVE = {"config.json", "memory.md", "owner.md", "identity.md"}
PRESERVE_DIRS = {"abilities", "data", "workspace"}


def raw_base():
    return (os.environ.get("OLA_UPDATE_RAW") or DEFAULT_RAW).rstrip("/")


def zip_url():
    return os.environ.get("OLA_UPDATE_ZIP") or DEFAULT_ZIP


def _raw_bases():
    env = os.environ.get("OLA_UPDATE_RAW")
    return [env.rstrip("/")] if env else list(RAW_MIRRORS)


def _zip_urls():
    env = os.environ.get("OLA_UPDATE_ZIP")
    return [env] if env else list(ZIP_MIRRORS)


def _source_label(url):
    if "gh-proxy" in url:
        return "国内镜像 gh-proxy"
    if "jsdelivr" in url:
        return "国内镜像 jsDelivr"
    return "GitHub 官方"


def parse_version(text):
    parts = []
    for chunk in str(text or "").strip().lstrip("v").split("."):
        num = ""
        for ch in chunk:
            if ch.isdigit():
                num += ch
            else:
                break
        parts.append(int(num or 0))
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def _fetch_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "olaagent-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_mirrored(path, timeout=8, on_progress=None, attempts=2):
    """逐个源（官方→国内镜像）拉文本，每源重试 attempts 次，全程报进度。"""
    last_error = None
    for base in _raw_bases():
        for attempt in range(1, attempts + 1):
            if on_progress:
                on_progress("正在连接%s检查版本（第 %d 次）…"
                            % (_source_label(base), attempt))
            try:
                return _fetch_text(base + path, timeout), base
            except Exception as e:
                last_error = e
                if on_progress:
                    on_progress("%s没连上（%s），换下一个源…"
                                % (_source_label(base),
                                   getattr(e, "reason", e)))
    raise last_error or RuntimeError("更新源全部不可用")


def check_update(timeout=8, on_progress=None):
    """返回 dict：current/latest/has_update/notes/error。"""
    result = {"current": VERSION, "latest": "", "has_update": False,
              "notes": "", "error": ""}
    if on_progress:
        on_progress("正在检查新版本（当前 v%s）…" % VERSION)
    try:
        text, _base = _fetch_mirrored("/olaagent/VERSION", timeout, on_progress)
        latest = text.strip()
    except Exception as e:
        result["error"] = (friendly_network(getattr(e, "reason", e),
                                            "更新服务器（GitHub 与国内镜像都试了）")
                           + " " + MANUAL_UPDATE_HINT)
        return result
    result["source"] = _source_label(_base)
    result["latest"] = latest
    result["has_update"] = parse_version(latest) > parse_version(VERSION)
    if result["has_update"]:
        try:
            changelog, _ = _fetch_mirrored("/olaagent/CHANGELOG.md",
                                           timeout, None, attempts=1)
            lines = changelog.splitlines()
            section, started = [], False
            for line in lines:
                if line.startswith("## "):
                    if started:
                        break
                    started = True
                if started:
                    section.append(line)
            result["notes"] = "\n".join(section[:30]).strip()
        except Exception:
            pass
    return result


def _is_preserved(rel):
    parts = Path(rel).parts
    if not parts:
        return True
    if parts[0] in PRESERVE_DIRS:
        return True
    return rel in PRESERVE


def plan_from_zip(zf, prefix):
    """列出将覆盖/新增的程序文件与保留的用户数据。"""
    update, preserve = [], []
    for name in zf.namelist():
        if name.endswith("/"):
            continue
        rel = name[len(prefix):] if name.startswith(prefix) else name
        # 仓库根 -> 应用根的映射：olaagent/ 子目录就是应用根
        if rel.startswith("olaagent/"):
            app_rel = rel[len("olaagent/"):]
            target_root = APP_HOME
        else:
            app_rel = rel
            target_root = APP_HOME.parent
        if "__pycache__" in rel or rel.endswith(".pyc"):
            continue
        if target_root == APP_HOME and _is_preserved(app_rel):
            preserve.append(app_rel)
        else:
            update.append((name, target_root / app_rel))
    return update, preserve


def _download_zip(on_progress=None, idle_timeout=20, deadline_seconds=240):
    """逐源下载更新包：分块读、报进度、慢速滴流也受总时限约束。"""
    last_error = None
    deadline = time.time() + deadline_seconds
    for url in _zip_urls():
        for attempt in range(1, 3):
            if time.time() > deadline:
                break
            if on_progress:
                on_progress("正在从%s下载更新包（第 %d 次）…"
                            % (_source_label(url), attempt))
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "olaagent-updater"})
                chunks, got, last_report = [], 0, 0.0
                with urllib.request.urlopen(req, timeout=idle_timeout) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    while True:
                        if time.time() > deadline:
                            raise TimeoutError("下载总时限 %d 秒到了"
                                               % deadline_seconds)
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
                        got += len(chunk)
                        now = time.time()
                        if on_progress and now - last_report >= 1:
                            last_report = now
                            if total:
                                on_progress("下载中：%.1f / %.1f MB（%d%%）"
                                            % (got / 1048576, total / 1048576,
                                               got * 100 // total))
                            else:
                                on_progress("下载中：已下载 %.1f MB"
                                            % (got / 1048576))
                blob = b"".join(chunks)
                if on_progress:
                    on_progress("下载完成：%.1f MB（%s），正在解压校验…"
                                % (len(blob) / 1048576, _source_label(url)))
                return blob
            except Exception as e:
                last_error = e
                if on_progress:
                    on_progress("%s下载失败（%s），换下一个源…"
                                % (_source_label(url),
                                   getattr(e, "reason", e)))
    raise last_error or RuntimeError("更新包下载失败")


def apply_update(dry_run=False, timeout=60, on_progress=None):
    """下载 zip 并覆盖程序文件。返回 (成功, 中文说明, 明细dict)。"""
    try:
        blob = _download_zip(on_progress=on_progress,
                             idle_timeout=max(5, min(timeout, 30)))
    except Exception as e:
        return False, (friendly_network(getattr(e, "reason", e),
                                        "更新服务器（GitHub 与国内镜像都试了）")
                       + " " + MANUAL_UPDATE_HINT), {}
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except Exception as e:
        return False, "下载到的更新包打不开（%s），可能网络中断，稍后再试。" % e, {}
    names = [n for n in zf.namelist() if not n.endswith("/")]
    if not names:
        return False, "更新包是空的，没有做任何改动。", {}
    # zip 顶层目录（如 olaagent-main/）
    first = names[0].split("/")[0] + "/"
    prefix = first if all(n.startswith(first) for n in names) else ""
    update, preserve = plan_from_zip(zf, prefix)
    detail = {"files": len(update), "preserved": preserve,
              "sample": [str(t) for _, t in update[:10]]}
    if dry_run:
        return True, ("dry-run：将更新 %d 个程序文件，保留你的配置/记忆/数据 %d 项，不会真的改动。"
                      % (len(update), len(preserve))), detail
    # 安全检查：目标必须落在应用根或其父目录内，防 zip 路径穿越
    roots = [APP_HOME.resolve(), APP_HOME.parent.resolve()]
    for name, target in update:
        resolved = target.resolve()
        if not any(str(resolved).startswith(str(r) + os.sep) or resolved == r
                   for r in roots):
            return False, "更新包里有可疑路径（%s），已停止更新，没有改动。" % name, detail
    written = 0
    if on_progress:
        on_progress("正在安装：共 %d 个程序文件…" % len(update))
    for name, target in update:
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(name) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        written += 1
        if on_progress and written % 50 == 0:
            on_progress("安装中：%d / %d 个文件" % (written, len(update)))
    if on_progress:
        on_progress("安装完成，正在清理旧缓存…")
    # 清掉旧字节码缓存，避免跑旧代码
    for cache in APP_HOME.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return True, ("更新完成：覆盖了 %d 个程序文件，你的配置、记忆和数据都保留原样。"
                  "重启 ola（olaagent gateway restart）后生效。" % written), detail


def self_update(on_progress=None):
    """客户端/接口一键更新：先查版本、备份，再覆盖程序文件。"""
    info = check_update(on_progress=on_progress)
    if info.get("error"):
        return {"ok": False, "error": info["error"], "update": info}
    if not info.get("has_update"):
        return {"ok": True, "message": "已经是最新版 v%s，不用更新。" % VERSION,
                "update": info}
    backup = ""
    try:
        from .learning import backup_before_upgrade
        backup = str(backup_before_upgrade())
    except Exception:
        pass
    ok, message, detail = apply_update(on_progress=on_progress)
    return {"ok": ok, "message": message, "error": "" if ok else message,
            "backup": backup, "detail": detail, "update": info}
