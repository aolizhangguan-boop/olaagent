# -*- coding: utf-8 -*-
"""真更新机制（版本号按日期：月.日.0.当天第几版，如 12.16.0.1；兼容旧 3.x 比对）：从 GitHub 仓库检查新版本并一键更新。

- 检查：拉取仓库 VERSION 文件比对版本，CHANGELOG 摘最新一段说明。
- 更新：下载仓库 zip，覆盖程序文件；用户数据（config.json / memory.md /
  owner.md / identity.md / abilities/ / data/ / workspace/）一律保留不覆盖。
- 环境变量可覆盖源（测试 mock / 镜像）：
  OLA_UPDATE_RAW（raw 基地址）、OLA_UPDATE_ZIP（zip 下载地址）
"""
import io
import os
import shutil
import urllib.request
import zipfile
from pathlib import Path

from .config import APP_HOME, VERSION
from .errors import friendly_network

DEFAULT_RAW = "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main"
DEFAULT_ZIP = "https://codeload.github.com/aolizhangguan-boop/olaagent/zip/refs/heads/main"

# 更新时绝不覆盖的用户数据（相对应用根目录）
PRESERVE = {"config.json", "memory.md", "owner.md", "identity.md"}
PRESERVE_DIRS = {"abilities", "data", "workspace"}


def raw_base():
    return (os.environ.get("OLA_UPDATE_RAW") or DEFAULT_RAW).rstrip("/")


def zip_url():
    return os.environ.get("OLA_UPDATE_ZIP") or DEFAULT_ZIP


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


def check_update(timeout=15):
    """返回 dict：current/latest/has_update/notes/error。"""
    result = {"current": VERSION, "latest": "", "has_update": False,
              "notes": "", "error": ""}
    try:
        latest = _fetch_text(raw_base() + "/olaagent/VERSION", timeout).strip()
    except Exception as e:
        result["error"] = friendly_network(getattr(e, "reason", e), "更新服务器（GitHub）")
        return result
    result["latest"] = latest
    result["has_update"] = parse_version(latest) > parse_version(VERSION)
    if result["has_update"]:
        try:
            changelog = _fetch_text(raw_base() + "/olaagent/CHANGELOG.md", timeout)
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


def apply_update(dry_run=False, timeout=60):
    """下载 zip 并覆盖程序文件。返回 (成功, 中文说明, 明细dict)。"""
    try:
        req = urllib.request.Request(zip_url(),
                                     headers={"User-Agent": "olaagent-updater"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            blob = resp.read()
    except Exception as e:
        return False, friendly_network(getattr(e, "reason", e), "更新服务器（GitHub）"), {}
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
    for name, target in update:
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(name) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        written += 1
    # 清掉旧字节码缓存，避免跑旧代码
    for cache in APP_HOME.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    return True, ("更新完成：覆盖了 %d 个程序文件，你的配置、记忆和数据都保留原样。"
                  "重启 ola（olaagent gateway restart）后生效。" % written), detail


def self_update():
    """客户端/接口一键更新：先查版本、备份，再覆盖程序文件。"""
    info = check_update()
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
    ok, message, detail = apply_update()
    return {"ok": ok, "message": message, "error": "" if ok else message,
            "backup": backup, "detail": detail, "update": info}
