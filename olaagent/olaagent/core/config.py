# -*- coding: utf-8 -*-
"""配置中心：路径、服务商/模型/通道清单、配置读写、密钥掩码。

所有模块都从这里拿路径和配置，不要在别处写死路径。
用户数据（config.json / identity.md / owner.md / memory.md / abilities/*.md /
workspace/ / data/）都在应用根目录，位置与 v2 完全一致，升级不丢。
"""
import json
import os
import threading
from pathlib import Path

# 应用根目录：本文件在 <根>/olaagent/core/config.py，往上三级就是根。
# 也可用环境变量 OLA_AGENT_HOME 指定（测试和便携运行用）。
APP_HOME = Path(os.environ.get("OLA_AGENT_HOME") or Path(__file__).resolve().parents[2])
WORKSPACE = APP_HOME / "workspace"
DATA_DIR = APP_HOME / "data"
ABILITIES_DIR = APP_HOME / "abilities"
CONFIG_FILE = APP_HOME / "config.json"
SESSIONS_FILE = DATA_DIR / "sessions.json"
REMINDERS_FILE = DATA_DIR / "reminders.json"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.json"
PORT = int(os.environ.get("OLA_PORT") or "8765")
HOST = os.environ.get("OLA_HOST") or "127.0.0.1"
MAX_STEPS = 12
LOCK = threading.RLock()


def _read_version():
    try:
        v = (APP_HOME / "VERSION").read_text(encoding="utf-8").strip()
        return v or "12.16.0.1"
    except Exception:
        return "12.16.0.1"


VERSION = _read_version()


def _load_providers():
    """服务商注册表：与 Node 版共用同一份 providers.json（应用根目录）。

    找不到/损坏时退回最小内置清单，保证程序能启动。"""
    candidates = [APP_HOME / "providers.json",
                  Path(__file__).resolve().parents[2] / "providers.json"]
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data.get("providers") if isinstance(data, dict) else data
            if isinstance(items, list) and items:
                return items
        except Exception:
            continue
    return [{"id": "deepseek", "label": "DeepSeek", "group": "国内",
             "base_url": "https://api.deepseek.com",
             "default_model": "deepseek-chat",
             "models": ["deepseek-chat", "deepseek-reasoner"],
             "need_key": True, "env_key": "DEEPSEEK_API_KEY",
             "protocol": "openai", "key_url": "", "note": "",
             "price_cny_per_1m": [2, 8]},
            {"id": "custom", "label": "OpenAI 兼容自定义", "group": "自定义",
             "base_url": "", "default_model": "", "models": [],
             "need_key": True, "env_key": "CUSTOM_API_KEY",
             "protocol": "openai", "key_url": "", "note": "",
             "price_cny_per_1m": None},
            {"id": "ollama", "label": "Ollama 本地", "group": "本地/自托管",
             "base_url": "http://127.0.0.1:11434/v1",
             "default_model": "llama3.1",
             "models": ["llama3.1", "qwen2.5", "deepseek-r1"],
             "need_key": False, "env_key": "", "protocol": "ollama",
             "key_url": "", "note": "", "price_cny_per_1m": [0, 0]}]


PROVIDERS = _load_providers()
PROVIDER_GROUPS = ["国内", "国际", "本地/自托管", "云平台", "自定义"]


def search_providers(keyword):
    """按关键词过滤服务商（id/名字/分组/模型名，大小写不敏感）。"""
    kw = str(keyword or "").strip().lower()
    if not kw:
        return list(PROVIDERS)
    out = []
    for prov in PROVIDERS:
        hay = " ".join([prov.get("id", ""), prov.get("label", ""),
                        prov.get("group", "")] + list(prov.get("models") or []))
        if kw in hay.lower():
            out.append(prov)
    return out


def provider_env_key(prov):
    """服务商在环境变量里的 Key（没设返回空）。"""
    env = (prov or {}).get("env_key") or ""
    return os.environ.get(env, "") if env else ""


CHANNELS = [
    {"id": "web", "label": "网页窗口"},
    {"id": "terminal", "label": "终端聊天"},
    {"id": "feishu_webhook", "label": "飞书群 webhook（往群里发消息）"},
    {"id": "feishu_bot", "label": "飞书机器人（事件回调接收+回复）"},
    {"id": "telegram", "label": "Telegram 机器人（长轮询收发）"},
    {"id": "discord", "label": "Discord（webhook 发送+Bot 预留）"},
    {"id": "wecom", "label": "企业微信群 webhook（往群里发消息）"},
    {"id": "dingtalk", "label": "钉钉群 webhook（往群里发消息）"},
    {"id": "whatsapp", "label": "WhatsApp（插件式通道，配置入口预留）"},
    {"id": "wechat", "label": "微信（插件式通道，配置入口预留）"},
]

VERSION_CHANNELS = [
    {"id": "stable", "label": "稳定版（推荐，少出问题）"},
    {"id": "beta", "label": "尝鲜版（新功能先体验）"},
]

DEFAULT_CONFIG = {
    "name": "ola",
    "provider": "deepseek",
    "model": "deepseek-chat",
    "base_url": "https://api.deepseek.com",
    "api_key": "",
    "channel": "web",
    "channels": ["web", "terminal"],
    "version_channel": "stable",
    "feishu_webhook": "",
    "feishu_app_id": "",
    "feishu_app_secret": "",
    "feishu_verification_token": "",
    "telegram_bot_token": "",
    "telegram_allowed_chats": [],
    "discord_webhook": "",
    "wecom_webhook": "",
    "dingtalk_webhook": "",
    "dingtalk_secret": "",
    "feishu_encrypt_key": "",
    "discord_bot_token": "",
    "whatsapp_token": "",
    "wechat_app_id": "",
    "wechat_app_secret": "",
    "tts_provider": "browser",
    "stt_base_url": "",
    "stt_api_key": "",
    "stt_model": "whisper-1",
    "mcp_servers": {},
    "learning": True,
}


def provider_by_id(pid):
    for prov in PROVIDERS:
        if prov["id"] == pid:
            return prov
    return PROVIDERS[0]


def channel_label(cid):
    for ch in CHANNELS:
        if ch["id"] == cid:
            return ch["label"]
    return cid


def version_channel_label(vid):
    for vc in VERSION_CHANNELS:
        if vc["id"] == vid:
            return vc["label"]
    return vid


def ensure_dirs():
    for d in (WORKSPACE, DATA_DIR, ABILITIES_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_json(path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    saved = load_json(CONFIG_FILE, {})
    if isinstance(saved, dict):
        cfg.update({k: v for k, v in saved.items() if k in DEFAULT_CONFIG})
    return cfg


def save_config(cfg):
    save_json(CONFIG_FILE, cfg)
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except Exception:
        pass


def mask_secret(value):
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return "****" + value[-4:]


def public_settings(cfg):
    prov = provider_by_id(cfg.get("provider", "deepseek"))
    return {
        "name": cfg["name"],
        "provider": prov["id"],
        "provider_label": prov["label"],
        "model": cfg["model"],
        "base_url": cfg["base_url"],
        "has_key": bool(cfg["api_key"]),
        "api_key_masked": mask_secret(cfg["api_key"]),
        "channel": cfg.get("channel", "web"),
        "channels": cfg.get("channels", ["web", "terminal"]),
        "version_channel": cfg.get("version_channel", "stable"),
        "version": VERSION,
        "has_feishu_webhook": bool(cfg["feishu_webhook"]),
        "feishu_webhook_masked": mask_secret(cfg["feishu_webhook"]),
        "has_feishu_bot": bool(cfg.get("feishu_app_id")),
    }


# ---------- 命令执行策略（approvals / exec-policy） ----------
POLICY_FILE = DATA_DIR / "policy.json"
APPROVALS_FILE = DATA_DIR / "approvals.json"


def load_policy():
    data = load_json(POLICY_FILE, {})
    policy = data.get("exec_policy") if isinstance(data, dict) else None
    return policy if policy in ("confirm", "allowlist", "deny") else "confirm"


def save_policy(policy):
    save_json(POLICY_FILE, {"exec_policy": policy})


def load_allowlist():
    data = load_json(APPROVALS_FILE, {})
    items = data.get("allowlist") if isinstance(data, dict) else []
    return [str(x) for x in items] if isinstance(items, list) else []


def save_allowlist(items):
    save_json(APPROVALS_FILE, {"allowlist": items})


def command_decision(command):
    """返回 allow（直接执行）/ confirm（问你）/ deny（拒绝）。"""
    policy = load_policy()
    if policy == "deny":
        return "deny"
    cmd = str(command or "").strip()
    for prefix in load_allowlist():
        if prefix and cmd.startswith(prefix):
            return "allow"
    if policy == "allowlist":
        return "deny"
    return "confirm"
