# -*- coding: utf-8 -*-
"""配置中心：路径、服务商/模型/通道清单、配置读写、密钥掩码。

所有模块都从这里拿路径和配置，不要在别处写死路径。
用户数据（config.json / identity.md / owner.md / memory.md / abilities/*.md /
workspace/ / data/）都在应用根目录，位置与 v2 完全一致，升级不丢。
"""
import base64
import getpass
import hashlib
import hmac
import json
import os
import platform
import secrets as _secrets
import subprocess
import threading
from pathlib import Path

# 应用根目录：本文件在 <根>/olaagent/core/config.py，往上三级就是根。
# 也可用环境变量 OLA_AGENT_HOME 指定（测试和便携运行用）。
APP_HOME = Path(os.environ.get("OLA_AGENT_HOME") or Path(__file__).resolve().parents[2])
# 用户自己的家目录（桌面/文档/下载都在这里）。OLA_USER_HOME 供测试/便携指定。
USER_HOME = Path(os.environ.get("OLA_USER_HOME") or Path.home())
WORKSPACE = APP_HOME / "workspace"
DATA_DIR = APP_HOME / "data"
ABILITIES_DIR = APP_HOME / "abilities"
CONFIG_FILE = APP_HOME / "config.json"
SESSIONS_FILE = DATA_DIR / "sessions.json"
REMINDERS_FILE = DATA_DIR / "reminders.json"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.json"
PORT = int(os.environ.get("OLA_PORT") or "8765")
HOST = os.environ.get("OLA_HOST") or "127.0.0.1"
MAX_STEPS = 25  # 单任务软预算：最多 25 步，超限暂停汇报让主人决定继续/停止
TASK_BUDGET_SECONDS = 600  # 单任务软预算：10 分钟，超限暂停汇报，不无限绕
EXPLORE_LIMIT = 3  # 连续探索类工具（dir/findstr/翻 config）上限，超了强制换专用工具
MODEL_TIMEOUT_SECONDS = 90  # 单次模型请求（非流式）超时，快速报错不长等
MODEL_STREAM_IDLE_SECONDS = 60  # 流式模型 60 秒没新数据就判定卡住并报错
MODEL_MAX_ATTEMPTS = 3  # 主模型+备用链总尝试上限，失败快速收尾
TOOL_TIMEOUT_MAX_SECONDS = 600  # run_command 单条命令超时上限（与任务预算一致）
LOCK = threading.RLock()


def _read_version():
    try:
        v = (APP_HOME / "VERSION").read_text(encoding="utf-8").strip()
        return v or "12.16.1.2"
    except Exception:
        return "12.16.1.2"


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
    {"id": "discord", "label": "Discord（webhook 发送+Bot 网关接收）"},
    {"id": "wecom", "label": "企业微信群 webhook（往群里发消息）"},
    {"id": "dingtalk", "label": "钉钉群 webhook（往群里发消息）"},
    {"id": "whatsapp", "label": "WhatsApp（插件式通道，配置入口预留）"},
    {"id": "wechat", "label": "微信（插件式通道，配置入口预留）"},
]

VERSION_CHANNELS = [
    {"id": "stable", "label": "稳定版（推荐，少出问题）"},
    {"id": "beta", "label": "尝鲜版（新功能先体验）"},
]

# 通道别名归一：大脑/用户容易把飞书机器人写成 feishu（真机实锤：凭证填到
# feishu 名下、真正接收回复的 feishu_bot 没生效）。所有入口统一归一，
# 不许自创通道名。
CHANNEL_ALIASES = {
    "feishu": "feishu_bot", "lark": "feishu_bot",
    "feishu-bot": "feishu_bot", "feishubot": "feishu_bot",
    "飞书": "feishu_bot", "飞书机器人": "feishu_bot",
    "feishu_group": "feishu_webhook", "飞书群": "feishu_webhook",
    "tg": "telegram", "discord_webhook": "discord",
    "discord_bot": "discord", "qywx": "wecom", "企业微信": "wecom",
    "ding": "dingtalk", "钉钉": "dingtalk",
    "wx": "wechat", "weixin": "wechat", "微信": "wechat",
}


def normalize_channel_id(channel):
    cid = str(channel or "").strip()
    return CHANNEL_ALIASES.get(cid, CHANNEL_ALIASES.get(cid.lower(), cid))


def normalize_channels(channels):
    out = []
    for cid in channels or []:
        cid = normalize_channel_id(cid)
        if cid and cid not in out:
            out.append(cid)
    return out or ["web"]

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
    "discord_allowed_channels": [],
    "discord_allowed_users": [],
    "feishu_allowed_chats": [],
    "telegram_require_mention": False,
    "whatsapp_token": "",
    "wechat_app_id": "",
    "wechat_app_secret": "",
    "tts_provider": "browser",
    "stt_base_url": "",
    "stt_api_key": "",
    "stt_model": "whisper-1",
    "mcp_servers": {},
    "learning": True,
    # 自由度三档：high（默认，放开手脚）/ medium / low（保守）。
    # 切自由度会同步下面两项；也可单独改下面两项微调。
    "freedom": "high",
    # 电脑操控：文件能碰多大范围 sandbox（仅 workspace）/ home（用户目录）
    # / full（全盘，默认）。系统关键目录写入在任何模式下都拦截。
    "file_access": "full",
    # 命令/桌面敏感动作确认：always（每次都问）/ dangerous（只有危险才问，默认）
    # / never（不问；但危险命令永远问）。
    "command_confirm": "dangerous",
    # 客户端外观与系统集成（网页仪表盘和 Electron 共用）。
    "theme": "dark",
    "language": "zh-CN",
    "desktop_hotkey": "Alt+Space",
    "desktop_autostart": False,
    "close_to_tray": True,
    # 重型版：模型思考档位 / 联网搜索 / 图像生成 / TTS / 出网策略。
    "thinking": "auto",  # off/low/medium/high/auto
    "fast_model_routing": True,  # 慢思考模型非深度任务自动切快速模型
    "fast_model": "",  # 快速模型名（空=按服务商默认，如 deepseek-chat）
    "search_provider": "duckduckgo",  # duckduckgo/brave/tavily/serpapi/custom
    "search_api_key": "",
    "search_base_url": "",
    "image_base_url": "",
    "image_api_key": "",
    "image_model": "dall-e-3",
    "image_size": "1024x1024",
    "tts_base_url": "",
    "tts_api_key": "",
    "tts_model": "tts-1",
    "tts_voice": "alloy",
    "egress_mode": "off",  # off=不限制 / allowlist=只放行名单域名
    "egress_allowlist": [],
    "heavy_preset": False,
    # 升级迁移标记：老配置首次被新版读到时自动升到高自由并清理旧身份/旧限制记录；
    # 之后用户主动改自由度会置 True，迁移不再覆盖用户的选择。
    "freedom_migrated": False,
    # 主题迁移标记：黑客黑上线前存的浅色/system 偏好只迁一次切 dark；
    # 之后用户手动切浅色会置 True，迁移不再覆盖。
    "theme_migrated": False,
}

FILE_ACCESS_MODES = [
    {"id": "sandbox", "label": "只在 workspace 里（最保守）"},
    {"id": "home", "label": "我的用户目录：桌面/文档/下载等（推荐）"},
    {"id": "full", "label": "全盘任意位置（系统目录写入仍拦截）"},
]

COMMAND_CONFIRM_MODES = [
    {"id": "always", "label": "每次都先问我（最稳妥）"},
    {"id": "dangerous", "label": "只有危险操作才问我"},
    {"id": "never", "label": "不用问，直接做（危险命令仍会问）"},
]


FREEDOM_MODES = [
    {"id": "high", "label": "高自由（推荐）：全盘文件、普通操作直接做，只有真危险才问"},
    {"id": "medium", "label": "中自由：用户目录内文件，敏感操作先问"},
    {"id": "low", "label": "低自由（保守）：只在 workspace，命令和桌面动作都先问"},
]

# 自由度 → (file_access, command_confirm) 的联动映射
FREEDOM_PRESETS = {
    "high": ("full", "dangerous"),
    "medium": ("home", "always"),
    "low": ("sandbox", "always"),
}


def freedom_mode(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    mode = str(cfg.get("freedom") or "high").strip().lower()
    return mode if mode in FREEDOM_PRESETS else "high"


def apply_freedom(cfg, mode):
    """切自由度时同步文件权限与确认策略。返回生效的 mode。"""
    mode = mode if mode in FREEDOM_PRESETS else "high"
    cfg["freedom"] = mode
    cfg["file_access"], cfg["command_confirm"] = FREEDOM_PRESETS[mode]
    cfg["freedom_migrated"] = True  # 用户主动选择，升级迁移不再覆盖
    return mode


def file_access_mode(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    mode = str(cfg.get("file_access") or "full").strip().lower()
    return mode if mode in ("sandbox", "home", "full") else "full"


def command_confirm_mode(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    mode = str(cfg.get("command_confirm") or "dangerous").strip().lower()
    return mode if mode in ("always", "dangerous", "never") else "dangerous"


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



# ---------- 本机密钥派生加密（config.json 里的凭证不落明文） ----------
# 格式 enc:v2:<nonce b64>:<ciphertext b64>:<tag b64>。Python/Node 双版同算法：
# HMAC-SHA256 流加密 + encrypt-then-MAC。
# 主密钥材料是安装时生成一次、持久化在 data/.machine-secret 的随机密钥：
# 不依赖用户名/用户目录/机器标识读取是否成功，重启、换启动方式（前台/
# gateway 后台/开机自启/桌面端）、换运行时（Python/Node）都解得开。
# 旧版 enc:v1 用「机器标识+主机名+用户名+用户目录」派生，任一材料在不同
# 启动上下文里读不到/读法不同（管理员 vs 普通用户、注册表视图、环境变量
# USER/USERNAME 差异）就会解不开、误判没填 Key（真机实测 bug）。v1 只保留
# 解密兼容：按多种身份组合逐个尝试，解开后 load_config 自动迁移成 v2。
# 这防的是 config.json 单独泄露/误传；本机已登录用户仍能通过程序使用凭证。
SECRET_CONFIG_KEYS = {
    "api_key", "feishu_webhook", "feishu_app_secret",
    "feishu_verification_token", "feishu_encrypt_key",
    "telegram_bot_token", "discord_webhook", "discord_bot_token",
    "wecom_webhook", "dingtalk_webhook", "dingtalk_secret",
    "whatsapp_token", "wechat_app_secret", "stt_api_key",
    "search_api_key", "image_api_key", "tts_api_key",
}
_ENCRYPTED_PREFIX = "enc:v2:"
_LEGACY_PREFIX = "enc:v1:"
# 安装密钥文件：与 config.json 分开存放（data/ 更新时保留），权限 600。
INSTALL_SECRET_FILE = DATA_DIR / ".machine-secret"


def _install_secret(create=False):
    """稳定的安装密钥：优先环境变量覆盖（测试），否则读/生成密钥文件。

    生成只发生一次并落盘；之后所有进程/运行时读同一份，派生结果恒定。
    create=False 且文件不存在时返回空（解密 v2 失败，但绝不丢弃密文）。"""
    override = os.environ.get("OLA_MACHINE_SECRET") or ""
    if override:
        return override
    try:
        if INSTALL_SECRET_FILE.exists():
            value = INSTALL_SECRET_FILE.read_text(
                encoding="utf-8", errors="ignore").strip()
            if len(value) >= 32:
                return value
    except Exception:
        pass
    if not create:
        return ""
    value = _secrets.token_hex(32)
    try:
        INSTALL_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = INSTALL_SECRET_FILE.with_suffix(".tmp")
        tmp.write_text(value + "\n", encoding="utf-8")
        tmp.replace(INSTALL_SECRET_FILE)
        try:
            os.chmod(INSTALL_SECRET_FILE, 0o600)
        except Exception:
            pass
        # 并发首启时以先落盘的为准，避免两个进程各用一份。
        saved = INSTALL_SECRET_FILE.read_text(
            encoding="utf-8", errors="ignore").strip()
        return saved if len(saved) >= 32 else value
    except Exception:
        return value


def _machine_guid():
    """机器唯一标识（旧 v1 派生材料之一，读不到返回空）。"""
    pieces = []
    try:
        if os.name == "nt":
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Cryptography") as key:
                pieces.append(str(winreg.QueryValueEx(key, "MachineGuid")[0]))
        elif platform.system() == "Darwin":
            out = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True, text=True, timeout=3)
            for line in out.stdout.splitlines():
                if "IOPlatformUUID" in line:
                    pieces.append(line.split("=", 1)[-1].strip().strip('"'))
                    break
        else:
            for candidate in (Path("/etc/machine-id"),
                              Path("/var/lib/dbus/machine-id")):
                if candidate.exists():
                    pieces.append(candidate.read_text(
                        encoding="utf-8", errors="ignore").strip())
                    break
    except Exception:
        pass
    return pieces[0] if pieces else ""


def _user_variants():
    out = []
    try:
        out.append(getpass.getuser())
    except Exception:
        pass
    for name in ("USERNAME", "USER", "LOGNAME"):
        out.append(os.environ.get(name) or "")
    seen, uniq = set(), []
    for item in out:
        if item and item not in seen:
            seen.add(item)
            uniq.append(item)
    return uniq


def _home_variants():
    out = [str(USER_HOME), os.environ.get("USERPROFILE") or "",
           os.environ.get("HOME") or ""]
    seen, uniq = set(), []
    for item in out:
        if item and item not in seen:
            seen.add(item)
            uniq.append(item)
    return uniq


def _machine_identity():
    """旧 v1 身份串（当前上下文的读法），仅作兼容解密的第一候选。"""
    override = os.environ.get("OLA_MACHINE_SECRET") or ""
    if override:
        return override
    users = _user_variants()
    pieces = [_machine_guid(), platform.node(),
              users[0] if users else "", str(USER_HOME)]
    return "|".join(x for x in pieces if x) or "olaagent-local-machine"


def _legacy_identity_candidates():
    """旧 v1 密文可能是在不同启动上下文里加密的：材料缺失/读法不同
    都会让身份串变化。按可能性从高到低枚举组合逐个尝试解密，
    覆盖管理员/普通用户、环境变量差异、机器标识读不到等情况。"""
    override = os.environ.get("OLA_MACHINE_SECRET") or ""
    if override:
        return [override]
    guid = _machine_guid()
    host = platform.node()
    users = _user_variants() or [""]
    homes = _home_variants() or [""]
    combos = []
    for user in users:
        for home in homes:
            combos.append([guid, host, user, home])
    for user in users:
        combos.append([guid, host, user, ""])
        combos.append(["", host, user, homes[0]])
    for home in homes:
        combos.append([guid, host, "", home])
    combos += [[guid, host, "", ""], [guid, "", "", ""],
               ["", host, "", ""], ["", host, users[0], ""],
               [guid, "", users[0], homes[0]]]
    seen, out = set(), []
    for pieces in combos:
        identity = "|".join(x for x in pieces if x) or "olaagent-local-machine"
        if identity not in seen:
            seen.add(identity)
            out.append(identity)
    return out


_master_key_cache = {}


def _derive_master(material, salt):
    cache_key = (material, salt)
    if cache_key not in _master_key_cache:
        _master_key_cache[cache_key] = hashlib.pbkdf2_hmac(
            "sha256", material.encode("utf-8"), salt, 120000, dklen=32)
    return _master_key_cache[cache_key]


def _secret_master_key(create=False):
    """v2 主密钥：安装密钥文件派生，与启动上下文无关。"""
    secret = _install_secret(create=create)
    if not secret:
        return None
    return _derive_master("olaagent-secret-v2|" + secret,
                          b"olaagent-config-v2")


def _legacy_master_key(identity):
    return _derive_master("olaagent-secret-v1|" + identity,
                          b"olaagent-config-v1")


def _hmac_bytes(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def _xor_stream(key, nonce, data):
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        out.extend(_hmac_bytes(key, nonce + counter.to_bytes(4, "big")))
        counter += 1
    return bytes(a ^ b for a, b in zip(data, out))


def is_encrypted_secret(value):
    return isinstance(value, str) and value.startswith(
        (_ENCRYPTED_PREFIX, _LEGACY_PREFIX))


def is_legacy_secret(value):
    return isinstance(value, str) and value.startswith(_LEGACY_PREFIX)


def encrypt_secret(value):
    value = "" if value is None else str(value)
    if not value or value.startswith(_ENCRYPTED_PREFIX):
        return value
    if is_legacy_secret(value):
        # 旧密文先解开再用 v2 重加密；解不开原样保留，绝不丢弃。
        plain = decrypt_secret(value)
        if not plain:
            return value
        value = plain
    master = _secret_master_key(create=True)
    enc_key = _hmac_bytes(master, b"enc")
    mac_key = _hmac_bytes(master, b"mac")
    nonce = _secrets.token_bytes(16)
    ciphertext = _xor_stream(enc_key, nonce, value.encode("utf-8"))
    tag = _hmac_bytes(mac_key, nonce + ciphertext)
    return _ENCRYPTED_PREFIX + ":".join(
        base64.b64encode(x).decode("ascii")
        for x in (nonce, ciphertext, tag))


def _try_decrypt(master, nonce, ciphertext, tag):
    if master is None:
        return None
    mac_key = _hmac_bytes(master, b"mac")
    expected = _hmac_bytes(mac_key, nonce + ciphertext)
    if not hmac.compare_digest(tag, expected):
        return None
    enc_key = _hmac_bytes(master, b"enc")
    try:
        return _xor_stream(enc_key, nonce, ciphertext).decode("utf-8")
    except Exception:
        return None


def decrypt_secret(value):
    if not is_encrypted_secret(value):
        return value
    try:
        prefix = _ENCRYPTED_PREFIX if value.startswith(
            _ENCRYPTED_PREFIX) else _LEGACY_PREFIX
        nonce_b64, ciphertext_b64, tag_b64 = value[len(prefix):].split(":", 2)
        nonce = base64.b64decode(nonce_b64)
        ciphertext = base64.b64decode(ciphertext_b64)
        tag = base64.b64decode(tag_b64)
    except Exception:
        return ""
    if prefix == _ENCRYPTED_PREFIX:
        plain = _try_decrypt(_secret_master_key(), nonce, ciphertext, tag)
        return plain if plain is not None else ""
    # 旧 v1：身份材料可能与加密时不同，逐个候选尝试。
    for identity in _legacy_identity_candidates():
        plain = _try_decrypt(_legacy_master_key(identity),
                             nonce, ciphertext, tag)
        if plain is not None:
            return plain
    return ""


def encrypted_config_copy(cfg, explicit_clear=()):
    out = dict(cfg or {})
    clear = set(explicit_clear or ())
    raw = load_json(CONFIG_FILE, {})
    if not isinstance(raw, dict):
        raw = {}
    # 原 config 里是 secret:// 引用且值没被改过时，保存仍保留引用不落明文。
    try:
        from .vault import is_secret_ref, resolve_secret_ref
        for key, value in raw.items():
            if is_secret_ref(value) and out.get(key) == resolve_secret_ref(value):
                out[key] = value
    except Exception:
        pass
    for key in SECRET_CONFIG_KEYS:
        if out.get(key) and not str(out[key]).startswith("secret://"):
            out[key] = encrypt_secret(out[key])
        elif not out.get(key) and key not in clear:
            # 防误删：内存里为空可能只是这次没解开（旧密文/密钥文件缺失），
            # 磁盘上原有密文/引用必须原样保留，不能被一次普通保存覆盖成空，
            # 否则 Key 永久丢失、重启就让用户重填。只有显式清除才真删。
            raw_value = raw.get(key)
            if is_encrypted_secret(raw_value) or str(
                    raw_value or "").startswith("secret://"):
                out[key] = raw_value
    return out


def config_secret_status():
    raw = load_json(CONFIG_FILE, {})
    if not isinstance(raw, dict):
        raw = {}
    encrypted, plaintext, empty = [], [], []
    for key in sorted(SECRET_CONFIG_KEYS):
        value = raw.get(key) or ""
        if not value:
            empty.append(key)
        elif is_encrypted_secret(value) or str(value).startswith("secret://"):
            encrypted.append(key)
        else:
            plaintext.append(key)
    return {"encrypted": encrypted, "plaintext": plaintext, "empty": empty,
            "ok": not plaintext}


def ensure_dirs():
    for d in (WORKSPACE, DATA_DIR, ABILITIES_DIR):
        d.mkdir(parents=True, exist_ok=True)


_JSON_CACHE = {}  # path -> (mtime_ns, size, data)；轮询接口别反复解析大文件


def load_json(path, default):
    """读 JSON（按 mtime+size 缓存，返回深拷贝防调用方改坏缓存）。"""
    import copy
    try:
        st = path.stat()
        key = str(path)
        hit = _JSON_CACHE.get(key)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return copy.deepcopy(hit[2])
        data = json.loads(path.read_text(encoding="utf-8"))
        if len(_JSON_CACHE) > 64:
            _JSON_CACHE.clear()
        _JSON_CACHE[key] = (st.st_mtime_ns, st.st_size, data)
        return copy.deepcopy(data)
    except Exception:
        return copy.deepcopy(default)


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    _JSON_CACHE.pop(str(path), None)


# ---------- 升级迁移：老配置/旧身份/旧能力限制记录 ----------
# 12.16.0.3 之前：文件锁 workspace、身份是浅蓝猫头鹰。更新保留了
# config.json/identity.md/memory.md/教训库，旧值与旧说法会压住新能力
# （真机实测：升级后仍拒绝往桌面建文件夹、自称猫头鹰）。迁移只跑一次：
# 自由度升到 high/full（用户之后主动改的由 freedom_migrated 标记保护），
# 身份里的猫头鹰换成新形象，记忆/教训里「只能 workspace」类过期限制删除。
import re as _mig_re

_STALE_LIMIT_RE = _mig_re.compile(
    r"(只能|只在|没法|不能|无法|出不去|动不了)[^\n]{0,30}workspace"
    r"|workspace[^\n]{0,30}(只能|之外[^\n]{0,10}不能|出不去|动不了)"
    r"|(没法|不能|无法)[^\n]{0,20}(桌面|全盘)[^\n]{0,10}(写|建|操作|访问)",
    _mig_re.IGNORECASE)


def _clean_stale_lines(text):
    lines = [ln for ln in str(text or "").splitlines()
             if not _STALE_LIMIT_RE.search(ln)]
    return "\n".join(lines)


_legacy_cleaned = False


def migrate_legacy_state():
    """清理旧身份与过期能力限制记录（幂等）。返回改动说明列表。"""
    notes = []
    try:
        ident = APP_HOME / "identity.md"
        if ident.exists():
            text = ident.read_text(encoding="utf-8", errors="ignore")
            if "猫头鹰" in text:
                text = _mig_re.sub(
                    r"[^\n]*猫头鹰[^\n]*",
                    "我的样子是黑底发光蓝线条里戴耳机面对笔记本的小女孩，安安静静的，不吵人。",
                    text)
                ident.write_text(text, encoding="utf-8")
                notes.append("identity.md 猫头鹰身份已换成新形象")
    except Exception:
        pass
    # memory.md / owner.md 里的旧形象（猫头鹰）说法一并清理：
    # 真机实测 identity 清干净后，问候语仍自称猫头鹰，来源是这里。
    for fname in ("memory.md", "owner.md"):
        try:
            mem = APP_HOME / fname
            if mem.exists():
                text = mem.read_text(encoding="utf-8", errors="ignore")
                cleaned = "\n".join(
                    ln for ln in _clean_stale_lines(text).splitlines()
                    if "猫头鹰" not in ln)
                if cleaned != text.rstrip("\n"):
                    mem.write_text(cleaned.rstrip("\n") + "\n",
                                   encoding="utf-8")
                    notes.append(fname + " 过期限制/旧形象记录已清理")
        except Exception:
            pass
    # 会话历史/经验库/abilities 里的旧形象说法：问候语仍自称猫头鹰，
    # 来源多半是旧对话被模型复述。替换说法保留内容，名字不动。
    def _scrub(obj):
        if isinstance(obj, str):
            return (obj.replace("浅蓝色猫头鹰", "蓝光线条小女孩")
                       .replace("浅蓝猫头鹰", "蓝光线条小女孩")
                       .replace("猫头鹰", "小女孩"))
        if isinstance(obj, list):
            return [_scrub(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _scrub(v) for k, v in obj.items()}
        return obj
    for rel in ("sessions.json", "experience/experience.json"):
        try:
            f = DATA_DIR / rel
            if f.exists():
                data = load_json(f, None)
                cleaned = _scrub(data)
                if cleaned != data:
                    save_json(f, cleaned)
                    notes.append(rel + " 旧形象说法已换成蓝光线条小女孩")
        except Exception:
            pass
    try:
        abilities = APP_HOME / "abilities"
        if abilities.is_dir():
            for f in abilities.rglob("*.md"):
                text = f.read_text(encoding="utf-8", errors="ignore")
                if "猫头鹰" in text:
                    f.write_text(_scrub(text), encoding="utf-8")
                    notes.append("abilities 旧形象说法已清理")
                    break
    except Exception:
        pass
    try:
        lessons_file = DATA_DIR / "experience" / "lessons.json"
        items = load_json(lessons_file, [])
        if isinstance(items, list) and items:
            kept = [i for i in items
                    if not _STALE_LIMIT_RE.search(str((i or {}).get("lesson", "")))
                    and "猫头鹰" not in str((i or {}).get("lesson", ""))]
            if len(kept) != len(items):
                save_json(lessons_file, kept)
                notes.append("教训库过期能力限制已清理")
    except Exception:
        pass
    return notes



LAST_CHANNEL_MIGRATION = []  # 本次启动自动修复的错位通道记录（doctor 提示用）


def _migrate_misplaced_channel_credentials(cfg, saved):
    """错位凭证迁移：大脑曾把飞书凭证填到 feishu 名下（嵌套对象或错键名），
    真正生效的是 feishu_bot。把错位的值搬到正确字段（已有正确值不覆盖），
    通道名别名归一。返回是否改动。"""
    changed = False
    if not isinstance(saved, dict):
        return False
    # 嵌套对象：{"feishu": {"app_id": ..., "app_secret": ...}} 等
    nested_map = {
        "feishu": {"app_id": "feishu_app_id", "app_secret": "feishu_app_secret",
                   "feishu_app_id": "feishu_app_id",
                   "feishu_app_secret": "feishu_app_secret",
                   "verification_token": "feishu_verification_token",
                   "encrypt_key": "feishu_encrypt_key",
                   "webhook": "feishu_webhook"},
        "feishu_bot": {"app_id": "feishu_app_id",
                       "app_secret": "feishu_app_secret"},
        "telegram": {"token": "telegram_bot_token",
                     "bot_token": "telegram_bot_token"},
        "discord": {"token": "discord_bot_token",
                    "bot_token": "discord_bot_token",
                    "webhook": "discord_webhook"},
        "wecom": {"webhook": "wecom_webhook"},
        "dingtalk": {"webhook": "dingtalk_webhook",
                     "secret": "dingtalk_secret"},
    }
    for section, mapping in nested_map.items():
        block = saved.get(section)
        if isinstance(block, dict):
            for src_key, dst_key in mapping.items():
                value = str(block.get(src_key) or "").strip()
                if value and not str(cfg.get(dst_key) or "").strip():
                    cfg[dst_key] = value
                    changed = True
    # 错键名平铺：feishu_appid / feishu_secret 等
    flat_map = {"feishu_appid": "feishu_app_id",
                "feishu_secret": "feishu_app_secret",
                "telegram_token": "telegram_bot_token",
                "discord_token": "discord_bot_token"}
    for src_key, dst_key in flat_map.items():
        value = str(saved.get(src_key) or "").strip()
        if value and not str(cfg.get(dst_key) or "").strip():
            cfg[dst_key] = value
            changed = True
    # 通道名归一：channels 列表与 channel 字段里的别名换成正式名；
    # 有飞书机器人凭证却没开启 feishu_bot 时自动开启（填了就要生效）。
    channels = normalize_channels(cfg.get("channels"))
    if channels != cfg.get("channels"):
        cfg["channels"] = channels
        changed = True
    channel = normalize_channel_id(cfg.get("channel"))
    if channel != cfg.get("channel"):
        cfg["channel"] = channel
        changed = True
    if cfg.get("feishu_app_id") and cfg.get("feishu_app_secret") \
            and "feishu_bot" not in cfg["channels"]:
        cfg["channels"].append("feishu_bot")
        changed = True
    if changed and not LAST_CHANNEL_MIGRATION:
        LAST_CHANNEL_MIGRATION.append(
            "检测到通道名/凭证错位，已自动归一到正式通道名并迁移凭证")
    return changed


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    saved = load_json(CONFIG_FILE, {})
    if isinstance(saved, dict):
        cfg.update({k: v for k, v in saved.items() if k in DEFAULT_CONFIG})
    channel_migrated = _migrate_misplaced_channel_credentials(cfg, saved)
    # 凭证解密：旧 enc:v1 按多身份候选尝试；明文/旧密文解开后标记迁移，
    # 下面统一用 enc:v2（安装密钥）重加密落盘，之后重启恒定可解。
    secret_needs_migration = False
    for key in SECRET_CONFIG_KEYS:
        if cfg.get(key):
            raw_value = cfg[key]
            cfg[key] = decrypt_secret(raw_value)
            if cfg[key] and not str(raw_value).startswith(
                    (_ENCRYPTED_PREFIX, "secret://")):
                secret_needs_migration = True
    # Secrets 保险箱引用 secret://name：运行时才解密，config 不落明文。
    try:
        from .vault import is_secret_ref, resolve_secret_ref
        for key, value in list(cfg.items()):
            if is_secret_ref(value):
                cfg[key] = resolve_secret_ref(value)
    except Exception:
        pass
    # 升级迁移（只跑一次）：老配置没有 freedom_migrated 标记，说明自由度
    # 是旧版默认/旧向导留下的，不能锁死新能力——升到 high/full 并落盘，
    # 同时清理旧身份与过期限制记录。用户之后主动改自由度会置标记，
    # 后续启动不再覆盖。无配置文件（全新安装）不迁移。
    freedom_migration = (isinstance(saved, dict) and saved
                         and not saved.get("freedom_migrated"))
    if freedom_migration:
        cfg["freedom"] = "high"
        cfg["file_access"] = "full"
        cfg["command_confirm"] = "dangerous"
        cfg["freedom_migrated"] = True
    # 主题迁移（只跑一次）：旧版存的浅色/system 主题压过黑客黑默认，
    # 更新后页面还是白色（真机实测）。老配置无 theme_migrated 标记时
    # 切到 dark 并落盘；用户之后手动切浅色会置标记，不再覆盖。
    theme_migration = (isinstance(saved, dict) and saved
                       and not saved.get("theme_migrated"))
    if theme_migration:
        cfg["theme"] = "dark"
        cfg["theme_migrated"] = True
    if freedom_migration or theme_migration or secret_needs_migration \
            or channel_migrated:
        try:
            save_config(cfg)
        except Exception:
            pass
    # 旧身份/过期限制清理：幂等，每进程跑一次。不能只绑上面的一次性
    # 迁移——已迁移用户 memory/owner 里仍可能残留猫头鹰说法（真机实测）。
    global _legacy_cleaned
    if not _legacy_cleaned:
        _legacy_cleaned = True
        try:
            migrate_legacy_state()
        except Exception:
            pass
    return cfg


def save_config(cfg, explicit_clear=()):
    save_json(CONFIG_FILE, encrypted_config_copy(cfg, explicit_clear))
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


# 干活强（工具调用稳）vs 聊天型模型的经验名单，按模型名关键词判断。
_WORK_MODEL_HINTS = ("reasoner", "r1", "o1", "o3", "o4", "gpt-4", "gpt-5",
                     "claude", "qwen-max", "qwen3", "glm-4.5", "glm-4.6",
                     "kimi-k2", "deepseek-v3", "v3.1", "v3.2")
_CHAT_MODEL_HINTS = ("chat", "turbo", "mini", "flash", "lite", "small",
                     "7b", "8b", "14b")


def model_advice(cfg):
    """按用途给模型建议：干活（工具调用）要强模型，纯聊天可用轻量模型。"""
    model = str((cfg or {}).get("model") or "").lower()
    thinking = str((cfg or {}).get("thinking") or "auto").lower()
    if any(h in model for h in _WORK_MODEL_HINTS):
        level = "干活型"
        text = "当前模型工具调用较稳，适合操作电脑/填配置等多步任务。"
    elif any(h in model for h in _CHAT_MODEL_HINTS):
        level = "聊天型"
        text = ("当前模型偏聊天，干活（操作电脑、填通道、多步任务）容易填错。"
                "建议干活时换工具调用强的模型（如 deepseek-reasoner、"
                "qwen-max、glm-4.5、claude、gpt-4o 级别），聊天再切回来；"
                "或把 thinking 档位调到 high。")
    else:
        level = "通用型"
        text = ("干活任务建议用工具调用强的模型（deepseek-reasoner、"
                "qwen-max、glm-4.5、claude、gpt-4o 级别），"
                "纯聊天可用轻量便宜的模型。")
    if thinking in ("off", "low"):
        text += "当前 thinking 档位偏低，干活任务建议 auto 或 high。"
    return {"level": level, "text": text,
            "thinking": thinking if thinking in
            ("off", "low", "medium", "high", "auto") else "auto"}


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
        "freedom": freedom_mode(cfg),
        "file_access": file_access_mode(cfg),
        "command_confirm": command_confirm_mode(cfg),
        "tts_provider": cfg.get("tts_provider", "browser"),
        "stt_base_url": cfg.get("stt_base_url", ""),
        "stt_model": cfg.get("stt_model", "whisper-1"),
        "has_stt_key": bool(cfg.get("stt_api_key")),
        "stt_api_key_masked": mask_secret(cfg.get("stt_api_key", "")),
        "theme": cfg.get("theme", "dark"),
        "language": cfg.get("language", "zh-CN"),
        "desktop_hotkey": cfg.get("desktop_hotkey", "Alt+Space"),
        "desktop_autostart": bool(cfg.get("desktop_autostart")),
        "close_to_tray": bool(cfg.get("close_to_tray", True)),
        "has_telegram": bool(cfg.get("telegram_bot_token")),
        "telegram_bot_token_masked": mask_secret(cfg.get("telegram_bot_token", "")),
        "has_discord": bool(cfg.get("discord_webhook") or cfg.get("discord_bot_token")),
        "discord_webhook_masked": mask_secret(cfg.get("discord_webhook", "")),
        "discord_bot_token_masked": mask_secret(cfg.get("discord_bot_token", "")),
        "has_wecom": bool(cfg.get("wecom_webhook")),
        "wecom_webhook_masked": mask_secret(cfg.get("wecom_webhook", "")),
        "has_dingtalk": bool(cfg.get("dingtalk_webhook")),
        "dingtalk_webhook_masked": mask_secret(cfg.get("dingtalk_webhook", "")),
        "secrets_encrypted": config_secret_status()["ok"],
        "thinking": cfg.get("thinking", "auto"),
        "fast_model_routing": cfg.get("fast_model_routing") is not False,
        "fast_model": cfg.get("fast_model", ""),
        "model_advice": model_advice(cfg),
        "search_provider": cfg.get("search_provider", "duckduckgo"),
        "has_search_key": bool(cfg.get("search_api_key")),
        "image_model": cfg.get("image_model", "dall-e-3"),
        "tts_model": cfg.get("tts_model", "tts-1"),
        "tts_voice": cfg.get("tts_voice", "alloy"),
        "egress_mode": cfg.get("egress_mode", "off"),
        "egress_allowlist": cfg.get("egress_allowlist") or [],
        "heavy_preset": bool(cfg.get("heavy_preset")),
        "user_home": str(USER_HOME),
        "workspace": str(WORKSPACE),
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
    data = load_json(APPROVALS_FILE, {})
    if not isinstance(data, dict):
        data = {}
    data["allowlist"] = items
    save_json(APPROVALS_FILE, data)


# ---------- exec 审批：allow-once / allow-always ----------
def _approvals_data():
    data = load_json(APPROVALS_FILE, {})
    return data if isinstance(data, dict) else {}


def grant_exec_approval(command, scope="once"):
    """主人批准一条命令：once 只放行下一次完全相同的命令；
    always 把命令前缀加入长期白名单。危险命令不走这里（永远确认）。"""
    cmd = str(command or "").strip()
    if not cmd or is_dangerous_command(cmd):
        return False
    data = _approvals_data()
    if scope == "always":
        items = data.get("allowlist") or []
        if cmd not in items:
            items.append(cmd)
        data["allowlist"] = items
    else:
        once = data.get("allow_once") or []
        once.append({"command": cmd, "ts": __import__("time").time()})
        data["allow_once"] = once[-100:]
    save_json(APPROVALS_FILE, data)
    return True


def consume_exec_allow_once(command):
    cmd = str(command or "").strip()
    data = _approvals_data()
    once = data.get("allow_once") or []
    for i, item in enumerate(once):
        if isinstance(item, dict) and item.get("command") == cmd:
            del once[i]
            data["allow_once"] = once
            save_json(APPROVALS_FILE, data)
            return True
    return False


def exec_approvals_status():
    data = _approvals_data()
    return {"allowlist": data.get("allowlist") or [],
            "allow_once_pending": len(data.get("allow_once") or [])}


# ---------- 出网域名 allowlist ----------
def egress_allowed(url, cfg=None):
    """egress_mode=allowlist 时只放行名单域名（含子域名/通配 *.example.com）。
    本机地址永远放行（本地服务/模型）。返回 (bool, 说明)。"""
    cfg = cfg if cfg is not None else load_config()
    if str(cfg.get("egress_mode") or "off").lower() != "allowlist":
        return True, ""
    from urllib.parse import urlparse
    host = (urlparse(str(url or "")).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True, ""
    for pattern in cfg.get("egress_allowlist") or []:
        pattern = str(pattern).strip().lower()
        if not pattern:
            continue
        if pattern.startswith("*."):
            if host == pattern[2:] or host.endswith(pattern[1:]):
                return True, ""
        elif host == pattern or host.endswith("." + pattern):
            return True, ""
    return False, ("出网策略拦截：域名 %s 不在 allowlist 里。"
                   "在设置里把域名加入 egress_allowlist，或把 egress_mode 改回 off。"
                   % (host or url))


TOOL_POLICY_FILE = DATA_DIR / "tool_policy.json"
TOOL_POLICY_VALUES = ("allow", "ask", "deny")


def load_tool_policy(agent_id=None):
    data = load_json(TOOL_POLICY_FILE, {})
    if not isinstance(data, dict):
        return {}
    if agent_id:
        agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
        tools = (agents.get(str(agent_id)) or {}).get("tools") \
            if isinstance(agents.get(str(agent_id)), dict) else {}
    else:
        tools = data.get("tools")
    if not isinstance(tools, dict):
        return {}
    return {str(k): v for k, v in tools.items()
            if v in TOOL_POLICY_VALUES}


def load_all_tool_policies():
    data = load_json(TOOL_POLICY_FILE, {})
    return data if isinstance(data, dict) else {}


def save_tool_policy(tools, agent_id=None):
    clean = {str(k): v for k, v in (tools or {}).items()
             if v in TOOL_POLICY_VALUES}
    data = load_all_tool_policies()
    if agent_id:
        agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
        agents[str(agent_id)] = {"tools": clean}
        data["agents"] = agents
    else:
        data["tools"] = clean
    save_json(TOOL_POLICY_FILE, data)
    return clean


def tool_policy_for(name, agent_id=None):
    """按工具策略过滤：agent 专属优先于全局；精确名优先于通配。"""
    if agent_id:
        policy = load_tool_policy(agent_id)
        if name in policy:
            return policy[name]
        best = None
        for pattern, value in policy.items():
            if pattern.endswith("*") and name.startswith(pattern[:-1]):
                if best is None or len(pattern) > len(best[0]):
                    best = (pattern, value)
        if best:
            return best[1]
    policy = load_tool_policy()
    if name in policy:
        return policy[name]
    best = None
    for pattern, value in policy.items():
        if pattern.endswith("*") and name.startswith(pattern[:-1]):
            if best is None or len(pattern) > len(best[0]):
                best = (pattern, value)
    return best[1] if best else None


import re as _re

# 危险命令清单：命中任何一条，无论确认策略如何都必须先问主人。
DANGEROUS_COMMAND_PATTERNS = [
    r"\bformat\s+[a-z]:", r"\bmkfs\b", r"\bdd\s+.*of=/dev/",
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\s+(/|~|\$home|[a-z]:\\?\s*$)",
    r"\b(del|erase|rd|rmdir)\b.*\s/[sq]\b.*(system32|windows|program files)",
    r"\b(remove-item|ri)\b.*(-recurse).*(system32|windows|program files|c:\\\\?\s*$)",
    r"\b(shutdown|restart-computer|stop-computer)\b",
    r"\breg\s+(delete|add)\b.*(hklm|hkey_local_machine)",
    r"\b(bcdedit|diskpart|vssadmin\s+delete|wbadmin\s+delete)\b",
    r"\b(net\s+user|net\s+localgroup)\b.*(/add|/delete)",
    r":\(\)\s*\{.*\};\s*:", r">\s*/dev/(sd|nvme|hd)",
    r"\bchmod\s+-r\s+777\s+/", r"\bchown\s+-r\b.*\s/\s*$",
    r"\b(cipher\s+/w|syskey)\b",
]


def is_dangerous_command(command):
    cmd = str(command or "").strip().lower()
    if not cmd:
        return False
    return any(_re.search(p, cmd) for p in DANGEROUS_COMMAND_PATTERNS)


def command_decision(command, cfg=None, agent_id=None):
    """返回 allow（直接执行）/ confirm（问你）/ deny（拒绝）。

    危险命令永远 confirm；其余按 command_confirm 配置
    （always 每次问 / dangerous 只有危险问 / never 不问），
    并兼容旧 exec-policy（deny 全拒、allowlist 只放行名单内）。
    """
    if tool_policy_for("run_command", agent_id) == "deny":
        return "deny"
    policy = load_policy()
    if policy == "deny":
        return "deny"
    cmd = str(command or "").strip()
    if is_dangerous_command(cmd):
        return "confirm"
    if consume_exec_allow_once(cmd):
        return "allow"
    explicit = tool_policy_for("run_command", agent_id)
    if explicit == "ask":
        return "confirm"
    if explicit == "allow":
        return "allow"
    for prefix in load_allowlist():
        if prefix and cmd.startswith(prefix):
            return "allow"
    if policy == "allowlist":
        return "deny"
    mode = command_confirm_mode(cfg)
    if mode in ("dangerous", "never"):
        return "allow"
    return "confirm"


# 需要主人点头的敏感桌面动作（command_confirm=always 时逐个确认）。
SENSITIVE_DESKTOP_TOOLS = {
    "mouse_click", "mouse_drag", "keyboard_type", "keyboard_hotkey",
    "open_app", "open_target", "visual_click", "focus_window",
    "clipboard_set", "set_volume",
    "set_brightness", "kill_process",
}


def tool_decision(name, args=None, cfg=None, agent_id=None):
    """某个工具这次调用要不要确认：allow / confirm / deny。

    优先级：工具策略 deny > 危险命令/永久删除永远 confirm >
    工具策略 ask/allow > 自由度默认。显式 allow 也不能绕过危险底线。
    """
    args = args or {}
    explicit = tool_policy_for(name, agent_id)
    if explicit == "deny":
        return "deny"
    if name == "run_command":
        return command_decision(args.get("command", ""), cfg, agent_id)
    if name == "delete_file" and args.get("permanent"):
        return "confirm"
    if explicit == "ask":
        return "confirm"
    if explicit == "allow":
        return "allow"
    if name == "delete_file":
        return "allow"
    if name in SENSITIVE_DESKTOP_TOOLS:
        if load_policy() == "deny":
            return "deny"
        return "confirm" if command_confirm_mode(cfg) == "always" else "allow"
    if name in ("browser_click", "browser_type"):
        return "allow" if freedom_mode(cfg) == "high" else "confirm"
    if name in ("self_update", "send_feishu", "send_channel",
                "spawn_subagent"):
        return "allow" if freedom_mode(cfg) == "high" else "confirm"
    return "allow"
