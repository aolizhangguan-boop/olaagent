# -*- coding: utf-8 -*-
"""Secrets 保险箱：凭证加密存 data/vault.json，配置里只放引用。

用法：olaagent secrets vault set mykey（掩码录入）后，
config 里写 secret://mykey，运行时才解密使用，明文不落 config。
"""
import re
import time

from .config import (DATA_DIR, LOCK, decrypt_secret, encrypt_secret,
                     is_encrypted_secret, is_legacy_secret, load_json,
                     mask_secret, save_json)

VAULT_FILE = DATA_DIR / "vault.json"
_REF_RE = re.compile(r"^secret://([A-Za-z0-9_.-]{1,80})$")


def is_secret_ref(value):
    return bool(_REF_RE.match(str(value or "").strip()))


def secret_ref_name(value):
    m = _REF_RE.match(str(value or "").strip())
    return m.group(1) if m else ""


def _load_vault():
    data = load_json(VAULT_FILE, {"secrets": {}})
    if not isinstance(data, dict) or not isinstance(data.get("secrets"), dict):
        return {"secrets": {}}
    return data


def vault_set(name, value):
    name = str(name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name):
        raise ValueError("保险箱名字只能用字母/数字/._-，最长 80")
    if not str(value or ""):
        raise ValueError("凭证不能为空")
    with LOCK:
        data = _load_vault()
        data["secrets"][name] = {
            "value": encrypt_secret(str(value)),
            "updated_at": time.time(),
        }
        save_json(VAULT_FILE, data)
    return {"name": name, "ref": "secret://" + name,
            "masked": mask_secret(str(value))}


def vault_get(name):
    item = _load_vault()["secrets"].get(str(name or ""))
    if not item:
        return ""
    value = item.get("value", "") if isinstance(item, dict) else str(item)
    plain = decrypt_secret(value) if is_encrypted_secret(value) else value
    if plain and is_legacy_secret(value):
        # 旧 enc:v1 解开后迁移成 enc:v2，之后重启恒定可解。
        try:
            with LOCK:
                data = _load_vault()
                entry = data["secrets"].get(str(name or ""))
                if isinstance(entry, dict):
                    entry["value"] = encrypt_secret(plain)
                    save_json(VAULT_FILE, data)
        except Exception:
            pass
    return plain


def resolve_secret_ref(value):
    name = secret_ref_name(value)
    return vault_get(name) if name else value


def vault_list():
    out = []
    for name, item in sorted(_load_vault()["secrets"].items()):
        plain = vault_get(name)
        out.append({"name": name, "ref": "secret://" + name,
                    "masked": mask_secret(plain),
                    "updated_at": item.get("updated_at", 0)
                    if isinstance(item, dict) else 0})
    return out


def vault_remove(name):
    with LOCK:
        data = _load_vault()
        existed = data["secrets"].pop(str(name or ""), None) is not None
        save_json(VAULT_FILE, data)
        return existed


def vault_status():
    items = vault_list()
    return {"count": len(items), "secrets": items,
            "file": str(VAULT_FILE)}
