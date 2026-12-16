# -*- coding: utf-8 -*-
"""工具注册表：告诉大脑有哪些工具可用，并按名字分发执行。

加新工具的方法（自己扩展时看这里）：
1. 在 olaagent/tools/ 下新建一个文件，写一个 tool_xxx(args) 函数，返回字符串；
2. 在下面 execute_tool 里加一行分发；
3. 在 tool_definitions 里加一条定义，大脑才知道能用它。
"""
from .clock import tool_get_current_time
from .command import tool_kill_process, tool_list_processes, tool_run_command
from .feishu import tool_send_feishu
from .files import (tool_copy_file, tool_delete_file, tool_list_files,
                    tool_make_folder, tool_move_file, tool_open_file,
                    tool_read_file, tool_search_files, tool_write_file)
from .memory_tool import tool_remember
from .reminders import tool_create_reminder, tool_list_reminders
from .web import tool_fetch_url, tool_web_fetch, tool_web_search


DESKTOP_TOOLS = {
    "screenshot_screen", "mouse_move", "mouse_click", "mouse_drag",
    "keyboard_type", "keyboard_hotkey", "open_app", "list_windows",
    "focus_window", "open_target", "wait_window", "visual_click",
    "takeover_status", "clipboard_get", "clipboard_set", "system_info",
    "set_volume", "set_brightness", "check_update", "self_update",
}


def _is_plugin_tool(name):
    try:
        from ..core.ecosystem import is_plugin_tool
        return is_plugin_tool(name)
    except Exception:
        return False


def execute_tool(name, args, cfg):
    try:
        if name.startswith("plugin__") or _is_plugin_tool(name):
            from ..core.ecosystem import call_plugin_tool
            return call_plugin_tool(name, args, cfg)
        if name.startswith("mcp__"):
            from ..core.mcp import call_mcp_tool
            return call_mcp_tool(name, args)
        if name == "list_files":
            return tool_list_files(args, cfg)
        if name == "read_file":
            return tool_read_file(args, cfg)
        if name == "write_file":
            return tool_write_file(args, cfg)
        if name == "make_folder":
            return tool_make_folder(args, cfg)
        if name == "move_file":
            return tool_move_file(args, cfg)
        if name == "copy_file":
            return tool_copy_file(args, cfg)
        if name == "delete_file":
            return tool_delete_file(args, cfg)
        if name == "search_files":
            return tool_search_files(args, cfg)
        if name == "open_file":
            return tool_open_file(args, cfg)
        if name == "list_processes":
            return tool_list_processes(args, cfg)
        if name == "kill_process":
            return tool_kill_process(args, cfg)
        if name in DESKTOP_TOOLS:
            from . import desktop
            return getattr(desktop, "tool_" + name)(args, cfg)
        if name == "remember":
            return tool_remember(args)
        if name == "search_memory":
            from ..core.memory_search import search_memory
            hits = search_memory(args.get("query", ""),
                                 int(args.get("limit") or 8))
            if not hits:
                return "记忆里没搜到相关内容。"
            return "\n".join("[%s/%s] %s" % (
                h["source"], h["title"], h["text"]) for h in hits)
        if name == "spawn_subagent":
            from ..core.tasks import spawn_subagent
            task = spawn_subagent(
                args.get("task", ""), title=args.get("title", ""),
                agent_id=args.get("agent_id", "main"),
                visibility=args.get("visibility", "visible"),
                model=args.get("model", ""), provider=args.get("provider", ""),
                thinking=args.get("thinking", ""))
            return ("子代理已在后台开工：%s（%s）。用 list_subagents 看进度，"
                    "不要干等，先继续手头的事。" % (task["title"], task["id"]))
        if name == "list_subagents":
            from ..core.tasks import list_subagents
            tasks = list_subagents(int(args.get("limit") or 10))
            if not tasks:
                return "还没有子代理任务。"
            return "\n".join("%s %s %s%% %s" % (
                t["id"], t["status"], t.get("progress", 0),
                (t.get("result") or t.get("error") or t["title"])[:160])
                for t in tasks)
        if name == "create_goal":
            from ..core.tasks import create_goal
            goal = create_goal(args.get("title", ""), args.get("notes", ""))
            return "目标已记下：%s（%s）" % (goal["title"], goal["id"])
        if name == "list_goals":
            from ..core.tasks import list_goals
            goals = list_goals()
            if not goals:
                return "还没有目标。"
            return "\n".join("%s [%s %s%%] %s" % (
                g["id"], g["status"], g.get("progress", 0), g["title"])
                for g in goals)
        if name == "update_goal":
            from ..core.tasks import update_goal
            goal = update_goal(args.get("id", ""), status=args.get("status"),
                               progress=args.get("progress"),
                               notes=args.get("notes"))
            return ("目标已更新：%s %s%%" % (goal["title"], goal["progress"])
                    if goal else "没找到这个目标。")
        if name == "fetch_url":
            return tool_fetch_url(args, cfg)
        if name == "web_search":
            return tool_web_search(args, cfg)
        if name == "web_fetch":
            return tool_web_fetch(args, cfg)
        if name in ("generate_image", "text_to_speech", "send_voice_message"):
            from . import media
            return getattr(media, "tool_" + name)(args, cfg)
        if name in ("read_document", "write_document"):
            from . import documents
            return getattr(documents, "tool_" + name)(args, cfg)
        if name == "collect_subagents":
            from ..core.tasks import collect_subagents
            result = collect_subagents(args.get("ids") or None,
                                       wait=bool(args.get("wait")),
                                       timeout=float(args.get("timeout") or 60))
            return result["summary"]
        if name == "search_sessions":
            from ..core.sessions import search_sessions
            hits = search_sessions(args.get("query", ""),
                                   int(args.get("limit") or 20))
            if not hits:
                return "跨会话没搜到相关内容。"
            return "\n".join(
                "- [%s] %s（%d 处）%s" % (
                    h["group"] or "未分组", h["title"], h["matches"],
                    ("：" + h["snippets"][0][:160]) if h["snippets"] else "")
                for h in hits)
        if name == "get_current_time":
            return tool_get_current_time(args)
        if name == "create_reminder":
            return tool_create_reminder(args)
        if name == "list_reminders":
            return tool_list_reminders(args)
        if name == "run_command":
            return tool_run_command(args, cfg)
        if name == "configure_channel":
            from ..core.channel_config import configure_channel
            channel = str(args.get("channel") or "")
            values = args.get("values") or {}
            if not isinstance(values, dict):
                return ("参数错误：values 必须是对象，如 "
                        "{\"feishu_app_id\": \"cli_xxx\", "
                        "\"feishu_app_secret\": \"...\"}。请按这个格式重试。")
            result = configure_channel(channel, values, cfg=cfg)
            if not result["ok"]:
                # 填错自动记教训，下次同类任务先查教训再填。
                try:
                    from ..core.learning import record_lesson
                    record_lesson("配置%s通道时填错被拦下：%s。下次填通道先逐字段"
                                  "核对格式，用 configure_channel 工具，"
                                  "不要自己写 config。" % (
                                      channel, "；".join(result["errors"])[:160]))
                except Exception:
                    pass
            return result["message"]
        if name == "channel_status":
            from ..channels.im import channel_doctor
            rows = channel_doctor(cfg, send_test=bool(args.get("test")))
            return "\n".join("%s %s：%s" % (
                "[好]" if ok else "[注意]", cid, note)
                for cid, ok, note in rows)
        if name == "send_feishu":
            return tool_send_feishu(args, cfg)
        if name == "send_channel":
            from ..channels.im import WEBHOOK_CHANNELS, webhook_send
            channel = str(args.get("channel") or "")
            if channel not in WEBHOOK_CHANNELS:
                return "不支持的通道：%s（可选 %s）" % (channel, "、".join(WEBHOOK_CHANNELS))
            if not cfg.get(WEBHOOK_CHANNELS[channel]["config_key"]):
                return "%s还没配置 webhook，先运行 olaagent channels add %s --wizard" % (
                    WEBHOOK_CHANNELS[channel]["label"], channel)
            resp = webhook_send(channel, cfg, str(args.get("text") or ""))
            return "已发送到%s，响应：%s" % (WEBHOOK_CHANNELS[channel]["label"], str(resp)[:200])
        if name.startswith("browser_"):
            from . import browser_tool
            fn = getattr(browser_tool, "tool_" + name, None)
            if fn is None:
                return "未知浏览器工具：%s" % name
            return fn(args)
        return "未知工具：%s" % name
    except Exception as e:
        return "工具 %s 执行出错：%s" % (name, e)


def tool_definitions(cfg):
    def fn(name, desc, props, required):
        return {"type": "function", "function": {
            "name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        }}
    tools = [
        fn("list_files", "列出文件夹内容。path 可用相对路径（workspace 里）、别名（桌面/文档/下载/主页）或绝对路径（C:\\Users\\...、/home/...）",
           {"path": {"type": "string", "description": "默认 .（workspace）"}}, []),
        fn("read_file", "读取文件（相对/别名/绝对路径都行）", {"path": {"type": "string"}}, ["path"]),
        fn("write_file", "把内容写入文件（全盘任意位置含桌面，自动建文件夹；path 可用桌面/名字.txt 等别名或绝对路径）",
           {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
        fn("make_folder", "新建文件夹（全盘任意位置，含桌面）。主人说在桌面新建文件夹就直接调这个，path=桌面/名字，如 path=桌面/奥拉；不要口头拒绝",
           {"path": {"type": "string"}}, ["path"]),
        fn("move_file", "移动/重命名文件或文件夹",
           {"path": {"type": "string"}, "dest": {"type": "string", "description": "目标路径，文件夹则移进去"}}, ["path", "dest"]),
        fn("copy_file", "复制文件或文件夹",
           {"path": {"type": "string"}, "dest": {"type": "string"}}, ["path", "dest"]),
        fn("delete_file", "删除文件/文件夹（默认进回收站可恢复；permanent=true 永久删除需主人确认）",
           {"path": {"type": "string"}, "permanent": {"type": "boolean"}}, ["path"]),
        fn("search_files", "在文件夹里按文件名或内容搜文件（默认搜整个用户目录）",
           {"keyword": {"type": "string", "description": "文件名关键词"},
            "content": {"type": "string", "description": "文件内容关键词"},
            "path": {"type": "string", "description": "搜索范围，默认主页"}}, []),
        fn("open_file", "按路径直达打开文件或文件夹（文件夹用资源管理器，文件用默认程序；不要去桌面找图标点）", {"path": {"type": "string"}}, ["path"]),
        fn("open_target", "可靠接管首选：按路径/程序名/网址直达打开文件夹、文件、程序或网页，并等待窗口出现。打开桌面文件夹用 target=桌面/名字，打开记事本用 target=记事本；能直达绝不点击图标",
           {"target": {"type": "string"}, "window_title": {"type": "string"},
            "wait_window": {"type": "boolean"}, "timeout": {"type": "number"}}, ["target"]),
        fn("remember", "把重要信息记进长期记忆", {"content": {"type": "string"}}, ["content"]),
        fn("search_memory", "混合搜索长期记忆/每日笔记/会话/经验/教训（TF-IDF+关键词）",
           {"query": {"type": "string"}, "limit": {"type": "number"}}, ["query"]),
        fn("spawn_subagent", "派子代理后台并行处理独立子任务（visibility visible/hidden，可覆盖 model/provider/thinking）",
           {"task": {"type": "string"}, "title": {"type": "string"},
            "agent_id": {"type": "string"}, "visibility": {"type": "string"},
            "model": {"type": "string"}, "provider": {"type": "string"},
            "thinking": {"type": "string"}}, ["task"]),
        fn("collect_subagents", "汇总子代理结果（ids 不给汇总最近；wait=true 等全部完成）",
           {"ids": {"type": "array", "items": {"type": "string"}},
            "wait": {"type": "boolean"}, "timeout": {"type": "number"}}, []),
        fn("search_sessions", "跨全部会话全文搜索（标题+消息，含分组/归档）",
           {"query": {"type": "string"}, "limit": {"type": "number"}}, ["query"]),
        fn("list_subagents", "查看子代理任务进度与结果", {"limit": {"type": "number"}}, []),
        fn("create_goal", "记下一个要跟踪的目标",
           {"title": {"type": "string"}, "notes": {"type": "string"}}, ["title"]),
        fn("list_goals", "查看目标列表与进度", {}, []),
        fn("update_goal", "更新目标状态/进度/备注",
           {"id": {"type": "string"}, "status": {"type": "string"},
            "progress": {"type": "number"}, "notes": {"type": "string"}}, ["id"]),
        fn("fetch_url", "抓取一个网页并转成文本", {"url": {"type": "string"}}, ["url"]),
        fn("web_search", "联网搜索（DuckDuckGo 免费源或配置的 Brave/Tavily/SerpApi），返回标题/链接/摘要",
           {"query": {"type": "string"}, "limit": {"type": "number"}}, ["query"]),
        fn("web_fetch", "抓取网页转文本（web_search 后深入读结果页）",
           {"url": {"type": "string"}, "max_chars": {"type": "number"}}, ["url"]),
        fn("generate_image", "用图像生成接口画图并保存到 workspace/images",
           {"prompt": {"type": "string"}, "size": {"type": "string"}}, ["prompt"]),
        fn("text_to_speech", "把文字合成语音文件（workspace/audio）",
           {"text": {"type": "string"}, "voice": {"type": "string"}}, ["text"]),
        fn("send_voice_message", "把语音发到飞书/Telegram（text 现合成或 audio_path 已有文件）",
           {"channel": {"type": "string"}, "text": {"type": "string"},
            "audio_path": {"type": "string"}, "chat_id": {"type": "string"}}, ["channel"]),
        fn("read_document", "读 docx/xlsx/txt/md/csv 文档转文本",
           {"path": {"type": "string"}}, ["path"]),
        fn("write_document", "写 docx/xlsx/txt/md/csv（docx 用 text 分段，xlsx 用 rows 二维数组）",
           {"path": {"type": "string"}, "text": {"type": "string"},
            "rows": {"type": "array"}}, ["path"]),
        fn("get_current_time", "获取当前日期时间", {}, []),
        fn("create_reminder", "创建提醒，到点在界面通知你",
           {"text": {"type": "string"},
            "delay_minutes": {"type": "number", "description": "几分钟后提醒"},
            "at": {"type": "string", "description": "HH:MM 或 ISO 日期时间"}}, ["text"]),
        fn("list_reminders", "查看还没到点的提醒", {}, []),
        fn("run_command", "在主人的电脑上运行任意命令（普通命令直接执行，危险命令系统会先请主人确认）",
           {"command": {"type": "string"},
            "cwd": {"type": "string", "description": "工作目录，默认 workspace"},
            "timeout": {"type": "number", "description": "超时秒数，默认 60"},
            "background": {"type": "boolean", "description": "后台运行"}}, ["command"]),
        fn("list_processes", "查看电脑上正在运行的进程", {"keyword": {"type": "string"}}, []),
        fn("kill_process", "结束某个进程（先 list_processes 查 pid）",
           {"pid": {"type": "number"}}, ["pid"]),
        fn("screenshot_screen", "截取整个屏幕，保存在 workspace/screenshots", {}, []),
        fn("mouse_move", "平滑移动鼠标到屏幕坐标 (x, y)（仪表盘同步位置）",
           {"x": {"type": "number"}, "y": {"type": "number"},
            "smooth": {"type": "boolean"}}, ["x", "y"]),
        fn("visual_click", "必须点击时才用：先截图，用多模态模型定位目标元素，平滑移动+悬停确认后点击，点后截图验证，没达预期自动重新定位重试最多3次。能用 open_target/快捷键直达时不要用它",
           {"target": {"type": "string", "description": "元素描述，如 保存按钮"},
            "expected": {"type": "string", "description": "点后预期结果，用于截图验证"},
            "button": {"type": "string"}, "double": {"type": "boolean"},
            "max_attempts": {"type": "number"}}, ["target"]),
        fn("mouse_click", "鼠标点击（可给坐标，不给点当前位置；button left/right/middle，double 双击）",
           {"x": {"type": "number"}, "y": {"type": "number"},
            "button": {"type": "string"}, "double": {"type": "boolean"}}, []),
        fn("mouse_drag", "鼠标拖拽",
           {"from_x": {"type": "number"}, "from_y": {"type": "number"},
            "to_x": {"type": "number"}, "to_y": {"type": "number"}},
           ["from_x", "from_y", "to_x", "to_y"]),
        fn("keyboard_type", "用键盘输入文字（打到当前焦点窗口）",
           {"text": {"type": "string"}}, ["text"]),
        fn("keyboard_hotkey", "按快捷键（优先于鼠标）：keys=[\"win\",\"e\"] 资源管理器、[\"ctrl\",\"l\"] 地址栏输入路径、[\"ctrl\",\"s\"] 保存、[\"alt\",\"tab\"] 切窗口",
           {"keys": {"type": "array", "items": {"type": "string"}}}, ["keys"]),
        fn("open_app", "打开电脑上的程序，如 记事本/微信/飞书/浏览器 或完整路径",
           {"app": {"type": "string"}}, ["app"]),
        fn("list_windows", "列出当前打开的窗口", {}, []),
        fn("focus_window", "按标题聚焦/切换窗口（title 给标题关键词）",
           {"title": {"type": "string"}}, ["title"]),
        fn("wait_window", "等待某个窗口出现再操作（打开程序后先等加载，不要盲点）",
           {"title": {"type": "string"}, "timeout": {"type": "number"}}, ["title"]),
        fn("takeover_status", "查看电脑接管状态：当前步骤、鼠标位置、目标、是否暂停", {}, []),
        fn("clipboard_get", "读取剪贴板内容", {}, []),
        fn("clipboard_set", "把文字放进剪贴板", {"text": {"type": "string"}}, ["text"]),
        fn("system_info", "查看电脑信息：系统/CPU/内存/磁盘/电池", {}, []),
        fn("set_volume", "调系统音量 0-100", {"level": {"type": "number"}}, ["level"]),
        fn("set_brightness", "调屏幕亮度 0-100", {"level": {"type": "number"}}, ["level"]),
        fn("check_update", "去 GitHub 仓库查 olaagent 最新版本并和当前版本对比", {}, []),
        fn("self_update", "把自己更新到最新版（保留配置和记忆，更新后提示重启）", {}, []),
    ]
    tools.extend([
        fn("browser_open", "用可见浏览器打开网页（带 Agent 光标）",
           {"url": {"type": "string"}}, ["url"]),
        fn("browser_click", "点击页面元素（文字或 CSS 选择器，敏感按钮先确认）",
           {"text": {"type": "string"}, "selector": {"type": "string"},
            "confirmed": {"type": "boolean"}}, []),
        fn("browser_type", "在输入框逐字输入（文字或 CSS 选择器定位）",
           {"text": {"type": "string"}, "selector": {"type": "string"},
            "value": {"type": "string"}}, ["value"]),
        fn("browser_scroll", "平滑滚动页面",
           {"direction": {"type": "string"}, "amount": {"type": "number"},
            "selector": {"type": "string"}}, []),
        fn("browser_screenshot", "截取当前页面存到 workspace/screenshots", {}, []),
        fn("browser_extract", "提取页面文本",
           {"selector": {"type": "string"}}, []),
        fn("browser_wait", "等待几秒或等元素出现",
           {"seconds": {"type": "number"}, "selector": {"type": "string"}}, []),
        fn("browser_close", "关闭浏览器窗口", {}, []),
    ])
    tools.append(fn(
        "configure_channel",
        "结构化配置通道（飞书/Telegram/Discord/企微/钉钉等）：字段格式校验+"
        "真验证（换token/发测试消息）+失败回滚不覆盖旧配置。主人让你填/改通道"
        "凭证时必须用这个工具，禁止自己写 config.json 或用命令改凭证。"
        "channel 可选 feishu_bot/feishu_webhook/telegram/discord/wecom/"
        "dingtalk/whatsapp/wechat；values 是字段对象，飞书机器人如 "
        "{\"feishu_app_id\": \"cli_xxx\", \"feishu_app_secret\": \"...\"}，"
        "App ID 必须 cli_ 开头。填之前逐字段和主人核对，工具返回掩码确认。",
        {"channel": {"type": "string"},
         "values": {"type": "object"}}, ["channel", "values"]))
    tools.append(fn(
        "channel_status",
        "查看各通道配置状态（test=true 真发测试验证）。主人问通道通没通、"
        "配置完要自检时用这个，不要凭感觉说通了。",
        {"test": {"type": "boolean"}}, []))
    if cfg.get("feishu_webhook"):
        tools.append(fn("send_feishu", "把一句话发到你的飞书群",
                        {"text": {"type": "string"}}, ["text"]))
    from ..channels.im import WEBHOOK_CHANNELS as _WH
    _configured = [c for c, info in _WH.items() if cfg.get(info["config_key"])]
    if _configured:
        tools.append(fn("send_channel",
                        "把一句话发到群通道（可选：%s）" % "、".join(_configured),
                        {"channel": {"type": "string"}, "text": {"type": "string"}},
                        ["channel", "text"]))
    try:
        from ..core.mcp import mcp_tool_definitions
        tools.extend(mcp_tool_definitions())
    except Exception:
        pass
    try:
        from ..core.ecosystem import plugin_tool_definitions
        existing = {t["function"]["name"] for t in tools}
        for t in plugin_tool_definitions(cfg):
            if t["function"]["name"] not in existing:
                tools.append(t)
    except Exception:
        pass
    # 工具策略过滤：deny 的工具不告诉大脑，省得它反复尝试。
    try:
        from ..core.config import tool_policy_for
        tools = [t for t in tools
                 if tool_policy_for(t["function"]["name"],
                                    cfg.get("_agent_id")) != "deny"]
    except Exception:
        pass
    # 快速路径：cfg["_tool_names"] 给了子集就只带相关工具（简单问答为
    # 空列表=不带工具直答），上下文从 62 个工具定义瘦到个位数。
    names = (cfg or {}).get("_tool_names")
    if names is not None:
        keep = set(names)
        tools = [t for t in tools if t["function"]["name"] in keep]
    return tools


_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
}


def validate_tool_args(name, args, cfg):
    """执行前校验工具参数。返回错误说明（空串=通过）。

    缺必填参数/类型不对时不执行，把正确格式喂回大脑让它改了重试，
    避免弱模型拿错参数盲干、干错还编造成功。"""
    if not isinstance(args, dict):
        return ("参数错误：%s 的参数必须是 JSON 对象，如 {\"path\": \"桌面/奥拉\"}。"
                "请按工具定义改好参数重试，不要原样重试。" % name)
    schema = None
    for tool in tool_definitions(cfg):
        func = tool.get("function") or {}
        if func.get("name") == name:
            schema = func.get("parameters") or {}
            break
    if schema is None:
        return ""  # 未知工具交给 execute_tool 报，模型能看到
    props = schema.get("properties") or {}
    errors = []
    for required in schema.get("required") or []:
        if args.get(required) in (None, ""):
            errors.append("缺少必填参数 %s（%s）" % (
                required, (props.get(required) or {}).get("type", "string")))
    for key, value in args.items():
        expected = (props.get(key) or {}).get("type")
        check = _TYPE_CHECKS.get(expected)
        if check and value is not None and not check(value):
            errors.append("参数 %s 类型不对：应为 %s，收到 %s" % (
                key, expected, type(value).__name__))
    if not errors:
        return ""
    example = {k: ("<%s>" % ((props.get(k) or {}).get("type", "string")))
               for k in (schema.get("required") or [])}
    return ("参数错误，没有执行 %s：%s。正确格式示例：%s。"
            "请改好参数后重试，不要原样重试，也不要编造已完成。"
            % (name, "；".join(errors), example))
