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
    "discord": {"label": "Discord", "config_key": "discord_bot_token",
                "status": "预留：配置入口已就绪，接收链路待 Discord Gateway 接入"},
    "whatsapp": {"label": "WhatsApp", "config_key": "whatsapp_token",
                 "status": "预留：配置入口已就绪，需 WhatsApp Business 账号与审核"},
    "wechat": {"label": "微信", "config_key": "wechat_app_secret",
               "status": "预留：配置入口已就绪，需公众号/企业微信资质与审核"},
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
