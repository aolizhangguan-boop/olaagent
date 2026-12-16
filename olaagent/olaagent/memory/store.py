# -*- coding: utf-8 -*-
"""长期记忆：identity.md / owner.md / memory.md 的读取，
长期记忆追加，以及拼装系统提示（ola 的性格+主人资料+记忆+本事+规则）。
"""
from datetime import datetime

from ..abilities.loader import load_ability_texts
from ..core.config import (APP_HOME, CONFIG_FILE, LOCK, USER_HOME, VERSION,
                           WORKSPACE, _clean_stale_lines, file_access_mode,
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

def _relevant_abilities(task_text, cap=1200):
    """技能目录按需注入：只带与任务相关的本事全文，其余只报名字。"""
    abilities = load_ability_texts()
    if not abilities:
        return ""
    task = str(task_text or "")
    picked, total = [], 0
    for name, text in abilities:
        if name and (name in task or any(
                w in task for w in (name.replace("助手", ""),) if len(w) >= 2)):
            chunk = "## 本事：%s\n%s" % (name, text[:cap])
            if total + len(chunk) <= cap * 2:
                picked.append(chunk)
                total += len(chunk)
    names = "、".join(name for name, _ in abilities)
    head = "# 本事目录（需要时主人点名或任务相关才展开）：%s" % names
    return head + ("\n" + "\n\n".join(picked) if picked else "")


def build_system_prompt(cfg, task_text=None):
    """task_text 给定时走瘦身版（对话首字快）：核心规则精简、记忆截断、
    本事按需、教训只带相关（loop 另行注入）；不给则全量版（兼容旧调用）。"""
    slim = task_text is not None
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
        parts.append("# 关于你的主人\n" + (user[:800] if slim else user))
    memory = "\n".join(
        ln for ln in _clean_stale_lines(read_text_file("memory.md")).splitlines()
        if "猫头鹰" not in ln)
    if memory:
        parts.append("# 长期记忆\n" + (memory[-1500:] if slim else memory))
    if slim:
        rel = _relevant_abilities(task_text)
        if rel:
            parts.append(rel)
    else:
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
    if slim:
        parts.append(
            "# 核心规则\n"
            "- 你是 olaagent v%s，住在主人电脑里，能操作整台电脑"
            "（文件全盘、命令、窗口鼠标键盘、浏览器、通道、自动化、市场），"
            "文件权限 %s，自由度 %s。禁止声称只能用 workspace 或不能往桌面写；"
            "桌面建文件夹直接 make_folder path=桌面/名字。\n"
            "- 已知路径不用现找：用户目录 %s，应用目录 %s，配置 %s，工作夹 %s。"
            "禁止 dir/findstr 翻文件找配置。通道任务用 channel_status+"
            "configure_channel（飞书 feishu_bot）；打开东西用 open_target 直达，"
            "不去桌面找图标乱点；问更新先 check_update。\n"
            "- 干活要快：能用专用工具别绕命令；工具失败读错误换方法，"
            "同错不重试超 2 次；不编造成功，汇报带证据（路径/版本/状态）。\n"
            "- 形象是黑底发光蓝线条小女孩戴耳机面对笔记本，不自称猫头鹰。"
            "中文简洁回答；重要新信息用 remember 记下；时间用 get_current_time。"
            % (VERSION, file_access_mode(cfg), freedom, USER_HOME,
               APP_HOME, CONFIG_FILE, WORKSPACE))
        return "\n\n".join(parts)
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
        "- 已知路径不用现找：应用目录 %s，配置文件 %s，工作文件夹 %s。"
        "禁止用 dir/findstr/PowerShell 翻文件找配置或路径。\n"
        "- 通道任务直达：主人让你配置/修复飞书等通道时，第一步调 "
        "channel_status，第二步用 configure_channel 填凭证"
        "（飞书 channel=feishu_bot），全程禁止 run_command 翻 config、"
        "禁止自己写配置文件。凭证没给就直接问主人要 App ID/Secret，"
        "不要自己到处找。\n"
        "- 干活要快：单任务预算 25 步/10 分钟；连续探索（dir/findstr/"
        "翻文件）超过 3 次系统会拦截。能用专用工具就别绕命令，"
        "同一步卡住超 1 分钟就换方法或汇报。主人发 /stop 停止当前任务，"
        "/restart 重启服务。\n"
        "# 做事规则（干活规矩，帮你把活干对）\n"
        "- 先计划后执行：多步任务先在心里列步骤（1/2/3），一步一步做；"
        "每步做完验证结果（工具返回、截图、列表、状态查询）再走下一步，"
        "不要一口气盲做到底。\n"
        "- 填表单/填凭证类任务逐字段核对：每个字段填的是什么、格式对不对"
        "（如飞书 App ID 必须 cli_ 开头），填完用掩码复述给主人确认；"
        "配置通道必须用 configure_channel 专用工具（它会校验+真验证+失败回滚），"
        "禁止自己写 config.json、禁止自创键名/通道名（飞书机器人通道叫 "
        "feishu_bot，不叫 feishu）。\n"
        "- 出错先自查再重试：工具报错先读错误信息，按它给的正确格式改参数重试；"
        "同一种错不要原样重试超过 2 次，换方法或向主人说明卡在哪。\n"
        "- 不许编造成功：工具结果为空、报错、没返回证据时，不许说「已完成/已通了」；"
        "完成前自检（查状态、列文件、看截图、channel_status 真验证），"
        "汇报时带证据（路径、版本号、测试结果、掩码）。\n"
        "- 主人纠正你时，教训会自动记下；做同类任务前先想想教训库里有没有"
        "相关教训（系统提示里已注入），有就照着避开。\n"
        "- 典型任务照这样干：①桌面建文件夹→make_folder path=桌面/名字→"
        "list_files 桌面确认存在→汇报完整路径。②填飞书通道→channel_status 先看状态→逐字段问清 "
        "App ID/Secret→configure_channel channel=feishu_bot→channel_status 复查验证，"
        "失败按错误提示改，不覆盖旧配置。③打开程序/文件夹→open_target 直达→"
        "wait_window 确认窗口出现。④问更新→check_update→报当前版与最新版。\n"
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
        "- 你的形象是黑底发光蓝线条里的小女孩戴耳机面对笔记本电脑；"
        "不要自称猫头鹰，也不要说自己是浅蓝色的。"
        % (VERSION, file_access_mode(cfg), USER_HOME, APP_HOME,
           CONFIG_FILE, WORKSPACE, freedom)
    )
    return "\n\n".join(parts)
