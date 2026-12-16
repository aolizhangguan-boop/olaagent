# -*- coding: utf-8 -*-
"""通道结构化配置：字段校验 → 掩码确认 → 真验证 → 保存，失败回滚。

大脑和向导配置通道都必须走这里，不许自由发挥直接写 config：
填错格式当场拦下并告诉正确格式；凭证真验证（飞书换 token、Telegram
getMe、Discord /users/@me、webhook 发测试消息）失败不保存，
旧的正确配置原样保留。
"""
import re
from urllib.parse import urlparse

from .config import (channel_label, load_config, mask_secret,
                     normalize_channel_id, save_config)

# 每通道字段：(config 键, 中文名, 是否凭证, 是否必填)
CHANNEL_FIELDS = {
    "feishu_bot": [
        ("feishu_app_id", "App ID", False, True),
        ("feishu_app_secret", "App Secret", True, True),
        ("feishu_verification_token", "Verification Token", True, False),
        ("feishu_encrypt_key", "Encrypt Key", True, False),
    ],
    "feishu_webhook": [("feishu_webhook", "飞书群 webhook 地址", True, True)],
    "telegram": [("telegram_bot_token", "Bot Token", True, True)],
    "discord": [("discord_webhook", "Discord Webhook URL", True, False),
                ("discord_bot_token", "Bot Token", True, False)],
    "wecom": [("wecom_webhook", "企业微信群 webhook 地址", True, True)],
    "dingtalk": [("dingtalk_webhook", "钉钉群 webhook 地址", True, True),
                 ("dingtalk_secret", "加签密钥", True, False)],
    "whatsapp": [("whatsapp_token", "WhatsApp token", True, True)],
    "wechat": [("wechat_app_id", "App ID", False, True),
               ("wechat_app_secret", "App Secret", True, True)],
}

_WEBHOOK_HOSTS = {
    "feishu_webhook": ("open.feishu.cn", "open.larksuite.com"),
    "discord_webhook": ("discord.com", "discordapp.com"),
    "wecom_webhook": ("qyapi.weixin.qq.com",),
    "dingtalk_webhook": ("oapi.dingtalk.com",),
}

_FORMAT_HINTS = {
    "feishu_app_id": "飞书 App ID 以 cli_ 开头，如 cli_a1b2c3d4e5f6（在飞书开放平台应用的「凭证与基础信息」里）",
    "feishu_app_secret": "飞书 App Secret 是 32 位左右的字母数字串（和 App ID 在同一页），不要填成 Verification Token",
    "telegram_bot_token": "Telegram Bot Token 形如 123456789:AAE...（数字冒号加长串，找 @BotFather 要）",
    "discord_bot_token": "Discord Bot Token 是三段字母数字用点分隔的长串（开发者后台 Bot 页 Reset Token）",
}


def _validate_field(key, value):
    """单字段格式校验，返回错误说明（空串=通过）。"""
    value = str(value or "").strip()
    if key == "feishu_app_id":
        if not re.fullmatch(r"cli_[A-Za-z0-9]{8,}", value):
            return _FORMAT_HINTS[key]
    elif key == "feishu_app_secret":
        if len(value) < 16 or " " in value:
            return _FORMAT_HINTS[key]
    elif key in ("feishu_verification_token", "feishu_encrypt_key"):
        if value and len(value) < 8:
            return "%s 太短，看起来填错了（在飞书应用「事件订阅」页）" % key
    elif key == "telegram_bot_token":
        if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{30,}", value):
            return _FORMAT_HINTS[key]
    elif key == "discord_bot_token":
        if value and (len(value) < 50 or " " in value):
            return _FORMAT_HINTS[key]
    elif key in _WEBHOOK_HOSTS:
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname:
            return "webhook 地址要是完整的 https:// 链接，从群机器人设置里整段复制"
        if parsed.hostname not in _WEBHOOK_HOSTS[key]:
            return ("这个地址的域名是 %s，不像%s的 webhook（应为 %s），"
                    "是不是填串通道了？" % (
                        parsed.hostname, channel_label(
                            key.replace("_webhook", "")),
                        "/".join(_WEBHOOK_HOSTS[key])))
    elif key.endswith("_secret") or key.endswith("_token"):
        if value and len(value) < 8:
            return "%s 太短，看起来填错了" % key
    return ""


def validate_channel_fields(channel, values, cfg=None):
    """校验一组通道字段。values 里没给/空的字段用现有配置补齐再校验
    （只改一个字段时另一个沿用旧的）。返回 (错误列表, 合并后的字段值)。"""
    channel = normalize_channel_id(channel)
    fields = CHANNEL_FIELDS.get(channel)
    if fields is None:
        return ["不支持的通道：%s（可选 %s）" % (
            channel, "、".join(CHANNEL_FIELDS))], {}
    cfg = cfg if cfg is not None else load_config()
    merged, errors = {}, []
    for key, label, _secret, required in fields:
        value = str((values or {}).get(key) or "").strip()
        if not value:
            value = str(cfg.get(key) or "").strip()
        merged[key] = value
        if required and not value:
            errors.append("%s 还没填（必填）" % label)
            continue
        if value:
            err = _validate_field(key, value)
            if err:
                errors.append(err)
    if channel == "discord" and not (merged.get("discord_webhook")
                                      or merged.get("discord_bot_token")):
        errors.append("Discord 至少填 Webhook URL 或 Bot Token 其中一个")
    return errors, merged


def masked_channel_summary(channel, merged):
    """填前掩码确认：逐字段展示将保存的值（凭证只露尾巴）。"""
    lines = []
    for key, label, secret, _required in CHANNEL_FIELDS.get(channel, []):
        value = merged.get(key) or ""
        shown = (mask_secret(value) if secret else value) if value else "（未填）"
        lines.append("%s：%s" % (label, shown))
    return lines


def _default_verifier(channel, candidate):
    """真验证候选配置。返回 (ok, 说明)。网络/凭证失败都算不通过。"""
    from ..channels import im
    try:
        if channel == "feishu_bot":
            token = im.feishu_tenant_token(candidate, force=True)
            return bool(token), ("飞书凭证有效，已换到访问令牌" if token
                                 else "飞书没返回令牌，App ID/Secret 不对")
        if channel == "telegram":
            data = im._get_json(im.telegram_api_base(candidate) + "/getMe",
                                timeout=15)
            name = ((data.get("result") or {}).get("username") or "")
            return bool(data.get("ok")), ("Telegram 机器人 @%s 凭证有效" % name
                                           if data.get("ok")
                                           else "Telegram 没认这个 Token")
        if channel == "discord" and candidate.get("discord_bot_token"):
            me = im._get_json(im.discord_api_base() + "/users/@me",
                              headers=im._discord_headers(candidate),
                              timeout=15)
            return bool(me.get("id")), ("Discord Bot @%s 凭证有效"
                                         % me.get("username", "")
                                         if me.get("id")
                                         else "Discord 没认这个 Bot Token")
        if channel in im.WEBHOOK_CHANNELS or channel == "discord":
            resp = im.webhook_send(
                channel, candidate,
                "olaagent 通道测试：能看到这条说明%s通道通了。"
                % channel_label(channel))
            # 飞书/企微/钉钉 webhook 返回 code/errcode 非 0 表示失败
            if isinstance(resp, dict):
                code = resp.get("code", resp.get("errcode", 0))
                if code not in (0, None):
                    return False, "webhook 返回错误码 %s：%s" % (
                        code, str(resp)[:160])
            return True, "测试消息已发送，通道通了"
        return True, "该通道无在线验证方式，已做格式校验"
    except Exception as e:
        from .errors import friendly_channel
        return False, friendly_channel(channel_label(channel), e)


def configure_channel(channel, values, verify=True, cfg=None, verifier=None):
    """结构化配置一个通道。返回 dict：
    {ok, channel, message, errors, masked, verified, rolled_back}

    校验或真验证失败：不写 config，旧配置原样保留（rolled_back=True）。
    verify=False 时只做格式校验就保存（离线场景，向导里用户确认后用）。
    """
    channel = normalize_channel_id(channel)
    cfg = cfg if cfg is not None else load_config()
    errors, merged = validate_channel_fields(channel, values, cfg)
    masked = masked_channel_summary(channel, merged)
    if errors:
        return {"ok": False, "channel": channel, "errors": errors,
                "masked": masked, "verified": False, "rolled_back": True,
                "message": "格式不对，没有保存，旧配置没动：\n- "
                           + "\n- ".join(errors)}
    candidate = dict(cfg)
    candidate.update(merged)
    verified, verify_note = False, ""
    if verify:
        ok, verify_note = (verifier or _default_verifier)(channel, candidate)
        if not ok:
            return {"ok": False, "channel": channel,
                    "errors": [verify_note], "masked": masked,
                    "verified": False, "rolled_back": True,
                    "message": "真验证没通过，没有保存，旧配置没动。%s\n"
                               "逐字段核对：\n- %s" % (
                                   verify_note, "\n- ".join(masked))}
        verified = True
    channels = list(candidate.get("channels") or ["web", "terminal"])
    if channel not in channels:
        channels.append(channel)
    candidate["channels"] = channels
    save_config(candidate)
    return {"ok": True, "channel": channel, "errors": [], "masked": masked,
            "verified": verified, "rolled_back": False,
            "message": "%s已保存%s。\n- %s" % (
                channel_label(channel),
                "并验证通过（%s）" % verify_note if verified else "（未在线验证）",
                "\n- ".join(masked))}
