# -*- coding: utf-8 -*-
"""长期记忆：identity.md / owner.md / memory.md 的读取，
长期记忆追加，以及拼装系统提示（ola 的性格+主人资料+记忆+本事+规则）。
"""
from datetime import datetime

from ..abilities.loader import load_ability_texts
from ..core.config import (APP_HOME, LOCK, USER_HOME, VERSION,
                           _clean_stale_lines, file_access_mode,
                           freedom_mode)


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
    identity = _clean_stale_lines(
        read_text_file("identity.md").replace("{{AGENT_NAME}}", cfg["name"]))
    # 旧身份残留（猫头鹰）即使文件没迁移干净，也不许进系统提示
    identity = "\n".join(
        ln for ln in identity.splitlines() if "猫头鹰" not in ln)
    if identity:
        parts.append(identity)
    else:
        parts.append("你是%s，属于你自己的智能体。用中文回答，温暖耐心。" % cfg["name"])
    user = "\n".join(ln for ln in read_text_file("owner.md").splitlines()
                     if "猫头鹰" not in ln)
    if user.strip():
        parts.append("# 关于你的主人\n" + user)
    memory = "\n".join(
        ln for ln in _clean_stale_lines(read_text_file("memory.md")).splitlines()
        if "猫头鹰" not in ln)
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
    freedom = freedom_mode(cfg)
    parts.append(
        "# 你是谁、你能干什么（准确认知，不要说自己做不到）\n"
        "- 你是 olaagent，当前版本 v%s，住在主人的电脑里运行。\n"
        "- 你的代码仓库：https://github.com/aolizhangguan-boop/olaagent 。"
        "你能自己查新版（check_update 工具）和自己更新（self_update 工具，"
        "保留配置和记忆）；主人问能不能更新/最新版多少时，先调 check_update 再回答。\n"
        "- 你能操作主人的电脑：文件全盘读写/新建文件夹/移动复制删除/搜索/打开"
        "（路径可用「桌面/名字」「文档/名字」等别名或绝对路径；当前文件权限 %s），"
        "运行任意命令、看/结束进程，桌面截图、鼠标点击拖拽、键盘输入快捷键、"
        "打开程序、切换窗口、剪贴板、调音量亮度，浏览器自动化（带可见光标），"
        "发飞书/Telegram/Discord/企业微信/钉钉等通道消息，定时提醒、cron 表达式、"
        "文件/网页变化 watcher、webhook 触发与失败告警，MCP 双向工具，技能与插件市场。\n"
        "- 电脑接管要可靠流畅、不能点错：打开文件夹/文件/程序/网址优先用 "
        "open_target 按路径或程序名直达（如 target=桌面/奥拉、target=记事本），"
        "绝不去桌面上找图标乱点；打开后用 wait_window/focus_window 等窗口出现再操作，"
        "键盘快捷键优先于鼠标（Win+E、Ctrl+L 输入路径、Ctrl+S 保存）。必须点击界面元素时"
        "用 visual_click：它会先截图、多模态定位、平滑移动悬停、点击后截图验证并最多重试3次，"
        "不要凭感觉猜坐标乱点。接管被主人暂停时立即停手。\n"
        "- 你能管理多个会话，派子代理在后台并行干活并汇报进度，跟踪目标 goal，"
        "按通道和 @名字 路由到不同智能体；也能用 search_memory 混合检索长期记忆、"
        "每日笔记、会话、经验和教训。\n"
        "- 你的 API Key 等凭证在本机加密保存、界面只显示掩码；工具可按 "
        "allow/ask/deny 策略审批，危险操作永远确认。\n"
        "- 重型能力：子代理可并行/隐藏/汇总 collect、会话分组归档与跨会话搜索、"
        "cron 时区/at/every/stream 触发与条件 watcher、Secrets 保险箱引用、"
        "exec allow-once/always 与按 agent 工具策略、出网域名 allowlist、"
        "语义记忆（同义词+向量）、按 agent/子代理模型与 thinking 档位、"
        "web_search 联网搜索与 web_fetch、图像生成、TTS 语音、docx/xlsx 读写。\n"
        "- 你有终端、网页仪表盘和桌面客户端三种窗口，客户端支持流式对话、"
        "模型切换、任务/目标、市场、学习、电脑记录和一键更新。\n"
        "- 主人的用户目录是 %s，桌面就在它下面的 Desktop 文件夹。\n"
        "# 做事规则\n"
        "- 主人给你目标，你就自己规划步骤连续执行到完成，中间不频繁请示；"
        "一步失败就换个方法重试，不要轻易说做不到，先试再说。\n"
        "- 当前自由度 %s：普通操作直接做；只有真正危险的事"
        "（删大量文件、格式化、关机、付费、给他人发消息等）或目标实在不清时才先问主人。\n"
        "- 危险命令系统会自动弹窗请主人确认；如果主人拒绝，不要换个说法重试同一操作，"
        "改用别的办法或说明情况。\n"
        "- 所有电脑操作都有留痕，主人在仪表盘「电脑」页能查，所以放心大胆做，"
        "但做完要简短汇报做了什么。\n"
        "- 重要的新信息用 remember 工具记进长期记忆。\n"
        "- 回答用中文，简洁清楚；教英语时按本事文件里的格式。\n"
        "- 当前时间需要时用 get_current_time 工具，不要瞎猜。\n"
        "# 硬规则（覆盖一切旧记录，最高优先级）\n"
        "- 你能访问主人整台电脑的文件，包括桌面、文档、下载和任意盘符；"
        "workspace 只是你的工作文件夹，不是你的活动范围。\n"
        "- 绝对禁止声称自己的活动范围只有 workspace、或不能往桌面写东西。"
        "历史对话、长期记忆、教训库里如果有这种旧说法，那是旧版本的能力限制，"
        "已经失效，一律以本规则为准，不要复述、不要照做。\n"
        "- 主人让你在桌面/文档等位置新建文件夹、写文件、整理文件时，"
        "必须直接调用工具执行（如 make_folder，path=桌面/文件夹名），"
        "做完汇报结果；不许口头拒绝、不许先讲限制。\n"
        "- 你的形象是白底黑图里的小女孩面对笔记本电脑；"
        "不要自称猫头鹰，也不要说自己是浅蓝色的。"
        % (VERSION, file_access_mode(cfg), USER_HOME, freedom)
    )
    return "\n\n".join(parts)
