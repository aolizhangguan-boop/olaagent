# -*- coding: utf-8 -*-
"""即时通讯通道：飞书双向原生、Telegram 深化、Discord Gateway 接收。

- 飞书：事件回调（明文/加密、去重、白名单、群聊 @、话题回复）、
  文本/富文本/图片/文件消息、交互卡片与按钮回调、图片/文件上传发送、
  置顶/取消置顶、表情回复（reaction）、群成员列表、群信息查询。
  事件回调需要公网能访问到本机服务或内网穿透；长连接需飞书 SDK，
  零依赖版不内置，docs/channels.md 写清替代路径。
- Telegram：长轮询收发、配对白名单、命令、按钮回调、图片/文件/语音/
  动画（GIF）、置顶、编辑消息文本、长消息分段、typing 状态。
- Discord：Bot Gateway WebSocket 真接收（零依赖手写 WS 客户端）、
  REST 回复/表情回复/置顶/拉取频道历史消息、频道/用户白名单、
  群里默认只响应 @机器人；
  webhook 发送保留。WhatsApp/微信仍受平台资质限制，诚实标注预留。
API 基地址可用环境变量覆盖（测试 mock 用）：
  OLA_FEISHU_API / OLA_TELEGRAM_API / OLA_DISCORD_API
"""
import base64
import hashlib
import json
import mimetypes
import os
import socket
import ssl
import struct
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from ..core.config import DATA_DIR, LOCK, load_config, load_json, save_json

PLUGIN_CHANNELS = {
    "whatsapp": {"label": "WhatsApp", "config_key": "whatsapp_token",
                 "status": "预留：需 WhatsApp Business 账号、号码与模板审核；"
                           "替代方案先用飞书/企业微信/Telegram"},
    "wechat": {"label": "微信", "config_key": "wechat_app_secret",
               "status": "预留：个人微信无官方机器人接口，需公众号/企业微信"
                         "资质与审核；替代方案先用企业微信/飞书"},
}

WEBHOOK_CHANNELS = {
    "feishu_webhook": {"label": "飞书群", "config_key": "feishu_webhook"},
    "discord": {"label": "Discord", "config_key": "discord_webhook"},
    "wecom": {"label": "企业微信群", "config_key": "wecom_webhook"},
    "dingtalk": {"label": "钉钉群", "config_key": "dingtalk_webhook"},
}

_STATE_FILE = DATA_DIR / "channel_state.json"
_token_cache = {"value": "", "expires_at": 0}


def _request_json(method, url, payload=None, headers=None, timeout=30):
    data = None
    all_headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        all_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=all_headers,
                                 method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}


def _post_json(url, payload, headers=None, timeout=30):
    return _request_json("POST", url, payload, headers, timeout)


def _get_json(url, headers=None, timeout=35):
    return _request_json("GET", url, None, headers, timeout)


def _post_multipart(url, fields, files, headers=None, timeout=60):
    boundary = "----olaagent" + uuid.uuid4().hex
    chunks = []
    for name, value in (fields or {}).items():
        chunks.append((
            "--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
            % (boundary, name, value)).encode("utf-8"))
    for name, (filename, content, content_type) in (files or {}).items():
        chunks.append((
            "--%s\r\nContent-Disposition: form-data; name=\"%s\"; "
            "filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
            % (boundary, name, filename, content_type)).encode("utf-8"))
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
    all_headers = dict(headers or {})
    all_headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    req = urllib.request.Request(url, data=b"".join(chunks),
                                 headers=all_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}


def _channel_state():
    data = load_json(_STATE_FILE, {})
    return data if isinstance(data, dict) else {}


def _seen_event(key):
    if not key:
        return False
    with LOCK:
        state = _channel_state()
        seen = state.setdefault("seen_events", [])
        if key in seen:
            return True
        seen.append(key)
        state["seen_events"] = seen[-1000:]
        save_json(_STATE_FILE, state)
        return False


def _dead_letter(channel, detail):
    with LOCK:
        data = load_json(DATA_DIR / "dead_letters.json", {"items": []})
        data.setdefault("items", []).append(
            {"channel": channel, "detail": str(detail)[:500],
             "ts": time.time()})
        data["items"] = data["items"][-200:]
        save_json(DATA_DIR / "dead_letters.json", data)


def _run_agent(session_id, text, channel, external_id=""):
    from ..core.loop import resolve_approval, start_chat
    from ..core.tasks import route_agent
    agent_id, routed_text = route_agent(channel, external_id, text)
    result = start_chat(session_id, routed_text, agent_id=agent_id,
                        channel=channel)
    while result.get("status") == "pending_approval":
        result = resolve_approval(result["approval_id"], False)
    return result


# ---------- 飞书 ----------
def feishu_api_base():
    return os.environ.get("OLA_FEISHU_API") or "https://open.feishu.cn"


def feishu_tenant_token(cfg, force=False):
    if not force and _token_cache["value"] and \
            _token_cache["expires_at"] > time.time() + 60:
        return _token_cache["value"]
    data = _post_json(
        feishu_api_base() + "/open-apis/auth/v3/tenant_access_token/internal",
        {"app_id": cfg.get("feishu_app_id", ""),
         "app_secret": cfg.get("feishu_app_secret", "")})
    token = data.get("tenant_access_token", "")
    _token_cache["value"] = token
    _token_cache["expires_at"] = time.time() + int(data.get("expire") or 3600)
    return token


def _feishu_headers(cfg):
    return {"Authorization": "Bearer " + feishu_tenant_token(cfg)}


def feishu_send_message(cfg, receive_id, msg_type, content,
                        receive_id_type="chat_id", reply_to="",
                        reply_in_thread=False):
    """应用 API 发送/回复消息。content 为 dict，自动 JSON 编码。"""
    payload = {"msg_type": msg_type,
               "content": json.dumps(content, ensure_ascii=False)}
    if reply_to:
        payload["reply_in_thread"] = bool(reply_in_thread)
        url = "%s/open-apis/im/v1/messages/%s/reply" % (
            feishu_api_base(), urllib.parse.quote(str(reply_to), safe=""))
    else:
        payload["receive_id"] = receive_id
        url = "%s/open-apis/im/v1/messages?receive_id_type=%s" % (
            feishu_api_base(), receive_id_type)
    return _post_json(url, payload, headers=_feishu_headers(cfg))


def feishu_card(text, buttons=None, title="olaagent"):
    elements = [{"tag": "div",
                 "text": {"tag": "lark_md", "content": str(text)}}]
    if buttons:
        actions = []
        flat = []
        for item in buttons:
            if isinstance(item, (list, tuple)):
                flat.extend(item)
            else:
                flat.append(item)
        for button in flat:
            if isinstance(button, str):
                button = {"text": button, "value": button}
            value = button.get("value", "")
            if isinstance(value, dict):
                action_value = value if "ola_action" in value else {"ola_action": value}
            else:
                action_value = {"ola_action": str(value)}
            actions.append({
                "tag": "button",
                "text": {"tag": "plain_text",
                         "content": str(button.get("text", "按钮"))},
                "type": button.get("type", "default"),
                "value": action_value,
            })
        elements.append({"tag": "action", "actions": actions})
    return {"config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": title},
                       "template": "blue"},
            "elements": elements}


def feishu_send_card(cfg, chat_id, text, buttons=None, reply_to=""):
    return feishu_send_message(cfg, chat_id, "interactive",
                               feishu_card(text, buttons), reply_to=reply_to)


def feishu_upload_image(cfg, path):
    path = Path(path)
    data = _post_multipart(
        feishu_api_base() + "/open-apis/im/v1/images",
        {"image_type": "message"},
        {"image": (path.name, path.read_bytes(),
                   mimetypes.guess_type(path.name)[0] or "image/png")},
        headers=_feishu_headers(cfg))
    return ((data.get("data") or {}).get("image_key") or "")


def feishu_upload_file(cfg, path):
    path = Path(path)
    data = _post_multipart(
        feishu_api_base() + "/open-apis/im/v1/files",
        {"file_type": "stream", "file_name": path.name},
        {"file": (path.name, path.read_bytes(),
                  mimetypes.guess_type(path.name)[0]
                  or "application/octet-stream")},
        headers=_feishu_headers(cfg))
    return ((data.get("data") or {}).get("file_key") or "")


def feishu_send_image(cfg, chat_id, path, reply_to=""):
    image_key = feishu_upload_image(cfg, path)
    if not image_key:
        raise ValueError("飞书图片上传失败：没拿到 image_key")
    return feishu_send_message(cfg, chat_id, "image",
                               {"image_key": image_key}, reply_to=reply_to)


def feishu_send_file(cfg, chat_id, path, reply_to=""):
    file_key = feishu_upload_file(cfg, path)
    if not file_key:
        raise ValueError("飞书文件上传失败：没拿到 file_key")
    return feishu_send_message(cfg, chat_id, "file",
                               {"file_key": file_key}, reply_to=reply_to)


def _feishu_call(cfg, method, path, payload=None):
    """飞书开放平台 im/v1 通用调用：带 tenant token，返回 API dict。

    path 以 /im/v1/... 开头（自动补 /open-apis 前缀）。API 返回
    code != 0 或 HTTP 出错时抛中文可读的 ValueError。
    """
    url = feishu_api_base() + "/open-apis" + path
    try:
        data = _request_json(method, url, payload,
                             headers=_feishu_headers(cfg))
    except Exception as e:
        detail = ""
        body = getattr(e, "read", None)
        if callable(body):
            try:
                detail = body().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
        raise ValueError("飞书接口调用失败（%s %s）：%s%s"
                         % (method, path, e,
                            ("；返回：" + detail) if detail else ""))
    if isinstance(data, dict) and data.get("code") not in (None, 0):
        raise ValueError("飞书接口返回错误（code=%s）：%s"
                         % (data.get("code"),
                            data.get("msg") or "未知错误，请检查应用权限与参数"))
    return data if isinstance(data, dict) else {"code": 0, "data": data}


def _require_id(value, label):
    text = str(value or "").strip()
    if not text:
        raise ValueError("缺少%s，不能调用接口" % label)
    return urllib.parse.quote(text, safe="")


def feishu_pin_message(cfg, message_id):
    """置顶一条消息：POST /open-apis/im/v1/pins {message_id}。"""
    _require_id(message_id, "message_id（要置顶的消息 ID）")
    return _feishu_call(cfg, "POST", "/im/v1/pins",
                        {"message_id": str(message_id)})


def feishu_unpin_message(cfg, message_id):
    """取消置顶：DELETE /open-apis/im/v1/pins/{message_id}。"""
    return _feishu_call(cfg, "DELETE", "/im/v1/pins/%s"
                        % _require_id(message_id, "message_id（要取消置顶的消息 ID）"))


def feishu_add_reaction(cfg, message_id, emoji_type):
    """给消息加表情回复：POST /open-apis/im/v1/messages/{id}/reactions。

    emoji_type 是飞书表情类型，如 "THUMBSUP"、"OK"、"SMILE"（见飞书
    开放平台「表情类型」表）。返回 dict 里 data.reaction_id 可用于删除。
    """
    if not str(emoji_type or "").strip():
        raise ValueError("缺少 emoji_type（表情类型，如 THUMBSUP）")
    return _feishu_call(
        cfg, "POST",
        "/im/v1/messages/%s/reactions"
        % _require_id(message_id, "message_id（消息 ID）"),
        {"reaction_type": {"emoji_type": str(emoji_type).strip()}})


def feishu_remove_reaction(cfg, message_id, reaction_id):
    """删除表情回复：DELETE /open-apis/im/v1/messages/{id}/reactions/{reaction_id}。"""
    return _feishu_call(
        cfg, "DELETE",
        "/im/v1/messages/%s/reactions/%s" % (
            _require_id(message_id, "message_id（消息 ID）"),
            _require_id(reaction_id, "reaction_id（表情回复 ID）")))


def feishu_list_chat_members(cfg, chat_id, page_size=50, page_token="",
                             member_id_type="open_id"):
    """群成员列表：GET /open-apis/im/v1/chats/{id}/members。

    返回 API dict，成员在 data.items，分页看 data.has_more/page_token。
    """
    try:
        size = max(1, min(100, int(page_size)))
    except (TypeError, ValueError):
        raise ValueError("page_size 必须是数字（1~100）")
    query = {"page_size": size, "member_id_type": member_id_type}
    if page_token:
        query["page_token"] = page_token
    return _feishu_call(
        cfg, "GET",
        "/im/v1/chats/%s/members?%s" % (
            _require_id(chat_id, "chat_id（群 ID）"),
            urllib.parse.urlencode(query)))


def feishu_get_chat(cfg, chat_id):
    """群信息：GET /open-apis/im/v1/chats/{id}，群名/群主等在 data 里。"""
    return _feishu_call(cfg, "GET", "/im/v1/chats/%s"
                        % _require_id(chat_id, "chat_id（群 ID）"))


def feishu_reply(cfg, chat_id, text, reply_to="", reply_in_thread=False):
    """优先应用 API 回原会话/话题；没配应用凭证时退回群 webhook。"""
    if cfg.get("feishu_app_id") and cfg.get("feishu_app_secret") and chat_id:
        return feishu_send_message(
            cfg, chat_id, "text", {"text": text}, reply_to=reply_to,
            reply_in_thread=reply_in_thread)
    if cfg.get("feishu_webhook"):
        return _post_json(cfg["feishu_webhook"],
                          {"msg_type": "text", "content": {"text": text}})
    return {"code": -1, "msg": "飞书未配置回复通道"}


# 飞书加密事件：AES-256-CBC，key=SHA256(encrypt_key)，IV=密文前 16 字节。
# 零依赖纯 Python AES 解密（只实现解密方向）。
_AES_INV_SBOX = [
    0x52,0x09,0x6a,0xd5,0x30,0x36,0xa5,0x38,0xbf,0x40,0xa3,0x9e,0x81,0xf3,0xd7,0xfb,
    0x7c,0xe3,0x39,0x82,0x9b,0x2f,0xff,0x87,0x34,0x8e,0x43,0x44,0xc4,0xde,0xe9,0xcb,
    0x54,0x7b,0x94,0x32,0xa6,0xc2,0x23,0x3d,0xee,0x4c,0x95,0x0b,0x42,0xfa,0xc3,0x4e,
    0x08,0x2e,0xa1,0x66,0x28,0xd9,0x24,0xb2,0x76,0x5b,0xa2,0x49,0x6d,0x8b,0xd1,0x25,
    0x72,0xf8,0xf6,0x64,0x86,0x68,0x98,0x16,0xd4,0xa4,0x5c,0xcc,0x5d,0x65,0xb6,0x92,
    0x6c,0x70,0x48,0x50,0xfd,0xed,0xb9,0xda,0x5e,0x15,0x46,0x57,0xa7,0x8d,0x9d,0x84,
    0x90,0xd8,0xab,0x00,0x8c,0xbc,0xd3,0x0a,0xf7,0xe4,0x58,0x05,0xb8,0xb3,0x45,0x06,
    0xd0,0x2c,0x1e,0x8f,0xca,0x3f,0x0f,0x02,0xc1,0xaf,0xbd,0x03,0x01,0x13,0x8a,0x6b,
    0x3a,0x91,0x11,0x41,0x4f,0x67,0xdc,0xea,0x97,0xf2,0xcf,0xce,0xf0,0xb4,0xe6,0x73,
    0x96,0xac,0x74,0x22,0xe7,0xad,0x35,0x85,0xe2,0xf9,0x37,0xe8,0x1c,0x75,0xdf,0x6e,
    0x47,0xf1,0x1a,0x71,0x1d,0x29,0xc5,0x89,0x6f,0xb7,0x62,0x0e,0xaa,0x18,0xbe,0x1b,
    0xfc,0x56,0x3e,0x4b,0xc6,0xd2,0x79,0x20,0x9a,0xdb,0xc0,0xfe,0x78,0xcd,0x5a,0xf4,
    0x1f,0xdd,0xa8,0x33,0x88,0x07,0xc7,0x31,0xb1,0x12,0x10,0x59,0x27,0x80,0xec,0x5f,
    0x60,0x51,0x7f,0xa9,0x19,0xb5,0x4a,0x0d,0x2d,0xe5,0x7a,0x9f,0x93,0xc9,0x9c,0xef,
    0xa0,0xe0,0x3b,0x4d,0xae,0x2a,0xf5,0xb0,0xc8,0xeb,0xbb,0x3c,0x83,0x53,0x99,0x61,
    0x17,0x2b,0x04,0x7e,0xba,0x77,0xd6,0x26,0xe1,0x69,0x14,0x63,0x55,0x21,0x0c,0x7d,
]
_AES_SBOX = [0] * 256
for _i, _v in enumerate(_AES_INV_SBOX):
    _AES_SBOX[_v] = _i
_AES_RCON = [0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36,0x6c,0xd8,0xab,0x4d]


def _aes256_round_keys(key):
    words = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    for i in range(8, 60):
        temp = list(words[i - 1])
        if i % 8 == 0:
            temp = [_AES_SBOX[temp[1]] ^ _AES_RCON[i // 8 - 1],
                    _AES_SBOX[temp[2]], _AES_SBOX[temp[3]],
                    _AES_SBOX[temp[0]]]
        elif i % 8 == 4:
            temp = [_AES_SBOX[x] for x in temp]
        words.append([words[i - 8][j] ^ temp[j] for j in range(4)])
    return words


def _gf_mul(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = ((a << 1) ^ 0x1b) & 0xff if a & 0x80 else a << 1
        b >>= 1
    return result


def _aes256_decrypt_block(block, words):
    state = [block[i] for i in range(16)]

    def add_round_key(round_index):
        for col in range(4):
            word = words[round_index * 4 + col]
            for row in range(4):
                state[col * 4 + row] ^= word[row]

    def inv_shift_rows():
        old = list(state)
        for row in range(4):
            for col in range(4):
                state[col * 4 + row] = old[((col - row) % 4) * 4 + row]

    def inv_sub_bytes():
        for i in range(16):
            state[i] = _AES_INV_SBOX[state[i]]

    def inv_mix_columns():
        for col in range(4):
            a = state[col * 4:col * 4 + 4]
            state[col * 4 + 0] = _gf_mul(a[0], 14) ^ _gf_mul(a[1], 11) ^ _gf_mul(a[2], 13) ^ _gf_mul(a[3], 9)
            state[col * 4 + 1] = _gf_mul(a[0], 9) ^ _gf_mul(a[1], 14) ^ _gf_mul(a[2], 11) ^ _gf_mul(a[3], 13)
            state[col * 4 + 2] = _gf_mul(a[0], 13) ^ _gf_mul(a[1], 9) ^ _gf_mul(a[2], 14) ^ _gf_mul(a[3], 11)
            state[col * 4 + 3] = _gf_mul(a[0], 11) ^ _gf_mul(a[1], 13) ^ _gf_mul(a[2], 9) ^ _gf_mul(a[3], 14)

    add_round_key(14)
    for round_index in range(13, 0, -1):
        inv_shift_rows()
        inv_sub_bytes()
        add_round_key(round_index)
        inv_mix_columns()
    inv_shift_rows()
    inv_sub_bytes()
    add_round_key(0)
    return bytes(state)


def feishu_decrypt_event(encrypt_key, encrypted):
    raw = base64.b64decode(encrypted)
    if len(raw) < 32 or (len(raw) - 16) % 16:
        raise ValueError("飞书加密事件长度不对")
    iv, ciphertext = raw[:16], raw[16:]
    key = hashlib.sha256(str(encrypt_key).encode("utf-8")).digest()
    words = _aes256_round_keys(key)
    plain = bytearray()
    previous = iv
    for offset in range(0, len(ciphertext), 16):
        block = ciphertext[offset:offset + 16]
        decrypted = _aes256_decrypt_block(block, words)
        plain.extend(a ^ b for a, b in zip(decrypted, previous))
        previous = block
    pad = plain[-1]
    if pad < 1 or pad > 16:
        raise ValueError("飞书加密事件解密失败：Encrypt Key 可能不对")
    return json.loads(bytes(plain[:-pad]).decode("utf-8"))


def _feishu_extract_text(message):
    try:
        content = json.loads(message.get("content") or "{}")
    except Exception:
        content = {}
    msg_type = message.get("message_type") or "text"
    if msg_type == "text":
        text = str(content.get("text") or "")
    elif msg_type == "post":
        lines = []
        post = content.get("zh_cn") or content.get("en_us") or {}
        if post.get("title"):
            lines.append(str(post["title"]))
        for paragraph in post.get("content") or []:
            lines.append("".join(str(item.get("text") or "")
                                 for item in paragraph
                                 if isinstance(item, dict)))
        text = "\n".join(lines)
    elif msg_type == "image":
        text = "用户在飞书发了一张图片，image_key=%s。请说明已收到；如需看图请让用户在仪表盘发图。" % content.get("image_key", "")
    elif msg_type in ("file", "audio", "media"):
        text = "用户在飞书发了%s文件，file_key=%s，文件名=%s。" % (
            msg_type, content.get("file_key", ""), content.get("file_name", ""))
    else:
        text = str(content.get("text") or "")
    for mention in message.get("mentions") or []:
        if mention.get("key"):
            text = text.replace(mention["key"], "")
    return text.strip(), content


def handle_feishu_event(body):
    """处理飞书事件回调，返回 (http状态, 响应dict)。"""
    cfg = load_config()
    if body.get("encrypt"):
        encrypt_key = cfg.get("feishu_encrypt_key") or ""
        if not encrypt_key:
            return 400, {"error": "收到加密事件，但还没配 feishu_encrypt_key"}
        try:
            body = feishu_decrypt_event(encrypt_key, body["encrypt"])
        except Exception as e:
            return 400, {"error": str(e)}
    if body.get("type") == "url_verification":
        token = cfg.get("feishu_verification_token") or ""
        if token and body.get("token") != token:
            return 403, {"error": "verification token 不对"}
        return 200, {"challenge": body.get("challenge", "")}
    header = body.get("header") or {}
    token = cfg.get("feishu_verification_token") or ""
    if token and header.get("token") and header.get("token") != token:
        return 403, {"error": "verification token 不对"}
    event_type = header.get("event_type") or body.get("type") or ""
    event = body.get("event") or {}
    event_id = header.get("event_id") or event.get("event_id") or ""
    if event_id and _seen_event("feishu:" + str(event_id)):
        return 200, {"ok": True, "duplicate": True}

    # 卡片按钮回调
    if event_type in ("card.action.trigger", "card.action.trigger_v1") \
            or (event.get("action") and event.get("context")):
        action = event.get("action") or {}
        value = action.get("value") or {}
        command = str(value.get("ola_action") or value.get("action")
                      or action.get("tag") or "").strip()
        chat_id = ((event.get("context") or {}).get("open_chat_id")
                   or event.get("open_chat_id") or "")
        if not command:
            return 200, {"ok": True, "ignored": "empty card action"}
        result = _run_agent("feishu-" + (chat_id or "card"), command,
                            "feishu_bot", chat_id)
        reply = result.get("reply") or ""
        sent = feishu_reply(cfg, chat_id, reply) if chat_id else {}
        return 200, {"ok": True, "reply": reply, "sent": sent,
                     "toast": {"type": "success", "content": "已处理"}}

    if event_type != "im.message.receive_v1":
        return 200, {"ok": True, "ignored": event_type}
    message = event.get("message") or {}
    chat_id = message.get("chat_id", "")
    message_id = message.get("message_id", "")
    if message_id and _seen_event("feishu-msg:" + str(message_id)):
        return 200, {"ok": True, "duplicate": True}
    allowed = [str(x) for x in cfg.get("feishu_allowed_chats") or []]
    if allowed and str(chat_id) not in allowed:
        return 200, {"ok": True, "ignored": "chat not allowed"}
    chat_type = message.get("chat_type") or ""
    mentions = message.get("mentions") or []
    if chat_type == "group" and not allowed and not mentions:
        return 200, {"ok": True, "ignored": "group message without mention"}
    text, _content = _feishu_extract_text(message)
    if not text:
        return 200, {"ok": True, "ignored": "empty text"}
    thread_id = message.get("thread_id") or message.get("root_id") or ""
    session_id = "feishu-" + (thread_id or chat_id or "dm")
    result = _run_agent(session_id, text, "feishu_bot", chat_id)
    reply = result.get("reply") or ""
    try:
        sent = feishu_reply(cfg, chat_id, reply, reply_to=message_id,
                            reply_in_thread=bool(thread_id))
    except Exception as e:
        _dead_letter("feishu_bot", e)
        sent = {"code": -1, "msg": str(e)}
    return 200, {"ok": True, "reply": reply, "sent": sent}


# ---------- Telegram ----------
def telegram_api_base(cfg):
    return (os.environ.get("OLA_TELEGRAM_API")
            or "https://api.telegram.org/bot" + cfg.get("telegram_bot_token", ""))


def _telegram_call(cfg, method, payload=None, timeout=35):
    return _post_json(telegram_api_base(cfg) + "/" + method,
                      payload or {}, timeout=timeout)


def telegram_send(cfg, chat_id, text, reply_to=None, buttons=None,
                  parse_mode=None):
    """发送文本，自动按 4096 分段；buttons 为 [[{text,callback_data}]]。"""
    text = str(text or "")
    chunks = [text[i:i + 4000] for i in range(0, max(1, len(text)), 4000)]
    last = {}
    for index, chunk in enumerate(chunks):
        payload = {"chat_id": chat_id, "text": chunk}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_to and index == 0:
            payload["reply_parameters"] = {"message_id": reply_to}
        if buttons and index == len(chunks) - 1:
            payload["reply_markup"] = {"inline_keyboard": buttons}
        last = _telegram_call(cfg, "sendMessage", payload)
    return last


def telegram_send_photo(cfg, chat_id, photo, caption=""):
    if isinstance(photo, (str, Path)) and Path(photo).exists():
        path = Path(photo)
        return _post_multipart(
            telegram_api_base(cfg) + "/sendPhoto",
            {"chat_id": str(chat_id), "caption": caption},
            {"photo": (path.name, path.read_bytes(),
                       mimetypes.guess_type(path.name)[0] or "image/png")})
    return _telegram_call(cfg, "sendPhoto",
                          {"chat_id": chat_id, "photo": str(photo),
                           "caption": caption})


def telegram_send_document(cfg, chat_id, document, caption=""):
    if isinstance(document, (str, Path)) and Path(document).exists():
        path = Path(document)
        return _post_multipart(
            telegram_api_base(cfg) + "/sendDocument",
            {"chat_id": str(chat_id), "caption": caption},
            {"document": (path.name, path.read_bytes(),
                          mimetypes.guess_type(path.name)[0]
                          or "application/octet-stream")})
    return _telegram_call(cfg, "sendDocument",
                          {"chat_id": chat_id, "document": str(document),
                           "caption": caption})


def _telegram_send_media(cfg, method, field, chat_id, media, caption="",
                         fallback_type="application/octet-stream"):
    """媒体发送共用：本地文件走 multipart 上传，URL/file_id 直接传。"""
    if chat_id in (None, ""):
        raise ValueError("缺少 chat_id（Telegram 会话 ID）")
    if media in (None, ""):
        raise ValueError("缺少要发送的媒体（本地路径、URL 或 file_id）")
    if isinstance(media, (str, Path)) and Path(media).exists():
        path = Path(media)
        fields = {"chat_id": str(chat_id)}
        if caption:
            fields["caption"] = str(caption)
        return _post_multipart(
            telegram_api_base(cfg) + "/" + method, fields,
            {field: (path.name, path.read_bytes(),
                     mimetypes.guess_type(path.name)[0] or fallback_type)})
    payload = {"chat_id": chat_id, field: str(media)}
    if caption:
        payload["caption"] = str(caption)
    return _telegram_call(cfg, method, payload)


def telegram_send_voice(cfg, chat_id, voice, caption=""):
    """发送语音消息（sendVoice）。voice 可为本地音频路径、URL 或 file_id。

    Telegram 语音气泡偏好 OGG/Opus；mp3 等格式也能发，可能显示为音频。
    """
    return _telegram_send_media(cfg, "sendVoice", "voice", chat_id, voice,
                                caption, fallback_type="audio/ogg")


def telegram_send_animation(cfg, chat_id, animation, caption=""):
    """发送动画/GIF（sendAnimation）。animation 可为本地路径、URL 或 file_id。"""
    return _telegram_send_media(cfg, "sendAnimation", "animation", chat_id,
                                animation, caption, fallback_type="image/gif")


def telegram_pin_message(cfg, chat_id, message_id,
                         disable_notification=False):
    """置顶消息（pinChatMessage）。"""
    if chat_id in (None, "") or message_id in (None, ""):
        raise ValueError("置顶需要 chat_id 和 message_id")
    return _telegram_call(cfg, "pinChatMessage", {
        "chat_id": chat_id, "message_id": message_id,
        "disable_notification": bool(disable_notification)})


def _inline_keyboard(buttons):
    """把 buttons 规整成 inline_keyboard 二维数组。

    接受 [[{text,callback_data}]] 或单行 [{text,callback_data}]，
    也接受纯文本列表（自动用文本当 callback_data）。
    """
    if not buttons:
        return None
    rows = []
    for item in buttons:
        row_items = item if isinstance(item, (list, tuple)) else [item]
        row = []
        for button in row_items:
            if isinstance(button, str):
                button = {"text": button, "callback_data": button}
            row.append({"text": str(button.get("text", "按钮")),
                        "callback_data": str(
                            button.get("callback_data",
                                       button.get("value", "")))})
        if row:
            rows.append(row)
    return rows or None


def telegram_edit_message_text(cfg, chat_id, message_id, text, buttons=None,
                               parse_mode=None):
    """编辑已发送消息的文本（editMessageText），可带 inline 按钮。"""
    if chat_id in (None, "") or message_id in (None, ""):
        raise ValueError("编辑消息需要 chat_id 和 message_id")
    payload = {"chat_id": chat_id, "message_id": message_id,
               "text": str(text or "")[:4096]}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    keyboard = _inline_keyboard(buttons)
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    return _telegram_call(cfg, "editMessageText", payload)


def telegram_answer_callback(cfg, callback_id, text=""):
    return _telegram_call(cfg, "answerCallbackQuery",
                          {"callback_query_id": callback_id, "text": text})


def telegram_pairing_code(chat_id):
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


def _telegram_allowed(cfg, chat_id):
    allowed = [str(x) for x in cfg.get("telegram_allowed_chats") or []]
    return not allowed or str(chat_id) in allowed


def _telegram_handle_text(cfg, chat_id, text, message_id=None):
    text = str(text or "").strip()
    if text.startswith("/start") or text.startswith("/help"):
        if _telegram_allowed(cfg, chat_id) and \
                (cfg.get("telegram_allowed_chats") or []):
            telegram_send(cfg, chat_id,
                          "你好，我是 %s。直接发消息就能让我干活；"
                          "/new 开新对话，/status 看状态，/goals 看目标。"
                          % cfg.get("name", "ola"),
                          buttons=[[{"text": "看状态",
                                     "callback_data": "ola:/status"},
                                    {"text": "看目标",
                                     "callback_data": "ola:/goals"}]])
        elif not (cfg.get("telegram_allowed_chats") or []):
            telegram_send(cfg, chat_id,
                          "你好，我是 %s。直接发消息就能让我干活。"
                          % cfg.get("name", "ola"))
        else:
            code = telegram_pairing_code(chat_id)
            telegram_send(cfg, chat_id,
                          "你好！为安全起见需要先配对：把配对码告诉主人，"
                          "让主人在电脑上运行 olaagent channels pair telegram %s。"
                          % code)
        return True
    if not _telegram_allowed(cfg, chat_id):
        code = telegram_pairing_code(chat_id)
        telegram_send(cfg, chat_id,
                      "还没配对，不能使用。配对码 %s，请主人运行 "
                      "olaagent channels pair telegram %s。" % (code, code))
        return True
    if text.startswith("/new"):
        from ..core.sessions import create_session
        sess = create_session(channel="telegram")
        telegram_send(cfg, chat_id, "新对话已开（%s），直接说事吧。" % sess["id"])
        return True
    if text.startswith("/status"):
        from ..core.config import VERSION
        telegram_send(cfg, chat_id,
                      "olaagent v%s · %s · 模型 %s" % (
                          VERSION, cfg.get("name", "ola"), cfg.get("model", "")))
        return True
    if text.startswith("/goals"):
        from ..core.tasks import list_goals
        goals = list_goals()
        telegram_send(cfg, chat_id,
                      "\n".join("[%s %s%%] %s" % (
                          g["status"], g.get("progress", 0), g["title"])
                          for g in goals) or "还没有目标。")
        return True
    try:
        _telegram_call(cfg, "sendChatAction",
                       {"chat_id": chat_id, "action": "typing"}, timeout=10)
    except Exception:
        pass
    result = _run_agent("telegram-%s" % chat_id, text, "telegram", chat_id)
    telegram_send(cfg, chat_id, result.get("reply") or "", reply_to=message_id)
    return True


def telegram_poll_once(cfg=None, timeout=0):
    """长轮询一轮：文本/命令/按钮/图片/文件逐条处理。返回处理条数。"""
    cfg = cfg or load_config()
    if not cfg.get("telegram_bot_token"):
        return 0
    state_file = DATA_DIR / "telegram_state.json"
    state = load_json(state_file, {"offset": 0})
    url = "%s/getUpdates?offset=%d&timeout=%d&allowed_updates=%s" % (
        telegram_api_base(cfg), state.get("offset", 0), timeout,
        urllib.parse.quote(json.dumps(
            ["message", "edited_message", "callback_query"])))
    data = _get_json(url, timeout=timeout + 10)
    handled = 0
    for update in data.get("result") or []:
        state["offset"] = max(state.get("offset", 0),
                              int(update.get("update_id", 0)) + 1)
        callback = update.get("callback_query") or {}
        if callback:
            chat_id = ((callback.get("message") or {}).get("chat") or {}).get("id")
            data_text = str(callback.get("data") or "")
            try:
                telegram_answer_callback(cfg, callback.get("id", ""), "收到")
            except Exception:
                pass
            if chat_id is not None and data_text.startswith("ola:"):
                _telegram_handle_text(cfg, chat_id, data_text[4:])
                handled += 1
            continue
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            continue
        text = str(message.get("text") or message.get("caption") or "").strip()
        if message.get("photo"):
            text = (text + "\n（用户发了一张 Telegram 图片）").strip()
        if message.get("document"):
            doc = message["document"] or {}
            text = (text + "\n（用户发了文件：%s）"
                    % doc.get("file_name", "")).strip()
        if not text:
            continue
        if cfg.get("telegram_require_mention") and \
                chat.get("type") in ("group", "supergroup") and \
                "@" not in text and not message.get("reply_to_message"):
            continue
        _telegram_handle_text(cfg, chat_id, text,
                              message_id=message.get("message_id"))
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


# ---------- Discord Gateway ----------
def discord_api_base():
    return os.environ.get("OLA_DISCORD_API") or "https://discord.com/api/v10"


def _discord_headers(cfg):
    return {"Authorization": "Bot " + str(cfg.get("discord_bot_token") or ""),
            "User-Agent": "olaagent (https://github.com/aolizhangguan-boop/olaagent)"}


def discord_send(cfg, channel_id, text, reply_to=None):
    payload = {"content": str(text or "")[:2000]}
    if reply_to:
        payload["message_reference"] = {"message_id": str(reply_to)}
    return _post_json("%s/channels/%s/messages" % (
        discord_api_base(), channel_id), payload,
        headers=_discord_headers(cfg))


def _discord_call(cfg, method, path, payload=None):
    """Discord REST 通用调用（Bot token 鉴权），返回 API dict/list。

    PUT 类接口成功时返回 204 空体，这里归一成 {"ok": True}。
    HTTP 出错抛中文可读的 ValueError。
    """
    try:
        data = _request_json(method, discord_api_base() + path, payload,
                             headers=_discord_headers(cfg))
    except Exception as e:
        detail = ""
        body = getattr(e, "read", None)
        if callable(body):
            try:
                detail = body().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
        raise ValueError("Discord 接口调用失败（%s %s）：%s%s"
                         % (method, path, e,
                            ("；返回：" + detail) if detail else ""))
    return data if data not in (None, {}, "") else {"ok": True}


def discord_add_reaction(cfg, channel_id, message_id, emoji):
    """给消息加表情：PUT /channels/{id}/messages/{id}/reactions/{emoji}/@me。

    emoji 是 Unicode 表情（如 "👍"）或自定义表情 "name:id"。
    """
    if not str(emoji or "").strip():
        raise ValueError("缺少 emoji（表情，如 👍 或 name:id）")
    return _discord_call(
        cfg, "PUT",
        "/channels/%s/messages/%s/reactions/%s/@me" % (
            _require_id(channel_id, "channel_id（频道 ID）"),
            _require_id(message_id, "message_id（消息 ID）"),
            urllib.parse.quote(str(emoji).strip(), safe="")))


def discord_pin_message(cfg, channel_id, message_id):
    """置顶消息：PUT /channels/{id}/pins/{message_id}。"""
    return _discord_call(
        cfg, "PUT",
        "/channels/%s/pins/%s" % (
            _require_id(channel_id, "channel_id（频道 ID）"),
            _require_id(message_id, "message_id（消息 ID）")))


def discord_list_channel_messages(cfg, channel_id, limit=50):
    """拉取频道历史消息：GET /channels/{id}/messages?limit=N（1~100）。

    返回消息 list（新到旧），每条含 id/content/author 等字段。
    """
    try:
        count = max(1, min(100, int(limit)))
    except (TypeError, ValueError):
        raise ValueError("limit 必须是数字（1~100）")
    data = _discord_call(
        cfg, "GET",
        "/channels/%s/messages?limit=%d" % (
            _require_id(channel_id, "channel_id（频道 ID）"), count))
    return data if isinstance(data, list) else []


def discord_identify_payload(cfg):
    # GUILDS + GUILD_MESSAGES + DIRECT_MESSAGES + MESSAGE_CONTENT
    return {"op": 2, "d": {
        "token": cfg.get("discord_bot_token", ""),
        "intents": 1 | (1 << 9) | (1 << 12) | (1 << 15),
        "properties": {"os": os.name, "browser": "olaagent",
                       "device": "olaagent"},
    }}


def handle_discord_message(cfg, message, send=None):
    """处理一条 MESSAGE_CREATE；返回是否已回复。send 可注入便于测试。"""
    author = message.get("author") or {}
    if author.get("bot"):
        return False
    channel_id = str(message.get("channel_id") or "")
    user_id = str(author.get("id") or "")
    allowed_channels = [str(x) for x in
                        cfg.get("discord_allowed_channels") or []]
    allowed_users = [str(x) for x in cfg.get("discord_allowed_users") or []]
    if allowed_channels and channel_id not in allowed_channels:
        return False
    if allowed_users and user_id not in allowed_users:
        return False
    content = str(message.get("content") or "").strip()
    attachments = message.get("attachments") or []
    if attachments:
        content = (content + "\n（附件：%s）" % "、".join(
            str(a.get("filename") or a.get("url") or "")
            for a in attachments)).strip()
    if not content:
        return False
    if message.get("guild_id") and not allowed_channels:
        mentions = message.get("mentions") or []
        bot_id = str(cfg.get("discord_bot_user_id") or "")
        mentioned = any(str(m.get("id")) == bot_id for m in mentions) \
            if bot_id else bool(mentions)
        if not mentioned:
            return False
    for mention in message.get("mentions") or []:
        content = content.replace("<@%s>" % mention.get("id"), "")
        content = content.replace("<@!%s>" % mention.get("id"), "")
    result = _run_agent("discord-" + channel_id, content.strip(),
                        "discord", channel_id)
    reply = result.get("reply") or ""
    sender = send or (lambda text: discord_send(
        cfg, channel_id, text, reply_to=message.get("id")))
    for index in range(0, max(1, len(reply)), 1900):
        sender(reply[index:index + 1900])
    return True


def _ws_connect(url):
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    raw = socket.create_connection((host, port), timeout=20)
    if parsed.scheme == "wss":
        raw = ssl.create_default_context().wrap_socket(
            raw, server_hostname=host)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
        "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\nUser-Agent: olaagent\r\n\r\n"
        % (path, host, key))
    raw.sendall(request.encode("ascii"))
    response = b""
    while b"\r\n\r\n" not in response:
        chunk = raw.recv(4096)
        if not chunk:
            raise ConnectionError("Discord Gateway 握手失败")
        response += chunk
    if b" 101 " not in response.split(b"\r\n", 1)[0]:
        raise ConnectionError("Discord Gateway 握手被拒：%s"
                              % response[:200].decode("utf-8", "replace"))
    return raw


def _ws_send(sock, payload):
    data = payload if isinstance(payload, bytes) else \
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
    mask = os.urandom(4)
    header = bytearray([0x81])
    if len(data) < 126:
        header.append(0x80 | len(data))
    elif len(data) <= 0xffff:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", len(data)))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", len(data)))
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    sock.sendall(bytes(header) + masked)


def _ws_recv_exact(sock, length, buffer):
    while len(buffer) < length:
        chunk = sock.recv(max(4096, length - len(buffer)))
        if not chunk:
            raise ConnectionError("Discord Gateway 连接断开")
        buffer.extend(chunk)
    out = bytes(buffer[:length])
    del buffer[:length]
    return out


def _ws_recv(sock, buffer):
    payload = bytearray()
    while True:
        first, second = _ws_recv_exact(sock, 2, buffer)
        fin = bool(first & 0x80)
        opcode = first & 0x0f
        masked = bool(second & 0x80)
        length = second & 0x7f
        if length == 126:
            length = struct.unpack("!H", _ws_recv_exact(sock, 2, buffer))[0]
        elif length == 127:
            length = struct.unpack("!Q", _ws_recv_exact(sock, 8, buffer))[0]
        mask = _ws_recv_exact(sock, 4, buffer) if masked else b""
        data = bytearray(_ws_recv_exact(sock, length, buffer)) if length else bytearray()
        if masked:
            for i in range(len(data)):
                data[i] ^= mask[i % 4]
        if opcode == 8:
            raise ConnectionError("Discord Gateway 已关闭连接")
        if opcode == 9:  # ping -> pong
            pong = bytearray([0x8a, 0x80 | len(data)])
            pong_mask = os.urandom(4)
            pong.extend(pong_mask)
            pong.extend(b ^ pong_mask[i % 4] for i, b in enumerate(data))
            sock.sendall(bytes(pong))
            continue
        payload.extend(data)
        if fin:
            return payload.decode("utf-8", errors="replace")


def discord_gateway_worker():
    """Gateway 长连接：心跳、Identify/Resume、断线退避重连。"""
    backoff = 2
    session_id, sequence, resume_url = "", None, ""
    while True:
        cfg = load_config()
        if not cfg.get("discord_bot_token") or \
                "discord" not in (cfg.get("channels") or []):
            time.sleep(10)
            continue
        sock = None
        heartbeat_stop = threading.Event()
        try:
            if resume_url and session_id:
                gateway_url = resume_url
            else:
                info = _get_json(discord_api_base() + "/gateway/bot",
                                 headers=_discord_headers(cfg), timeout=20)
                gateway_url = info.get("url") or "wss://gateway.discord.gg"
            if "?" not in gateway_url:
                gateway_url += "/?v=10&encoding=json"
            sock = _ws_connect(gateway_url)
            sock.settimeout(60)
            buffer = bytearray()
            state = {"sequence": sequence, "acked": True}

            def heartbeat(interval_ms):
                while not heartbeat_stop.wait(interval_ms / 1000.0):
                    try:
                        _ws_send(sock, {"op": 1, "d": state["sequence"]})
                    except Exception:
                        return

            while True:
                packet = json.loads(_ws_recv(sock, buffer))
                op, data = packet.get("op"), packet.get("d")
                if packet.get("s") is not None:
                    state["sequence"] = packet["s"]
                    sequence = packet["s"]
                if op == 10:
                    interval = int((data or {}).get("heartbeat_interval") or 41250)
                    threading.Thread(target=heartbeat, args=(interval,),
                                     daemon=True).start()
                    if session_id and sequence is not None:
                        _ws_send(sock, {"op": 6, "d": {
                            "token": cfg.get("discord_bot_token", ""),
                            "session_id": session_id, "seq": sequence}})
                    else:
                        _ws_send(sock, discord_identify_payload(cfg))
                elif op == 11:
                    state["acked"] = True
                elif op == 1:
                    _ws_send(sock, {"op": 1, "d": state["sequence"]})
                elif op == 7:
                    raise ConnectionError("Discord 要求重连")
                elif op == 9:
                    if not data:
                        session_id, sequence, resume_url = "", None, ""
                    raise ConnectionError("Discord 会话失效，重新 Identify")
                elif op == 0:
                    event = packet.get("t")
                    if event == "READY":
                        session_id = (data or {}).get("session_id", "")
                        resume_url = (data or {}).get("resume_gateway_url", "")
                        user = (data or {}).get("user") or {}
                        if user.get("id"):
                            cfg["discord_bot_user_id"] = str(user["id"])
                        backoff = 2
                        with LOCK:
                            state_data = _channel_state()
                            state_data["discord"] = {
                                "connected": True, "user": user.get("username"),
                                "ts": time.time()}
                            save_json(_STATE_FILE, state_data)
                    elif event == "MESSAGE_CREATE":
                        threading.Thread(
                            target=lambda msg=data: handle_discord_message(
                                load_config(), msg),
                            daemon=True).start()
        except Exception as e:
            _dead_letter("discord_gateway", e)
            time.sleep(backoff)
            backoff = min(60, backoff * 2)
        finally:
            heartbeat_stop.set()
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass


def start_channel_workers():
    threading.Thread(target=telegram_poll_worker, daemon=True).start()
    threading.Thread(target=discord_gateway_worker, daemon=True).start()


# ---------- webhook 发送 ----------
def webhook_send(channel, cfg, text):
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
            import hmac as _hmac
            ts = str(int(time.time() * 1000))
            sign = urllib.parse.quote_plus(base64.b64encode(
                _hmac.new(secret.encode("utf-8"),
                          (ts + "\n" + secret).encode("utf-8"),
                          hashlib.sha256).digest()).decode("utf-8"))
            url = url + ("&" if "?" in url else "?") + \
                "timestamp=%s&sign=%s" % (ts, sign)
        return _post_json(url, {"msgtype": "text", "text": {"content": text}})
    raise ValueError("不是 webhook 通道：%s" % channel)


def discord_gateway_note():
    return ("Discord Bot Gateway 已实现：填 Bot Token 并开启 discord 通道后，"
            "服务会长连接接收消息（需在开发者后台开启 Message Content Intent）；"
            "webhook 发送也可用。")


# ---------- 通道体检 ----------
def channel_doctor(cfg=None, send_test=False):
    cfg = cfg or load_config()
    enabled = cfg.get("channels") or []
    rows = []

    def add(cid, ok, note):
        rows.append((cid, ok, note))

    # 错位凭证检测：凭证填在 feishu 等别名下不会生效，提示并已自动迁移。
    try:
        from ..core.config import (CHANNEL_ALIASES, CONFIG_FILE,
                                   LAST_CHANNEL_MIGRATION,
                                   load_json as _load_json)
        if LAST_CHANNEL_MIGRATION:
            add("channel_alias", True, LAST_CHANNEL_MIGRATION[0] +
                "；以后填通道用 configure_channel 工具或 channels add 向导")
        _raw = _load_json(CONFIG_FILE, {})
        _misplaced = []
        if isinstance(_raw, dict):
            for _key in _raw:
                if _key in CHANNEL_ALIASES and isinstance(_raw.get(_key), dict):
                    _misplaced.append(_key)
            for _cid in (_raw.get("channels") or []):
                if _cid in CHANNEL_ALIASES:
                    _misplaced.append(str(_cid))
        if _misplaced and not LAST_CHANNEL_MIGRATION:
            add("channel_alias", True,
                "检测到通道名写错（%s），已自动归一到正式通道名并迁移凭证；"
                "以后填通道用 configure_channel 工具或 channels add 向导"
                % "、".join(sorted(set(_misplaced))))
    except Exception:
        pass
    add("web", True, "网页窗口/仪表盘本地可用（olaagent dashboard）")
    add("terminal", True, "终端聊天本地可用（olaagent chat）")
    for cid, info in WEBHOOK_CHANNELS.items():
        url = cfg.get(info["config_key"]) or ""
        if cid == "discord" and cfg.get("discord_bot_token"):
            if send_test:
                try:
                    me = _get_json(discord_api_base() + "/users/@me",
                                   headers=_discord_headers(cfg), timeout=15)
                    add(cid, bool(me.get("id")),
                        "Discord Bot @%s 凭证有效，Gateway 接收已启用"
                        % me.get("username", ""))
                except Exception as e:
                    from ..core.errors import friendly_channel
                    add(cid, False, friendly_channel("Discord", e))
            else:
                add(cid, True, "Discord Bot Token 已填，Gateway 长连接接收；"
                               "REST 可回复/加表情/置顶/拉历史消息；"
                               "记得开启 Message Content Intent")
            continue
        if not url:
            add(cid, cid not in enabled,
                "%s还没填 webhook 地址（olaagent channels add %s 配置）"
                % (info["label"], cid))
        elif send_test:
            try:
                resp = webhook_send(cid, cfg,
                                    "olaagent 通道测试：能看到这条说明%s通道通了。"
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
                token = feishu_tenant_token(cfg, force=True)
                add("feishu_bot", bool(token),
                    "飞书机器人凭证有效，已拿到访问令牌" if token
                    else "飞书机器人凭证不对：检查 App ID/Secret，见 docs/channels.md")
            except Exception as e:
                from ..core.errors import friendly_channel
                add("feishu_bot", False, friendly_channel("飞书机器人", e))
        else:
            add("feishu_bot", True,
                "飞书双向原生已启用：事件回调接收、话题回复、卡片按钮、"
                "图片/文件发送、置顶/表情回复、群成员与群信息查询；"
                "回调需公网可达或内网穿透")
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
            add("telegram", True,
                "Telegram 长轮询收发、按钮回调、图片/文件/语音/动画、"
                "置顶/编辑消息已启用；白名单 %s"
                % ("已配 %d 个会话" % len(allowed) if allowed
                   else "未设置（任何人可聊，建议配对）"))
    else:
        add("telegram", "telegram" not in enabled,
            "Telegram 还没填 Bot Token（olaagent channels add telegram）")
    for cid, info in PLUGIN_CHANNELS.items():
        add(cid, True, info["status"])
    return rows
