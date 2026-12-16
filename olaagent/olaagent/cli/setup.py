# -*- coding: utf-8 -*-
"""配置向导：选大脑服务商 / 模型 / Key / 通道 / 版本通道 / 名字。"""
import urllib.error
import urllib.request

from ..core.config import (CHANNELS, DATA_DIR, FREEDOM_MODES, PROVIDER_GROUPS,
                           PROVIDERS, VERSION, VERSION_CHANNELS,
                           apply_freedom, channel_label, ensure_dirs,
                           freedom_mode, load_config, provider_by_id,
                           save_config, save_json, search_providers)
from .prompts import _ask, _ask_secret, _choose


def test_connection(cfg):
    """向大脑接口发一个轻量请求验证地址与 Key，返回 (成功, 中文说明)。"""
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base:
        return False, "接口地址是空的"
    prov = provider_by_id(cfg.get("provider") or "")
    protocol = prov.get("protocol") or "openai"
    if protocol == "cloud":
        return False, ("云平台需签名/OAuth 凭证，原生直连未内置，"
                       "建议经 OpenRouter 等网关接入")
    headers = {}
    key = cfg.get("api_key") or ""
    if protocol == "anthropic":
        root = base[:-3] if base.endswith("/v1") else base
        url = root + "/v1/models"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    elif protocol == "gemini":
        root = base[:-7] if base.endswith("/openai") else base
        url = root + "/models"
        headers = {"x-goog-api-key": key}
    else:
        url = base + "/models"
        if key:
            headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read(200)
        return True, "连接成功，Key 可以用"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "服务器拒绝了（%d），Key 可能不对或没粘贴完整" % e.code
        return False, "服务器返回 %d" % e.code
    except Exception as e:
        return False, "连不上（%s），检查网络或接口地址" % e


def _provider_label(prov):
    label = "%s（%s）" % (prov["label"], prov["id"])
    if not prov["need_key"]:
        label += "（本地运行，不要 Key）"
    return label


def _choose_provider(cfg):
    """选服务商：先列常用 13 家，输数字直接选；输关键词搜索全部 51 家；
    输 all 看全部分组清单。序号与旧版一致（12=自定义，13=Ollama）。"""
    default = [p["id"] for p in PROVIDERS].index(
        cfg.get("provider", "deepseek")) + 1
    print("\n第 1 步：选大脑服务商（共 %d 家）" % len(PROVIDERS))
    print("  常用：")
    for i, prov in enumerate(PROVIDERS[:13], 1):
        mark = "（默认）" if i == default else ""
        print("  %d. %s%s" % (i, _provider_label(prov), mark))
    print("  其它 %d 家：输入关键词搜索（如 groq、混元、本地），"
          "或输 all 看全部，或直接输序号（14-%d）。"
          % (len(PROVIDERS) - 13, len(PROVIDERS)))
    while True:
        raw = _ask("请输入数字/关键词（回车选 %d）：" % default)
        if raw == "":
            return PROVIDERS[default - 1]
        if raw.isdigit() and 1 <= int(raw) <= len(PROVIDERS):
            return PROVIDERS[int(raw) - 1]
        if raw.lower() == "all":
            for group in PROVIDER_GROUPS:
                members = [(i + 1, p) for i, p in enumerate(PROVIDERS)
                           if p.get("group") == group]
                if members:
                    print("【%s】" % group)
                    for i, prov in members:
                        print("  %d. %s" % (i, _provider_label(prov)))
            continue
        found = search_providers(raw)
        if not found:
            print("  没找到含「%s」的服务商，换个关键词，或输 all 看全部。"
                  % raw)
            continue
        if len(found) == 1:
            print("  找到：%s" % _provider_label(found[0]))
            return found[0]
        labels = [_provider_label(p) for p in found]
        return found[_choose("  找到 %d 家，选一个：" % len(found), labels, 1)]


def cmd_setup():
    ensure_dirs()
    cfg = load_config()
    print("=" * 52)
    print("  olaagent 配置向导")
    print("  一步步来，每步输入数字回车就行，输错可以重选。")
    print("=" * 52)

    # 第 1 步：大脑服务商（可搜索）
    prov = _choose_provider(cfg)
    cfg["provider"] = prov["id"]
    if prov["id"] == "custom" or "{" in (prov.get("base_url") or ""):
        if "{" in (prov.get("base_url") or ""):
            print("  接口模板：%s" % prov["base_url"])
            print("  把花括号部分换成你自己的，回车用模板原样（之后可改）。")
        while True:
            base = _ask("  输入接口地址（如 https://api.example.com/v1）：")
            if base == "" and "{" in (prov.get("base_url") or ""):
                cfg["base_url"] = prov["base_url"]
                break
            if base:
                cfg["base_url"] = base.rstrip("/")
                break
            print("  接口地址不能为空，再输一次。")
    else:
        cfg["base_url"] = prov["base_url"]
    print("  已选：%s（接口 %s）" % (prov["label"], cfg["base_url"]))

    # 第 2 步：模型
    if prov["models"]:
        labels = list(prov["models"]) + ["自定义输入模型名"]
        idx = _choose("\n第 2 步：选模型", labels, 1)
        if idx < len(prov["models"]):
            cfg["model"] = prov["models"][idx]
        else:
            while True:
                model = _ask("  输入模型名：")
                if model:
                    cfg["model"] = model
                    break
                print("  模型名不能为空，再输一次。")
    else:
        while True:
            model = _ask("\n第 2 步：输入模型名：")
            if model:
                cfg["model"] = model
                break
            print("  模型名不能为空，再输一次。")
    print("  已选模型：%s" % cfg["model"])
    try:
        from ..core.config import model_advice
        print("  模型建议：%s" % model_advice(cfg)["text"])
    except Exception:
        pass

    # 第 3 步：API Key
    if prov["need_key"]:
        if prov.get("key_url"):
            print("  Key 在这里申请：%s" % prov["key_url"])
        if prov.get("note"):
            print("  说明：%s" % prov["note"])
        hint = "（回车保留已保存的 Key）" if cfg.get("api_key") else ""
        key = _ask_secret("\n第 3 步：粘贴 API Key%s（输入时不显示，正常现象）：" % hint)
        if key:
            cfg["api_key"] = key
        if cfg.get("api_key"):
            yn = _ask("  现在测试一下连接吗？(y/N)：").lower()
            if yn in ("y", "yes"):
                ok, msg = test_connection(cfg)
                print("  测试结果：%s" % msg)
                if not ok:
                    print("  没关系，先保存下来，之后运行 olaagent setup 可以重填，"
                          "或 olaagent doctor --net 再检查。")
        else:
            print("  这次没填 Key，先保存其他设置，之后运行 olaagent setup 补填。")
    else:
        print("\n第 3 步：%s 在本机运行，不需要 Key，跳过。" % prov["label"])
        if prov["id"] == "ollama":
            print("  提醒：先装好并启动 Ollama，再拉取模型，如 ollama pull %s"
                  % cfg["model"])
        elif prov.get("note"):
            print("  提醒：%s" % prov["note"])

    # 第 4 步：通道（可多选）
    print("\n第 4 步：选通道（可以多选，用逗号隔开，如 1,2；回车默认 1,2）")
    for i, ch in enumerate(CHANNELS, 1):
        print("  %d. %s" % (i, ch["label"]))
    while True:
        raw = _ask("请输入数字（回车选 1,2）：")
        if raw == "":
            picked = [0, 1]
            break
        parts = [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
        if parts and all(x.isdigit() and 1 <= int(x) <= len(CHANNELS) for x in parts):
            picked = sorted({int(x) - 1 for x in parts})
            break
        print("  没看懂，请输入 1 到 %d 的数字，多选用逗号隔开。" % len(CHANNELS))
    cfg["channels"] = [CHANNELS[i]["id"] for i in picked]
    cfg["channel"] = cfg["channels"][0]
    if "feishu_webhook" in cfg["channels"]:
        hook = _ask("  粘贴飞书群 webhook 地址（回车保留已有/跳过）：")
        if hook:
            cfg["feishu_webhook"] = hook
    if "feishu_bot" in cfg["channels"]:
        app_id = _ask("  飞书机器人 App ID（回车保留已有/跳过）：")
        if app_id:
            cfg["feishu_app_id"] = app_id
        secret = _ask_secret("  飞书机器人 App Secret（输入不显示，回车保留已有/跳过）：")
        if secret:
            cfg["feishu_app_secret"] = secret
        print("  说明：凭证先存本机；事件订阅地址 /channels/feishu/event，开通步骤见 docs/channels.md。")
    if "telegram" in cfg["channels"]:
        token = _ask_secret("  Telegram Bot Token（回车保留已有/跳过）：")
        if token:
            cfg["telegram_bot_token"] = token
        print("  说明：服务启动后长轮询收发；陌生人先配对，白名单见 docs/channels.md。")
    if "discord" in cfg["channels"]:
        token = _ask_secret("  Discord Bot Token（回车保留已有/跳过；网关接收用）：")
        if token:
            cfg["discord_bot_token"] = token
        hook = _ask("  Discord webhook 地址（回车保留已有/跳过；只发送可用）：")
        if hook:
            cfg["discord_webhook"] = hook
        print("  说明：Bot 接收需在开发者后台开启 Message Content Intent。")
    if "wecom" in cfg["channels"]:
        hook = _ask("  企业微信群 webhook 地址（回车保留已有/跳过）：")
        if hook:
            cfg["wecom_webhook"] = hook
    if "dingtalk" in cfg["channels"]:
        hook = _ask("  钉钉群 webhook 地址（回车保留已有/跳过）：")
        if hook:
            cfg["dingtalk_webhook"] = hook
        secret = _ask_secret("  钉钉加签 Secret（回车保留已有/跳过）：")
        if secret:
            cfg["dingtalk_secret"] = secret
    if "whatsapp" in cfg["channels"] or "wechat" in cfg["channels"]:
        print("  说明：WhatsApp 需 Business 账号与模板审核，个人微信无官方机器人接口；"
              "日常双向聊天建议飞书/企业微信/Telegram。")
    print("  已选通道：%s" % "、".join(channel_label(c) for c in cfg["channels"]))

    # 第 5 步：版本通道
    default = [v["id"] for v in VERSION_CHANNELS].index(cfg.get("version_channel", "stable")) + 1
    vc = VERSION_CHANNELS[_choose("\n第 5 步：选版本通道",
                                  [v["label"] for v in VERSION_CHANNELS], default)]
    cfg["version_channel"] = vc["id"]

    # 第 6 步：名字
    name = _ask("\n第 6 步：智能体的名字（回车就叫 %s）：" % (cfg.get("name") or "ola"))
    if name:
        cfg["name"] = name[:40]

    # 第 7 步：自由度（能操作电脑到什么程度）
    print("\n它能操作你的电脑：建文件夹、整理文件、运行命令、点鼠标打字。")
    print("  危险操作（格式化/关机/删系统等）永远会先问你，所有操作都有记录可查。")
    fdefault = [f["id"] for f in FREEDOM_MODES].index(freedom_mode(cfg)) + 1
    fmode = FREEDOM_MODES[_choose("\n第 7 步：选自由度",
                                  [f["label"] for f in FREEDOM_MODES], fdefault)]
    apply_freedom(cfg, fmode["id"])


    # 第 8 步：备用模型（主模型失败自动切换，可跳过）
    fallback_raw = _ask("\n第 8 步：备用模型（可跳过；填 模型名 或 服务商id:模型名，如 deepseek:deepseek-chat）：")
    fallback_label = "未设置（可之后在设置页补）"
    if fallback_raw:
        if ":" in fallback_raw:
            f_provider, f_model = fallback_raw.split(":", 1)
        else:
            f_provider, f_model = cfg["provider"], fallback_raw
        f_prov = provider_by_id(f_provider.strip())
        save_json(DATA_DIR / "models.json", {"fallbacks": [{
            "provider": f_prov["id"], "model": f_model.strip(),
            "base_url": f_prov.get("base_url", ""),
            "api_key": cfg.get("api_key", "")
            if f_prov["id"] == cfg["provider"] else "",
        }]})
        fallback_label = "%s · %s" % (f_prov["label"], f_model.strip())
        if f_prov["id"] != cfg["provider"]:
            print("  提醒：备用服务商与主服务商不同，它的 Key 需在设置页或 models 命令里补。")

    # 第 9 步：语音（默认浏览器朗读/识别，可配 Whisper 兼容 STT）
    voice_idx = _choose("\n第 9 步：选语音方式", [
        "浏览器自带朗读与语音输入（推荐，零配置）",
        "配置 Whisper 兼容语音识别服务（STT）",
        "先不用语音",
    ], 1)
    if voice_idx == 0:
        cfg["tts_provider"] = "browser"
    elif voice_idx == 1:
        cfg["tts_provider"] = "browser"
        stt_base = _ask("  STT 接口地址（如 https://api.openai.com/v1，回车跳过）：")
        if stt_base:
            cfg["stt_base_url"] = stt_base.rstrip("/")
        stt_key = _ask_secret("  STT API Key（回车保留已有/跳过）：")
        if stt_key:
            cfg["stt_api_key"] = stt_key
        stt_model = _ask("  STT 模型名（回车用 whisper-1）：")
        cfg["stt_model"] = stt_model or cfg.get("stt_model") or "whisper-1"
    else:
        cfg["tts_provider"] = "off"

    # 第 10 步：客户端外观与桌面集成（都可回车用默认）
    theme_idx = _choose("\n第 10 步：选客户端主题", ["浅色（推荐）", "深色", "跟随系统"], 1)
    cfg["theme"] = ("light", "dark", "system")[theme_idx]
    cfg["theme_migrated"] = True  # 向导里用户亲选，迁移不覆盖
    hotkey = _ask("  桌面全局快捷键（回车用 %s）："
                  % (cfg.get("desktop_hotkey") or "Alt+Space"))
    if hotkey:
        cfg["desktop_hotkey"] = hotkey
    autostart = _ask("  开机自动启动桌面客户端吗？(y/N)：").lower()
    cfg["desktop_autostart"] = autostart in ("y", "yes")

    # 第 11 步：重型预设（装常用技能插件 + 搜索/thinking，装完即重型可用）
    heavy_idx = _choose("\n第 11 步：要重型预设吗", [
        "重型版（推荐）：装常用技能插件、联网搜索、thinking auto、子代理/自动化/看板全开",
        "轻量版：只用基础功能，之后随时在市场装",
    ], 1)
    heavy_label = "轻量版"
    if heavy_idx == 0:
        cfg["heavy_preset"] = True
        cfg["thinking"] = cfg.get("thinking") or "auto"
        cfg["search_provider"] = cfg.get("search_provider") or "duckduckgo"
        installed = []
        try:
            from ..core import ecosystem
            for skill_id in ("daily-briefing", "english-coach",
                             "file-organizer", "web-research",
                             "writing-assistant", "code-assistant"):
                entry = ecosystem.find_registry_entry("skills", skill_id)
                if entry:
                    ecosystem.install_skill_entry(entry)
                    installed.append(entry.get("name") or skill_id)
            for plugin_id in ("calculator", "notes", "todo", "weather",
                              "calendar", "rss-reader", "web-title"):
                entry = ecosystem.find_registry_entry("plugins", plugin_id)
                if entry:
                    ecosystem.install_plugin_entry(entry)
                    installed.append(entry.get("name") or plugin_id)
        except Exception as e:
            print("  常用技能插件安装有几项没成（%s），之后在市场里补装。" % e)
        heavy_label = "重型版（已装 %s）" % ("、".join(installed) or "常用技能插件")
        if not fallback_raw:
            print("  提醒：重型版建议配备用模型，之后在设置页补也可以。")
        if len(cfg.get("channels") or []) <= 2:
            print("  提醒：还没配飞书/Telegram 等通道，之后 channels add 向导可补。")
    else:
        cfg["heavy_preset"] = False

    save_config(cfg)
    print("\n" + "=" * 52)
    print("  配置好了！摘要：")
    print("    名字：%s" % cfg["name"])
    print("    大脑：%s · 模型 %s" % (prov["label"], cfg["model"]))
    print("    通道：%s" % "、".join(channel_label(c) for c in cfg["channels"]))
    print("    版本通道：%s（当前版本 v%s）" % (vc["label"].split("（")[0], VERSION))
    print("    自由度：%s（文件权限 %s，确认策略 %s）"
          % (fmode["label"].split("：")[0], cfg["file_access"],
             cfg["command_confirm"]))
    print("    备用模型：%s" % fallback_label)
    print("    语音：%s%s" % (cfg.get("tts_provider", "browser"),
          " + STT " + cfg.get("stt_base_url", "") if cfg.get("stt_base_url") else ""))
    print("    凭证：已用本机密钥派生加密保存，界面只显示掩码")
    print("    预设：%s；联网搜索 %s；thinking %s" % (
        heavy_label, cfg.get("search_provider", "duckduckgo"),
        cfg.get("thinking", "auto")))
    print("    客户端：主题 %s，快捷键 %s，开机自启 %s" % (
        cfg.get("theme", "dark"), cfg.get("desktop_hotkey", "Alt+Space"),
        "开" if cfg.get("desktop_autostart") else "关"))
    print("  下一步：")
    print("    olaagent start   打开聊天窗口")
    print("    olaagent chat    在终端里聊天")
    print("    olaagent doctor  检查一切是否正常")
    print("=" * 52)
    return 0
