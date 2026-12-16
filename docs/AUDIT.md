# olaagent 完整审计：与 OpenClaw 逐项对比

审计对象：olaagent v12.16.1.1（原 v12.16.0.11，ola 定版改名；版本号按日期：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增））。
对比对象：OpenClaw（同类个人智能体，下称「龙虾」），依据其公开文档与
公开命令参考做定性对比；olaagent 一侧的每条结论都给出可复查的证据
（命令 / 文件 / 测试）。不夸大：补不了的差距如实写明并给出补齐路径。

## 结论速览

| 轮次 | 类别 | 谁强 |
|---|---|---|
| 1 | 安装 | olaagent 略胜（方式多、双运行时容错；npm 官方源未发是短板） |
| 2 | 运行时 | **olaagent 胜**（Python+Node 双运行时，同类只有一种） |
| 3 | 命令 | 平（64 顶层 + 177 子命令，另有独有 learn） |
| 4 | 窗口 | 平（终端/仪表盘/桌面三窗；会话分组/看板/进度卡/提问卡；无手机 App） |
| 5 | 通道 | **龙虾胜**（总数量/成熟度）；olaagent 飞书 pin/reaction/成员、Telegram 语音、Discord 网关，国内占优 |
| 6 | 模型 | 平（51 家+按 agent/子代理路由+thinking 档位；真实 Key 覆盖不如对方） |
| 7 | 记忆与学习 | **olaagent 胜**（语义记忆同义词+向量、自主学习经验/技能/教训/画像） |
| 8 | 自动化 | 平（cron 时区/at/every/stream、条件 watcher 去重 pacing、投递重试死信、子代理编排） |
| 9 | 技能/插件/MCP | 平（内置 106+30 胜；社区生态规模输） |
| 10 | 安全与发布 | 平（保险箱引用/allow-once/always/出网 allowlist/按 agent 策略/技能审计；上架未全通） |
| 11 | 电脑操控 | 平（文件全盘/命令/桌面鼠标键盘/截图齐，默认高自由；Windows 真机未实测） |

**3 胜、7 平、1 负（新增第 11 轮电脑操控）。** 输的一轮（通道）和生态规模差距，原因与补齐路径
见文末「诚实差距」。

## 10 轮逐项对比

### 第 1 轮：安装 —— olaagent 略胜
- 龙虾：npm / 一行脚本等多种安装，生态成熟。
- olaagent：PowerShell 一行、npm（GitHub 源）、npx、bash 一行、
  git clone（Python/Node 两条路）、zip、Docker，共 7 种；
  Windows 安装器无运行时会自动尝试下载 Python 嵌入版并中文引导。
- 证据：`install.ps1`、`install.sh`、`Dockerfile`、`docker-compose.yml`、
  README「安装」表；`tests/test_node.js` 验证 bin 按运行时分发。
- 短板：npm 官方 registry 尚未发布（现为 GitHub 源安装），
  winget/Scoop/Homebrew 清单已备好但未正式上架（`packaging/`）。

### 第 2 轮：运行时 —— olaagent 胜
- 龙虾：Node.js 单运行时。
- olaagent：**Python 3.8+ 与 Node.js 16+ 双运行时**，有哪个用哪个，
  共用同一份 config/memory/identity/owner/abilities/workspace/data，
  换运行时不丢数据；零第三方依赖。
- 证据：`olaagent/`（Python 版）+ `node/agent.js`（Node 版）；
  `tests/test_ecosystem.py` 跨运行时共享技能/插件用例；
  `tests/test_v32.py` Node 读 Python 写的学习数据用例。

### 第 3 轮：命令 —— 平
- 龙虾：命令体系完整（安装配置/聊天/网关/通道/模型/记忆/自动化/
  技能插件/MCP/安全等类别）。
- olaagent：逐类别对齐，**64 个顶层命令 + 177 个子命令/选项**，
  另有独有 `learn`（自主学习）。全中文帮助。
- 证据：`COMMANDS.md`（含 10 轮对齐记录）、`olaagent help`；
  `tests/test_commands.py` 312 项全过（含双版命令一致性校验）。

### 第 4 轮：窗口 —— 平
- 龙虾：终端 + 网页控制台等。
- olaagent：**三窗口**——终端聊天、网页仪表盘与正式桌面客户端
  （新版 logo：白底黑图小女孩面对笔记本；对话列表/真流式/Markdown/
  代码复制/模型切换/任务目标/市场/学习/电脑记录/完整设置/深浅色；
  Electron 托盘/Alt+Space 快捷键/开机自启/窗口记忆/单实例/一键更新）。
- 证据：`olaagent chat`、`olaagent dashboard`（127.0.0.1:8765）、
  `desktop/package.json`；`tests/test_node.js` 桌面端配置校验。
- 短板：无手机 App（仪表盘移动端浏览器可用）；桌面端 exe 需
  Windows 真机打包验证。

### 第 5 轮：通道 —— 龙虾胜（olaagent 国内占优）
- 龙虾：WhatsApp/Telegram/Discord/Slack 等大量通道，成熟稳定。
- olaagent：飞书双向原生（事件回调含加密事件、群聊话题回复、卡片按钮、
  发图片/文件、pin/unpin、reaction、群成员/群信息查询）、Telegram 深化
  （按钮/图片/文件/语音/动画/pin/编辑/命令/配对白名单）、
  Discord Bot 网关长连接接收+REST 发送/reaction/pin/历史、企业微信/钉钉 webhook 发送
  （钉钉加签；接收需企业应用回调资质）。`channels add` 中文向导分步开通，
  `channels doctor --test` 逐通道体检真发。
- 证据：`docs/channels.md`；`tests/test_features.py`、
  `tests/test_v31.py` 飞书/Telegram mock 全链路用例。
- 差距：WhatsApp/微信接收未真通（资质限制，替代方案飞书/企业微信/
  Telegram）；飞书长连接未内置（现为事件回调，需公网/内网穿透）；
  通道总数量与成熟度仍不如对方。

### 第 6 轮：模型 —— 平
- 龙虾：支持大量模型服务商。
- olaagent：**51 家预设**（国内 16：DeepSeek/通义/Kimi/智谱/硅基流动/
  火山/百度/腾讯混元/讯飞星火/MiniMax/阶跃/零一/百川/商汤/昆仑万维/魔搭；
  国际 25：OpenAI/Claude/Gemini/Grok/Groq/Cerebras/Mistral/OpenRouter 等；
  本地 6：Ollama/LM Studio/vLLM/LocalAI/Jan/text-generation-webui；
  云平台 3：Azure/Bedrock/Vertex；自定义 1）。Claude 走 Anthropic
  原生协议、Gemini 走原生协议（含工具调用转换），其余 OpenAI 兼容；
  setup 向导输关键词搜索；跨服务商备用链自动用对应环境变量 Key；
  用量价格表覆盖主要服务商；按 agent 配模型、子代理覆盖模型、
  thinking off/low/medium/high/auto 档位（reasoning_effort/thinking budget）。
- 证据：`olaagent/providers.json`（双版共用注册表）、`docs/providers.md`；
  `tests/test_v32.py` 注册表逐家校验 + Anthropic/Gemini mock 协议 +
  备用链切换 + 向导搜索用例。
- 差距：未用真实 Key 逐家实测 51 家（协议格式 mock 验证）；
  Bedrock/Vertex 需云凭证签名（SigV4/OAuth），原生直连未内置，
  已诚实标注并给网关/自定义端点替代方案。

### 第 7 轮：记忆与学习 —— olaagent 胜
- 龙虾：长期记忆文件、会话记忆。
- olaagent：语义记忆（TF-IDF+同义词扩展+本地哈希嵌入向量余弦；
  长期记忆/每日笔记/会话/经验/
  教训/本事分层，相关记忆自动注入对话），记忆之上加**自主学习系统**——任务后自动复盘写经验库、
  类似任务先检索经验；重复流程自动沉淀自创技能（待批准才生效）；
  用户纠正自动记教训并遵守；心跳定期整理记忆（去重/过期归档/
  提炼主人画像，改动留痕可回滚）；定期查新版本、升级前自动备份。
  默认开启但全透明：仪表盘「学习」页 + `learn review` 可见，
  `learn forget <id>` 可撤销，`learn off` 可关。
- 证据：`olaagent/olaagent/core/learning.py`、`docs/self-learning.md`；
  `tests/test_v32.py` 学习全流程用例（写经验/生成技能/记教训/
  撤销/关闭不学/双版共用）。

### 第 8 轮：自动化 —— 平
- 龙虾：定时任务、心跳、webhook 等。
- olaagent：cron 表达式+时区、at（每日/ISO 一次性）、every（分/秒）、
  stream 内容变化触发；watcher 条件正则/脚本、去重窗口、自适应 pacing；
  webhook token 触发、hooks、主动心跳；投递失败多通道路由重试+死信。
  子代理编排：可见/隐藏、并行、collect 汇总、看板五列；会话分组/归档/
  置顶/跨会话搜索；目标跟踪、多智能体路由（任务页+CLI+大脑工具）。
  联网 web_search（DDG 免费/Brave/Tavily/SerpApi）+web_fetch、
  图像生成、TTS 语音、docx/xlsx 读写亦已补齐（docs/heavy.md）。
- 证据：`olaagent cron`、`olaagent system heartbeat`；
  `tests/test_commands.py`、`tests/test_features.py` 相关用例。

### 第 9 轮：技能 / 插件 / MCP —— 平
- 龙虾：技能市场生态大、社区贡献多；MCP 支持。
- olaagent：**内置 106 个技能 + 30 个双语言插件开箱即用**
  （办公/学习/生活/创作/技术/商业/效率等类别；插件含天气/待办/
  日历/房贷/个税/RSS 等真可运行工具，需网络的已标注）；
  市场搜索/安装/更新/启停/doctor，离线优先；
  MCP 客户端（stdio+HTTP，工具注册进大脑）与服务端（`mcp serve`
  把自己的工具暴露给外部）双向。
- 证据：`skills-library/`、`plugins/`、`registry/`；
  `tests/test_ecosystem.py` 228 项全过。
- 差距：社区生态规模远不如对方（第三方技能数量、贡献者）；
  内置数量胜、生态输，综合判平。

### 第 10 轮：安全与发布 —— 平
- 龙虾：命令审批、安全策略、成熟发布渠道。
- olaagent：Secrets 保险箱（secret:// 引用不落明文）+凭证加密掩码、
  exec allow-once/always、按工具与按 agent allow/ask/deny、出网域名
  allowlist、技能安全审计、危险底线、exec-policy、security audit 真检查、
  备份/恢复/重置
  （先自动备份）、更新路径穿越防护、Key 只存本机掩码显示；
  发布：GitHub 仓库 + 一行安装 + Docker + winget/Scoop/Homebrew
  清单（`packaging/`）、LICENSE/CONTRIBUTING/SECURITY/CHANGELOG 齐全。
- 证据：`olaagent security audit`、`olaagent approvals`、
  `olaagent backup`；`tests/test_commands.py` 安全类用例。
- 差距：winget/Homebrew/npm 官方源未正式上架（清单与占位哈希已备，
  需打 tag 发 Release 后替换）；无第三方安全审计背书。

### 第 11 轮：电脑操控 —— 平（12.16.0.3 新增）
- 龙虾：文件/命令/浏览器/桌面操控齐全，默认放开、危险审批。
- olaagent：文件全盘（别名+绝对路径、系统目录写入拦截）、任意命令+
  进程管理、桌面截图/鼠标/键盘/窗口/剪贴板/音量亮度、浏览器自动化
  小鼠标、自我更新工具；默认高自由（普通直接做、危险永远确认）、
  全部操作留痕（仪表盘「电脑」页）、自由度三档可调；可靠接管：
  open_target 路径直达不点图标、wait_window 等加载、快捷键优先、
  visual_click 截图定位/平滑悬停/点后验证重试3次、实时截图与暂停接管。
  证据：`tests/test_takeover.py`（直达/坐标/DPI/重试/暂停 mock）。
  证据：`docs/computer-control.md`、`tests/test_computer.py`
  （含验收：桌面真建「奥拉」文件夹、问更新报最新版号）。
  短板：Windows/macOS 真机桌面操控未实测（开发环境 Linux，
  Windows 走 PowerShell+user32 标准 API，mock/命令构造已验证）。

## olaagent 独有优势（做实清单）

1. **Python+Node 双运行时**，共用数据、零第三方依赖（第 2 轮）。
2. **全中文**向导、报错、文档：错误直接给解决步骤。
3. **自主学习**：经验/自创技能/教训/画像/自我升级，全透明可撤销（第 7 轮）。
4. **可视化浏览器小鼠标**：可见窗口、Agent 光标移动/点击涟漪/逐字输入、
   目标高亮、仪表盘步骤同步、可暂停/停止、敏感按钮先确认
   （`olaagent browser`，`tests/test_browser_tool.py`）。
5. **国内模型与通道**：16 家国内模型预设 + 飞书/企业微信/钉钉中文向导。
6. **日期版本号**：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增），一眼知新旧，兼容旧 3.x 与 12.16.0.x 比对。
7. **106 技能 + 30 插件内置**，开箱即用（第 9 轮）。
8. **新版品牌**：蓝光线条小女孩面对笔记本（透明底抠图），logo/仪表盘/桌面端/安装器统一形象。

## v12.16.0.10 完整缺口审计（命令/按钮/占位逐项核对）

审计方法：COMMANDS.md 承诺 vs 实际分发逐项核对、UI 全部 onclick
handler 找定义、占位/空壳关键词全仓 grep、通道/模型/市场/自动化/
学习/电脑接管/子代理/安全/备份/更新全链路自检（测试覆盖）。

- **命令**：顶层 64 个（62→64，新增 stop/restart），Python/Node
  TOP_COMMANDS 集合一致且全部有分发处理；聊天内 /stop、/restart
  已补。命令帮助里每个命令真能跑（test_commands 312 项覆盖）。
- **UI 按钮**：31 个 onclick handler 全部有定义、无重复 id；
  顶栏新增重启/「关闭 Agent」按钮真停服务并显示已关闭页。
- **占位/空壳**：仅 WhatsApp/微信「配置入口预留」（平台资质限制，
  已诚实标注+替代通道）与 packaging 哈希占位（发布时替换）；
  无 TODO/FIXME 空壳。
- **本轮补齐**：工具循环治理+任务预算（25 步/10 分钟暂停汇报）、
  通道任务直达（channel_status→configure_channel，禁翻 config）、
  停止真停（杀进程树/兜底全停/立即发新消息）、关闭/重启指令、
  更新全程进度+国内镜像自动切换、模型超时收紧、主题迁移切黑客黑
  （旧浅色偏好只迁一次）、透明底 logo、下拉框不被扫描线盖、
  聊天靠左整屏宽、身份残留扩清（会话/经验/abilities）。
- **仍诚实标注未通**：见下方差距表（WhatsApp/微信接收、飞书长连接、
  企微/钉钉接收、Bedrock/Vertex、51 家真 Key、生态、商店上架、
  Windows 真机/exe）。

## 诚实差距与补齐路径

| 差距 | 原因 | 补齐路径 |
|---|---|---|
| WhatsApp/微信接收未通 | WhatsApp 需 Business 账号/号码/模板审核；个人微信无官方机器人接口 | 替代方案：飞书/企业微信/Telegram；取得资质后按通道接口接入 |
| 飞书长连接未内置 | 零依赖版不内置 SDK 长连接，现为事件回调 | 需公网/内网穿透；后续评估长连接模式 |
| 国内镜像（更新已含/安装脚本未改） | 0.10 更新器已自动切 gh-proxy/jsDelivr；install.ps1 本身仍官方源 | 更新走镜像；首次安装可用 gh-proxy 一行命令，脚本改造待确认 |
| 企微/钉钉接收 | 需企业应用回调资质 | 当前群 webhook 发送；替代双向用飞书/Telegram |
| Bedrock/Vertex 原生直连 | 需 SigV4/OAuth 云凭证签名 | 后续补签名层；现可用兼容网关/自定义端点 |
| 51 家模型未逐家真 Key 实测 | 无各家真实 Key | 用户实测反馈逐家修正；协议已 mock 验证 |
| 社区生态规模 | 新项目，用户与贡献者少 | 开放投稿（CONTRIBUTING 已备）、市场持续扩容 |
| npm/winget/Homebrew 未上架 | 需发 Release 并提交审核 | 打 tag v12.16.1.1 → 传产物 → 替换哈希 → 提交 |
| Windows 真机/桌面 exe 未实测 | 开发环境为 Linux | 需 Windows 真机安装与打包验证 |

## 全量测试汇总（v12.16.1.1）

| 测试文件 | 结果 |
|---|---|
| tests/test_commands.py | 312/312 |
| tests/test_ecosystem.py | 228/228 |
| tests/test_hacker_ui.py | 104/104 |
| tests/test_features.py | 78/78 |
| tests/test_client_gaps.py | 74/74 |
| tests/test_v31.py | 62/62 |
| tests/test_nav_pages.py | 56/56 |
| tests/test_keyfix_harness.py | 48/48 |
| tests/test_computer.py | 42/42 |
| tests/test_heavy.py | 37/37 |
| tests/test_node.js | 36/36 |
| tests/test_v32.py | 32/32 |
| olaagent/tests/test_structure.py | 32/32 |
| tests/test_migration.py | 26/26 |
| olaagent/tests/test_cli.py | 25/25 |
| tests/test_perf.py（性能） | 23/23 |
| olaagent/tests/test_e2e.py | 22/22 |
| tests/test_takeover.py | 20/20 |
| tests/test_efficiency_stop.py | 32/32 |
| tests/test_theme_logo_layout.py | 37/37 |
| tests/test_browser_tool.py | 4/4，1 跳过（无浏览器环境） |
| **合计** | **约 1330 项通过 + 1 跳过**（0.9 的 1257 + 本轮新增 73） |
