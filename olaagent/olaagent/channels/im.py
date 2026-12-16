# -*- coding: utf-8 -*-
"""即时通讯通道：飞书事件回调接收、Telegram Bot API 长轮询收发。

- 飞书：POST /channels/feishu/event（url_verification 挑战 + 消息事件），
  收到文本消息 → 大脑处理 → 用飞书应用 API 或群 webhook 回复。
  需要公网能访问到本机服务（或用内网穿透），并在飞书开放平台配置事件订阅。
- Telegram：Bot API getUpdates 长轮询（不需要公网），sendMessage 回复。
  服务启动且配置了 telegram_bot_token 时自动轮询。
- Discord/WhatsApp/微信：插件式通道框架，配置入口已预留（config 键 +
  channels login），接收链路待各平台资质/审核，状态诚实标注为「预留」。
API 基地址可用环境变量覆盖（测试 mock 用）：
  OLA_FEISHU_API / OLA_TELEGRAM_API
"""
import json
import os
import threading
import time
import urllib.request

from ..core.config import DATA_DIR, load_config, load_json, save_json

PLUGIN_CHANNELS = {
    "whatsapp": {"label": "WhatsApp", "config_key": "whatsapp_token",
                 "status": "预留：配置入口已就绪，需 WhatsApp Business 账号与审核"},
    "wechat": {"label": "微信", "config_key": "wechat_app_secret",
               "status": "预留：配置入口已就绪，需公众号/企业微信资质与审核"},
}

# webhook 型通道：往群里发消息（企业微信/钉钉/Discord/飞书群）
WEBHOOK_CHANNELS = {
    "feishu_webhook": {"label": "飞书群", "config_key": "feishu_webhook"},
    "discord": {"label": "Discord", "config_key": "discord_webhook"},
    "wecom": {"label": "企业微信群", "config_key": "wecom_webhook"},
    "dingtalk": {"label": "钉钉群", "config_key": "dingtalk_webhook"},
}


def _post_json(url, payload, headers=None, timeout=30):
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=dict({"Content-Type": "application/json"}, **(headers or {})),
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _get_json(url, timeout=35):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


# ---------- 飞书 ----------
def feishu_api_base():
    return os.environ.get("OLA_FEISHU_API") or "https://open.feishu.cn"


def feishu_tenant_token(cfg):
    data = _post_json(
        feishu_api_base() + "/open-apis/auth/v3/tenant_access_token/internal",
        {"app_id": cfg.get("feishu_app_id", ""),
         "app_secret": cfg.get("feishu_app_secret", "")})
    return data.get("tenant_access_token", "")


def feishu_reply(cfg, chat_id, text):
    """优先用应用 API 回到原会话；没配应用凭证时退回群 webhook。"""
    if cfg.get("feishu_app_id") and cfg.get("feishu_app_secret") and chat_id:
        token = feishu_tenant_token(cfg)
        return _post_json(
            feishu_api_base() + "/open-apis/im/v1/messages"
            "?receive_id_type=chat_id",
            {"receive_id": chat_id, "msg_type": "text",
             "content": json.dumps({"text": text}, ensure_ascii=False)},
            headers={"Authorization": "Bearer " + token})
    if cfg.get("feishu_webhook"):
        return _post_json(cfg["feishu_webhook"],
                          {"msg_type": "text", "content": {"text": text}})
    return {"code": -1, "msg": "飞书未配置回复通道"}


def handle_feishu_event(body):
    """处理飞书事件回调，返回 (http状态, 响应dict)。"""
    cfg = load_config()
    if body.get("type") == "url_verification":
        token = cfg.get("feishu_verification_token") or ""
        if token and body.get("token") != token:
            return 403, {"error": "verification token 不对"}
        return 200, {"challenge": body.get("challenge", "")}
    header = body.get("header") or {}
    if header.get("event_type") != "im.message.receive_v1":
        return 200, {"ok": True, "ignored": header.get("event_type", "")}
    event = body.get("event") or {}
    message = event.get("message") or {}
    chat_id = message.get("chat_id", "")
    try:
        content = json.loads(message.get("content") or "{}")
    except Exception:
        content = {}
    text = str(content.get("text") or "").strip()
    # 去掉 @机器人 的占位符
    for mention in message.get("mentions") or []:
        text = text.replace(mention.get("key", ""), "").strip()
    if not text:
        return 200, {"ok": True, "ignored": "empty text"}
    from ..core.loop import start_chat
    result = start_chat("feishu-" + (chat_id or "dm"), text)
    while result.get("status") == "pending_approval":
        from ..core.loop import resolve_approval
        result = resolve_approval(result["approval_id"], False)
    reply = result.get("reply") or ""
    sent = feishu_reply(cfg, chat_id, reply)
    return 200, {"ok": True, "reply": reply, "sent": sent}


# ---------- Telegram ----------
def telegram_api_base(cfg):
    return (os.environ.get("OLA_TELEGRAM_API")
            or "https://api.telegram.org/bot" + cfg.get("telegram_bot_token", ""))


def telegram_send(cfg, chat_id, text):
    return _post_json(telegram_api_base(cfg) + "/sendMessage",
                      {"chat_id": chat_id, "text": text})


def telegram_poll_once(cfg=None, timeout=0):
    """长轮询一轮：拉更新、逐条处理并回复。返回处理条数。"""
    cfg = cfg or load_config()
    if not cfg.get("telegram_bot_token"):
        return 0
    state_file = DATA_DIR / "telegram_state.json"
    state = load_json(state_file, {"offset": 0})
    url = "%s/getUpdates?offset=%d&timeout=%d" % (
        telegram_api_base(cfg), state.get("offset", 0), timeout)
    data = _get_json(url, timeout=timeout + 10)
    updates = data.get("result") or []
    handled = 0
    for update in updates:
        state["offset"] = max(state.get("offset", 0),
                              int(update.get("update_id", 0)) + 1)
        message = update.get("message") or {}
        text = str(message.get("text") or "").strip()
        chat_id = (message.get("chat") or {}).get("id")
        if not text or chat_id is None:
            continue
        allowed = [str(x) for x in (cfg.get("telegram_allowed_chats") or [])]
        if text.startswith("/start"):
            if not allowed or str(chat_id) in allowed:
                telegram_send(cfg, chat_id,
                              "你好，我是 %s。直接发消息就能让我干活。"
                              % cfg.get("name", "ola"))
            else:
                code = telegram_pairing_code(chat_id)
                telegram_send(cfg, chat_id,
                              "你好！为安全起见需要先配对：把这个配对码告诉主人，"
                              "让主人在电脑上运行 olaagent channels pair telegram %s，"
                              "配对后就能聊天了。" % code)
            handled += 1
            continue
        if allowed and str(chat_id) not in allowed:
            code = telegram_pairing_code(chat_id)
            telegram_send(cfg, chat_id,
                          "还没配对，不能使用。配对码 %s，"
                          "请主人运行 olaagent channels pair telegram %s。" % (code, code))
            handled += 1
            continue
        from ..core.loop import resolve_approval, start_chat
        result = start_chat("telegram-%s" % chat_id, text)
        while result.get("status") == "pending_approval":
            result = resolve_approval(result["approval_id"], False)
        telegram_send(cfg, chat_id, result.get("reply") or "")
        handled += 1
    save_json(state_file, state)
    return handled


def telegram_poll_worker():
    while True:
        try:
            cfg = load_config()
            if cfg.get("telegram_bot_token") and \
                    "telegram" in (cfg.get("channels") or []):
                telegram_poll_once(cfg, timeout=25)
            else:
                time.sleep(10)
        except Exception:
            time.sleep(5)


def start_channel_workers():
    threading.Thread(target=telegram_poll_worker, daemon=True).start()


# ---------- Telegram 配对 / 白名单 ----------
def telegram_pairing_code(chat_id):
    """给未配对的 chat 生成/复用 6 位配对码，存 data/telegram_pairing.json。"""
    import random
    state_file = DATA_DIR / "telegram_pairing.json"
    data = load_json(state_file, {"pending": {}})
    pending = data.setdefault("pending", {})
    for code, cid in pending.items():
        if str(cid) == str(chat_id):
            return code
    code = "%06d" % random.randint(0, 999999)
    pending[code] = chat_id
    save_json(state_file, data)
    return code


def telegram_pair_approve(code):
    """主人批准配对码：把对应 chat 加入白名单。返回 (成功, 说明)。"""
    from ..core.config import save_config
    state_file = DATA_DIR / "telegram_pairing.json"
    data = load_json(state_file, {"pending": {}})
    pending = data.get("pending") or {}
    if code not in pending:
        return False, "没有这个配对码：%s（让对方在 Telegram 里发 /start 重新获取）" % code
    chat_id = pending.pop(code)
    save_json(state_file, data)
    cfg = load_config()
    allowed = [str(x) for x in (cfg.get("telegram_allowed_chats") or [])]
    if str(chat_id) not in allowed:
        allowed.append(str(chat_id))
    cfg["telegram_allowed_chats"] = allowed
    if "telegram" not in (cfg.get("channels") or []):
        cfg["channels"] = list(cfg.get("channels") or []) + ["telegram"]
    save_config(cfg)
    return True, "配对成功：Telegram 会话 %s 已加入白名单，现在可以聊天了。" % chat_id


# ---------- webhook 发送（飞书群/Discord/企业微信/钉钉） ----------
def webhook_send(channel, cfg, text):
    """往群 webhook 发一条文本。返回服务商响应 dict。"""
    if channel == "feishu_webhook":
        return _post_json(cfg["feishu_webhook"],
                          {"msg_type": "text", "content": {"text": text}})
    if channel == "discord":
        return _post_json(cfg["discord_webhook"], {"content": text[:2000]})
    if channel == "wecom":
        return _post_json(cfg["wecom_webhook"],
                          {"msgtype": "text", "text": {"content": text}})
    if channel == "dingtalk":
        url = cfg["dingtalk_webhook"]
        secret = cfg.get("dingtalk_secret") or ""
        if secret:
            import base64
            import hashlib
            import hmac
            import urllib.parse
            ts = str(int(time.time() * 1000))
            sign = urllib.parse.quote_plus(base64.b64encode(
                hmac.new(secret.encode("utf-8"),
                         (ts + "\n" + secret).encode("utf-8"),
                         hashlib.sha256).digest()).decode("utf-8"))
            url = url + ("&" if "?" in url else "?") + \
                "timestamp=%s&sign=%s" % (ts, sign)
        return _post_json(url, {"msgtype": "text", "text": {"content": text}})
    raise ValueError("不是 webhook 通道：%s" % channel)


def discord_gateway_note():
    return ("Discord 接收消息需要 Bot Gateway 长连接（WebSocket），当前版本支持 "
            "webhook 往频道发消息；Bot Token 可先存本机（channels add discord），"
            "Gateway 接收在路线图上，状态诚实标注为预留。")


# ---------- 通道体检 ----------
def channel_doctor(cfg=None, send_test=False):
    """逐通道体检，返回 [(通道id, 是否正常, 中文说明)]。send_test 时真发测试消息。"""
    cfg = cfg or load_config()
    enabled = cfg.get("channels") or []
    rows = []

    def add(cid, ok, note):
        rows.append((cid, ok, note))

    add("web", True, "网页窗口/仪表盘本地可用（olaagent dashboard）")
    add("terminal", True, "终端聊天本地可用（olaagent chat）")
    for cid, info in WEBHOOK_CHANNELS.items():
        url = cfg.get(info["config_key"]) or ""
        if not url:
            add(cid, cid not in enabled,
                "%s还没填 webhook 地址（olaagent channels add %s 配置）"
                % (info["label"], cid))
        elif send_test:
            try:
                resp = webhook_send(cid, cfg, "olaagent 通道测试：能看到这条说明%s通道通了。"
                                    % info["label"])
                add(cid, True, "%s测试消息已发送，响应：%s"
                    % (info["label"], str(resp)[:120]))
            except Exception as e:
                from ..core.errors import friendly_channel
                add(cid, False, friendly_channel(info["label"], e))
        else:
            add(cid, True, "%swebhook 已填（--test 可真发一条验证）" % info["label"])
    if cfg.get("feishu_app_id") and cfg.get("feishu_app_secret"):
        if send_test:
            try:
                token = feishu_tenant_token(cfg)
                add("feishu_bot", bool(token),
                    "飞书机器人凭证有效，已拿到访问令牌" if token
                    else "飞书机器人凭证不对：检查 App ID/Secret，见 docs/channels.md")
            except Exception as e:
                from ..core.errors import friendly_channel
                add("feishu_bot", False, friendly_channel("飞书机器人", e))
        else:
            add("feishu_bot", True,
                "飞书机器人凭证已填，事件回调 /channels/feishu/event（需公网可达或内网穿透；"
                "也可用飞书长连接模式，见 docs/channels.md）")
    else:
        add("feishu_bot", "feishu_bot" not in enabled,
            "飞书机器人还没填 App ID/Secret（olaagent channels add feishu_bot）")
    if cfg.get("telegram_bot_token"):
        if send_test:
            try:
                data = _get_json(telegram_api_base(cfg) + "/getMe", timeout=15)
                name = ((data.get("result") or {}).get("username") or "")
                add("telegram", bool(data.get("ok")),
                    "Telegram 机器人 @%s 凭证有效，长轮询收发中" % name)
            except Exception as e:
                from ..core.errors import friendly_channel
                add("telegram", False, friendly_channel("Telegram", e))
        else:
            allowed = cfg.get("telegram_allowed_chats") or []
            add("telegram", True, "Telegram Bot Token 已填，长轮询收发；白名单 %s"
                % ("已配 %d 个会话" % len(allowed) if allowed else "未设置（任何人可聊，建议配对）"))
    else:
        add("telegram", "telegram" not in enabled,
            "Telegram 还没填 Bot Token（olaagent channels add telegram）")
    for cid, info in PLUGIN_CHANNELS.items():
        add(cid, True, info["status"])
    return rows
