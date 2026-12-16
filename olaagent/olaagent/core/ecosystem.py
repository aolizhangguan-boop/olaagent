# -*- coding: utf-8 -*-
"""技能与插件生态：注册表索引、市场安装、插件加载与工具注册。

仓库布局（仓库根或安装目录下都能找到）：
    skills-library/<id>/SKILL.md     内置技能库
    registry/skills.json             技能市场索引
    registry/plugins.json            插件市场索引
    plugins/<id>/manifest.json       内置插件（plugin.py + plugin.js 双入口）

安装去向：
    技能 -> abilities/<中文名>.md（下次对话自动加载进系统提示）
    插件 -> workspace/plugins/<id>/，登记在 data/plugins.json，
            开启状态下其工具会注册进大脑工具表（chat/agent 可调用）。

离线优先：本地有 skills-library/plugins 就直接复制；
本地没有（比如只装了程序本体）则从 GitHub raw 地址下载。
可用环境变量 OLA_REGISTRY_RAW 换镜像源，OLA_REPO_ROOT 指定生态目录位置。
"""
import importlib.util
import json
import os
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from .config import (ABILITIES_DIR, APP_HOME, DATA_DIR, WORKSPACE,
                     ensure_dirs, load_json, save_json)

RAW_BASE = os.environ.get(
    "OLA_REGISTRY_RAW",
    "https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main",
).rstrip("/")

_MODULE_CACHE = {}


# ---------- 生态目录发现 ----------
def ecosystem_roots():
    roots = []
    env = os.environ.get("OLA_REPO_ROOT")
    if env:
        roots.append(Path(env).expanduser())
    roots.append(APP_HOME)
    roots.append(APP_HOME.parent)
    # 从代码位置推导：<根>/olaagent/core/ecosystem.py，
    # parents[2]=应用根（安装布局），parents[3]=仓库根（仓库布局）。
    # 这样 OLA_AGENT_HOME 指向临时目录（测试/多配置）时也能找到生态目录。
    code_root = Path(__file__).resolve()
    roots.append(code_root.parents[2])
    if len(code_root.parents) > 3:
        roots.append(code_root.parents[3])
    seen, out = set(), []
    for r in roots:
        try:
            key = str(r.resolve())
        except Exception:
            key = str(r)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def find_ecosystem_dir(name):
    for root in ecosystem_roots():
        cand = root / name
        if cand.is_dir():
            return cand
    return None


def _fetch_text(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _raw_url(rel_path):
    return RAW_BASE + "/" + urllib.parse.quote(rel_path)


# ---------- 注册表 ----------
def _scan_skills_library():
    """registry 缺失时从 skills-library/ 目录现场生成索引（离线兜底）。"""
    entries = []
    lib = find_ecosystem_dir("skills-library")
    if not lib:
        return entries
    for skill_dir in sorted(lib.iterdir()):
        md = skill_dir / "SKILL.md"
        if not md.is_file():
            continue
        name, desc = skill_dir.name, ""
        try:
            for line in md.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("# ") and name == skill_dir.name:
                    name = line[2:].strip()
                elif line.startswith("> "):
                    desc = line[2:].strip()
                    break
        except Exception:
            pass
        entries.append({
            "id": skill_dir.name, "name": name, "description": desc,
            "version": "1.0.0", "author": "olaagent contributors",
            "path": "skills-library/%s/SKILL.md" % skill_dir.name, "tags": [],
        })
    return entries


def _scan_plugins_library():
    entries = []
    lib = find_ecosystem_dir("plugins")
    if not lib:
        return entries
    for plugin_dir in sorted(lib.iterdir()):
        meta = load_plugin_manifest(plugin_dir)
        if not meta:
            continue
        entries.append({
            "id": meta.get("id") or plugin_dir.name,
            "name": meta.get("name") or plugin_dir.name,
            "description": meta.get("description", ""),
            "version": meta.get("version", ""),
            "author": meta.get("author", ""),
            "path": "plugins/%s" % plugin_dir.name,
            "tags": meta.get("tags", []),
            "tools": [t.get("name") for t in meta.get("tools", [])],
            "files": sorted(p.name for p in plugin_dir.iterdir() if p.is_file()),
        })
    return entries


def load_registry(kind):
    """kind: 'skills' 或 'plugins'。返回条目列表。"""
    reg_dir = find_ecosystem_dir("registry")
    if reg_dir:
        data = load_json(reg_dir / (kind + ".json"), None)
        if isinstance(data, dict) and isinstance(data.get(kind), list):
            return data[kind]
        if isinstance(data, list):
            return data
    return _scan_skills_library() if kind == "skills" else _scan_plugins_library()


def search_registry(kind, keyword):
    keyword = (keyword or "").strip().lower()
    out = []
    for e in load_registry(kind):
        hay = " ".join([
            str(e.get("id", "")), str(e.get("name", "")),
            str(e.get("description", "")),
            " ".join(e.get("tags") or []),
        ]).lower()
        if not keyword or keyword in hay:
            out.append(e)
    return out


def find_registry_entry(kind, query):
    query = (query or "").strip()
    entries = load_registry(kind)
    for e in entries:
        if query in (e.get("id"), e.get("name")):
            return e
    hits = search_registry(kind, query)
    return hits[0] if len(hits) == 1 else None


# ---------- 技能安装 ----------
def install_skill_entry(entry):
    """把市场技能装到 abilities/<中文名>.md，返回 (路径, 来源说明)。"""
    ensure_dirs()
    rel = entry.get("path") or ("skills-library/%s/SKILL.md" % entry.get("id"))
    text, source = None, ""
    for root in ecosystem_roots():
        local = root / rel
        if local.is_file():
            text = local.read_text(encoding="utf-8")
            source = "本地技能库"
            break
    if text is None:
        text = _fetch_text(_raw_url(rel))
        source = "GitHub 市场"
    name = entry.get("name") or entry.get("id") or "新技能"
    dest = ABILITIES_DIR / (name + ".md")
    dest.write_text(text, encoding="utf-8")
    return dest, source


def skill_library_text(entry):
    rel = entry.get("path") or ("skills-library/%s/SKILL.md" % entry.get("id"))
    for root in ecosystem_roots():
        local = root / rel
        if local.is_file():
            return local.read_text(encoding="utf-8")
    return None


# ---------- 插件清单与登记 ----------
def load_plugin_manifest(plugin_dir):
    plugin_dir = Path(plugin_dir)
    for fname in ("manifest.json", "plugin.json"):
        f = plugin_dir / fname
        if f.is_file():
            try:
                meta = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(meta, dict):
                    meta.setdefault("id", plugin_dir.name)
                    return meta
            except Exception:
                return None
    return None


def plugins_registry_data():
    data = load_json(DATA_DIR / "plugins.json", {"plugins": []})
    if not isinstance(data, dict):
        data = {"plugins": []}
    data.setdefault("plugins", [])
    return data


def save_plugins_registry(data):
    ensure_dirs()
    save_json(DATA_DIR / "plugins.json", data)


def register_plugin(meta, dest):
    data = plugins_registry_data()
    pid = meta.get("id") or Path(dest).name
    name = meta.get("name") or pid
    data["plugins"] = [p for p in data["plugins"]
                       if p.get("id") != pid and p.get("name") != name]
    entry = {
        "id": pid, "name": name, "version": meta.get("version", ""),
        "description": meta.get("description", ""),
        "path": str(dest), "enabled": True,
        "tools": [t.get("name") for t in meta.get("tools", [])],
    }
    data["plugins"].append(entry)
    save_plugins_registry(data)
    return entry


def install_plugin_entry(entry):
    """把市场插件装到 workspace/plugins/<id>/ 并登记，返回登记条目。"""
    ensure_dirs()
    pid = entry.get("id") or entry.get("name")
    rel = entry.get("path") or ("plugins/%s" % pid)
    dest = WORKSPACE / "plugins" / pid
    local_src = None
    for root in ecosystem_roots():
        cand = root / rel
        if cand.is_dir() and load_plugin_manifest(cand):
            # 不要把已安装目录自己复制给自己
            try:
                if cand.resolve() != dest.resolve():
                    local_src = cand
                    break
            except Exception:
                local_src = cand
                break
    if local_src is not None:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(local_src, dest,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    else:
        files = entry.get("files") or ["manifest.json", "plugin.py",
                                        "plugin.js", "README.md"]
        dest.mkdir(parents=True, exist_ok=True)
        for fname in files:
            text = _fetch_text(_raw_url(rel + "/" + fname))
            (dest / fname).write_text(text, encoding="utf-8")
    meta = load_plugin_manifest(dest)
    if not meta:
        raise ValueError("插件 %s 没有可读的 manifest.json" % pid)
    return register_plugin(meta, dest)


def uninstall_skill_entry(entry):
    """卸载市场技能：删 abilities/<中文名>.md。返回是否真删了。"""
    name = entry.get("name") or entry.get("id") or ""
    dest = ABILITIES_DIR / (name + ".md")
    if dest.is_file():
        dest.unlink()
        return True
    return False


def uninstall_plugin_entry(entry):
    """卸载市场插件：注销登记 + 删除 workspace/plugins/<id>/。"""
    pid = entry.get("id") or entry.get("name") or ""
    data = plugins_registry_data()
    before = len(data["plugins"])
    data["plugins"] = [p for p in data["plugins"]
                       if p.get("id") != pid and p.get("name") != entry.get("name")]
    if len(data["plugins"]) != before:
        save_plugins_registry(data)
    dest = WORKSPACE / "plugins" / pid
    removed = False
    # 只删 workspace/plugins 下的目录，防路径穿越
    try:
        if dest.is_dir() and dest.resolve().parent == (WORKSPACE / "plugins").resolve():
            shutil.rmtree(dest)
            removed = True
    except Exception:
        pass
    return removed or len(data["plugins"]) != before


def install_plugin_dir(src_dir):
    """从本地目录安装插件（复制到 workspace/plugins/<id>/）。"""
    ensure_dirs()
    src_dir = Path(src_dir).expanduser()
    meta = load_plugin_manifest(src_dir)
    if not meta:
        raise ValueError("没找到可读的 manifest.json / plugin.json：%s" % src_dir)
    pid = meta.get("id") or src_dir.name
    dest = WORKSPACE / "plugins" / pid
    try:
        same = src_dir.resolve() == dest.resolve()
    except Exception:
        same = False
    if not same:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src_dir, dest,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return register_plugin(meta, dest)


# ---------- 插件加载与工具 ----------
def _plugin_context(plugin_entry, cfg):
    pid = plugin_entry.get("id") or plugin_entry.get("name") or "plugin"
    data_dir = DATA_DIR / "plugin-data" / pid
    data_dir.mkdir(parents=True, exist_ok=True)
    return {
        "app_home": str(APP_HOME),
        "workspace": str(WORKSPACE),
        "data_dir": str(DATA_DIR),
        "plugin_dir": str(plugin_entry.get("path", "")),
        "plugin_data_dir": str(data_dir),
        "config": cfg or {},
    }


def _load_python_plugin(plugin_entry, meta):
    plugin_dir = Path(plugin_entry.get("path", ""))
    entry = (meta.get("entry") or {}).get("python") or "plugin.py"
    entry_path = plugin_dir / entry
    if not entry_path.is_file():
        return None, "入口文件不存在：%s" % entry_path
    key = (str(entry_path), entry_path.stat().st_mtime)
    if key in _MODULE_CACHE:
        return _MODULE_CACHE[key], None
    mod_name = "olaagent_plugin_%s" % (plugin_entry.get("id")
                                       or plugin_entry.get("name") or "x")
    mod_name = "".join(c if c.isalnum() or c == "_" else "_" for c in mod_name)
    spec = importlib.util.spec_from_file_location(mod_name, entry_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    _MODULE_CACHE[key] = module
    return module, None


def _module_tools(module, meta):
    """统一两种插件写法：
    1) 模块级 TOOLS 列表 + call_tool(name, args, ctx)
    2) register(api)，api.add_tool(name, description, parameters, fn)
    返回 {工具名: {description, parameters, fn 或 None}}；fn 为 None 时走 call_tool。
    """
    tools = {}
    if hasattr(module, "register"):
        def add_tool(name, description, parameters, fn):
            tools[name] = {"description": description,
                           "parameters": parameters or
                           {"type": "object", "properties": {}},
                           "fn": fn}
        module.register(type("Api", (), {"add_tool": staticmethod(add_tool)})())
        return tools
    declared = getattr(module, "TOOLS", None) or meta.get("tools") or []
    for t in declared:
        if isinstance(t, dict) and t.get("name"):
            tools[t["name"]] = {
                "description": t.get("description", ""),
                "parameters": t.get("parameters") or
                {"type": "object", "properties": {}},
                "fn": None,
            }
    return tools


def enabled_plugin_tools(cfg=None):
    """返回 (工具定义列表, {工具名: (登记条目, meta, module, 工具信息)}, 错误列表)。"""
    definitions, dispatch, errors = [], {}, []
    for entry in plugins_registry_data()["plugins"]:
        if entry.get("enabled") is False:
            continue
        meta = load_plugin_manifest(entry.get("path", ""))
        if not meta:
            errors.append("%s：manifest 不可读" % entry.get("name"))
            continue
        try:
            module, err = _load_python_plugin(entry, meta)
            if err:
                errors.append("%s：%s" % (entry.get("name"), err))
                continue
            tools = _module_tools(module, meta)
        except Exception as e:
            errors.append("%s：加载失败 %s" % (entry.get("name"), e))
            continue
        for tool_name, info in tools.items():
            if tool_name in dispatch:
                errors.append("工具名重复，已跳过：%s（插件 %s）"
                              % (tool_name, entry.get("name")))
                continue
            dispatch[tool_name] = (entry, meta, module, info)
            definitions.append({
                "type": "function",
                "function": {
                    "name": tool_name,
                    "description": info["description"],
                    "parameters": info["parameters"],
                },
            })
    return definitions, dispatch, errors


def plugin_tool_definitions(cfg=None):
    try:
        definitions, _, _ = enabled_plugin_tools(cfg)
        return definitions
    except Exception:
        return []


def is_plugin_tool(name):
    try:
        _, dispatch, _ = enabled_plugin_tools()
        return name in dispatch
    except Exception:
        return False


def call_plugin_tool(name, args, cfg=None):
    _, dispatch, _ = enabled_plugin_tools(cfg)
    if name not in dispatch:
        return "未知工具：%s" % name
    entry, meta, module, info = dispatch[name]
    ctx = _plugin_context(entry, cfg)
    if info.get("fn") is not None:
        result = info["fn"](args or {}, ctx)
    elif hasattr(module, "call_tool"):
        result = module.call_tool(name, args or {}, ctx)
    else:
        return "插件 %s 没有实现工具 %s" % (entry.get("name"), name)
    return result if isinstance(result, str) else json.dumps(
        result, ensure_ascii=False)


def plugin_doctor():
    """逐个插件检查：路径、manifest、入口、工具加载。返回 (行列表, 坏的个数)。"""
    lines, bad = [], 0
    plugins = plugins_registry_data()["plugins"]
    if not plugins:
        return ["没有插件，无需检查。"], 0
    for entry in plugins:
        name = entry.get("name")
        path = Path(entry.get("path", ""))
        if not path.is_dir():
            lines.append("[注意] %s：路径不存在 %s" % (name, path))
            bad += 1
            continue
        meta = load_plugin_manifest(path)
        if not meta:
            lines.append("[注意] %s：manifest.json 不可读" % name)
            bad += 1
            continue
        if entry.get("enabled") is False:
            lines.append("[关闭] %s %s（已禁用，不加载）"
                         % (name, meta.get("version", "")))
            continue
        try:
            module, err = _load_python_plugin(entry, meta)
            if err:
                lines.append("[注意] %s：%s" % (name, err))
                bad += 1
                continue
            tools = _module_tools(module, meta)
            lines.append("[好] %s %s：%d 个工具（%s）" % (
                name, meta.get("version", ""), len(tools),
                "、".join(tools) or "无"))
        except Exception as e:
            lines.append("[注意] %s：加载失败 %s" % (name, e))
            bad += 1
    return lines, bad
