# olaagent

属于你自己的智能体：能聊天、能记事、能操作你的电脑（文件全盘、运行命令、
截图、鼠标键盘、打开程序）、能抓网页和浏览器自动化、能到点提醒、能接 MCP
工具、能自己查新版自己更新。黑底发光蓝线条小女孩戴耳机面对笔记本是它的样子，仪表盘默认黑客主题（纯黑底+蓝光）。

- **双运行时**：Python 3.8+ 或 Node.js 16+，有哪个用哪个；两个版本共用同一份
  配置和记忆，随时互换不丢数据。零第三方依赖。
- **三个窗口**：终端聊天、网页仪表盘、正式桌面客户端（对话列表/流式输出/
  Markdown/代码复制/模型切换/任务目标/市场/学习/电脑记录/设置/深浅色）。
- **完整命令体系**：62 个顶层命令 + 177 个子命令，见 [COMMANDS.md](COMMANDS.md)。

### 和同类智能体比，olaagent 强在哪

- **双运行时**：Python 和 Node 有哪个用哪个、共用一份数据；同类多半只有
  一种运行时，装不上就用不了。
- **全中文**：配置向导、报错、文档全中文人话，错误直接告诉你怎么修。
- **自主学习**：自己记经验、自己总结技能（待你批准）、记住你的纠正、
  整理记忆提炼画像、检查升级；全部可见可撤销。
- **模型接得多**：51 家服务商预设，国内 16 家 + 国际 25 家 + 本地 6 家 +
  云平台，Claude/Gemini 原生协议，向导输关键词就能搜。
- **通道深度**：飞书双向原生（事件/话题/卡片按钮/图片文件）、Telegram
  按钮与图片文件、Discord Bot 网关接收、企业微信/钉钉 webhook；中文向导开通。
- **看得见的浏览器自动化**：Agent 小鼠标在页面上移动点击，你能全程盯着、
  随时暂停，敏感按钮先问你。
- **内置生态**：106 个技能 + 30 个插件开箱即用，不用先去市场淘。
- **真能操作电脑、可靠接管**：默认高自由——桌面建文件夹、整理全盘文件、
  运行命令；打开文件夹/程序按路径直达不点图标，必须点击时截图视觉定位、
  平滑移动悬停、点后验证重试；仪表盘实时截图+鼠标/目标位置，可随时暂停接管。
  危险操作永远先问你，全部操作留痕可查。
  详见 [docs/computer-control.md](docs/computer-control.md)。
- **重型版能力**：子代理编排/看板/collect、cron 时区与 stream 触发、
  Secrets 保险箱、exec 审批、出网 allowlist、语义记忆、模型路由与
  thinking 档位、联网搜索、图像/TTS、docx/xlsx。见 [docs/heavy.md](docs/heavy.md)。
- **日期版本号**：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增），一眼知道新旧。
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
通道（网页窗口 / 终端聊天 / 飞书 / Telegram / Discord / 企业微信 / 钉钉，
逐项引导填凭证）→ 稳定版或尝鲜版 → 名字 → 自由度（高/中/低，默认高：
全盘文件、普通操作直接做、危险才问）→ 备用模型 → 语音 → 主题/快捷键/
开机自启。装完不是空配置。主模型出问题时自动切备用模型：
`olaagent models fallbacks add qwen:qwen-plus`（支持跨服务商备用，
自动用对应环境变量里的 Key）。Claude 与 Gemini 走各自原生协议，
其余走 OpenAI 兼容协议。

**版本号按日期命名**：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增）；更新检查兼容旧 3.x 与 12.16.0.x 版本号（12.16.1.2 比 12.16.0.11 新）。它知道自己的版本号和仓库，
问它「你可以更新吗」它会自己去查最新版并回答，说「更新吧」它就自己更新。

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

仪表盘地址 http://127.0.0.1:8765 —— 左侧对话列表可新建/搜索/重命名/删除，
聊天真流式输出、Markdown 与代码高亮复制、顶部模型切换；还有状态、任务
（子代理/目标/自动化）、市场、学习、电脑记录与完整设置页。
后台服务管理：`olaagent gateway start|stop|status|restart`，看日志 `olaagent logs`。

### 3. Windows 桌面端

`desktop/` 里是 Electron 正式客户端：新版 logo、托盘菜单、Alt+Space 全局
快捷键（可改）、开机自启、窗口记忆、单实例、关窗最小化到托盘、深浅色；
启动时自动拉起本地服务，自动找 Python/Node，无运行时中文引导，首次打开
走配置向导，客户端内可检查并一键更新程序文件。

```bash
cd desktop
npm install
npm start            # 直接运行桌面端
npm run dist:win     # 打包 Windows 安装包（NSIS + portable exe）
```

两种装法：终端一行命令安装（上表），或下载/打包客户端安装包。
Windows 打包命令：`cd desktop && npm install && npm run dist:win`
（生成 NSIS 安装包 + portable 免安装版，含图标/卸载/快捷方式）。
说明：exe 需在 Windows 上打包并真机验证，本仓库未预打包 exe。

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
仪表盘「能力库」页也能搜索一键安装。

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

支持：飞书双向原生（事件回调含加密事件、群聊话题回复、卡片按钮、
发图片/文件）、Telegram 长轮询收发（按钮/图片/文件/命令/配对白名单）、
Discord Bot 网关长连接接收 + webhook 发送、企业微信/钉钉群 webhook 发送
（钉钉支持加签；接收需企业应用回调资质）。WhatsApp 需 Business 账号与
模板审核、个人微信无官方机器人接口，替代方案是飞书/企业微信/Telegram。
每个通道怎么开通（分步说明）见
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

- API Key 等凭证只存在你自己电脑的 `config.json` 里，并用本机密钥派生
  加密保存；界面和日志只显示掩码，不上传。`olaagent secrets status|encrypt`
  可查/迁移，`olaagent security audit` 做真检查。
- 本地服务只监听 `127.0.0.1`；默认高自由可全盘操作电脑，系统关键目录
  写入拦截、危险命令永远确认、删除进回收站、全部操作留痕。工具可按
  allow/ask/deny 单独审批：`olaagent approvals tools set <工具> deny`。
- 长期记忆在 `memory.md`，性格在 `identity.md`，你的资料在 `owner.md`，
  本事在 `abilities/` 文件夹——放一个 .md 说明文件进去就多一个本事
  （或用 `olaagent skills install` 从内置库装）。
- 备份：`olaagent backup create`；诊断包：`olaagent triage`（不含 Key 明文）。

## 通道、语音、看图与浏览器自动化

- **飞书**：群 webhook 发消息；机器人双向原生——事件回调接收（含加密
  事件）、群聊话题回复、卡片按钮、发图片/文件（事件订阅地址
  `/channels/feishu/event`，需公网可达或内网穿透；零依赖版不内置 SDK 长连接）。
- **Telegram**：长轮询收发、按钮回调、图片/文件、命令菜单、配对白名单，
  不需要公网。
- **Discord**：Bot 网关长连接接收（需开启 Message Content Intent）+
  webhook 发送，频道/用户白名单。
- **WhatsApp / 微信**：资质限制——WhatsApp 需 Business 账号/号码/模板
  审核，个人微信无官方机器人接口；替代方案飞书/企业微信/Telegram。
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
- **多会话/子代理/目标/多智能体**：会话新建/搜索/重命名/删除；
  `olaagent agents spawn <任务>` 派子代理后台并行（进度/取消），
  `agents goals` 跟踪目标，通道绑定或 @名字 路由到不同智能体。
- **自动化**：cron 表达式（如 `0 9 * * 1-5`）、文件/网页 watcher、
  webhook 接收触发、hooks、失败告警，不只是提醒轮询。
- **记忆检索**：本地 TF-IDF+关键词混合搜索长期记忆/每日笔记/会话/经验/
  教训/本事，`olaagent memory search|daily|organize`。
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
