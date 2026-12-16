# -*- coding: utf-8 -*-
"""IP查询插件。需要联网。"""
TOOLS = [
    {
        "name": "ip_lookup",
        "description": "查询 IP 归属地，不填则查本机出口 IP",
        "parameters": {
            "type": "object",
            "properties": {
                "ip": {
                    "type": "string",
                    "description": "可选，要查的 IP 或域名，如 8.8.8.8；不填查自己"
                }
            },
            "required": []
        }
    }
]
import json
import urllib.parse
import urllib.request


def call_tool(name, args, ctx):
    args = args or {}
    if name != "ip_lookup":
        return "未知工具：%s" % name
    ip = str(args.get("ip", "")).strip()
    url = ("http://ip-api.com/json/%s?lang=zh-CN&fields=status,message,country,"
           "regionName,city,zip,lat,lon,timezone,isp,org,as,query"
           % urllib.parse.quote(ip))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return "IP 查询失败（需要联网，可能是网络问题）：%s" % e
    if data.get("status") != "success":
        return "查不到这个 IP「%s」：%s" % (ip or "本机", data.get("message", "未知原因"))
    lines = ["IP：%s" % data.get("query", ip),
             "归属地：%s %s %s %s" % (data.get("country", ""), data.get("regionName", ""),
                                  data.get("city", ""), data.get("zip", "")),
             "运营商：%s%s" % (data.get("isp", ""),
                            ("（%s）" % data["org"]) if data.get("org") and
                            data["org"] != data.get("isp") else ""),
             "时区：%s，经纬度：%s, %s" % (data.get("timezone", ""),
                                     data.get("lat", "?"), data.get("lon", "?"))]
    return "\n".join(x.strip() for x in lines)
