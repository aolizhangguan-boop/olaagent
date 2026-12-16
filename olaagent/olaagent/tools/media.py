# -*- coding: utf-8 -*-
"""媒体工具：AI 生成图片、文字转语音、把语音发到飞书/Telegram。

走 OpenAI 兼容接口，零依赖（urllib）：
- 生图：POST {image_base_url 或 base_url}/images/generations
  配置 image_model（默认 dall-e-3）、image_api_key（缺省用 api_key）、
  image_size（默认 1024x1024）；结果 b64_json 或 url 都能保存，
  落到 workspace/images/*.png。
- 语音合成：POST {tts_base_url 或 base_url}/audio/speech
  配置 tts_model（默认 tts-1）、tts_voice（默认 alloy）、
  tts_api_key（缺省用 api_key）；落到 workspace/audio/*.mp3。
  tts_provider=browser 时是仪表盘浏览器朗读，不生成文件，会中文说明。
- 发语音消息：已有音频文件或先合成，再按 channel 发飞书（文件）/
  Telegram（voice 气泡），复用 channels.im 的发送函数。

请求走模块级 _post_json / _download，测试可 monkeypatch：
_post_json(url, payload, headers=None, timeout=...) 返回 dict，
语音接口返回音频字节时返回 bytes；_download(url) 返回 bytes。
所有工具函数返回中文字符串。
"""
import base64
import json
import time
import urllib.request
import uuid
from pathlib import Path

from ..core.config import WORKSPACE, load_config


def _post_json(url, payload, headers=None, timeout=120):
    """POST JSON。响应是 JSON 返回 dict，是音频等二进制返回 bytes。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    all_headers = {"Content-Type": "application/json"}
    all_headers.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=all_headers,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        content_type = (resp.headers.get("Content-Type") or "").lower()
    if "json" in content_type or raw[:1] in (b"{", b"["):
        try:
            return json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return raw
    return raw


def _download(url, timeout=120):
    """下载 URL 内容，返回 bytes。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": "olaagent"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _cfg(cfg):
    if cfg is not None:
        return cfg
    try:
        return load_config()
    except Exception:
        return {}


def _base_url(cfg, specific_key):
    base = (cfg.get(specific_key) or cfg.get("base_url")
            or "https://api.openai.com/v1")
    return str(base).rstrip("/")


def _api_key(cfg, specific_key):
    return str(cfg.get(specific_key) or cfg.get("api_key") or "").strip()


def _auth_headers(key):
    return {"Authorization": "Bearer " + key}


def _output_path(args, cfg, subdir, suffix):
    """决定保存路径：args 给了 path/filename 就用它，否则时间戳命名。

    相对路径经 tools.files.resolve_path 把关（workspace 内）；
    没给路径时落 workspace/<subdir>/（cfg 可用 workspace 覆盖根目录）。
    """
    raw = args.get("path") or args.get("output_path") or args.get("filename")
    if raw:
        raw = str(raw)
        if "/" not in raw and "\\" not in raw:
            raw = "%s/%s" % (subdir, raw)
        if cfg.get("workspace") and not Path(raw).is_absolute():
            # 测试/嵌入场景显式给了 workspace 根，相对路径落它下面
            path = Path(cfg["workspace"]) / raw
        else:
            from .files import resolve_path
            path, err = resolve_path(raw, write=True, cfg=cfg)
            if path is None:
                return None, err
        if not path.suffix:
            path = path.with_suffix(suffix)
    else:
        root = Path(cfg.get("workspace") or WORKSPACE)
        name = "%s-%s%s" % (time.strftime("%Y%m%d-%H%M%S"),
                            uuid.uuid4().hex[:8], suffix)
        path = root / subdir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, ""


def _error_text(data, what):
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return "%s失败：%s" % (what, err["message"])
        if isinstance(err, str) and err:
            return "%s失败：%s" % (what, err)
        if data.get("message"):
            return "%s失败：%s" % (what, data["message"])
    return ""


def tool_generate_image(args, cfg=None):
    """按 prompt 生成图片，保存到 workspace/images/，返回中文结果+路径。"""
    args = args or {}
    cfg = _cfg(cfg)
    prompt = str(args.get("prompt") or args.get("text") or "").strip()
    if not prompt:
        return "没说要画什么。给 prompt（图片描述），比如「白底黑图小女孩面对笔记本」。"
    key = _api_key(cfg, "image_api_key")
    if not key:
        return ("还没配生图用的 API Key，不能生成图片。在设置里填 "
                "image_api_key（或共用 api_key），如服务商不是 OpenAI 兼容"
                "默认地址，再填 image_base_url；模型用 image_model"
                "（默认 dall-e-3）。")
    model = str(args.get("model") or cfg.get("image_model") or "dall-e-3")
    size = str(args.get("size") or cfg.get("image_size") or "1024x1024")
    payload = {"model": model, "prompt": prompt, "n": 1, "size": size}
    if args.get("response_format"):
        payload["response_format"] = str(args["response_format"])
    url = _base_url(cfg, "image_base_url") + "/images/generations"
    try:
        data = _post_json(url, payload, headers=_auth_headers(key))
    except Exception as e:
        return ("生成图片失败：请求 %s 出错（%s）。检查 image_base_url、"
                "Key 和模型名 %s 是否对。" % (url, e, model))
    err = _error_text(data, "生成图片")
    if err:
        return err
    item = {}
    if isinstance(data, dict):
        items = data.get("data") or []
        if items and isinstance(items[0], dict):
            item = items[0]
        elif data.get("b64_json") or data.get("url"):
            item = data
    raw = None
    if item.get("b64_json"):
        try:
            raw = base64.b64decode(item["b64_json"])
        except Exception:
            return "生成图片失败：接口返回的 b64_json 解不开。"
    elif item.get("url"):
        try:
            raw = _download(str(item["url"]))
        except Exception as e:
            return "图片已生成但下载失败：%s（地址：%s）" % (e, item["url"])
    if not raw:
        return "生成图片失败：接口没返回图片数据（既无 b64_json 也无 url）。"
    path, err = _output_path(args, cfg, "images", ".png")
    if path is None:
        return err
    path.write_bytes(raw)
    return "已生成图片：%s（模型 %s，尺寸 %s）" % (path, model, size)


def _synthesize(args, cfg):
    """语音合成核心：返回 (Path 或 None, 中文说明)。"""
    text = str(args.get("text") or args.get("input") or "").strip()
    if not text:
        return None, "没说要念什么。给 text（要转成语音的文字）。"
    provider = str(args.get("provider")
                   or cfg.get("tts_provider") or "").strip().lower()
    if provider == "browser":
        return None, ("当前 tts_provider=browser，是仪表盘里用浏览器朗读，"
                      "不会生成音频文件，所以没法保存或发到聊天里。"
                      "想生成文件：把 tts_provider 改成 openai，并填 "
                      "tts_api_key（或共用 api_key）；服务商地址不同再填 "
                      "tts_base_url，模型 tts_model（默认 tts-1）、"
                      "音色 tts_voice（默认 alloy）。")
    key = _api_key(cfg, "tts_api_key")
    if not key:
        return None, ("还没配语音合成的 API Key，不能生成语音。在设置里填 "
                      "tts_api_key（或共用 api_key），并把 tts_provider "
                      "改成 openai；服务商地址不同再填 tts_base_url。")
    model = str(args.get("model") or cfg.get("tts_model") or "tts-1")
    voice = str(args.get("voice") or cfg.get("tts_voice") or "alloy")
    fmt = str(args.get("format") or args.get("response_format")
              or "mp3").strip().lower().lstrip(".")
    payload = {"model": model, "input": text, "voice": voice,
               "response_format": fmt}
    url = _base_url(cfg, "tts_base_url") + "/audio/speech"
    try:
        data = _post_json(url, payload, headers=_auth_headers(key))
    except Exception as e:
        return None, ("语音合成失败：请求 %s 出错（%s）。检查 tts_base_url、"
                      "Key 和模型名 %s 是否对。" % (url, e, model))
    err = _error_text(data, "语音合成")
    if err:
        return None, err
    raw = None
    if isinstance(data, (bytes, bytearray)) and data:
        raw = bytes(data)
    elif isinstance(data, dict):
        b64 = data.get("b64_json") or data.get("audio") or data.get("data")
        if isinstance(b64, str) and b64:
            try:
                raw = base64.b64decode(b64)
            except Exception:
                return None, "语音合成失败：接口返回的音频数据解不开。"
        elif data.get("url"):
            try:
                raw = _download(str(data["url"]))
            except Exception as e:
                return None, "语音已合成但下载失败：%s（地址：%s）" % (e, data["url"])
    if not raw:
        return None, "语音合成失败：接口没返回音频数据。"
    path, err = _output_path(args, cfg, "audio", "." + fmt)
    if path is None:
        return None, err
    path.write_bytes(raw)
    return path, "已生成语音：%s（模型 %s，音色 %s）" % (path, model, voice)


def tool_text_to_speech(args, cfg=None):
    """文字转语音，保存到 workspace/audio/，返回中文结果+文件路径。"""
    _path, message = _synthesize(args or {}, _cfg(cfg))
    return message


def tool_send_voice_message(args, cfg=None):
    """把语音发到飞书/Telegram：给 audio_path 用现成的，给 text 先合成。

    args: channel=feishu|telegram、chat_id、text 或 audio_path、caption。
    飞书以文件消息发送（飞书语音消息需 opus 格式，文件最稳妥）；
    Telegram 用 sendVoice 发语音气泡。
    """
    args = args or {}
    cfg = _cfg(cfg)
    channel = str(args.get("channel") or "").strip().lower()
    chat_id = args.get("chat_id") or args.get("chat") or ""
    if not channel:
        if cfg.get("telegram_bot_token"):
            channel = "telegram"
        elif cfg.get("feishu_app_id") and cfg.get("feishu_app_secret"):
            channel = "feishu"
    if channel not in ("feishu", "telegram"):
        return ("没说发到哪。给 channel=feishu 或 channel=telegram，"
                "并先在设置里配好对应机器人的凭证。")
    if not chat_id:
        return ("没说发到哪个会话。给 chat_id（%s 的会话 ID）。"
                % ("飞书群" if channel == "feishu" else "Telegram"))
    if channel == "telegram" and not cfg.get("telegram_bot_token"):
        return "还没配 Telegram Bot Token，不能发语音。先在设置里填 telegram_bot_token。"
    if channel == "feishu" and not (cfg.get("feishu_app_id")
                                    and cfg.get("feishu_app_secret")):
        return ("还没配飞书机器人 App ID/Secret，不能发语音文件。"
                "先在设置里填 feishu_app_id 和 feishu_app_secret。")

    audio = args.get("audio_path") or args.get("path") or args.get("file")
    if audio:
        from .files import resolve_path
        path, err = resolve_path(audio, cfg=cfg)
        if path is None:
            return err
        if not path.is_file():
            return "音频文件不存在：%s" % path
    else:
        path, message = _synthesize(args, cfg)
        if path is None:
            return message

    caption = str(args.get("caption") or "")
    try:
        if channel == "telegram":
            from ..channels.im import telegram_send_voice
            result = telegram_send_voice(cfg, chat_id, str(path),
                                         caption=caption)
            if isinstance(result, dict) and result.get("ok") is False:
                return "发 Telegram 语音失败：%s" % (
                    result.get("description") or result)
            return "已把语音发到 Telegram 会话 %s（文件：%s）" % (chat_id, path)
        from ..channels.im import feishu_send_file
        result = feishu_send_file(cfg, str(chat_id), str(path))
        if isinstance(result, dict) and result.get("code") not in (None, 0):
            return "发飞书语音文件失败：%s" % (result.get("msg") or result)
        return "已把语音文件发到飞书会话 %s（文件：%s）" % (chat_id, path)
    except Exception as e:
        return "发语音到%s失败：%s" % (
            "Telegram" if channel == "telegram" else "飞书", e)
