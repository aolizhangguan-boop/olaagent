# -*- coding: utf-8 -*-
"""中文人话错误提示：把技术错误翻译成「出了什么事 + 怎么解决」。"""


def friendly_http(code, what="大脑接口"):
    if code in (401, 403):
        return ("%s拒绝了请求（%d）：多半是 Key 不对或没粘贴完整。"
                "解决：运行 olaagent setup 重新粘贴 Key，注意不要带空格和引号；"
                "通道凭证不对时运行 olaagent channels doctor 看是哪一项。" % (what, code))
    if code == 402:
        return "%s账户余额不足（402）。解决：去服务商后台充值，或换一个服务商：olaagent setup。" % what
    if code == 404:
        return ("%s找不到这个地址或模型（404）。解决：检查模型名拼写（olaagent models 看清单），"
                "或接口地址是否正确（olaagent config 看 base_url）。" % what)
    if code == 429:
        return ("%s请求太频繁被限流了（429）。解决：等一分钟再试；"
                "经常出现就给它配个备用模型：olaagent models fallbacks add <模型名>。" % what)
    if code >= 500:
        return ("%s那边出问题了（%d），不是你的错。解决：稍后再试，"
                "或配备用模型自动切换：olaagent models fallbacks add <模型名>。" % (what, code))
    return "%s返回错误 %d。解决：运行 olaagent doctor --net 自检，按提示处理。" % (what, code)


def friendly_network(reason, what="大脑接口"):
    text = str(reason or "")
    if "timed out" in text.lower() or "timeout" in text.lower():
        return ("连%s超时了。解决：检查电脑能不能上网；国内网络连国外服务商可能慢，"
                "可换国内服务商（DeepSeek/通义/Kimi）：olaagent setup。" % what)
    if "Name or service not known" in text or "getaddrinfo" in text or "nodename" in text:
        return ("找不到%s的地址（域名解析失败）。解决：检查网络和 DNS，"
                "再确认接口地址没写错：olaagent config。" % what)
    if "Connection refused" in text or "Errno 111" in text or "10061" in text:
        return ("连不上%s（对方没开门）。如果是 Ollama 本地模型，先启动 Ollama 再试；"
                "如果是本地服务端口，运行 olaagent gateway status 看服务在不在。" % what)
    return ("连不上%s（%s）。解决：先确认电脑能上网，再运行 olaagent doctor --net 自检。" % (what, text))


def friendly_port(port):
    return ("本地端口 %d 被占用了。解决：先看是不是 ola 已经在运行（olaagent gateway status）；"
            "是就直接用仪表盘，不是就关掉占端口的程序，或换端口启动："
            "PowerShell 里 $env:OLA_PORT=8766; olaagent start。" % port)


def friendly_channel(channel_label, reason):
    return ("%s通道出错：%s。解决：运行 olaagent channels doctor 逐项体检，"
            "凭证问题运行 olaagent channels add 重新配置，开通步骤见 docs/channels.md。"
            % (channel_label, reason))
