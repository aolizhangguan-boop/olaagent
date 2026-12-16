# olaagent 更新记录

## v3.1.0 全面完善版（通道/模型/更新/仪表盘/技能插件扩容）

- 通道做扎实：飞书（群 webhook 发送 + 事件回调接收 + 长连接说明）、
  Telegram（长轮询收发、/start 配对码、白名单拦截）、Discord webhook 发送
  （Bot Gateway 接收诚实标注预留）、企业微信/钉钉群 webhook 发送（钉钉支持加签）；
  `channels add` 中文交互向导（分步说明、掩码填凭证、测连接）、
  `channels doctor [--test]` 逐通道体检、`channels pair/test`；
  开通文档 docs/channels.md。
- 模型扩容到 13 家：DeepSeek/通义/Kimi/智谱/OpenAI/Claude/Gemini/OpenRouter/
  SiliconFlow/火山引擎/百度千帆/自定义/Ollama；`models scan` 真探测连通性；
  备用链真切换（主模型失败自动切 fallbacks，支持「服务商:模型」）、别名解析；
  用量价格表补齐新模型，仪表盘有每日用量序列。
- 真更新机制：`update status` 从 GitHub 仓库查新版并显示更新说明，
  `update --dry-run` 预览将覆盖/保留的文件，`update` 一键下载 zip 覆盖程序文件，
  配置/记忆/数据/技能一律保留；路径穿越防护。
- 仪表盘完善：技能/插件市场页（搜索/筛选/一键安装）、通道状态卡、心跳卡、
  浏览器自动化步骤直播区、用量图表（近 10 次柱状图+按模型占比），
  浅蓝猫头鹰风格，移动端可用；新增 /api/market、/api/market/install，
  /api/status 增加 channels_detail 与 heartbeat（双版一致）。
- 体验打磨：错误提示全中文人话（Key/余额/限流/网络/端口/通道都给解决步骤）、
  首次启动引导、doctor --fix 自动修非法配置并轮转日志、日志分级（OLA_LOG_LEVEL）
  与轮转（2MB×3）。
- 技能 24→30（新增小红书文案、简历优化、合同审阅要点、菜谱规划、面试模拟、
  读书笔记），插件 6→10（新增汇率换算、二维码生成、密码生成、文本统计），
  注册表同步。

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
