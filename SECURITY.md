# 安全说明

## 安全默认与边界

- 本地服务只监听 `127.0.0.1`，不对外暴露；飞书事件回调、入站 webhook
  如需公网访问，请设置 Verification Token / webhook token 并使用内网穿透。
- 默认自由度 high：可全盘操作文件、运行普通命令和桌面动作；中/低自由
  可收紧到用户目录或 workspace，并要求敏感操作先确认。
- 安全底线任何档位都保留：危险命令与永久删除永远确认，系统关键目录
  写入拦截，删除默认进回收站，全部电脑操作留痕。
- 工具可按 allow/ask/deny 单独审批（`olaagent approvals tools`），
  deny 工具不会出现在大脑工具表；显式 allow 不能绕过危险底线。
- API Key 等凭证只存在本机 `config.json`，用本机密钥派生加密保存；
  界面与日志只显示掩码，日志不记录凭证。加密防的是配置文件单独泄露，
  本机已登录用户仍可通过程序使用凭证，不是硬件级密钥库。
- `olaagent security audit` 可检查加密、工具策略、通道白名单、
  webhook token、自动化与监听范围。
- `.gitignore` 已排除 config.json、data/、记忆等用户数据，请勿把它们提交到仓库。

## 报告漏洞

发现安全问题，请不要在公开 Issue 里贴出密钥或利用细节；
请通过 GitHub 仓库的 Security 页私下报告，或联系仓库维护者。
