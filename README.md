# olaagent

属于你自己的智能体：能聊天、能记事、能读写文件、能抓网页、能运行电脑命令干活
（危险动作先请你确认）、能到点提醒、能接 MCP 工具。浅蓝色猫头鹰是它的样子。

- **双运行时**：Python 3.8+ 或 Node.js 16+，有哪个用哪个；两个版本共用同一份
  配置和记忆，随时互换不丢数据。零第三方依赖。
- **三个窗口**：终端聊天、网页仪表盘、Windows 桌面端。
- **完整命令体系**：62 个顶层命令 + 160 个子命令，见 [COMMANDS.md](COMMANDS.md)。

### 和同类智能体比，olaagent 强在哪

- **双运行时**：Python 和 Node 有哪个用哪个、共用一份数据；同类多半只有
  一种运行时，装不上就用不了。
- **全中文**：配置向导、报错、文档全中文人话，错误直接告诉你怎么修。
- **自主学习**：自己记经验、自己总结技能（待你批准）、记住你的纠正、
  整理记忆提炼画像、检查升级；全部可见可撤销。
- **模型接得多**：51 家服务商预设，国内 16 家 + 国际 25 家 + 本地 6 家 +
  云平台，Claude/Gemini 原生协议，向导输关键词就能搜。
- **国内通道开箱**：飞书、企业微信、钉钉、Telegram 中文向导一步步开通。
- **看得见的浏览器自动化**：Agent 小鼠标在页面上移动点击，你能全程盯着、
  随时暂停，敏感按钮先问你。
- **内置生态**：106 个技能 + 30 个插件开箱即用，不用先去市场淘。
- **日期版本号**：月.日.0.当天第几版（如 12.16.0.1），一眼知道新旧。
逐项对比审计见 [docs/AUDIT.md](docs/AUDIT.md)。

## 安装（选一种就行）

| 方式 | 命令 | 适合谁 |
|---|---|---|
| Windows PowerShell 一行 | `irm https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.ps1 \| iex` | Windows 用户（推荐） |
| npm 全局安装 | `npm install -g github:aolizhangguan-boop/olaagent` 然后 `olaagent setup` | 有 Node 的电脑 |
| npx 先试一下 | `npx github:aolizhangguan-boop/olaagent setup` | 不想全局安装 |
| macOS / Linux 一行 | `curl -fsSL https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.sh \| bash` | macOS / Linux 用户 |
| git clone + Python | 见下方 | 想看源码/自己改 |
| git clone + Node | 见下方 | 只有 Node、想看源码 |
| zip 手动安装 | 下载仓库 zip 解压，先运行 `python scripts/restore-assets.py` 还原图标和启动文件，再进 `olaagent/` 文件夹双击 `安装.bat`（Windows） | 不想用命令行下载 |

### git clone + Python

```bash
git clone https://github.com/aolizhangguan-boop/olaagent.git
cd olaagent
python scripts/restore-assets.py
cd olaagent
python agent.py setup
```

### git clone + Node

```bash
git clone https://github.com/aolizhangguan-boop/olaagent.git
cd olaagent
node bin/olaagent.js setup
```

### 运行时怎么选（不用你操心）

- 电脑上有 Python → 用 Python 版；只有 Node → 用 Node 版；两个都有优先 Python。
- 想强制：`OLA_RUNTIME=node olaagent chat` 或 `OLA_RUNTIME=python olaagent chat`。
- 两个都没有：Windows 安装器会自动尝试下载 Python 嵌入版，失败时中文分步引导
  你装 Python 或 Node（二选一）；macOS/Linux 安装器会中文引导安装。
- 两个版本共用同一份数据：`config.json` / `identity.md` / `owner.md` /
  `memory.md` / `abilities/` / `workspace/` / `data/`，换运行时记忆不丢。

安装时跟着中文向导选：大脑服务商（**51 家预设**：国内 DeepSeek / 通义千问 /
Kimi / 智谱 / 硅基流动 / 火山 / 百度 / 腾讯混元 / 讯飞星火 / MiniMax 等 16 家，
国际 OpenAI / Claude / Gemini / Grok / Groq / Mistral / OpenRouter 等 25 家，
本地 Ollama / LM Studio / vLLM 等 6 家，云平台 Azure / Bedrock / Vertex，
外加任意 OpenAI 兼容自定义；向导里输入关键词即可搜索，完整名单和
申请 Key 地址见 [docs/providers.md](docs/providers.md)）→ 模型 → API Key
（掩码输入，只存本机；本地模型可免 Key）→
通道（网页窗口 / 终端聊天 / 飞书 / Telegram / Discord / 企业微信 / 钉钉）→
稳定版或尝鲜版 → 名字。主模型出问题时自动切备用模型：
`olaagent models fallbacks add qwen:qwen-plus`（支持跨服务商备用，
自动用对应环境变量里的 Key）。Claude 与 Gemini 走各自原生协议，
其余走 OpenAI 兼容协议。

**版本号按日期命名**：月.日.0.当天第几版（如 `12.16.0.1` 是 12 月 16 日
当天第 1 版）；更新检查兼容旧 3.x 版本号。

**自主学习**：它会自己记经验（任务后自动复盘）、自己总结技能（重复流程
沉淀成新技能，待你批准才生效）、记住你的纠正、定期整理记忆提炼画像、
检查新版本一键升级（升级前自动备份）。所有学习成果在仪表盘「学习」页
和 `olaagent learn review` 里可见、可撤销，也可 `olaagent learn off`
关掉。详见 [docs/self-learning.md](docs/self-learning.md)。

## 三个窗口

### 1. 终端聊天窗口

```bash
olaagent chat        # 也可以 olaagent tui / olaagent terminal
```

在终端里直接聊天、让它干活；运行电脑命令前会问你 y/n。

### 2. 网页仪表盘窗口

```bash
olaagent dashboard   # 确保服务在运行并打开仪表盘（--no-open 只启动不打开）
olaagent start       # 前台启动服务并打开仪表盘
```

仪表盘地址 http://127.0.0.1:8765 —— 不只是聊天，还有状态概览：当前模型/
服务商/通道/版本、记忆条数、本事列表、提醒列表、会话数、健康状态。
后台服务管理：`olaagent gateway start|stop|status|restart`，看日志 `olaagent logs`。

### 3. Windows 桌面端

`desktop/` 里是 Electron 桌面应用：猫头鹰图标、托盘菜单、关窗最小化到托盘，
启动时自动拉起本地服务并打开仪表盘，自动找 Python/Node 运行时。

```bash
cd desktop
npm install
npm start            # 直接运行桌面端
npm run dist:win     # 打包 Windows 安装包（NSIS + portable exe）
```

发布后也可以直接下载打包好的 exe 安装（见仓库 Releases）。
说明：桌面端打包需在 Windows 上执行 electron-builder，本仓库未预打包 exe。

## 常用命令

```bash
olaagent onboard     # 配置向导（同 setup / configure）
olaagent chat        # 终端聊天
olaagent dashboard   # 网页仪表盘
olaagent gateway start   # 后台启动服务
olaagent status      # 总览：版本/运行时/服务/模型/通道
olaagent doctor      # 自检哪里没配好（--fix 自动修）
olaagent agent -m "帮我写个本周计划"   # 一句话执行
olaagent cron add --every 60 --text 喝水   # 定时任务
olaagent skills list # 本事列表
olaagent help        # 全部命令（完整表见 COMMANDS.md）
```

## 技能与插件（市场）

内置市场：**106 个技能**（办公/学习/生活/创作/技术/商业/效率等类别铺满：
周报、会议纪要、邮件、PPT 大纲、英语陪练、读书笔记、菜谱、健身、旅行、
小红书文案、短视频脚本、代码审查、调试、Git、Docker、市场分析、SEO、
时间管理、决策分析……每个都有触发场景、具体步骤和示例）和
**30 个插件**（天气、计算器、待办、笔记、番茄钟、单位/汇率换算、二维码、
密码、文本统计、日历提醒、倒数日、抽奖、骰子、IP/域名查询、网页标题、
RSS、Markdown 转 HTML、JSON 格式化、Base64、颜色转换、BMI、房贷、个税、
油耗、世界时钟、节假日、成语、名言；双语言真可运行，需网络的已标注）。
仪表盘「市场」页也能搜索一键安装。

```bash
olaagent skills library        # 看技能市场
olaagent skills search 英语     # 搜技能
olaagent skills install 英语陪练 # 装技能（下次对话自动生效）
olaagent plugins search        # 看插件市场
olaagent plugins install weather  # 装插件（工具注册给大脑，聊天里直接用）
olaagent plugins tools         # 看插件给大脑加了哪些工具
olaagent plugins doctor        # 检查插件是否正常加载
```

- 技能是一份 Markdown 说明书，装进 `abilities/`；插件是代码
  （Python + Node 双入口），装进 `workspace/plugins/`，开启后工具进大脑工具表。
- 安装离线优先：本地技能库直接复制，没有才从 GitHub 下载。
- 自己写技能/插件、投稿进市场：见
  [docs/skills-and-plugins.md](docs/skills-and-plugins.md)。
  `olaagent plugins init 我的插件` 一键生成可运行脚手架。

## 通道（在飞书/Telegram/群里跟它说话）

```bash
olaagent channels add              # 中文向导：选通道→看开通说明→填凭证→测连接
olaagent channels doctor --test    # 逐通道体检并真发测试消息
olaagent channels pair telegram <配对码>  # 批准 Telegram 配对（白名单）
olaagent message send "你好" --channel dingtalk  # 往群里发一条
```

支持：飞书群 webhook 发送、飞书机器人事件回调接收+回复、Telegram 长轮询
收发（/start 配对码+白名单）、Discord webhook 发送、企业微信/钉钉群 webhook
发送（钉钉支持加签）。每个通道怎么开通（分步说明）见
[docs/channels.md](docs/channels.md)。

## 更新

```bash
olaagent update status    # 从 GitHub 查新版并看更新说明
olaagent update --dry-run # 预览将覆盖/保留哪些文件，不真改
olaagent update           # 一键更新：覆盖程序文件，配置/记忆/数据保留原样
```

## MCP（接入外部工具，也能被外部接入）

```bash
# 接入一个外部 MCP 服务器（stdio 或 HTTP），它的工具会被大脑直接调用
olaagent mcp add 文件系统 npx -y @modelcontextprotocol/server-filesystem ~/Documents
olaagent mcp add 远程服务 --url https://example.com/mcp
olaagent mcp tools   # 看有哪些 MCP 工具
olaagent mcp call 文件系统 read_file '{"path":"a.txt"}'

# 把 olaagent 自己的工具暴露给外部 MCP 客户端
olaagent mcp serve
```

## 数据与安全

- API Key 只存在你自己电脑的 `config.json` 里，界面和日志只显示掩码，不上传。
- 本地服务只监听 `127.0.0.1`；文件工具被沙箱限制在 `workspace/`；
  运行命令默认要你确认（`olaagent exec-policy` / `olaagent approvals` 可调）。
- 长期记忆在 `memory.md`，性格在 `identity.md`，你的资料在 `owner.md`，
  本事在 `abilities/` 文件夹——放一个 .md 说明文件进去就多一个本事
  （或用 `olaagent skills install` 从内置库装）。
- 备份：`olaagent backup create`；诊断包：`olaagent triage`（不含 Key 明文）。

## 通道、语音、看图与浏览器自动化

- **飞书**：群 webhook 发消息；机器人事件回调接收+回复
  （`olaagent channels login feishu_bot` 存凭证，事件订阅地址
  `/channels/feishu/event`，需公网可达或内网穿透）。
- **Telegram**：`olaagent channels login telegram` 存 Bot Token，
  服务运行时自动长轮询收发（不需要公网）。
- **Discord / WhatsApp / 微信**：插件式通道预留，配置入口已就绪，
  接收链路需各平台资质/审核，状态会在 `channels capabilities` 里诚实标注。
- **语音**：仪表盘有「语音」输入与「朗读」按钮（浏览器自带识别/合成）；
  也可配置 Whisper 兼容 STT 服务（config 里 `stt_base_url`/`stt_api_key`）。
- **看图**：仪表盘点「图片」发图，或 `olaagent agent -m "看这张图" --image 图.png`；
  多模态模型（qwen-vl/glm-4v/gpt-4o 等）能看，非多模态会中文提示换模型。
- **可视化浏览器自动化**：让它「打开某网页帮我点登录」时，会打开可见的
  Edge/Chrome 窗口，页面上有 Agent 光标（蓝色箭头+ola 标签）平滑移动、
  点击涟漪、逐字输入，操作前高亮目标；仪表盘同步显示当前步骤，
  可暂停/继续/停止。敏感按钮（提交/支付/删除）先请你确认。
  自检：`olaagent browser doctor`。
- **用量**：`olaagent usage` 看 token/模型/估算费用，仪表盘也有。
- **多智能体**：`olaagent agents add 名字` 建隔离智能体，
  `olaagent --agent <id> chat` 和它聊，各自记忆互不干扰。
- **心跳**：`olaagent system heartbeat run` 立即检查提醒/通道/清单，
  服务运行时每 30 分钟自动检查并通知（清单写在 `HEARTBEAT.md`）。
- **市场**：内置技能/插件市场见上文「技能与插件」；也能从外部装：
  `olaagent skills install github:用户/仓库/路径.md`、
  `olaagent plugins install npm:包名` 或 `github:用户/仓库`。
- **开机自启**：`olaagent gateway install`（Windows 计划任务/macOS launchd/
  Linux systemd），`gateway uninstall` 移除。
- **发布渠道**：winget/Scoop/Homebrew 清单与 Docker 在 `packaging/`，
  发布步骤见 `packaging/README.md`。

## 说明与限制
- 更新走 GitHub 仓库：一键更新只覆盖程序文件，配置/记忆/数据保留；更新前可用 `--dry-run` 预览。
- 架构说明见 `olaagent/ARCHITECTURE.md`，命令全集见 `COMMANDS.md`，
  参与贡献见 `CONTRIBUTING.md`，安全说明见 `SECURITY.md`，许可为 MIT（`LICENSE`）。
