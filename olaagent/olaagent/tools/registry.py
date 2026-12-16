# -*- coding: utf-8 -*-
"""工具注册表：告诉大脑有哪些工具可用，并按名字分发执行。

加新工具的方法（自己扩展时看这里）：
1. 在 olaagent/tools/ 下新建一个文件，写一个 tool_xxx(args) 函数，返回字符串；
2. 在下面 execute_tool 里加一行分发；
3. 在 tool_definitions 里加一条定义，大脑才知道能用它。
"""
from .clock import tool_get_current_time
from .command import tool_run_command
from .feishu import tool_send_feishu
from .files import tool_list_files, tool_read_file, tool_write_file
from .memory_tool import tool_remember
from .reminders import tool_create_reminder, tool_list_reminders
from .web import tool_fetch_url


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
            return tool_list_files(args)
        if name == "read_file":
            return tool_read_file(args)
        if name == "write_file":
            return tool_write_file(args)
        if name == "remember":
            return tool_remember(args)
        if name == "fetch_url":
            return tool_fetch_url(args)
        if name == "get_current_time":
            return tool_get_current_time(args)
        if name == "create_reminder":
            return tool_create_reminder(args)
        if name == "list_reminders":
            return tool_list_reminders(args)
        if name == "run_command":
            return tool_run_command(args)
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
        fn("list_files", "列出 workspace 文件夹里的文件", {"path": {"type": "string", "description": "相对路径，默认 ."}}, []),
        fn("read_file", "读取 workspace 里的文件", {"path": {"type": "string"}}, ["path"]),
        fn("write_file", "把内容写入 workspace 里的文件（自动建文件夹）",
           {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
        fn("remember", "把重要信息记进长期记忆", {"content": {"type": "string"}}, ["content"]),
        fn("fetch_url", "抓取一个网页并转成文本", {"url": {"type": "string"}}, ["url"]),
        fn("get_current_time", "获取当前日期时间", {}, []),
        fn("create_reminder", "创建提醒，到点在界面通知你",
           {"text": {"type": "string"},
            "delay_minutes": {"type": "number", "description": "几分钟后提醒"},
            "at": {"type": "string", "description": "HH:MM 或 ISO 日期时间"}}, ["text"]),
        fn("list_reminders", "查看还没到点的提醒", {}, []),
        fn("run_command", "在你的电脑上运行命令（系统会先弹窗请你确认）",
           {"command": {"type": "string"}}, ["command"]),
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
    return tools
