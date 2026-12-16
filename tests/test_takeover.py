# -*- coding: utf-8 -*-
"""可靠电脑接管测试：直达计划、坐标换算、视觉重试、等待窗口、暂停。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "olaagent"))
os.environ.setdefault("OLA_AGENT_HOME", tempfile.mkdtemp(prefix="ola-takeover-"))
user_home = Path(tempfile.mkdtemp(prefix="ola-user-"))
os.environ["OLA_USER_HOME"] = str(user_home)
(user_home / "Desktop" / "奥拉").mkdir(parents=True)

from olaagent.core.takeover import (  # noqa: E402
    acceptance_cases, direct_open_plan, map_screenshot_point,
    parse_vision_json, pause_takeover, resume_takeover, takeover_state)
from olaagent.tools.desktop import visual_click_impl, wait_for_window  # noqa: E402
from olaagent.tools.registry import tool_definitions  # noqa: E402
from olaagent.memory.store import build_system_prompt  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed += 1
        print("FAIL", name, detail)


cfg = {"file_access": "full", "freedom": "high", "command_confirm": "dangerous",
       "name": "ola", "model": "qwen-vl"}
plan = direct_open_plan("桌面/奥拉", cfg=cfg, platform="win")
check("验收1 桌面奥拉 explorer 路径直达",
      plan["ok"] and plan["command"][0] == "explorer.exe"
      and plan["command"][1].endswith("Desktop\\奥拉".replace("\\", os.sep))
      and plan["window_title"] == "奥拉", str(plan))
plan = direct_open_plan("记事本", cfg=cfg, platform="win")
check("验收2 记事本 start 直达",
      plan["command"] == ["cmd", "/c", "start", "", "notepad"], str(plan))
plan = direct_open_plan("https://www.bing.com/search?q=olaagent",
                        cfg=cfg, platform="win")
check("验收3 浏览器网址直达", plan["kind"] == "url"
      and plan["command"][-1].startswith("https://"), str(plan))
plan = direct_open_plan("桌面/不存在的文件夹", cfg=cfg, platform="win")
check("不存在路径不瞎找图标", not plan["ok"] and "不会去桌面" in plan["error"])
check("验收用例三条", len(acceptance_cases()) == 3)

point = map_screenshot_point(800, 450, 1600, 900, 1920, 1080)
check("截图像素坐标映射真实屏幕", point["x"] == 960 and point["y"] == 540)
point = map_screenshot_point(500, 500, 1600, 900, 2560, 1440,
                             origin_x=-1920, coordinate_space="per_mille")
check("千分比+多屏负原点映射", point["x"] == -640 and point["y"] == 720)
point = map_screenshot_point(0.5, 0.5, 1600, 900, 3840, 2160,
                             coordinate_space="normalized", dpi_scale=2)
check("DPI 缩放映射", point["x"] == 960 and point["y"] == 540)
check("视觉 JSON 解析", parse_vision_json(
    '```json\n{"found":true,"x":10,"y":20}\n```')["x"] == 10)

# 等待窗口：第三次轮询出现
polls = {"n": 0}


def lister():
    polls["n"] += 1
    return [] if polls["n"] < 3 else [{"title": "奥拉 - 文件资源管理器",
                                       "process": "explorer"}]


row = wait_for_window("奥拉", timeout=2, poll=0.01, lister=lister,
                      sleep=lambda _s: None)
check("等待窗口出现", row and "奥拉" in row["title"] and polls["n"] == 3)

# 视觉点击：第一次验证失败，第二次重新定位成功
shots = {"n": 0}
moves, clicks = [], []


def capture():
    shots["n"] += 1
    return {"path": "/tmp/shot.png", "width": 1600, "height": 900,
            "screen": {"origin_x": 0, "origin_y": 0, "width": 1920,
                       "height": 1080}}


def locate(shot, target):
    return {"found": True, "x": 800, "y": 450, "label": "保存按钮"}


verdicts = iter([{"ok": False, "reason": "还没保存"},
                 {"ok": True, "reason": "标题已更新"}])
result = visual_click_impl(
    "保存按钮", expected="文件已保存", cfg=cfg, capture=capture,
    locate=locate, verify=lambda shot, expected: next(verdicts),
    mover=lambda x, y, label: moves.append((x, y)) or "",
    clicker=lambda x, y, button, double: clicks.append((x, y)) or "clicked",
    sleep=lambda _s: None)
check("视觉定位坐标换算后点击", clicks == [(960, 540), (960, 540)], str(clicks))
check("点后验证失败自动重试成功", "第 2 次" in result and "验证通过" in result,
      result)
check("平滑移动先于点击", moves == clicks)

# 三次都失败停手汇报
result = visual_click_impl(
    "不存在按钮", expected="完成", cfg=cfg, capture=capture,
    locate=lambda shot, target: {"found": False},
    verify=lambda shot, expected: {"ok": False},
    mover=lambda x, y, label: "", clicker=lambda *a: "clicked",
    sleep=lambda _s: None)
check("最多3次失败停手汇报", "试了 3 次" in result and "没有继续乱点" in result)

pause_takeover()
check("暂停接管状态", takeover_state()["paused"] is True)
result = visual_click_impl("保存按钮", cfg=cfg, capture=capture,
                           locate=locate,
                           verify=lambda shot, expected: {"ok": True},
                           mover=lambda x, y, label: "",
                           clicker=lambda *a: "clicked",
                           sleep=lambda _s: None)
check("暂停时视觉点击停手", "已暂停" in result)
resume_takeover()
check("恢复接管状态", takeover_state()["paused"] is False)

names = {t["function"]["name"] for t in tool_definitions(cfg)}
check("新工具注册", {"open_target", "visual_click", "wait_window",
                     "takeover_status"} <= names)
prompt = build_system_prompt(cfg)
check("系统提示可靠接管规则", "open_target" in prompt and "visual_click" in prompt
      and "绝不去桌面上找图标乱点" in prompt)
ui = (ROOT / "olaagent/olaagent/ui/index.html").read_text(encoding="utf-8")
check("仪表盘实时接管 UI", all(x in ui for x in (
    "实时接管", "takeoverAction('pause')", "refresh=1", "takeover-marker",
    "takeover-target", "startTakeoverPoll")))

print("\n%d/%d 通过" % (passed, passed + failed))
sys.exit(1 if failed else 0)
