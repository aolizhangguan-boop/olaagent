# -*- coding: utf-8 -*-
"""飞书发送工具：往飞书群 webhook 发一句话。"""
import json
import urllib.request


def tool_send_feishu(args, cfg):
    webhook = cfg.get("feishu_webhook", "")
    if not webhook:
        return "还没有设置飞书群 webhook，请先在设置页填写。"
    payload = json.dumps(
        {"msg_type": "text", "content": {"text": str(args.get("text", ""))}},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook, data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        return "已发送到飞书群。返回：%s" % body[:500]
    except Exception as e:
        return "发送飞书失败：%s" % e
