# -*- coding: utf-8 -*-
"""长期记忆：identity.md / owner.md / memory.md 的读取，
长期记忆追加，以及拼装系统提示（ola 的性格+主人资料+记忆+本事+规则）。
"""
from datetime import datetime

from ..abilities.loader import load_ability_texts
from ..core.config import APP_HOME, LOCK


def read_text_file(name):
    p = APP_HOME / name
    try:
        return p.read_text(encoding="utf-8") if p.exists() else ""
    except Exception:
        return ""


def append_memory(content):
    """把一条信息带日期追加进 memory.md。"""
    mem = APP_HOME / "memory.md"
    stamp = datetime.now().strftime("%Y-%m-%d")
    with LOCK:
        old = mem.read_text(encoding="utf-8") if mem.exists() else "# 长期记忆\n"
        if not old.endswith("\n"):
            old += "\n"
        mem.write_text(old + "- [%s] %s\n" % (stamp, content), encoding="utf-8")

def build_system_prompt(cfg):
    parts = []
    identity = read_text_file("identity.md").replace("{{AGENT_NAME}}", cfg["name"])
    if identity:
        parts.append(identity)
    else:
        parts.append("你是%s，属于你自己的智能体。用中文回答，温暖耐心。" % cfg["name"])
    user = read_text_file("owner.md")
    if user:
        parts.append("# 关于你的主人\n" + user)
    memory = read_text_file("memory.md")
    if memory:
        parts.append("# 长期记忆\n" + memory)
    skill_texts = ["## 本事：%s\n%s" % (name, text)
                   for name, text in load_ability_texts()]
    if skill_texts:
        parts.append("# 你已学会的本事\n" + "\n\n".join(skill_texts))
    try:
        from ..core.learning import lessons_text
        lt = lessons_text()
        if lt:
            parts.append(lt)
    except Exception:
        pass
    parts.append(
        "# 做事规则\n"
        "- 需要动手时就调用工具，不要只说不做；多步任务一步步执行到完成。\n"
        "- 文件只能放在你的 workspace 文件夹里。\n"
        "- 运行电脑命令前系统会弹窗请你确认；如果你拒绝，不要换个说法重试同一命令，改用别的办法或说明情况。\n"
        "- 重要的新信息用 remember 工具记进长期记忆。\n"
        "- 回答用中文，简洁清楚；教英语时按本事文件里的格式。\n"
        "- 当前时间需要时用 get_current_time 工具，不要瞎猜。"
    )
    return "\n\n".join(parts)
