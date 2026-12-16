# olaagent 更新记录

## v3.0.0 公开发布版（双运行时 + 三窗口 + 命令全集 + MCP）

- Python + Node.js 双运行时：纯标准库零依赖，共用同一份配置/记忆/数据，
  bin 垫片自动选择，OLA_RUNTIME 可强制；安装器自适应（无 Python 走 Node，
  两者都没有时 Windows 自动下载 Python 嵌入版或中文引导）。
- 三个窗口：终端聊天（chat）、网页仪表盘（dashboard/start，含状态概览
  /api/status）、Windows 桌面端（desktop/ Electron，猫头鹰图标/托盘）。
- 命令体系补全：60 个顶层命令 + 149 个子命令/选项（gateway 服务管理、
  channels/devices、models/agents、memory/sessions、cron/hooks/webhooks、
  skills/plugins、security/approvals/sandbox/secrets 等），双版一致，
  见 COMMANDS.md 的 10 轮对齐对比。
- MCP 双向接入：客户端（stdio/HTTP，外部工具注册进大脑工具表）与
  服务端（mcp serve 暴露自身工具）。
- 12 项能力补齐：飞书事件接收+Telegram 长轮询（Discord/WhatsApp/微信
  插件式预留）、可视化浏览器自动化（CDP+Agent 光标+敏感确认）、开机自启、
  用量统计、语音（浏览器识别/朗读+Whisper 兼容 STT）、看图（多模态）、
  多智能体隔离、主动心跳、技能/插件市场（GitHub/npm）、
  winget/Scoop/Homebrew/Docker 发布清单、桌面端打包配置完善。
- 公开发布清理：通用模板（owner/memory/identity/abilities 示例）、
  LICENSE（MIT）、CONTRIBUTING、SECURITY、安全默认（只监听 127.0.0.1、
  命令默认确认、Key 掩码、.gitignore 排除用户数据）。

## v3.0.0（大工程版）

- 从单文件重构成多模块包：core（配置/大脑/循环/会话）、channels（网页窗口/
  终端/飞书）、tools（文件/命令/网页/记忆/提醒/时间/飞书发送）、memory（长期
  记忆）、abilities（本事加载）、scheduler（定时提醒）、cli（向导与命令）、
  ui（网页界面），每层只管自己的事，方便自己看懂和扩展。
- 新增 ARCHITECTURE.md 架构说明：每层干什么、数据怎么流、怎么加新通道/
  新工具/新本事。
- 新增 VERSION 文件与 CHANGELOG.md；测试随包放在 tests/。
- 网页界面抽成 ui/index.html，改长相不用动程序代码。
- 行为与 v2 完全一致：终端安装、配置向导选服务商/模型/Key/通道/版本通道、
  chat/start/setup/doctor/models/channels/config/update/version、工具确认、
  文件沙箱、提醒、飞书群发消息，全部保留；用户数据文件位置不变，
  升级安装不丢配置和记忆。原 47 项测试全过。

## v2.0.0（终端安装版）

- 终端安装：装到 %LOCALAPPDATA%\olaagent，生成 olaagent 命令加入 PATH，
  桌面快捷方式，装完自动进配置向导；支持卸载（可选保留记忆）。
- 配置向导选大脑服务商（DeepSeek/通义/Kimi/智谱/自定义/Ollama）、模型、
  Key（掩码输入、可当场测连接）、通道、版本通道（稳定版/尝鲜版）、名字。
- 终端命令：chat/start/setup/config/models/channels/doctor/update/version/help。
- 终端聊天与网页窗口共用同一大脑、工具和记忆。

## v1.0.0（第一版）

- 属于自己的智能体诞生：DeepSeek 大脑、浅蓝网页窗口、长期记忆、本事文件夹、
  文件沙箱、命令执行前弹窗确认、抓网页、定时提醒、飞书群发消息。
