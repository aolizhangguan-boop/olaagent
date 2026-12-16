# -*- coding: utf-8 -*-
"""配置向导：选大脑服务商 / 模型 / Key / 通道 / 版本通道 / 名字。"""
import urllib.error
import urllib.request

from ..core.config import (CHANNELS, PROVIDERS, VERSION, VERSION_CHANNELS,
                           channel_label, ensure_dirs, load_config,
                           save_config)
from .prompts import _ask, _ask_secret, _choose


def test_connection(cfg):
    """向大脑接口发一个轻量请求验证地址与 Key，返回 (成功, 中文说明)。"""
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base:
        return False, "接口地址是空的"
    url = base + "/models"
    headers = {}
    if cfg.get("api_key"):
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read(200)
        return True, "连接成功，Key 可以用"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "服务器拒绝了（%d），Key 可能不对或没粘贴完整" % e.code
        return False, "服务器返回 %d" % e.code
    except Exception as e:
        return False, "连不上（%s），检查网络或接口地址" % e


def cmd_setup():
    ensure_dirs()
    cfg = load_config()
    print("=" * 52)
    print("  olaagent 配置向导")
    print("  一步步来，每步输入数字回车就行，输错可以重选。")
    print("=" * 52)

    # 第 1 步：大脑服务商
    labels = [p["label"] + ("（本地运行，不要 Key）" if not p["need_key"] else "")
              for p in PROVIDERS]
    default = [p["id"] for p in PROVIDERS].index(cfg.get("provider", "deepseek")) + 1
    prov = PROVIDERS[_choose("\n第 1 步：选大脑服务商", labels, default)]
    cfg["provider"] = prov["id"]
    if prov["id"] == "custom":
        while True:
            base = _ask("  输入接口地址（如 https://api.example.com/v1）：")
            if base:
                cfg["base_url"] = base.rstrip("/")
                break
            print("  接口地址不能为空，再输一次。")
    else:
        cfg["base_url"] = prov["base_url"]
    print("  已选：%s（接口 %s）" % (prov["label"], cfg["base_url"]))

    # 第 2 步：模型
    if prov["models"]:
        labels = list(prov["models"]) + ["自定义输入模型名"]
        idx = _choose("\n第 2 步：选模型", labels, 1)
        if idx < len(prov["models"]):
            cfg["model"] = prov["models"][idx]
        else:
            while True:
                model = _ask("  输入模型名：")
                if model:
                    cfg["model"] = model
                    break
                print("  模型名不能为空，再输一次。")
    else:
        while True:
            model = _ask("\n第 2 步：输入模型名：")
            if model:
                cfg["model"] = model
                break
            print("  模型名不能为空，再输一次。")
    print("  已选模型：%s" % cfg["model"])

    # 第 3 步：API Key
    if prov["need_key"]:
        hint = "（回车保留已保存的 Key）" if cfg.get("api_key") else ""
        key = _ask_secret("\n第 3 步：粘贴 API Key%s（输入时不显示，正常现象）：" % hint)
        if key:
            cfg["api_key"] = key
        if cfg.get("api_key"):
            yn = _ask("  现在测试一下连接吗？(y/N)：").lower()
            if yn in ("y", "yes"):
                ok, msg = test_connection(cfg)
                print("  测试结果：%s" % msg)
                if not ok:
                    print("  没关系，先保存下来，之后运行 olaagent setup 可以重填，"
                          "或 olaagent doctor --net 再检查。")
        else:
            print("  这次没填 Key，先保存其他设置，之后运行 olaagent setup 补填。")
    else:
        print("\n第 3 步：%s 在本机运行，不需要 Key，跳过。" % prov["label"])
        print("  提醒：先装好并启动 Ollama，再拉取模型，如 ollama pull %s" % cfg["model"])

    # 第 4 步：通道（可多选）
    print("\n第 4 步：选通道（可以多选，用逗号隔开，如 1,2；回车默认 1,2）")
    for i, ch in enumerate(CHANNELS, 1):
        print("  %d. %s" % (i, ch["label"]))
    while True:
        raw = _ask("请输入数字（回车选 1,2）：")
        if raw == "":
            picked = [0, 1]
            break
        parts = [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
        if parts and all(x.isdigit() and 1 <= int(x) <= len(CHANNELS) for x in parts):
            picked = sorted({int(x) - 1 for x in parts})
            break
        print("  没看懂，请输入 1 到 %d 的数字，多选用逗号隔开。" % len(CHANNELS))
    cfg["channels"] = [CHANNELS[i]["id"] for i in picked]
    cfg["channel"] = cfg["channels"][0]
    if "feishu_webhook" in cfg["channels"]:
        hook = _ask("  粘贴飞书群 webhook 地址（回车保留已有/跳过）：")
        if hook:
            cfg["feishu_webhook"] = hook
    if "feishu_bot" in cfg["channels"]:
        app_id = _ask("  飞书机器人 App ID（回车保留已有/跳过）：")
        if app_id:
            cfg["feishu_app_id"] = app_id
        secret = _ask_secret("  飞书机器人 App Secret（输入不显示，回车保留已有/跳过）：")
        if secret:
            cfg["feishu_app_secret"] = secret
        print("  说明：凭证先存本机；你在飞书发消息让 ola 干活的接收功能二期开通，"
              "现在飞书群发消息可用 webhook 通道。")
    print("  已选通道：%s" % "、".join(channel_label(c) for c in cfg["channels"]))

    # 第 5 步：版本通道
    default = [v["id"] for v in VERSION_CHANNELS].index(cfg.get("version_channel", "stable")) + 1
    vc = VERSION_CHANNELS[_choose("\n第 5 步：选版本通道",
                                  [v["label"] for v in VERSION_CHANNELS], default)]
    cfg["version_channel"] = vc["id"]

    # 第 6 步：名字
    name = _ask("\n第 6 步：智能体的名字（回车就叫 %s）：" % (cfg.get("name") or "ola"))
    if name:
        cfg["name"] = name[:40]

    save_config(cfg)
    print("\n" + "=" * 52)
    print("  配置好了！摘要：")
    print("    名字：%s" % cfg["name"])
    print("    大脑：%s · 模型 %s" % (prov["label"], cfg["model"]))
    print("    通道：%s" % "、".join(channel_label(c) for c in cfg["channels"]))
    print("    版本通道：%s（当前版本 v%s）" % (vc["label"].split("（")[0], VERSION))
    print("  下一步：")
    print("    olaagent start   打开聊天窗口")
    print("    olaagent chat    在终端里聊天")
    print("    olaagent doctor  检查一切是否正常")
    print("=" * 52)
    return 0
