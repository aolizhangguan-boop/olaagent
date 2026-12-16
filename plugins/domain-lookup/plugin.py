# -*- coding: utf-8 -*-
"""域名查询插件。需要联网。"""
TOOLS = [
    {
        "name": "domain_lookup",
        "description": "查询域名的 DNS 解析记录",
        "parameters": {
            "type": "object",
            "properties": {
                "domain": {
                    "type": "string",
                    "description": "域名，如 example.com"
                }
            },
            "required": [
                "domain"
            ]
        }
    }
]
import random
import socket
import struct

_QTYPES = {"A": 1, "NS": 2, "CNAME": 5, "MX": 15, "TXT": 16, "AAAA": 28}
_FALLBACK_SERVERS = ["223.5.5.5", "8.8.8.8", "114.114.114.114"]


def _servers():
    """优先用系统 DNS（/etc/resolv.conf），再试公共 DNS。"""
    servers = []
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver" \
                        and ":" not in parts[1]:  # 只用 IPv4 服务器
                    servers.append(parts[1])
    except Exception:
        pass
    for s in _FALLBACK_SERVERS:
        if s not in servers:
            servers.append(s)
    return servers


def _encode_name(name):
    out = b""
    for label in name.rstrip(".").split("."):
        out += bytes([len(label)]) + label.encode("idna")
    return out + b"\x00"


def _decode_name(data, off):
    labels, jumped, end = [], False, off
    while True:
        length = data[off]
        if length == 0:
            off += 1
            if not jumped:
                end = off
            break
        if length & 0xC0 == 0xC0:
            pointer = struct.unpack(">H", data[off:off + 2])[0] & 0x3FFF
            if not jumped:
                end = off + 2
            off, jumped = pointer, True
            continue
        labels.append(data[off + 1:off + 1 + length].decode("utf-8", "replace"))
        off += 1 + length
    return ".".join(labels), end


def _query(server, domain, qtype):
    tid = random.randint(0, 65535)
    packet = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) \
        + _encode_name(domain) + struct.pack(">HH", _QTYPES[qtype], 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    try:
        sock.sendto(packet, (server, 53))
        data, _ = sock.recvfrom(4096)
    finally:
        sock.close()
    qd, an = struct.unpack(">HH", data[4:8])
    off = 12
    for _ in range(qd):
        _, off = _decode_name(data, off)
        off += 4
    results = []
    for _ in range(an):
        _, off = _decode_name(data, off)
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[off:off + 10])
        off += 10
        rdata = data[off:off + rdlen]
        try:
            if rtype == 1 and rdlen == 4:
                results.append(socket.inet_ntoa(rdata))
            elif rtype == 28 and rdlen == 16:
                results.append(socket.inet_ntop(socket.AF_INET6, rdata))
            elif rtype in (2, 5):
                results.append(_decode_name(data, off)[0])
            elif rtype == 15:
                pref = struct.unpack(">H", rdata[:2])[0]
                results.append("%s（优先级 %d）" % (_decode_name(data, off + 2)[0], pref))
            elif rtype == 16:
                txt, i = [], 0
                while i < rdlen:
                    ln = rdata[i]
                    txt.append(rdata[i + 1:i + 1 + ln].decode("utf-8", "replace"))
                    i += 1 + ln
                results.append("".join(txt))
        except Exception:
            pass
        off += rdlen
    return results


def _addrinfo_fallback(domain, found):
    """UDP 直连 DNS 不通时（如代理环境），用系统解析补 A/AAAA。"""
    try:
        infos = socket.getaddrinfo(domain, None)
    except Exception:
        return
    for family, _type, _proto, _canon, sockaddr in infos:
        ip = sockaddr[0]
        key = "A" if family == socket.AF_INET else \
            "AAAA" if family == socket.AF_INET6 else None
        if key and ip not in found.get(key, []):
            found.setdefault(key, []).append(ip)


def call_tool(name, args, ctx):
    args = args or {}
    if name != "domain_lookup":
        return "未知工具：%s" % name
    domain = str(args.get("domain", "")).strip().lower()
    for prefix in ("https://", "http://"):
        if domain.startswith(prefix):
            domain = domain[len(prefix):]
    domain = domain.split("/")[0].strip(".")
    if not domain or "." not in domain:
        return "请给我要查的域名，如 example.com。"
    found = {}
    servers = _servers()
    for qtype in ("A", "AAAA", "CNAME", "MX", "NS", "TXT"):
        for server in servers:
            try:
                records = _query(server, domain, qtype)
            except Exception:
                continue
            if records:
                found[qtype] = records
            break
    if "A" not in found and "AAAA" not in found:
        _addrinfo_fallback(domain, found)
    if not found:
        return ("没查到 %s 的 DNS 记录（域名可能不存在，或当前网络无法访问 DNS，"
                "本工具需网络）。" % domain)
    lines = ["域名 %s 的 DNS 记录：" % domain]
    for qtype in ("A", "AAAA", "CNAME", "MX", "NS", "TXT"):
        if found.get(qtype):
            lines.append("%s：%s" % (qtype, "；".join(found[qtype])))
    return "\n".join(lines)
