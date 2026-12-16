# -*- coding: utf-8 -*-
"""终端命令：models / channels / config / doctor / update。"""
import socket
import sys

from ..core.config import (ABILITIES_DIR, APP_HOME, CHANNELS, CONFIG_FILE,
                           PORT, PROVIDERS, VERSION, VERSION_CHANNELS,
                           channel_label, ensure_dirs, load_config,
                           PROVIDER_GROUPS, SECRET_CONFIG_KEYS, mask_secret,
                           provider_by_id, save_config, search_providers,
                           version_channel_label)
from .setup import test_connection


def cmd_models(keyword=""):
    cfg = load_config()
    providers = search_providers(keyword) if keyword else PROVIDERS
    print("可选的大脑服务商和模型（共 %d 家，运行 olaagent setup 选择，"
          "向导里可输关键词搜索）：\n" % len(PROVIDERS))
    if keyword and not providers:
        print("没找到含「%s」的服务商。试试：olaagent models list groq" % keyword)
        return 1
    for group in PROVIDER_GROUPS:
        members = [p for p in providers if p.get("group") == group]
        if not members:
            continue
        print("【%s】%d 家" % (group, len(members)))
        for prov in members:
            mark = "  ← 当前" if prov["id"] == cfg.get("provider") else ""
            print("%s（%s）%s" % (prov["label"], prov["id"], mark))
            print("  接口：%s" % (prov["base_url"] or "自定义填写"))
            print("  模型：%s" % ("、".join(prov["models"])
                                 if prov["models"] else "自定义填写"))
            key_line = "需要" if prov["need_key"] else "不需要（本地运行）"
            if prov.get("env_key"):
                key_line += "（环境变量 %s）" % prov["env_key"]
            if prov.get("protocol") not in ("openai", None):
                key_line += "；协议 %s" % prov["protocol"]
            print("  Key：%s\n" % key_line)
    print("当前使用：%s · %s" % (provider_by_id(cfg.get("provider"))["label"],
                                 cfg["model"]))
    return 0


def cmd_channels():
    cfg = load_config()
    print("通道状态（运行 olaagent setup 选择）：\n")
    for ch in CHANNELS:
        on = ch["id"] in cfg.get("channels", [])
        extra = ""
        if ch["id"] == "feishu_webhook":
            extra = "，已填地址" if cfg.get("feishu_webhook") else "，还没填 webhook 地址"
        if ch["id"] == "feishu_bot":
            extra = ("，凭证已存本机，事件回调 /channels/feishu/event"
                     if cfg.get("feishu_app_id")
                     else "，还没填 App ID/Secret（channels login feishu_bot）")
        if ch["id"] == "telegram":
            extra = ("，Bot Token 已存本机，长轮询收发"
                     if cfg.get("telegram_bot_token")
                     else "，还没填 Bot Token（channels login telegram）")
        if ch["id"] == "discord":
            extra = ("，Bot Token 已填，Gateway 长连接接收" if cfg.get("discord_bot_token")
                     else "，webhook 已填可发消息" if cfg.get("discord_webhook")
                     else "，还没填 Bot Token/webhook（channels add discord）")
        if ch["id"] == "wecom":
            extra = ("，webhook 已填可发消息" if cfg.get("wecom_webhook")
                     else "，还没填 webhook（channels add wecom）")
        if ch["id"] == "dingtalk":
            extra = ("，webhook 已填可发消息" if cfg.get("dingtalk_webhook")
                     else "，还没填 webhook（channels add dingtalk）")
        if ch["id"] in ("whatsapp", "wechat"):
            extra = ("，需 Business 账号与模板审核；替代：飞书/企业微信/Telegram"
                     if ch["id"] == "whatsapp" else
                     "，个人微信无官方机器人接口；替代：飞书/企业微信/Telegram")
        print("  %s %s%s" % ("[开]" if on else "[关]", ch["label"], extra))
    print("\n主通道：%s" % channel_label(cfg.get("channel", "web")))
    return 0


CONFIG_KEYS = ["name", "provider", "model", "base_url", "api_key", "channel",
               "telegram_bot_token", "discord_bot_token", "discord_webhook",
               "wecom_webhook", "dingtalk_webhook", "dingtalk_secret",
               "feishu_encrypt_key", "whatsapp_token",
               "wechat_app_id", "wechat_app_secret", "feishu_verification_token",
               "tts_provider", "stt_base_url", "stt_api_key", "stt_model",
               "version_channel", "feishu_webhook", "feishu_app_id", "feishu_app_secret",
               "learning", "freedom", "file_access", "command_confirm",
               "theme", "desktop_hotkey", "desktop_autostart", "close_to_tray",
               "telegram_require_mention", "thinking", "search_provider",
               "search_api_key", "search_base_url", "image_base_url",
               "image_api_key", "image_model", "image_size", "tts_base_url",
               "tts_api_key", "tts_model", "tts_voice", "egress_mode",
               "egress_allowlist", "heavy_preset"]
SECRET_KEYS = set(SECRET_CONFIG_KEYS)


def print_config(cfg):
    prov = provider_by_id(cfg.get("provider"))
    print("当前配置（文件 %s）：" % CONFIG_FILE)
    print("  name            = %s" % cfg["name"])
    print("  provider        = %s（%s）" % (prov["id"], prov["label"]))
    print("  model           = %s" % cfg["model"])
    print("  base_url        = %s" % cfg["base_url"])
    print("  api_key         = %s" % (mask_secret(cfg["api_key"]) or "（未填）"))
    print("  channel         = %s（%s）" % (cfg.get("channel"), channel_label(cfg.get("channel", ""))))
    print("  channels        = %s" % ",".join(cfg.get("channels", [])))
    print("  version_channel = %s（%s）" % (cfg.get("version_channel"),
                                          version_channel_label(cfg.get("version_channel", ""))))
    print("  feishu_webhook  = %s" % (mask_secret(cfg["feishu_webhook"]) or "（未填）"))
    print("  feishu_app_id   = %s" % (cfg.get("feishu_app_id") or "（未填）"))
    print("  freedom         = %s（high 高自由 / medium / low）" % cfg.get("freedom", "high"))
    print("  file_access     = %s（full 全盘 / home 用户目录 / sandbox 仅 workspace）"
          % cfg.get("file_access", "full"))
    print("  command_confirm = %s（dangerous 危险才问 / always 每次问 / never 不问）"
          % cfg.get("command_confirm", "dangerous"))
    print("  theme           = %s" % cfg.get("theme", "dark"))
    print("  desktop_hotkey  = %s" % cfg.get("desktop_hotkey", "Alt+Space"))
    print("  desktop_autostart = %s" % cfg.get("desktop_autostart", False))
    print("  凭证存储        = 本机密钥派生加密，界面掩码显示")
    print("  feishu_app_secret = %s" % (mask_secret(cfg.get("feishu_app_secret", "")) or "（未填）"))


def cmd_config(args):
    ensure_dirs()
    cfg = load_config()
    if args and args[0] == "set":
        explicit_clear = []
        pairs = args[1:]
        if not pairs:
            print("用法：olaagent config set 键=值，如 config set model=deepseek-reasoner")
            print("可改的键：%s" % "、".join(CONFIG_KEYS))
            return 1
        for pair in pairs:
            if "=" not in pair:
                print("看不懂这一项：%s（要写成 键=值）" % pair)
                return 1
            key, value = pair.split("=", 1)
            key, value = key.strip(), value.strip()
            if key not in CONFIG_KEYS:
                print("没有这个键：%s。可改的键：%s" % (key, "、".join(CONFIG_KEYS)))
                return 1
            if key == "provider" and value not in [p["id"] for p in PROVIDERS]:
                print("服务商只能选：%s" % "、".join(p["id"] for p in PROVIDERS))
                return 1
            if key == "version_channel" and value not in [v["id"] for v in VERSION_CHANNELS]:
                print("版本通道只能选：stable（稳定版）或 beta（尝鲜版）")
                return 1
            if key == "channel" and value not in [c["id"] for c in CHANNELS]:
                print("通道只能选：%s" % "、".join(c["id"] for c in CHANNELS))
                return 1
            if key == "freedom" and value not in ("high", "medium", "low"):
                print("自由度只能选：high（高，推荐）/ medium（中）/ low（低）")
                return 1
            if key == "file_access" and value not in ("sandbox", "home", "full"):
                print("文件权限只能选：full（全盘）/ home（用户目录）/ sandbox（仅 workspace）")
                return 1
            if key == "thinking" and value not in ("off", "low", "medium", "high", "auto"):
                print("thinking 只能选：off/low/medium/high/auto")
                return 1
            if key == "search_provider" and value not in (
                    "duckduckgo", "brave", "tavily", "serpapi", "custom"):
                print("search_provider 只能选：duckduckgo/brave/tavily/serpapi/custom")
                return 1
            if key == "egress_mode" and value not in ("off", "allowlist"):
                print("egress_mode 只能选：off/allowlist")
                return 1
            if key == "command_confirm" and value not in ("always", "dangerous", "never"):
                print("确认策略只能选：dangerous（危险才问）/ always（每次问）/ never（不问）")
                return 1
            if key == "freedom":
                from ..core.config import apply_freedom
                apply_freedom(cfg, value)
                print("  已同步：file_access=%s，command_confirm=%s"
                      % (cfg["file_access"], cfg["command_confirm"]))
            elif key == "egress_allowlist":
                cfg[key] = [x.strip() for x in value.split(",") if x.strip()]
                value = ",".join(cfg[key])
            elif key in ("learning", "desktop_autostart", "close_to_tray",
                         "telegram_require_mention", "heavy_preset"):
                cfg[key] = value.strip().lower() not in (
                    "off", "false", "0", "no", "关")
                value = "on" if cfg[key] else "off"
            else:
                cfg[key] = value
                if key in ("file_access", "command_confirm"):
                    cfg["freedom_migrated"] = True
                if key == "theme":
                    cfg["theme_migrated"] = True
            if key == "provider":
                prov = provider_by_id(value)
                given = {x.split("=", 1)[0].strip() for x in pairs
                         if "=" in x}
                if prov.get("base_url") and "base_url" not in given:
                    cfg["base_url"] = prov["base_url"]
                    print("  接口已同步为 %s" % prov["base_url"])
                if prov.get("default_model") and "model" not in given:
                    cfg["model"] = prov["default_model"]
                    print("  模型已同步为 %s" % prov["default_model"])
            if key == "channel" and value not in cfg.get("channels", []):
                cfg["channels"] = [value] + list(cfg.get("channels", []))
            if key in SECRET_KEYS and not value:
                explicit_clear.append(key)
            shown = mask_secret(value) if key in SECRET_KEYS else value
            print("已设置 %s = %s" % (key, shown))
        save_config(cfg, explicit_clear=explicit_clear)
        return 0
    print_config(cfg)
    print("\n修改：olaagent config set 键=值；重新选服务商/模型/通道：olaagent setup")
    return 0


def cmd_doctor(args):
    ensure_dirs()
    cfg = load_config()
    prov = provider_by_id(cfg.get("provider"))
    print("olaagent 自检（doctor）\n")
    ok_all = True

    def line(ok, text):
        nonlocal ok_all
        ok_all = ok_all and ok
        print("  %s %s" % ("[好]" if ok else "[注意]", text))

    line(sys.version_info >= (3, 8), "Python 版本 %s" % sys.version.split()[0])
    line(CONFIG_FILE.exists(), "配置文件 %s%s" % (CONFIG_FILE, "" if CONFIG_FILE.exists()
                                                else "（还没生成，运行 olaagent setup）"))
    line(True, "大脑：%s · 模型 %s" % (prov["label"], cfg["model"]))
    if prov["need_key"]:
        line(bool(cfg.get("api_key")), "API Key %s" % ("已填（" + mask_secret(cfg["api_key"]) + "）"
                                                       if cfg.get("api_key") else "还没填，运行 olaagent setup"))
    else:
        line(True, "本地大脑，不需要 Key（记得先启动 Ollama）")
    line(True, "通道：%s；版本通道：%s" % (
        "、".join(channel_label(c) for c in cfg.get("channels", [])),
        version_channel_label(cfg.get("version_channel", ""))))
    # 端口是否可用
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", PORT))
        line(True, "本地端口 %d 空闲，olaagent start 可以启动" % PORT)
    except OSError:
        line(False, "本地端口 %d 被占用（ola 可能已经在运行，或别的程序占了）" % PORT)
    finally:
        sock.close()
    for fname, desc in [("identity.md", "性格文件"), ("owner.md", "主人资料"),
                        ("memory.md", "长期记忆")]:
        line((APP_HOME / fname).exists(), "%s %s" % (desc, fname))
    abilities = sorted(ABILITIES_DIR.glob("*.md")) if ABILITIES_DIR.exists() else []
    line(bool(abilities), "本事文件夹 abilities/ 里有 %d 个本事" % len(abilities))
    try:
        from ..core import learning
        st = learning.learning_status()
        line(True, "自主学习%s：经验 %d 条、教训 %d 条、自创技能 %d 个"
             "（olaagent learn review 查看）" % (
                 "开启" if st["enabled"] else "关闭",
                 st["experience_count"], st["lesson_count"],
                 len(st["self_skills"])))
    except Exception:
        pass
    if "--net" in args:
        ok, msg = test_connection(cfg)
        line(ok, "网络测试大脑接口：%s" % msg)
    else:
        print("  [提示] 想测网络连通大脑接口，运行 olaagent doctor --net")
    print("\n%s" % ("一切正常，可以运行 olaagent start 或 olaagent chat。"
                     if ok_all else "有上面标 [注意] 的项，按提示处理后再试。"))
    return 0 if ok_all else 1


def cmd_update():
    cfg = load_config()
    vc = version_channel_label(cfg.get("version_channel", "stable"))
    print("当前版本：olaagent v%s" % VERSION)
    print("版本通道：%s" % vc)
    print("检查更新：运行 olaagent update status 从 GitHub 查新版，"
          "olaagent update 一键更新（保留配置/记忆/数据）。")
    return 0
