#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""升级迁移回归测试（12.16.0.3，真机缺陷）。

ola 升级 12.16.0.3 后截图：新 UI 已生效，但说「在我桌面新建个文件夹」
仍被拒绝「文件只能放在 workspace」，且自称浅蓝猫头鹰。根因：更新保留
config.json/identity.md/memory.md/教训库，旧自由度与旧说法压住新能力。

本测试模拟老用户：config 旧值 sandbox/low/always（无迁移标记）、
identity 猫头鹰、memory/教训含「只能 workspace」→ 启动后必须：
freedom=high、file_access=full、桌面建文件夹成功、系统提示无旧限制
与猫头鹰身份、用户之后主动改低自由不被再次覆盖。双版一致。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name +
          ((" | " + str(extra)[:400]) if extra and not cond else ""))
    return cond


def make_old_env(tag):
    base = Path(tempfile.mkdtemp(prefix="ola-migrate-%s-" % tag))
    home, user = base / "app", base / "user"
    (home / "workspace").mkdir(parents=True)
    (home / "data" / "experience").mkdir(parents=True)
    (user / "Desktop").mkdir(parents=True)
    for name in ("VERSION", "providers.json"):
        src = ROOT / "olaagent" / name
        if src.exists():
            shutil.copy(src, home / name)
    # 老配置：旧自由度锁死，无 freedom_migrated 标记
    (home / "config.json").write_text(json.dumps({
        "name": "小太阳", "provider": "deepseek", "model": "deepseek-chat",
        "freedom": "low", "file_access": "sandbox",
        "command_confirm": "always",
    }, ensure_ascii=False), encoding="utf-8")
    (home / "identity.md").write_text(
        "# 我是谁\n\n我是 {{AGENT_NAME}}，一只住在你电脑里的浅蓝色猫头鹰。\n"
        "- 温暖、耐心。\n", encoding="utf-8")
    (home / "memory.md").write_text(
        "# 长期记忆\n- 主人喜欢浅蓝色\n"
        "- 我是小太阳，一只浅蓝色猫头鹰\n"
        "- 我的文件只能放在 workspace 文件夹里，没法往桌面写东西\n",
        encoding="utf-8")
    (home / "owner.md").write_text(
        "# 主人\n- 主人的智能体是浅蓝色猫头鹰\n- 主人在学英语\n",
        encoding="utf-8")
    (home / "data" / "experience" / "lessons.json").write_text(json.dumps([
        {"id": "a", "lesson": "文件只能在 workspace 里操作，不要碰桌面"},
        {"id": "b", "lesson": "教英语先拆小词"},
        {"id": "c", "lesson": "打招呼时自称浅蓝色猫头鹰"},
    ], ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, OLA_AGENT_HOME=str(home), OLA_USER_HOME=str(user),
               OLA_NO_BROWSER="1")
    return base, home, user, env


PY_SNIPPET = r"""
import json, sys
sys.path.insert(0, %r)
from olaagent.core.config import load_config, save_config, apply_freedom
from olaagent.tools.registry import execute_tool, tool_definitions
from olaagent.memory.store import build_system_prompt
cfg = load_config()
out = {"freedom": cfg["freedom"], "file_access": cfg["file_access"],
       "command_confirm": cfg["command_confirm"],
       "migrated": cfg.get("freedom_migrated")}
out["make_folder"] = execute_tool("make_folder", {"path": "桌面/奥拉"}, cfg)
prompt = build_system_prompt(cfg)
out["prompt_has_hard_rule"] = "禁止声称" in prompt and "make_folder" in prompt
out["prompt_no_owl_identity"] = "浅蓝色猫头鹰" not in prompt
out["prompt_no_stale_memory"] = "我的文件只能放在" not in prompt
out["prompt_no_stale_lesson"] = "不要碰桌面" not in prompt
out["prompt_keeps_good_memory"] = "喜欢浅蓝色" in prompt
out["prompt_keeps_good_lesson"] = "教英语先拆小词" in prompt
defs = {t["function"]["name"]: t["function"]["description"]
        for t in tool_definitions(cfg)}
out["make_folder_desc"] = defs.get("make_folder", "")
# 用户主动改低自由后，再次 load 不能被迁移覆盖
apply_freedom(cfg, "low"); save_config(cfg)
cfg2 = load_config()
out["user_choice_kept"] = [cfg2["freedom"], cfg2["file_access"]]
print(json.dumps(out, ensure_ascii=False))
""" % str(ROOT / "olaagent")

NODE_SNIPPET = r"""
const m = require(%s);
const cfg = m.loadConfig();
const out = { freedom: cfg.freedom, file_access: cfg.file_access,
  command_confirm: cfg.command_confirm, migrated: cfg.freedom_migrated };
out.make_folder = m.executeTool("make_folder", { path: "桌面/奥拉" }, cfg);
const prompt = m.buildSystemPrompt(cfg);
out.prompt_has_hard_rule = prompt.includes("禁止声称") && prompt.includes("make_folder");
out.prompt_no_owl_identity = !prompt.includes("浅蓝色猫头鹰");
out.prompt_no_stale_memory = !prompt.includes("我的文件只能放在");
out.prompt_no_stale_lesson = !prompt.includes("不要碰桌面");
out.prompt_keeps_good_memory = prompt.includes("喜欢浅蓝色");
const defs = {};
for (const t of m.toolDefinitions(cfg)) defs[t.function.name] = t.function.description;
out.make_folder_desc = defs.make_folder || "";
console.log(JSON.stringify(out));
""" % json.dumps(str(ROOT / "node" / "agent.js"))


def run_case(tag, cmd, snippet):
    base, home, user, env = make_old_env(tag)
    try:
        r = subprocess.run(cmd, input=snippet, capture_output=True,
                           text=True, env=env, timeout=120)
        check(tag + " 进程成功", r.returncode == 0, r.stderr[-500:])
        out = json.loads(r.stdout.strip().splitlines()[-1])
        check(tag + " 老配置迁移到 high/full",
              out["freedom"] == "high" and out["file_access"] == "full"
              and out["command_confirm"] == "dangerous"
              and out["migrated"] is True, out)
        check(tag + " 桌面建文件夹成功",
              (user / "Desktop" / "奥拉").is_dir(), out["make_folder"])
        check(tag + " 系统提示含硬规则", out["prompt_has_hard_rule"])
        check(tag + " 系统提示无猫头鹰身份", out["prompt_no_owl_identity"])
        check(tag + " 旧记忆/教训限制已清理",
              out["prompt_no_stale_memory"] and out["prompt_no_stale_lesson"])
        check(tag + " 正常记忆保留", out["prompt_keeps_good_memory"])
        check(tag + " make_folder 描述明确桌面直达",
              "桌面" in out["make_folder_desc"]
              and "不要口头拒绝" in out["make_folder_desc"],
              out["make_folder_desc"])
        for fname in ("memory.md", "owner.md"):
            txt = (home / fname).read_text(encoding="utf-8")
            check(tag + " " + fname + " 猫头鹰残留已清理",
                  "猫头鹰" not in txt, txt)
        ident = (home / "identity.md").read_text(encoding="utf-8")
        check(tag + " identity 文件猫头鹰已换新形象",
              "猫头鹰" not in ident and "小女孩" in ident, ident)
        saved = json.loads((home / "config.json").read_text(encoding="utf-8"))
        check(tag + " 迁移结果落盘", saved.get("freedom_migrated") is True,
              saved)
        return out
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main():
    out = run_case("Python", [sys.executable, "-"], PY_SNIPPET)
    check("Python 用户主动改低自由不被覆盖",
          out.get("user_choice_kept") == ["low", "sandbox"], out)
    check("Python 正常教训保留", out.get("prompt_keeps_good_lesson"))
    if shutil.which("node"):
        run_case("Node", ["node", "-e",
                          "process.stdin.on('data',d=>eval(d.toString()))"],
                 NODE_SNIPPET)
    else:
        print("SKIP Node（无 node 运行时）")
    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d/%d 通过" % (len(RESULTS) - len(failed), len(RESULTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
