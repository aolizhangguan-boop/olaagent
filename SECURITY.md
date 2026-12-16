# 安全说明

## 安全默认

- 本地服务只监听 `127.0.0.1`，不对外暴露
- 运行电脑命令默认要用户确认（`olaagent exec-policy` 可改策略，`olaagent approvals` 管理白名单）
- 文件工具被沙箱限制在 `workspace/` 目录内，越界读写会被拒绝
- API Key 只存在本机 `config.json`，界面与日志只显示掩码，日志不记录 Key
- `.gitignore` 已排除 config.json、data/、记忆等用户数据，请勿把它们提交到仓库

## 报告漏洞

发现安全问题，请不要在公开 Issue 里贴出密钥或利用细节；
请通过 GitHub 仓库的 Security 页私下报告，或联系仓库维护者。
