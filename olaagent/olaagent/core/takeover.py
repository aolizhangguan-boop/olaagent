# -*- coding: utf-8 -*-
"""可靠电脑接管：状态、暂停/接管、坐标换算、直达打开计划。

原则：能用路径/程序名直达就不点图标；必须点击时才走视觉定位，
并把当前步骤、鼠标位置和目标同步到仪表盘/客户端，用户可随时暂停。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

from .config import DATA_DIR, LOCK, load_json, save_json

STATE_FILE = DATA_DIR / "takeover.json"
APP_ALIASES = {
    "记事本": "notepad", "计算器": "calc", "画图": "mspaint",
    "文件资源管理器": "explorer", "资源管理器": "explorer",
    "微信": "WeChat", "飞书": "Feishu", "钉钉": "DingTalk",
}


def default_state():
    return {"active": False, "paused": False, "step": "空闲",
            "mouse": None, "target": None, "screenshot": "",
            "last_result": "", "updated_at": 0}


def takeover_state():
    data = load_json(STATE_FILE, {})
    state = default_state()
    if isinstance(data, dict):
        state.update({k: data.get(k, state[k]) for k in state})
    return state


def update_takeover(**changes):
    with LOCK:
        state = takeover_state()
        state.update(changes)
        state["updated_at"] = time.time()
        save_json(STATE_FILE, state)
        return state


def set_takeover_step(step, active=True, mouse=None, target=None,
                      screenshot=None, last_result=None):
    changes = {"step": str(step)[:300], "active": bool(active)}
    if mouse is not None:
        changes["mouse"] = mouse
    if target is not None:
        changes["target"] = target
    if screenshot is not None:
        changes["screenshot"] = str(screenshot)
    if last_result is not None:
        changes["last_result"] = str(last_result)[:500]
    return update_takeover(**changes)


def pause_takeover():
    return update_takeover(paused=True, active=False,
                           step="已暂停，用户已接管回来")


def resume_takeover():
    return update_takeover(paused=False, active=True,
                           step="已恢复接管，等待下一步")


def stop_takeover():
    return update_takeover(paused=False, active=False, step="已停止接管",
                           target=None)


def paused_message():
    state = takeover_state()
    if state.get("paused"):
        return ("电脑接管已暂停（用户已接管回来），我先停手。"
                "在仪表盘/客户端「电脑」页点「恢复接管」后我再继续。")
    return ""


def map_screenshot_point(x, y, shot_width, shot_height, screen_width,
                         screen_height, origin_x=0, origin_y=0,
                         coordinate_space="pixel", dpi_scale=1.0):
    """截图坐标 -> 真实屏幕坐标。

    coordinate_space:
    - pixel：模型按截图实际像素给坐标；
    - normalized：0~1 比例；
    - per_mille：0~1000（不少视觉模型用这种）。
    screen_width/height 是操作系统鼠标坐标系尺寸；origin 是虚拟桌面左上角
    （多屏时可为负数）。dpi_scale 仅在调用方拿到的屏幕尺寸是物理像素、
    而鼠标坐标是逻辑像素时使用：真实坐标 = origin + 比例*screen/dpi_scale。
    """
    try:
        x, y = float(x), float(y)
        sw, sh = float(shot_width), float(shot_height)
        tw, th = float(screen_width), float(screen_height)
        scale = float(dpi_scale or 1.0)
    except Exception:
        raise ValueError("坐标或屏幕尺寸不是数字")
    if min(sw, sh, tw, th, scale) <= 0:
        raise ValueError("截图/屏幕尺寸必须大于 0")
    space = str(coordinate_space or "pixel").lower()
    if space in ("normalized", "ratio", "fraction"):
        rx, ry = x, y
    elif space in ("per_mille", "permille", "1000"):
        rx, ry = x / 1000.0, y / 1000.0
    else:
        rx, ry = x / sw, y / sh
    if not (-0.05 <= rx <= 1.05 and -0.05 <= ry <= 1.05):
        raise ValueError("定位坐标超出截图范围")
    rx = min(1.0, max(0.0, rx))
    ry = min(1.0, max(0.0, ry))
    return {
        "x": int(round(float(origin_x) + rx * tw / scale)),
        "y": int(round(float(origin_y) + ry * th / scale)),
        "ratio_x": rx, "ratio_y": ry,
    }


def parse_vision_json(text):
    """从视觉模型回复里抽 JSON（容忍代码块和前后废话）。"""
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    candidates = [raw]
    m = re.search(r"\{.*\}", raw, flags=re.S)
    if m:
        candidates.append(m.group(0))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return None


def direct_open_plan(target, cfg=None, platform=None, exists=None,
                     is_dir=None):
    """生成“直达打开”计划，纯函数便于 mock 测试。

    返回 dict：kind=folder/file/app/url，method，command(list)，path，
    window_title（打开后可等待/聚焦的标题关键词），description。
    路径别名复用文件工具；不存在的普通词按程序名处理，绝不去桌面找图标。
    """
    raw = str(target or "").strip().strip('"')
    if not raw:
        return {"ok": False, "error": "没说要打开什么（给文件夹/文件路径、程序名或网址）。"}
    plat = platform or ("win" if sys.platform.startswith("win")
                        else "mac" if sys.platform == "darwin" else "linux")
    if re.match(r"^https?://", raw, flags=re.I):
        if plat == "win":
            command = ["cmd", "/c", "start", "", raw]
        elif plat == "mac":
            command = ["open", raw]
        else:
            command = ["xdg-open", raw]
        return {"ok": True, "kind": "url", "method": "default_browser",
                "command": command, "path": raw, "window_title": "",
                "description": "用默认浏览器直达打开网址 %s" % raw}

    # 先按路径解析；别名/绝对路径/带分隔符的都优先当路径。
    resolved = None
    path_error = ""
    looks_path = ("/" in raw or "\\" in raw or raw.startswith("~")
                  or raw.split("/")[0].split("\\")[0] in
                  ("桌面", "文档", "下载", "图片", "音乐", "视频", "主页",
                   "Desktop", "Documents", "Downloads", "Pictures",
                   "Music", "Videos", "workspace"))
    try:
        from ..tools.files import resolve_path
        candidate, path_error = resolve_path(raw, cfg=cfg)
        if candidate is not None:
            resolved = candidate
    except Exception as e:
        path_error = str(e)
    path_exists = False
    path_is_dir = False
    if resolved is not None:
        path_exists = exists(resolved) if exists else Path(resolved).exists()
        path_is_dir = is_dir(resolved) if is_dir else Path(resolved).is_dir()
    if resolved is not None and (path_exists or looks_path):
        if looks_path and not path_exists:
            return {"ok": False, "kind": "path", "path": str(resolved),
                    "error": "要打开的位置不存在：%s。先确认名字/路径，我不会去桌面上瞎找图标。" % resolved}
        kind = "folder" if path_is_dir else "file"
        path = str(resolved)
        if plat == "win":
            command = (["explorer.exe", path] if kind == "folder"
                       else ["cmd", "/c", "start", "", path])
            method = "explorer_path" if kind == "folder" else "default_program"
        elif plat == "mac":
            command = ["open", path]
            method = "open_path"
        else:
            command = ["xdg-open", path]
            method = "xdg_open_path"
        return {"ok": True, "kind": kind, "method": method,
                "command": command, "path": path,
                "window_title": Path(path).name,
                "description": "按路径直达打开%s：%s" % (
                    "文件夹" if kind == "folder" else "文件", path)}
    if looks_path and path_error:
        return {"ok": False, "kind": "path", "error": path_error}

    app = APP_ALIASES.get(raw, raw)
    if raw == "浏览器":
        app = "msedge" if plat == "win" else "xdg-open"
    if raw == "终端":
        app = "cmd" if plat == "win" else "Terminal" if plat == "mac" else "x-terminal-emulator"
    if plat == "win":
        command = ["cmd", "/c", "start", "", app]
        method = "start_program"
    elif plat == "mac":
        command = ["open", "-a", app]
        method = "open_app"
    else:
        command = [app]
        method = "exec_program"
    return {"ok": True, "kind": "app", "method": method,
            "command": command, "path": app, "window_title": raw,
            "description": "按程序名直达启动：%s（不点桌面图标）" % app}


def acceptance_cases():
    """文档/测试共用的验收用例说明。"""
    return [
        {"name": "打开桌面「奥拉」文件夹", "tool": "open_target",
         "args": {"target": "桌面/奥拉"},
         "expect": "explorer.exe 按完整路径直达，不找桌面图标；等待标题含「奥拉」的窗口"},
        {"name": "打开记事本打字保存", "tool": "open_target+keyboard_type+keyboard_hotkey",
         "args": {"target": "记事本"},
         "expect": "start notepad 直达，等待记事本窗口，键盘输入，Ctrl+S 保存"},
        {"name": "打开浏览器搜东西", "tool": "browser_open",
         "args": {"url": "https://www.bing.com/search?q=olaagent"},
         "expect": "浏览器自动化按网址直达并在页面内操作，不点桌面浏览器图标"},
    ]
