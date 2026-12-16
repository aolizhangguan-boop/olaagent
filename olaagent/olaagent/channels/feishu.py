# -*- coding: utf-8 -*-
"""飞书通道：现在支持往飞书群发消息（webhook）；
在飞书里发消息让 ola 干活（接收）是二期，凭证已可先存本机。
"""
from ..tools.feishu import tool_send_feishu

__all__ = ["tool_send_feishu", "feishu_status"]


def feishu_status(cfg):
    """返回飞书通道开通状态的中文说明。"""
    parts = []
    parts.append("群发消息：" + ("已填 webhook，可以发" if cfg.get("feishu_webhook")
                                  else "还没填 webhook 地址"))
    parts.append("接收消息：" + ("凭证已存本机，二期开通" if cfg.get("feishu_app_id")
                                  else "还没填 App ID/Secret，二期开通"))
    return "；".join(parts)


