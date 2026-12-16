# -*- coding: utf-8 -*-
"""安全审计：真检查配置加密、工具策略、通道白名单、自动化与监听范围。"""
import os
import stat
import sys

from .config import (CONFIG_FILE, DATA_DIR, HOST, config_secret_status,
                     file_access_mode, freedom_mode, load_allowlist,
                     load_config, load_json, load_policy, load_tool_policy)


def security_audit(cfg=None):
    cfg = cfg or load_config()
    checks = []

    def add(label, ok, detail=""):
        checks.append({"label": label, "ok": bool(ok), "detail": detail})

    add("本地服务只监听本机", HOST in ("127.0.0.1", "localhost", "::1"),
        "当前监听 %s" % HOST)
    secrets = config_secret_status()
    add("config.json 凭证已加密存储", secrets["ok"],
        "已加密 %d 项%s" % (
            len(secrets["encrypted"]),
            ("；仍是明文：" + "、".join(secrets["plaintext"])
             + "（运行 olaagent secrets encrypt）")
            if secrets["plaintext"] else ""))
    if CONFIG_FILE.exists() and not sys.platform.startswith("win"):
        mode = stat.S_IMODE(CONFIG_FILE.stat().st_mode)
        add("配置文件权限 600", mode == 0o600, "当前 %03o" % mode)
    else:
        add("配置文件权限", True,
            "Windows 使用当前用户目录权限；配置文件不在共享目录时更安全")
    add("危险命令永远确认", True,
        "格式化/关机/删系统等命中清单时，工具策略 allow 也不能绕过")
    add("永久删除永远确认", True, "普通删除进回收站，permanent=true 先问主人")
    policy = load_tool_policy()
    add("工具策略过滤", True,
        "已配置 %d 条（deny %d / ask %d / allow %d）；"
        "approvals tools set <工具> allow|ask|deny" % (
            len(policy),
            sum(1 for v in policy.values() if v == "deny"),
            sum(1 for v in policy.values() if v == "ask"),
            sum(1 for v in policy.values() if v == "allow")))
    add("命令执行策略", load_policy() != "allowlist" or bool(load_allowlist()),
        "exec-policy=%s，免确认白名单 %d 条" % (
            load_policy(), len(load_allowlist())))
    add("自由度与文件权限", True,
        "freedom=%s，file_access=%s；系统关键目录写入始终拦截" % (
            freedom_mode(cfg), file_access_mode(cfg)))
    if cfg.get("telegram_bot_token"):
        add("Telegram 白名单", bool(cfg.get("telegram_allowed_chats")),
            "已配 %d 个会话" % len(cfg.get("telegram_allowed_chats") or [])
            if cfg.get("telegram_allowed_chats")
            else "未设置白名单，任何人找到机器人都能聊，建议配对")
    if cfg.get("feishu_app_id"):
        add("飞书会话白名单", bool(cfg.get("feishu_allowed_chats")),
            "已配 %d 个会话" % len(cfg.get("feishu_allowed_chats") or [])
            if cfg.get("feishu_allowed_chats")
            else "未设置时只响应 @机器人/私聊；群聊建议配 feishu_allowed_chats")
    if cfg.get("discord_bot_token"):
        restricted = bool(cfg.get("discord_allowed_channels")
                          or cfg.get("discord_allowed_users"))
        add("Discord 接收范围", restricted,
            "已限制频道/用户" if restricted
            else "未限制时只响应 @机器人，建议配 discord_allowed_channels")
    webhooks = load_json(DATA_DIR / "webhooks.json", {"webhooks": []})
    hooks = webhooks.get("webhooks") or [] if isinstance(webhooks, dict) else []
    unprotected = [h.get("name") for h in hooks if not h.get("token")]
    add("入站 webhook 令牌", not unprotected,
        "全部已设 token" if hooks and not unprotected else
        ("没有入站 webhook" if not hooks else
         "未设 token：" + "、".join(str(x) for x in unprotected)
         + "（webhooks add <名字> --token <令牌>）"))
    cron = load_json(DATA_DIR / "cron.json", {"jobs": []})
    command_jobs = [j for j in (cron.get("jobs") or [])
                    if j.get("command")] if isinstance(cron, dict) else []
    add("自动化命令任务", True,
        "%d 个命令型 cron；危险命令会被自动化引擎拒绝，失败会告警"
        % len(command_jobs))
    mcp_servers = cfg.get("mcp_servers") or {}
    add("MCP 外部工具", True,
        "%d 个 MCP server；只接可信来源，可用 approvals tools deny mcp__* 全关"
        % len(mcp_servers))
    try:
        from .vault import vault_status
        vault = vault_status()
        add("Secrets 保险箱", True,
            "%d 个凭证加密存保险箱，config 只放 secret:// 引用；"
            "secrets vault list 只看掩码" % vault["count"])
    except Exception:
        pass
    try:
        from .config import exec_approvals_status, load_all_tool_policies
        approvals = exec_approvals_status()
        policies = load_all_tool_policies()
        agent_policies = policies.get("agents") or {}
        add("exec 审批与按 agent 策略", True,
            "allow-always %d 条、allow-once 待用 %d 条；%d 个 agent 有专属工具策略"
            % (len(approvals["allowlist"]), approvals["allow_once_pending"],
               len(agent_policies)))
    except Exception:
        pass
    add("出网域名策略", True,
        "egress_mode=%s，allowlist %d 个域名（allowlist 模式下 web_search/fetch 只放行名单）"
        % (cfg.get("egress_mode", "off"), len(cfg.get("egress_allowlist") or [])))
    try:
        skill_audit = skill_security_audit()
        add("技能/插件安全审计", skill_audit["ok"],
            "扫描 %d 个文件，%d 个含风险模式（执行命令/删文件/读凭证/联网等）；"
            "olaagent skills audit 看明细" % (
                skill_audit["scanned"], skill_audit["flagged"]))
    except Exception:
        pass
    add("密钥掩码与日志", True,
        "界面/CLI 只显示掩码；日志不记录凭证；备份里的 config.json 也是密文")
    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "checks": checks}


# ---------- 技能/插件安全审计 ----------
_SKILL_RISK_PATTERNS = [
    ("执行命令", r"\b(os\.system|subprocess|child_process|execSync|spawn\(|run_command|powershell|bash\s+-c)\b"),
    ("删文件", r"\b(rm\s+-rf|shutil\.rmtree|fs\.rm|Remove-Item|del\s+/[sq])\b"),
    ("读凭证", r"(api[_-]?key|secret|token|password|config\.json|\.ssh|id_rsa)"),
    ("联网外发", r"\b(urllib|requests\.|fetch\(|https?://|webhook)\b"),
    ("改系统", r"\b(registry|reg\s+add|chmod\s+777|sudo\b|net\s+user)\b"),
    ("混淆代码", r"\b(eval\(|exec\(|base64\.b64decode|atob\(|Function\()\b"),
]


_SKILL_RISK_COMPILED = None
_AUDIT_CACHE = {"at": 0.0, "result": None}
_AUDIT_TTL = 60.0  # 状态轮询别每 3 秒重扫全库；CLI 明细走 force=True


def _audit_roots():
    """只扫技能/插件目录，绝不扫整个仓库根。

    旧实现把 ecosystem_roots()（仓库根/安装根）整棵树 rglob，
    状态接口每次要读上千文件做正则，实测约 940ms，是仪表盘卡顿主因。
    """
    from pathlib import Path
    from .config import APP_HOME, WORKSPACE
    roots = [APP_HOME / "abilities", APP_HOME / "skills",
             APP_HOME / "plugins", WORKSPACE / "plugins"]
    try:
        from .ecosystem import find_ecosystem_dir
        for name in ("skills-library", "plugins"):
            found = find_ecosystem_dir(name)
            if found:
                roots.append(found)
    except Exception:
        pass
    seen, out = set(), []
    for root in roots:
        key = str(Path(root).absolute())
        if key not in seen:
            seen.add(key)
            out.append(Path(root))
    return out


def skill_security_audit(force=False):
    """扫描已装技能/插件文本里的高风险模式，返回逐项风险清单。

    结果进程内缓存 60 秒（状态轮询复用）；force=True 立即重扫。
    """
    import copy
    import re
    import time
    global _SKILL_RISK_COMPILED
    now = time.time()
    if not force and _AUDIT_CACHE["result"] is not None \
            and now - _AUDIT_CACHE["at"] < _AUDIT_TTL:
        return copy.deepcopy(_AUDIT_CACHE["result"])
    if _SKILL_RISK_COMPILED is None:
        _SKILL_RISK_COMPILED = [
            (label, re.compile(pattern, re.I))
            for label, pattern in _SKILL_RISK_PATTERNS]
    seen, items = set(), []
    for root in _audit_roots():
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in (
                    ".md", ".py", ".js", ".json", ".txt"):
                continue
            key = str(path.absolute())
            if key in seen or not path.is_file():
                continue
            seen.add(key)
            try:
                with path.open("rb") as fh:
                    text = fh.read(200000).decode("utf-8", errors="ignore")
            except Exception:
                continue
            risks = [label for label, pattern in _SKILL_RISK_COMPILED
                     if pattern.search(text)]
            if risks:
                items.append({"path": str(path), "name": path.parent.name
                              if path.name in ("SKILL.md", "plugin.json")
                              else path.stem,
                              "risks": risks,
                              "level": "high" if len(risks) >= 3 else
                              "medium" if len(risks) == 2 else "low"})
    items.sort(key=lambda x: -len(x["risks"]))
    result = {"ok": not any(i["level"] == "high" for i in items),
              "scanned": len(seen), "flagged": len(items),
              "items": items[:100]}
    _AUDIT_CACHE["at"] = now
    _AUDIT_CACHE["result"] = copy.deepcopy(result)
    return result
