# -*- coding: utf-8 -*-
"""桌面操控工具：截图、鼠标、键盘、窗口、剪贴板、系统信息。

零依赖实现：
- Windows：Python ctypes 直调 user32（SetCursorPos/mouse_event/keybd_event），
  截图/窗口/剪贴板/音量走 PowerShell（CopyFromScreen、Get-Clipboard 等）。
- macOS：screencapture / osascript / pbcopy-pbpaste / open。
- Linux：scrot/import 截图、xdotool 鼠标键盘、xclip 剪贴板（装了才有）。
没有图形界面时返回中文说明，不装成功。所有动作留痕到仪表盘「电脑」页；
敏感动作（点击/打字/打开程序等）的确认关卡在 core/loop.py。
"""
import base64
import json
import os
import platform
import re
import struct
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..core.config import DATA_DIR, WORKSPACE

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


def _log(tool, summary, ok=True):
    try:
        from ..core.activity import log_computer_action
        log_computer_action(tool, summary, ok)
    except Exception:
        pass


def _no_gui(what):
    return ("现在没有可用的图形桌面，%s做不了。常见原因：在服务器/远程无桌面"
            "环境里运行，或还没登录桌面。请在你自己的电脑桌面上运行 olaagent，"
            "或先用文件/命令工具完成同样的事。" % what)


def _run(cmd, timeout=30):
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    return proc.returncode, out.strip(), err.strip()


def _powershell(script, timeout=30):
    return _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-Command", script], timeout)


def _has_display():
    if IS_WIN or IS_MAC:
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _step(step, active=True, mouse=None, target=None, screenshot=None,
          last_result=None):
    try:
        from ..core.takeover import set_takeover_step
        set_takeover_step(step, active=active, mouse=mouse, target=target,
                          screenshot=screenshot, last_result=last_result)
    except Exception:
        pass


def _paused():
    try:
        from ..core.takeover import paused_message
        return paused_message()
    except Exception:
        return ""


def png_dimensions(path):
    """零依赖读 PNG 宽高；不是 PNG 返回 (0,0)。"""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            return struct.unpack(">II", head[16:24])
    except Exception:
        pass
    return (0, 0)


def screen_geometry():
    """鼠标坐标系的虚拟桌面范围 + DPI 缩放。拿不到返回 {}。"""
    try:
        if IS_WIN:
            script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
                "$dpi=96; try { Add-Type @'\n"
                "using System; using System.Runtime.InteropServices;\n"
                "public class Dpi { [DllImport(\"user32.dll\")] "
                "public static extern uint GetDpiForSystem(); }\n'@; "
                "$dpi=[Dpi]::GetDpiForSystem() } catch {}; "
                "Write-Output \"$($b.X),$($b.Y),$($b.Width),$($b.Height),$dpi\"")
            rc, out, _err = _powershell(script)
            parts = [float(v) for v in out.split(",")]
            if rc == 0 and len(parts) == 5:
                return {"origin_x": int(parts[0]), "origin_y": int(parts[1]),
                        "width": int(parts[2]), "height": int(parts[3]),
                        "dpi": parts[4], "dpi_scale": parts[4] / 96.0}
        elif IS_MAC:
            rc, out, _err = _run(["osascript", "-e",
                                  'tell application "Finder" to get bounds of window of desktop'])
            nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", out)]
            if rc == 0 and len(nums) >= 4:
                return {"origin_x": int(nums[0]), "origin_y": int(nums[1]),
                        "width": int(nums[2] - nums[0]),
                        "height": int(nums[3] - nums[1]),
                        "dpi": 72, "dpi_scale": 1.0}
        else:
            r = _xdotool("getdisplaygeometry")
            if r and r[0] == 0:
                w, h = [int(v) for v in r[1].split()[:2]]
                return {"origin_x": 0, "origin_y": 0, "width": w,
                        "height": h, "dpi": 96, "dpi_scale": 1.0}
    except Exception:
        pass
    return {}


def _downscale_png(path, max_width=1600):
    """视觉定位前把大截图缩到 max_width，省流量；失败保留原图。"""
    width, height = png_dimensions(path)
    if not width or width <= max_width:
        return path
    try:
        if IS_WIN:
            script = (
                "Add-Type -AssemblyName System.Drawing; "
                "$img=[System.Drawing.Image]::FromFile('%s'); "
                "$h=[int]($img.Height*%d/$img.Width); "
                "$bmp=New-Object System.Drawing.Bitmap %d,$h; "
                "$g=[System.Drawing.Graphics]::FromImage($bmp); "
                "$g.DrawImage($img,0,0,%d,$h); $img.Dispose(); "
                "$bmp.Save('%s',[System.Drawing.Imaging.ImageFormat]::Png); "
                "$g.Dispose(); $bmp.Dispose()"
                % (str(path).replace("'", "''"), max_width, max_width,
                   max_width, str(path).replace("'", "''")))
            _powershell(script)
        elif IS_MAC and shutil.which("sips"):
            _run(["sips", "--resampleWidth", str(max_width), str(path)])
        elif shutil.which("convert"):
            _run(["convert", str(path), "-resize", "%dx" % max_width,
                  str(path)])
    except Exception:
        pass
    return path


def capture_screen(max_width=0, live=False):
    """截图并返回 {path,width,height,screen}；失败返回 {error}。"""
    if not _has_display():
        return {"error": _no_gui("截图")}
    shots = WORKSPACE / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    dest = shots / ("screen-live.png" if live else "screen-%s-%d.png" % (
        time.strftime("%Y%m%d-%H%M%S"), int(time.time() * 1000) % 1000))
    try:
        if IS_WIN:
            script = (
                "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
                "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
                "$g=[System.Drawing.Graphics]::FromImage($bmp); "
                "$g.CopyFromScreen($b.X,$b.Y,0,0,$bmp.Size); "
                "$bmp.Save('%s',[System.Drawing.Imaging.ImageFormat]::Png); "
                "$g.Dispose(); $bmp.Dispose()"
                % str(dest).replace("'", "''"))
            rc, out, err = _powershell(script)
            if rc != 0 or not dest.exists():
                return {"error": "截图失败：%s" % (err or out or "PowerShell 没返回")}
        elif IS_MAC:
            rc, out, err = _run(["screencapture", "-x", str(dest)])
            if rc != 0 or not dest.exists():
                return {"error": "截图失败：%s（可能要在系统设置里给终端开屏幕录制权限）" % err}
        else:
            done = False
            for cmd in (["scrot", str(dest)],
                        ["import", "-window", "root", str(dest)],
                        ["gnome-screenshot", "-f", str(dest)]):
                if shutil.which(cmd[0]):
                    rc, out, err = _run(cmd)
                    done = rc == 0 and dest.exists()
                    if done:
                        break
            if not done:
                return {"error": "截图失败：这台 Linux 没装截图工具。装一个就行：sudo apt install scrot"}
    except Exception as e:
        return {"error": "截图失败：%s" % e}
    if max_width:
        _downscale_png(dest, max_width)
    width, height = png_dimensions(dest)
    screen = screen_geometry()
    if not screen and width:
        screen = {"origin_x": 0, "origin_y": 0, "width": width,
                  "height": height, "dpi": 96, "dpi_scale": 1.0}
    try:
        from ..core.config import save_json
        save_json(DATA_DIR / "last_screenshot.json",
                  {"path": str(dest), "ts": time.time(), "width": width,
                   "height": height, "screen": screen})
    except Exception:
        pass
    _step("已截图 %dx%d" % (width, height), screenshot=str(dest))
    return {"path": str(dest), "width": width, "height": height,
            "screen": screen}


# ---------- 截图 ----------
def tool_screenshot_screen(args, cfg=None):
    result = capture_screen()
    if result.get("error"):
        return result["error"]
    _log("screenshot_screen", "全屏截图 %s" % Path(result["path"]).name)
    return "已截图（%dx%d），保存在 %s。仪表盘「电脑」页能实时预览。" % (
        result["width"], result["height"], result["path"])


# ---------- 鼠标 / 键盘 ----------
def _win_user32():
    import ctypes
    return ctypes.windll.user32


def _mouse_event_win(dx, dy, flags):
    user32 = _win_user32()
    if dx is not None and dy is not None:
        user32.SetCursorPos(int(dx), int(dy))
    if flags:
        user32.mouse_event(flags, 0, 0, 0, 0)


_MOUSE_FLAGS = {"left_down": 0x0002, "left_up": 0x0004,
                "right_down": 0x0008, "right_up": 0x0010,
                "middle_down": 0x0020, "middle_up": 0x0040}


def _xdotool(*argv):
    if not shutil.which("xdotool"):
        return None
    return _run(["xdotool"] + list(argv))



def mouse_position():
    """当前鼠标坐标；拿不到返回 None。"""
    try:
        if IS_WIN:
            import ctypes

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            if _win_user32().GetCursorPos(ctypes.byref(pt)):
                return {"x": int(pt.x), "y": int(pt.y)}
        elif IS_MAC:
            rc, out, _err = _run(["osascript", "-e",
                                  'tell application "System Events" to get position of mouse'])
            nums = re.findall(r"-?\d+", out)
            if rc == 0 and len(nums) >= 2:
                return {"x": int(nums[0]), "y": int(nums[1])}
        else:
            r = _xdotool("getmouselocation", "--shell")
            if r and r[0] == 0:
                vals = dict(re.findall(r"([XY])=(-?\d+)", r[1]))
                if "X" in vals and "Y" in vals:
                    return {"x": int(vals["X"]), "y": int(vals["Y"])}
    except Exception:
        pass
    return None


def _raw_mouse_move(x, y):
    if IS_WIN:
        _mouse_event_win(x, y, 0)
        return ""
    if IS_MAC:
        rc, _out, err = _run(["osascript", "-e",
                              'tell application "System Events" to '
                              'set position of mouse to {%d, %d}' % (x, y)])
        return "" if rc == 0 else "移动鼠标失败：%s（macOS 可能需要辅助功能权限）" % err
    r = _xdotool("mousemove", str(int(x)), str(int(y)))
    if r is None:
        return "移动鼠标失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。"
    return "" if r[0] == 0 else "移动鼠标失败：%s" % (r[2] or r[1])


def smooth_mouse_move(x, y, duration=0.45, label=""):
    """平滑移动（缓入缓出），仪表盘同步鼠标位置；返回错误字符串或 ''。"""
    x, y = int(round(float(x))), int(round(float(y)))
    start = mouse_position() or {"x": x, "y": y}
    steps = max(8, min(40, int(float(duration or 0.45) / 0.016)))
    for i in range(1, steps + 1):
        t = i / steps
        ease = t * t * (3 - 2 * t)
        cx = int(round(start["x"] + (x - start["x"]) * ease))
        cy = int(round(start["y"] + (y - start["y"]) * ease))
        err = _raw_mouse_move(cx, cy)
        if err:
            return err
        if i == steps or i % 6 == 0:
            _step("鼠标平滑移动到 (%d, %d)%s" % (
                cx, cy, "：" + label if label else ""),
                mouse={"x": cx, "y": cy},
                target={"x": x, "y": y, "label": label} if label else None)
        if i < steps:
            time.sleep(max(0.008, float(duration or 0.45) / steps))
    return ""


def tool_mouse_move(args, cfg=None):
    x, y = args.get("x"), args.get("y")
    if x is None or y is None:
        return "没说鼠标移到哪（给 x、y 坐标）。"
    paused = _paused()
    if paused:
        return paused
    if not _has_display():
        return _no_gui("移动鼠标")
    try:
        if args.get("smooth", True):
            err = smooth_mouse_move(x, y, args.get("duration", 0.45))
        else:
            err = _raw_mouse_move(int(x), int(y))
        if err:
            return err
    except Exception as e:
        return "移动鼠标失败：%s" % e
    _log("mouse_move", "鼠标移到 (%s, %s)" % (x, y))
    return "鼠标已移到 (%s, %s)。" % (x, y)


def tool_mouse_click(args, cfg=None):
    x, y = args.get("x"), args.get("y")
    button = str(args.get("button") or "left").lower()
    if button not in ("left", "right", "middle"):
        button = "left"
    clicks = 2 if args.get("double") else 1
    paused = _paused()
    if paused:
        return paused
    if not _has_display():
        return _no_gui("点击鼠标")
    if x is not None and y is not None:
        label = str(args.get("label") or "")
        err = smooth_mouse_move(x, y, args.get("duration", 0.45), label)
        if err:
            return err
        _step("悬停确认目标 (%s, %s)%s" % (
            x, y, "：" + label if label else ""),
            mouse={"x": int(x), "y": int(y)},
            target={"x": int(x), "y": int(y), "label": label})
        time.sleep(float(args.get("hover_seconds", 0.25)))
        x = y = None  # 已平滑到位，点击当前位置，避免瞬移
    try:
        if IS_WIN:
            for _ in range(clicks):
                _mouse_event_win(x, y, _MOUSE_FLAGS[button + "_down"])
                time.sleep(0.05)
                _mouse_event_win(None, None, _MOUSE_FLAGS[button + "_up"])
                time.sleep(0.08)
        elif IS_MAC:
            pos = mouse_position()
            if pos is None:
                return "macOS 点击需要先给 x、y 坐标定位。"
            script = ('tell application "System Events" to click at {%d, %d}'
                      % (pos["x"], pos["y"]))
            for _ in range(clicks):
                rc, out, err = _run(["osascript", "-e", script])
                if rc != 0:
                    return "点击失败：%s（macOS 可能需要辅助功能权限）" % err
        else:
            argv = []
            if x is not None and y is not None:
                argv += ["mousemove", str(int(x)), str(int(y))]
            btn = {"left": "1", "middle": "2", "right": "3"}[button]
            argv += ["click", "--repeat", str(clicks), btn]
            r = _xdotool(*argv)
            if r is None:
                return "点击失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。"
    except Exception as e:
        return "点击失败：%s" % e
    pos = mouse_position() or {}
    where = "(%s, %s)" % (pos.get("x"), pos.get("y")) if pos else "当前位置"
    _log("mouse_click", "%s键%s点击 %s" % (
        {"left": "左", "right": "右", "middle": "中"}[button],
        "双" if clicks == 2 else "", where))
    return "已在%s%s键%s点击。" % (where, {"left": "左", "right": "右",
                                          "middle": "中"}[button],
                                   "双" if clicks == 2 else "")


def tool_mouse_drag(args, cfg=None):
    try:
        x1, y1 = int(args["from_x"]), int(args["from_y"])
        x2, y2 = int(args["to_x"]), int(args["to_y"])
    except Exception:
        return "拖拽要给 from_x/from_y（起点）和 to_x/to_y（终点）。"
    paused = _paused()
    if paused:
        return paused
    if not _has_display():
        return _no_gui("拖拽鼠标")
    _step("拖拽 (%d,%d)→(%d,%d)" % (x1, y1, x2, y2),
          mouse={"x": x1, "y": y1}, target={"x": x2, "y": y2, "label": "拖拽终点"})
    try:
        if IS_WIN:
            _mouse_event_win(x1, y1, _MOUSE_FLAGS["left_down"])
            steps = 20
            for i in range(1, steps + 1):
                _mouse_event_win(x1 + (x2 - x1) * i // steps,
                                 y1 + (y2 - y1) * i // steps, 0)
                time.sleep(0.02)
            _mouse_event_win(x2, y2, _MOUSE_FLAGS["left_up"])
        elif IS_MAC:
            return ("macOS 上拖拽要用辅助功能 API，当前版本还做不了。"
                    "可以改用键盘快捷键或让我打开程序后用浏览器自动化。")
        else:
            r = _xdotool("mousemove", str(x1), str(y1), "mousedown", "1",
                         "mousemove", "--sync", str(x2), str(y2),
                         "mouseup", "1")
            if r is None:
                return "拖拽失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。"
    except Exception as e:
        return "拖拽失败：%s" % e
    _log("mouse_drag", "拖拽 (%d,%d)→(%d,%d)" % (x1, y1, x2, y2))
    return "已拖拽：(%d, %d) → (%d, %d)。" % (x1, y1, x2, y2)


def _sendkeys_escape(text):
    out = []
    for ch in text:
        if ch in "+^%~(){}[]":
            out.append("{%s}" % ch)
        elif ch == "\n":
            out.append("{ENTER}")
        elif ch == "\t":
            out.append("{TAB}")
        else:
            out.append(ch)
    return "".join(out)


def tool_keyboard_type(args, cfg=None):
    text = str(args.get("text") or "")
    if not text:
        return "没说要打什么字。"
    paused = _paused()
    if paused:
        return paused
    if not _has_display():
        return _no_gui("键盘输入")
    _step("键盘输入 %d 个字" % len(text))
    try:
        if IS_WIN:
            script = ("Add-Type -AssemblyName System.Windows.Forms; "
                      "[System.Windows.Forms.SendKeys]::SendWait('%s')"
                      % _sendkeys_escape(text).replace("'", "''"))
            rc, out, err = _powershell(script)
            if rc != 0:
                return "打字失败：%s" % (err or out)
        elif IS_MAC:
            script = ('tell application "System Events" to keystroke "%s"'
                      % text.replace("\\", "\\\\").replace('"', '\\"'))
            rc, out, err = _run(["osascript", "-e", script])
            if rc != 0:
                return "打字失败：%s（macOS 可能需要辅助功能权限）" % err
        else:
            r = _xdotool("type", "--delay", "20", "--", text)
            if r is None:
                return "打字失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。"
    except Exception as e:
        return "打字失败：%s" % e
    _log("keyboard_type", "键盘输入 %d 个字" % len(text))
    return "已输入 %d 个字。" % len(text)


_HOTKEY_WIN = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+",
               "win": "^{ESC}", "enter": "{ENTER}", "esc": "{ESC}",
               "tab": "{TAB}", "space": " ", "backspace": "{BS}",
               "delete": "{DEL}", "home": "{HOME}", "end": "{END}",
               "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}",
               "right": "{RIGHT}", "f1": "{F1}", "f2": "{F2}", "f3": "{F3}",
               "f4": "{F4}", "f5": "{F5}", "f6": "{F6}", "f7": "{F7}",
               "f8": "{F8}", "f9": "{F9}", "f10": "{F10}", "f11": "{F11}",
               "f12": "{F12}"}


def tool_keyboard_hotkey(args, cfg=None):
    keys = args.get("keys")
    if isinstance(keys, str):
        keys = [k.strip() for k in keys.replace("+", " ").split() if k.strip()]
    if not keys:
        return "没说按什么快捷键（如 keys=[\"ctrl\",\"s\"]）。"
    keys = [str(k).lower() for k in keys]
    paused = _paused()
    if paused:
        return paused
    if not _has_display():
        return _no_gui("按快捷键")
    _step("按快捷键 %s" % "+".join(keys))
    try:
        if IS_WIN and any(k in ("win", "windows", "meta", "super")
                          for k in keys):
            # Win+E / Win+R 等必须用 keybd_event，SendKeys 的 ^{ESC} 不是 Win 键。
            vk = {"win": 0x5B, "windows": 0x5B, "meta": 0x5B, "super": 0x5B,
                  "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10,
                  "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20,
                  "backspace": 0x08, "delete": 0x2E, "home": 0x24,
                  "end": 0x23, "up": 0x26, "down": 0x28, "left": 0x25,
                  "right": 0x27}
            codes = []
            for k in keys:
                if k in vk:
                    codes.append(vk[k])
                elif len(k) == 1:
                    codes.append(ord(k.upper()))
                elif k.startswith("f") and k[1:].isdigit():
                    codes.append(0x70 + int(k[1:]) - 1)
                else:
                    return "快捷键失败：不认识的键 %s" % k
            user32 = _win_user32()
            for code in codes:
                user32.keybd_event(code, 0, 0, 0)
                time.sleep(0.03)
            for code in reversed(codes):
                user32.keybd_event(code, 0, 0x0002, 0)
        elif IS_WIN:
            seq = "".join(_HOTKEY_WIN.get(k, k) for k in keys)
            script = ("Add-Type -AssemblyName System.Windows.Forms; "
                      "[System.Windows.Forms.SendKeys]::SendWait('%s')"
                      % seq.replace("'", "''"))
            rc, out, err = _powershell(script)
            if rc != 0:
                return "快捷键失败：%s" % (err or out)
        elif IS_MAC:
            mods = {"cmd": "command down", "command": "command down",
                    "ctrl": "control down", "control": "control down",
                    "alt": "option down", "option": "option down",
                    "shift": "shift down"}
            main = [k for k in keys if k not in mods]
            using = ", ".join(mods[k] for k in keys if k in mods)
            key = main[-1] if main else ""
            script = ('tell application "System Events" to keystroke "%s"%s'
                      % (key, (" using {%s}" % using) if using else ""))
            rc, out, err = _run(["osascript", "-e", script])
            if rc != 0:
                return "快捷键失败：%s（macOS 可能需要辅助功能权限）" % err
        else:
            combo = "+".join(
                {"ctrl": "ctrl", "control": "ctrl", "win": "super",
                 "cmd": "super"}.get(k, k) for k in keys)
            r = _xdotool("key", combo)
            if r is None:
                return "快捷键失败：这台 Linux 没装 xdotool（sudo apt install xdotool）。"
    except Exception as e:
        return "快捷键失败：%s" % e
    _log("keyboard_hotkey", "快捷键 %s" % "+".join(keys))
    return "已按下快捷键：%s。" % "+".join(keys)


# ---------- 程序 / 窗口：能直达不点击 ----------
def list_windows_data():
    """返回 ([{pid,process,title}], error)。"""
    try:
        if IS_WIN:
            script = ("Get-Process | Where-Object {$_.MainWindowTitle} | "
                      "ForEach-Object { \"$($_.Id)`t$($_.ProcessName)`t"
                      "$($_.MainWindowTitle)\" }")
            rc, out, err = _powershell(script)
            if rc != 0:
                return [], "列窗口失败：%s" % (err or out)
            rows = []
            for row in out.splitlines():
                if "\t" not in row:
                    continue
                pid, process, title = row.split("\t", 2)
                rows.append({"pid": pid, "process": process, "title": title})
            return rows, ""
        if IS_MAC:
            script = ('tell application "System Events" to get name of '
                      'every process whose visible is true')
            rc, out, err = _run(["osascript", "-e", script])
            if rc != 0:
                return [], "列窗口失败：%s" % err
            return [{"pid": "", "process": n.strip(), "title": n.strip()}
                    for n in out.split(",") if n.strip()], ""
        r = _xdotool("search", "--onlyvisible", "--name", ".",
                     "getwindowname", "%@")
        if r is None:
            return [], "列窗口需要 xdotool（sudo apt install xdotool）。"
        return [{"pid": "", "process": "", "title": n}
                for n in r[1].splitlines() if n.strip()], ""
    except Exception as e:
        return [], "列窗口失败：%s" % e


def wait_for_window(title, timeout=10, poll=0.4, lister=None, sleep=None):
    """等待标题含 title 的窗口出现；返回窗口 dict 或 None。"""
    title = str(title or "").strip().lower()
    if not title:
        return None
    lister = lister or (lambda: list_windows_data()[0])
    sleep = sleep or time.sleep
    deadline = time.time() + max(0, float(timeout or 0))
    while True:
        for row in lister() or []:
            if title in str(row.get("title") or "").lower() or \
                    title in str(row.get("process") or "").lower():
                return row
        if time.time() >= deadline:
            return None
        sleep(min(float(poll or 0.4), max(0.01, deadline - time.time())))


def tool_wait_window(args, cfg=None):
    title = str(args.get("title") or args.get("name") or "").strip()
    if not title:
        return "没说等哪个窗口（给 title 标题关键词）。"
    timeout = float(args.get("timeout", 10))
    _step("等待窗口出现：%s（最多 %g 秒）" % (title, timeout))
    row = wait_for_window(title, timeout=timeout)
    if row:
        _step("窗口已出现：%s" % row.get("title"), last_result=row.get("title"))
        return "窗口已出现：%s%s。" % (
            row.get("title"),
            ("（进程 %s）" % row.get("process")) if row.get("process") else "")
    return ("等了 %g 秒没等到标题含「%s」的窗口。先 list_windows 看看，"
            "或检查程序是不是还在加载。" % (timeout, title))


def _execute_open_plan(plan):
    command = plan["command"]
    # explorer / Linux 程序用 Popen；start/open/xdg-open 等它返回结果。
    if command[0] == "explorer.exe" or plan.get("method") == "exec_program":
        subprocess.Popen(command, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return 0, "", ""
    return _run(command, timeout=20)


def tool_open_target(args, cfg=None):
    """直达打开文件夹/文件/程序/网址：路径或程序名，不点桌面图标。"""
    target = str(args.get("target") or args.get("path")
                 or args.get("app") or args.get("name") or "").strip()
    paused = _paused()
    if paused:
        return paused
    from ..core.takeover import direct_open_plan
    plan = direct_open_plan(target, cfg=cfg)
    if not plan.get("ok"):
        return plan.get("error") or "打开失败。"
    _step(plan["description"])
    try:
        rc, out, err = _execute_open_plan(plan)
    except FileNotFoundError:
        return ("没找到程序「%s」。给我它的完整路径"
                "（如 C:\\Program Files\\...\\app.exe）我就能直达打开。" % target)
    except Exception as e:
        return "打开失败：%s" % e
    if rc != 0:
        if plan["kind"] == "app":
            return ("没找到程序「%s」。给我它的完整路径"
                    "（如 C:\\Program Files\\...\\app.exe）我就能直达打开。" % target)
        return "打开失败：%s" % (err or out or plan["description"])
    note = ""
    title = str(args.get("window_title") or plan.get("window_title") or "")
    if args.get("wait_window", True) and title and _has_display():
        timeout = float(args.get("timeout", 8))
        _step("已直达打开，等待窗口：%s" % title)
        row = wait_for_window(title, timeout=timeout)
        if row:
            note = "窗口已出现：%s。" % row.get("title")
            _step(note, last_result=note)
        else:
            note = ("已发出直达打开命令，但 %g 秒内没等到标题含「%s」的窗口，"
                    "可能还在加载；先 list_windows 确认，不要乱点。" % (timeout, title))
    _log("open_target", plan["description"])
    return "已%s。%s" % (plan["description"], note)


def tool_open_app(args, cfg=None):
    app = str(args.get("app") or args.get("name") or "").strip()
    if not app:
        return "没说要打开什么程序（如 app=\"记事本\" 或 app=\"notepad\"）。"
    return tool_open_target(dict(args, target=app), cfg=cfg)


def tool_list_windows(args, cfg=None):
    rows, err = list_windows_data()
    if err:
        return err
    lines = ["- pid %s [%s] %s" % (r["pid"], r["process"], r["title"])
             if r.get("pid") else "- " + r["title"] for r in rows]
    return "现在打开的窗口：\n" + ("\n".join(lines) if lines else "（没有可见窗口）")


def tool_focus_window(args, cfg=None):
    title = str(args.get("title") or args.get("name") or "").strip()
    if not title:
        return "没说要切到哪个窗口（给 title 关键词，先 list_windows 看）。"
    paused = _paused()
    if paused:
        return paused
    _step("聚焦窗口：%s" % title)
    try:
        if IS_WIN:
            script = (
                "$p = Get-Process | Where-Object {$_.MainWindowTitle -like "
                "'*%s*'} | Select-Object -First 1; "
                "if (-not $p) { exit 2 }; "
                "Add-Type @'\nusing System; using System.Runtime.InteropServices;\n"
                "public class W { [DllImport(\"user32.dll\")] public static "
                "extern bool SetForegroundWindow(IntPtr h); "
                "[DllImport(\"user32.dll\")] public static extern bool "
                "ShowWindow(IntPtr h,int n); }\n'@; "
                "[W]::ShowWindow($p.MainWindowHandle,9) | Out-Null; "
                "[W]::SetForegroundWindow($p.MainWindowHandle) | Out-Null; "
                "Write-Output $p.MainWindowTitle"
                % title.replace("'", "''"))
            rc, out, err = _powershell(script)
            if rc == 2:
                return "没找到标题含「%s」的窗口。先 list_windows 看看有哪些。" % title
            if rc != 0:
                return "切换窗口失败：%s" % (err or out)
            _log("focus_window", "切到窗口 %s" % out)
            _step("已聚焦窗口：%s" % out, last_result=out)
            return "已切到窗口：%s。" % out
        if IS_MAC:
            rc, out, err = _run(["osascript", "-e",
                                 'tell application "%s" to activate'
                                 % title.replace('"', '\\"')])
            if rc != 0:
                return "切换窗口失败：%s" % err
            _log("focus_window", "切到 %s" % title)
            return "已切到：%s。" % title
        r = _xdotool("search", "--name", title, "windowactivate")
        if r is None:
            return "切换窗口需要 xdotool（sudo apt install xdotool）。"
        if r[0] != 0:
            return "没找到标题含「%s」的窗口。" % title
        _log("focus_window", "切到窗口 %s" % title)
        return "已切到窗口：%s。" % title
    except Exception as e:
        return "切换窗口失败：%s" % e


# ---------- 视觉定位点击：截图 -> 多模态定位 -> 平滑移动 -> 验证重试 ----------
def _vision_json(cfg, prompt, image_path):
    from ..core.brain import call_llm
    from ..core.loop import model_supports_vision
    cfg = cfg or {}
    if not model_supports_vision(cfg.get("model")):
        raise RuntimeError(
            "当前模型 %s 不支持看图，视觉定位用不了。换多模态模型"
            "（qwen-vl / glm-4v / gpt-4o 等）或把备用模型配成多模态；"
            "能直达打开的东西我仍会用路径/程序名打开，不靠点击。"
            % cfg.get("model"))
    data = Path(image_path).read_bytes()
    image_url = "data:image/png;base64," + base64.b64encode(data).decode()
    message = call_llm(cfg, [
        {"role": "system", "content": "你是屏幕元素定位器，只输出 JSON，不要解释。"},
        {"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]},
    ])
    from ..core.takeover import parse_vision_json
    parsed = parse_vision_json(message.get("content") or "")
    if parsed is None:
        raise RuntimeError("视觉模型没返回可解析的 JSON 坐标：%s"
                           % str(message.get("content") or "")[:200])
    return parsed


def visual_click_impl(target, expected="", cfg=None, button="left",
                      double=False, max_attempts=3, capture=None,
                      locate=None, verify=None, mover=None, clicker=None,
                      sleep=None):
    """可注入 mock 的视觉点击核心。返回中文结果字符串。"""
    from ..core.takeover import map_screenshot_point
    target = str(target or "").strip()
    if not target:
        return "没说要点什么（给 target 元素描述，如「保存按钮」）。"
    attempts = max(1, min(3, int(max_attempts or 3)))
    capture = capture or (lambda: capture_screen(max_width=1600))
    sleep = sleep or time.sleep

    def _locate(shot):
        if locate:
            return locate(shot, target)
        return _vision_json(
            cfg,
            "截图尺寸 %dx%d。定位「%s」的中心点。只输出 JSON："
            "{\"found\":true,\"x\":像素x,\"y\":像素y,"
            "\"coordinate_space\":\"pixel\",\"confidence\":0到1,"
            "\"label\":\"你看到的元素\"}。找不到输出 {\"found\":false}。"
            % (shot["width"], shot["height"], target),
            shot["path"])

    def _verify(shot):
        if verify:
            return verify(shot, expected or target)
        if not expected:
            return {"ok": True, "reason": "未给预期结果，点后截图已留存"}
        return _vision_json(
            cfg,
            "这是点击后的截图。判断是否达到预期：「%s」。只输出 JSON："
            "{\"ok\":true或false,\"reason\":\"简短原因\"}。" % expected,
            shot["path"])

    def _move(x, y):
        if mover:
            return mover(x, y, target)
        return smooth_mouse_move(x, y, 0.45, target)

    def _click(x, y):
        if clicker:
            return clicker(x, y, button, double)
        return tool_mouse_click(
            {"x": x, "y": y, "button": button, "double": double,
             "label": target, "hover_seconds": 0.3}, cfg=cfg)

    last_reason = ""
    for attempt in range(1, attempts + 1):
        paused = _paused()
        if paused:
            return paused
        _step("视觉定位第 %d/%d 次：截图找「%s」" % (attempt, attempts, target))
        shot = capture()
        if shot.get("error"):
            return shot["error"]
        try:
            found = _locate(shot)
        except Exception as e:
            return "视觉定位失败：%s" % e
        if not found or not found.get("found", True):
            last_reason = "截图里没找到「%s」" % target
            _step(last_reason, screenshot=shot.get("path"))
            continue
        screen = shot.get("screen") or {}
        try:
            point = map_screenshot_point(
                found.get("x"), found.get("y"), shot["width"], shot["height"],
                screen.get("width") or shot["width"],
                screen.get("height") or shot["height"],
                origin_x=screen.get("origin_x", 0),
                origin_y=screen.get("origin_y", 0),
                coordinate_space=found.get("coordinate_space", "pixel"))
        except Exception as e:
            last_reason = "定位坐标换算失败：%s" % e
            continue
        label = str(found.get("label") or target)
        _step("已定位「%s」到 (%d, %d)，平滑移动并悬停确认" % (
            label, point["x"], point["y"]),
            target={"x": point["x"], "y": point["y"], "label": label},
            screenshot=shot.get("path"))
        err = _move(point["x"], point["y"])
        if err:
            return err
        sleep(0.3)  # 悬停高亮确认，不盲点
        result = _click(point["x"], point["y"])
        if isinstance(result, str) and ("失败" in result or "暂停" in result):
            return result
        sleep(0.6)  # 等界面响应/加载
        after = capture()
        if after.get("error"):
            return "已点击「%s」(%d, %d)，但点后截图验证失败：%s" % (
                label, point["x"], point["y"], after["error"])
        try:
            verdict = _verify(after)
        except Exception as e:
            return "已点击「%s」(%d, %d)，但验证模型出错：%s" % (
                label, point["x"], point["y"], e)
        if verdict.get("ok"):
            msg = ("已视觉定位并点击「%s」(%d, %d)，第 %d 次尝试后截图验证通过：%s"
                   % (label, point["x"], point["y"], attempt,
                      verdict.get("reason") or "达到预期"))
            _step(msg, mouse={"x": point["x"], "y": point["y"]},
                  target={"x": point["x"], "y": point["y"], "label": label},
                  screenshot=after.get("path"), last_result=msg)
            _log("visual_click", msg)
            return msg
        last_reason = str(verdict.get("reason") or "点后没达到预期")
        _step("第 %d 次点击未达预期：%s，重新截图定位纠正" % (attempt, last_reason),
              screenshot=after.get("path"))
    msg = ("视觉点击「%s」试了 %d 次仍没达到预期：%s。"
           "我已停手汇报，没有继续乱点；请确认目标是否在当前窗口，"
           "或让我改用路径直达/快捷键。" % (target, attempts, last_reason))
    _step(msg, active=False, last_result=msg)
    _log("visual_click", msg, ok=False)
    return msg


def tool_visual_click(args, cfg=None):
    return visual_click_impl(
        args.get("target") or args.get("label") or "",
        expected=args.get("expected") or "", cfg=cfg,
        button=str(args.get("button") or "left").lower(),
        double=bool(args.get("double")),
        max_attempts=args.get("max_attempts", 3))


def tool_takeover_status(args, cfg=None):
    from ..core.takeover import takeover_state
    state = takeover_state()
    pos = mouse_position()
    if pos:
        state["mouse"] = pos
    return json.dumps(state, ensure_ascii=False)



# ---------- 剪贴板 ----------
def tool_clipboard_get(args, cfg=None):
    try:
        if IS_WIN:
            rc, out, err = _powershell("Get-Clipboard -Raw")
            if rc != 0:
                return "读剪贴板失败：%s" % (err or out)
            text = out
        elif IS_MAC:
            rc, out, err = _run(["pbpaste"])
            text = out
        else:
            text = ""
            for cmd in (["xclip", "-selection", "clipboard", "-o"],
                        ["xsel", "--clipboard", "--output"],
                        ["wl-paste"]):
                if shutil.which(cmd[0]):
                    rc, out, err = _run(cmd)
                    text = out
                    break
            else:
                return "读剪贴板需要 xclip（sudo apt install xclip）。"
    except Exception as e:
        return "读剪贴板失败：%s" % e
    _log("clipboard_get", "读取剪贴板（%d 字）" % len(text))
    return text[:8000] if text else "（剪贴板是空的）"


def tool_clipboard_set(args, cfg=None):
    text = str(args.get("text") or "")
    try:
        if IS_WIN:
            script = ("Set-Clipboard -Value '%s'"
                      % text.replace("'", "''"))
            rc, out, err = _powershell(script)
            if rc != 0:
                return "写剪贴板失败：%s" % (err or out)
        elif IS_MAC:
            proc = subprocess.run(["pbcopy"], input=text.encode("utf-8"),
                                  capture_output=True, timeout=15)
            if proc.returncode != 0:
                return "写剪贴板失败。"
        else:
            done = False
            for cmd in (["xclip", "-selection", "clipboard"],
                        ["xsel", "--clipboard", "--input"], ["wl-copy"]):
                if shutil.which(cmd[0]):
                    proc = subprocess.run(cmd, input=text.encode("utf-8"),
                                          capture_output=True, timeout=15)
                    done = proc.returncode == 0
                    break
            if not done:
                return "写剪贴板需要 xclip（sudo apt install xclip）。"
    except Exception as e:
        return "写剪贴板失败：%s" % e
    _log("clipboard_set", "写入剪贴板（%d 字）" % len(text))
    return "已把 %d 个字放进剪贴板，你按 Ctrl+V 就能粘贴。" % len(text)


# ---------- 系统信息 / 音量 / 亮度 ----------
def _fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%s %s" % (round(n, 1), unit)
        n = n / 1024.0


def tool_system_info(args, cfg=None):
    lines = ["系统：%s %s（%s）" % (platform.system(), platform.release(),
                                     platform.machine()),
             "电脑名：%s" % platform.node(),
             "CPU 核心：%s" % (os.cpu_count() or "未知")]
    try:
        if IS_WIN:
            script = ("$os=Get-CimInstance Win32_OperatingSystem; "
                      "$cpu=Get-CimInstance Win32_Processor | "
                      "Select-Object -First 1; "
                      "$bat=Get-CimInstance Win32_Battery | "
                      "Select-Object -First 1; "
                      "\"CPU=$($cpu.Name)\"; "
                      "\"内存总=$([math]::Round($os.TotalVisibleMemorySize/1MB,1))GB\"; "
                      "\"内存空闲=$([math]::Round($os.FreePhysicalMemory/1MB,1))GB\"; "
                      "if($bat){\"电池=$($bat.EstimatedChargeRemaining)%\"}")
            rc, out, err = _powershell(script)
            if rc == 0 and out:
                lines.extend(out.splitlines())
        elif IS_MAC:
            rc, out, _ = _run(["sysctl", "-n", "machdep.cpu.brand_string"])
            if out:
                lines.append("CPU=" + out)
            rc, out, _ = _run(["sysctl", "-n", "hw.memsize"])
            if out.isdigit():
                lines.append("内存总=%s" % _fmt_bytes(int(out)))
            rc, out, _ = _run(["pmset", "-g", "batt"])
            for row in out.splitlines():
                if "%" in row:
                    lines.append("电池：" + row.strip())
                    break
        else:
            try:
                mem = {}
                for row in Path("/proc/meminfo").read_text().splitlines():
                    key, _, val = row.partition(":")
                    mem[key.strip()] = val.strip()
                if "MemTotal" in mem:
                    lines.append("内存总=%s" % _fmt_bytes(
                        int(mem["MemTotal"].split()[0]) * 1024))
                if "MemAvailable" in mem:
                    lines.append("内存可用=%s" % _fmt_bytes(
                        int(mem["MemAvailable"].split()[0]) * 1024))
            except Exception:
                pass
            for bat in Path("/sys/class/power_supply").glob("BAT*/capacity"):
                lines.append("电池=%s%%" % bat.read_text().strip())
                break
    except Exception:
        pass
    try:
        usage = shutil.disk_usage(str(Path.home()))
        lines.append("主硬盘：共 %s，空闲 %s"
                     % (_fmt_bytes(usage.total), _fmt_bytes(usage.free)))
    except Exception:
        pass
    _log("system_info", "查看系统信息")
    return "\n".join(lines)


def tool_set_volume(args, cfg=None):
    try:
        level = max(0, min(100, int(args.get("level"))))
    except Exception:
        return "没说音量调到多少（level 给 0-100）。"
    try:
        if IS_WIN:
            # 用媒体键步进调音量（零依赖）：先静音步进到 0 再升到目标
            script = (
                "$w=New-Object -ComObject WScript.Shell; "
                "1..50 | ForEach-Object { $w.SendKeys([char]174) }; "
                "$steps=[math]::Round(%d/2); "
                "if($steps -gt 0){ 1..$steps | ForEach-Object "
                "{ $w.SendKeys([char]175) } }" % level)
            rc, out, err = _powershell(script)
            if rc != 0:
                return "调音量失败：%s" % (err or out)
        elif IS_MAC:
            rc, out, err = _run(["osascript", "-e",
                                 "set volume output volume %d" % level])
            if rc != 0:
                return "调音量失败：%s" % err
        else:
            done = False
            for cmd in (["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                         "%d%%" % level],
                        ["amixer", "set", "Master", "%d%%" % level]):
                if shutil.which(cmd[0]):
                    rc, out, err = _run(cmd)
                    done = rc == 0
                    if done:
                        break
            if not done:
                return "调音量失败：没找到 pactl/amixer。"
    except Exception as e:
        return "调音量失败：%s" % e
    _log("set_volume", "音量调到 %d" % level)
    return "音量已调到约 %d。" % level


def tool_set_brightness(args, cfg=None):
    try:
        level = max(0, min(100, int(args.get("level"))))
    except Exception:
        return "没说亮度调到多少（level 给 0-100）。"
    try:
        if IS_WIN:
            script = ("(Get-WmiObject -Namespace root/WMI -Class "
                      "WmiMonitorBrightnessMethods).WmiSetBrightness(1,%d)"
                      % level)
            rc, out, err = _powershell(script)
            if rc != 0:
                return ("调亮度失败：%s（台式机外接显示器通常调不了，"
                        "笔记本内置屏才行）" % (err or out))
        elif IS_MAC:
            return ("macOS 调亮度需要额外工具，当前版本做不了。"
                    "你按键盘上的亮度键调，或者让我用快捷键试试。")
        else:
            if shutil.which("brightnessctl"):
                rc, out, err = _run(["brightnessctl", "set", "%d%%" % level])
                if rc != 0:
                    return "调亮度失败：%s" % err
            else:
                return "调亮度需要 brightnessctl（sudo apt install brightnessctl）。"
    except Exception as e:
        return "调亮度失败：%s" % e
    _log("set_brightness", "亮度调到 %d" % level)
    return "亮度已调到 %d。" % level


# ---------- 自我更新 ----------
def tool_check_update(args, cfg=None):
    from ..core.config import VERSION
    from ..core.updater import check_update
    result = check_update()
    if result.get("error"):
        return ("我现在是 v%s。查最新版没查成：%s"
                % (VERSION, result["error"]))
    if result.get("has_update"):
        notes = ("\n更新说明：\n" + result["notes"]) if result.get("notes") else ""
        return ("有新版本！我现在是 v%s，最新是 v%s。%s\n"
                "你说一声「更新吧」，我就自己更新（配置和记忆都会保留），"
                "更新完重启生效。" % (VERSION, result["latest"], notes))
    return "我现在是 v%s，已经是最新版了（刚去 GitHub 仓库查过）。" % VERSION


def tool_self_update(args, cfg=None):
    from ..core.config import VERSION
    from ..core.updater import apply_update, check_update
    result = check_update()
    if result.get("error"):
        return "更新前检查失败：%s" % result["error"]
    if not result.get("has_update"):
        return "我已经是最新版 v%s，不用更新。" % VERSION
    backup_note = ""
    try:
        from ..core.learning import backup_before_upgrade
        backup_note = "已先备份你的数据到 %s。" % backup_before_upgrade()
    except Exception:
        pass
    ok, message, _detail = apply_update()
    _log("self_update", "自我更新到 v%s：%s" % (result["latest"], message), ok)
    if ok:
        return ("已从 v%s 更新到 v%s。%s%s\n"
                "请重启我让新版生效：在终端运行 olaagent gateway restart，"
                "或关掉窗口重新打开。" % (VERSION, result["latest"],
                                           backup_note, message))
    return "更新没成功：%s%s" % (message, backup_note)
