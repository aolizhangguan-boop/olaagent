# -*- coding: utf-8 -*-
"""快速路径：对话慢+工作慢一起治。

- 意图识别：简单问答不带工具直答；行动任务只带相关工具子集，
  系统先执行状态预检（channel_status/check_update/system_info 等）
  注入上下文，模型不用自己探索找状态。
- 慢模型降级：reasoner 类慢思考模型非深度任务自动切快速模型。
- 历史裁剪/工具结果精简：上下文 token 量可测地降下来。
"""
import re

# 意图 -> (关键词, 工具子集, 预检工具或 None)
_INTENTS = [
    ("channel", r"飞书|feishu|lark|telegram|discord|钉钉|dingtalk|企业微信|企微|wecom|whatsapp|微信通道|通道|channel",
     ["channel_status", "configure_channel", "send_feishu", "send_channel"],
     ("channel_status", {})),
    ("update", r"更新|升级|最新版|新版本|update|upgrade",
     ["check_update", "self_update"], ("check_update", {})),
    ("computer", r"打开|启动|关闭程序|窗口|鼠标|键盘|截图|音量|亮度|进程|桌面|接管|点击",
     ["open_target", "list_windows", "wait_window", "screenshot_screen",
      "visual_click", "keyboard_hotkey", "system_info", "make_folder",
      "list_files"], ("system_info", {})),
    ("file", r"文件|文件夹|目录|整理|移动|复制|删除|重命名|写入|新建|创建|保存到",
     ["list_files", "read_file", "write_file", "make_folder", "move_file",
      "copy_file", "delete_file", "search_files", "open_target",
      "read_document", "write_document"], None),
    ("market", r"技能|插件|市场|安装.*本事|本事",
     ["list_files", "search_memory", "web_search"], None),
    ("automation", r"定时|提醒|每天|每周|cron|自动任务|闹钟",
     ["create_reminder", "list_reminders", "get_current_time"], None),
    ("memory", r"记住|记一下|以前|上次|回忆|搜索.*记录|查.*记忆",
     ["remember", "search_memory", "search_sessions"], None),
    ("web", r"搜索|查一下|联网|网页|新闻|天气|价格|最新",
     ["web_search", "web_fetch", "fetch_url"], None),
    ("model", r"模型|换.*大脑|api ?key|密钥",
     ["system_info"], ("system_info", {})),
    ("time", r"几点|时间|日期|星期|今天几号",
     ["get_current_time"], ("get_current_time", {})),
    ("goal", r"目标|子代理|后台.*干|并行",
     ["create_goal", "list_goals", "update_goal", "spawn_subagent",
      "list_subagents", "collect_subagents"], None),
]
_ACTION_HINT = re.compile(
    r"帮我|请|把|给|去|弄|修|装|建|写|发|查|看|打开|运行|执行|操作|配置|设置|"
    r"整理|删除|移动|复制|创建|新建|下载|上传|搜索|提醒|记住|更新|升级|算|计算|转换|翻译")
_DEEP_HINT = re.compile(r"深度|仔细分析|认真想|推理|复杂|论证|推导|长文|写一篇|方案设计")
_SLOW_MODEL = re.compile(r"reasoner|deepseek-r1|(^|[-_/])r1\b|o1|o3|o4|thinking", re.I)
# 独立只读工具：可并行
PARALLEL_SAFE = {"list_files", "read_file", "search_files", "channel_status",
                 "check_update", "system_info", "get_current_time",
                 "list_reminders", "list_goals", "list_subagents",
                 "list_windows", "list_processes", "search_memory",
                 "search_sessions", "takeover_status", "web_search"}


def classify(text):
    """返回 {kind: chat|action, intents:[...], tools:[...]|None, precheck}。
    chat=简单问答不带工具；action 带相关子集（识别不出意图时 None=全量，
    保证能力不缩水）。"""
    t = str(text or "")
    hits = [(name, tools, pre) for name, pat, tools, pre in _INTENTS
            if re.search(pat, t, re.I)]
    if not hits and not _ACTION_HINT.search(t):
        return {"kind": "chat", "intents": [], "tools": [], "precheck": None}
    if not hits:
        return {"kind": "action", "intents": [], "tools": None,
                "precheck": None}
    tools, precheck = [], None
    for _name, subset, pre in hits:
        for tool in subset:
            if tool not in tools:
                tools.append(tool)
        if pre and precheck is None:
            precheck = pre
    # 通用兜底工具：时间/记忆/命令（命令仍受治理拦截）
    for tool in ("get_current_time", "remember"):
        if tool not in tools:
            tools.append(tool)
    return {"kind": "action", "intents": [h[0] for h in hits],
            "tools": tools, "precheck": precheck}


def fast_model_route(cfg, text):
    """慢思考模型非深度任务切快速模型。返回 (新cfg, 说明或空)。"""
    cfg = dict(cfg or {})
    if cfg.get("fast_model_routing") is False:
        return cfg, ""
    model = str(cfg.get("model") or "")
    if not _SLOW_MODEL.search(model):
        return cfg, ""
    if _DEEP_HINT.search(str(text or "")) or \
            str(cfg.get("thinking") or "").lower() == "high":
        return cfg, ""
    fast = str(cfg.get("fast_model") or "").strip()
    if not fast:
        if "deepseek" in model.lower() or \
                str(cfg.get("provider") or "") == "deepseek":
            fast = "deepseek-chat"
        else:
            return cfg, ""
    if fast == model:
        return cfg, ""
    cfg["model"] = fast
    cfg["_routed_from_model"] = model
    if str(cfg.get("thinking") or "auto").lower() in ("auto", "medium"):
        cfg["thinking"] = "low"
    return cfg, "慢思考模型 %s 本次切快速模型 %s（设置可关）" % (model, fast)


def trim_history(history, keep=12, per_msg=800):
    """历史裁剪：最近 keep 条原文（单条截断），更早的压成一行摘要。"""
    history = list(history or [])
    if len(history) <= keep:
        return [{"role": m.get("role", "user"),
                 "content": str(m.get("content") or "")[:per_msg]}
                for m in history]
    older, recent = history[:-keep], history[-keep:]
    snippets = []
    for m in older[-6:]:
        c = re.sub(r"\s+", " ", str(m.get("content") or ""))[:60]
        if c:
            snippets.append(("%s：%s" % (m.get("role", ""), c)))
    summary = {"role": "system", "content":
               "（更早的 %d 条对话已摘要：%s。需要细节用 search_sessions 查。）"
               % (len(older), "；".join(snippets) or "无要点")}
    return [summary] + [{"role": m.get("role", "user"),
                         "content": str(m.get("content") or "")[:per_msg]}
                        for m in recent]


def trim_tool_result(result, cap=4000):
    """工具结果精简回填：超长保留头尾，中间注明省略字数。"""
    text = str(result or "")
    if len(text) <= cap:
        return text
    head, tail = cap * 2 // 3, cap // 3
    return (text[:head] + "\n…（中间省略 %d 字，需要细节再分段读）…\n"
            % (len(text) - head - tail) + text[-tail:])


def estimate_tokens(text):
    """粗估 token：中文约 1 字 1 token，英文约 4 字符 1 token。"""
    text = str(text or "")
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    return cjk + (len(text) - cjk) // 4
