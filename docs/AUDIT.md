# olaagent 完整审计：与 OpenClaw 逐项对比

审计对象：olaagent v12.16.0.1（版本号按日期：月.日.0.当天第几版）。
对比对象：OpenClaw（同类个人智能体，下称「龙虾」），依据其公开文档与
公开命令参考做定性对比；olaagent 一侧的每条结论都给出可复查的证据
（命令 / 文件 / 测试）。不夸大：补不了的差距如实写明并给出补齐路径。

## 结论速览

| 轮次 | 类别 | 谁强 |
|---|---|---|
| 1 | 安装 | olaagent 略胜（方式多、双运行时容错；npm 官方源未发是短板） |
| 2 | 运行时 | **olaagent 胜**（Python+Node 双运行时，同类只有一种） |
| 3 | 命令 | 平（62 顶层 + 160 子命令，另有独有 learn） |
| 4 | 窗口 | 平（终端/仪表盘/桌面三窗；无手机 App） |
| 5 | 通道 | **龙虾胜**（通道数量与成熟度）；olaagent 国内通道+中文向导占优 |
| 6 | 模型 | 平（51 家预设数量不输；真实 Key 实测覆盖不如对方用户量） |
| 7 | 记忆与学习 | **olaagent 胜**（自主学习系统：经验/自创技能/教训/画像） |
| 8 | 自动化 | 平（cron/心跳/hooks/webhooks 都有） |
| 9 | 技能/插件/MCP | 平（内置 106+30 胜；社区生态规模输） |
| 10 | 安全与发布 | 平（审批/沙箱/审计/备份齐；上架渠道未全通） |

**3 胜、6 平、1 负。** 输的一轮（通道）和生态规模差距，原因与补齐路径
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
- olaagent：逐类别对齐，**62 个顶层命令 + 160 个子命令/选项**，
  另有独有 `learn`（自主学习）。全中文帮助。
- 证据：`COMMANDS.md`（含 10 轮对齐记录）、`olaagent help`；
  `tests/test_commands.py` 312 项全过（含双版命令一致性校验）。

### 第 4 轮：窗口 —— 平
- 龙虾：终端 + 网页控制台等。
- olaagent：**三窗口**——终端聊天、网页仪表盘（浅蓝猫头鹰风格，
  含市场/通道/心跳/浏览器步骤/用量/学习页）、Windows 桌面端
  （Electron 配置，猫头鹰图标）。
- 证据：`olaagent chat`、`olaagent dashboard`（127.0.0.1:8765）、
  `desktop/package.json`；`tests/test_node.js` 桌面端配置校验。
- 短板：无手机 App（仪表盘移动端浏览器可用）；桌面端 exe 需
  Windows 真机打包验证。

### 第 5 轮：通道 —— 龙虾胜（olaagent 国内占优）
- 龙虾：WhatsApp/Telegram/Discord/Slack 等大量通道，成熟稳定。
- olaagent：飞书（webhook 发送 + 事件回调接收+回复）、Telegram
  （长轮询收发、配对码、白名单）真通；企业微信/钉钉 webhook 发送
  （钉钉加签）；Discord webhook 发送。`channels add` 中文向导分步开通，
  `channels doctor --test` 逐通道体检真发。
- 证据：`docs/channels.md`；`tests/test_features.py`、
  `tests/test_v31.py` 飞书/Telegram mock 全链路用例。
- 差距：Discord Bot Gateway 接收、WhatsApp、微信接收未真通
  （需各平台开发者资质/审核，见文末路径）；飞书长连接未内置
  （现为事件回调，需公网回调地址）。

### 第 6 轮：模型 —— 平
- 龙虾：支持大量模型服务商。
- olaagent：**51 家预设**（国内 16：DeepSeek/通义/Kimi/智谱/硅基流动/
  火山/百度/腾讯混元/讯飞星火/MiniMax/阶跃/零一/百川/商汤/昆仑万维/魔搭；
  国际 25：OpenAI/Claude/Gemini/Grok/Groq/Cerebras/Mistral/OpenRouter 等；
  本地 6：Ollama/LM Studio/vLLM/LocalAI/Jan/text-generation-webui；
  云平台 3：Azure/Bedrock/Vertex；自定义 1）。Claude 走 Anthropic
  原生协议、Gemini 走原生协议（含工具调用转换），其余 OpenAI 兼容；
  setup 向导输关键词搜索；跨服务商备用链自动用对应环境变量 Key；
  用量价格表覆盖主要服务商。
- 证据：`olaagent/providers.json`（双版共用注册表）、`docs/providers.md`；
  `tests/test_v32.py` 注册表逐家校验 + Anthropic/Gemini mock 协议 +
  备用链切换 + 向导搜索用例。
- 差距：未用真实 Key 逐家实测 51 家（协议格式 mock 验证）；
  Bedrock/Vertex 需云凭证签名（SigV4/OAuth），原生直连未内置，
  已诚实标注并给网关/自定义端点替代方案。

### 第 7 轮：记忆与学习 —— olaagent 胜
- 龙虾：长期记忆文件、会话记忆。
- olaagent：记忆之上加**自主学习系统**——任务后自动复盘写经验库、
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
- olaagent：cron（间隔/每日定时/命令/消息四种）、主动心跳
  （提醒/通道/HEARTBEAT.md 清单）、hooks、webhooks（外部 POST
  到 /hooks/<名字>），服务运行时自动触发；心跳还驱动记忆整理与
  升级检查。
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
  `tests/test_ecosystem.py` 152 项全过。
- 差距：社区生态规模远不如对方（第三方技能数量、贡献者）；
  内置数量胜、生态输，综合判平。

### 第 10 轮：安全与发布 —— 平
- 龙虾：命令审批、安全策略、成熟发布渠道。
- olaagent：危险命令先确认、审批白名单、exec-policy、文件沙箱、
  secrets 审计（不显示明文）、security audit、备份/恢复/重置
  （先自动备份）、更新路径穿越防护、Key 只存本机掩码显示；
  发布：GitHub 仓库 + 一行安装 + Docker + winget/Scoop/Homebrew
  清单（`packaging/`）、LICENSE/CONTRIBUTING/SECURITY/CHANGELOG 齐全。
- 证据：`olaagent security audit`、`olaagent approvals`、
  `olaagent backup`；`tests/test_commands.py` 安全类用例。
- 差距：winget/Homebrew/npm 官方源未正式上架（清单与占位哈希已备，
  需打 tag 发 Release 后替换）；无第三方安全审计背书。

## olaagent 独有优势（做实清单）

1. **Python+Node 双运行时**，共用数据、零第三方依赖（第 2 轮）。
2. **全中文**向导、报错、文档：错误直接给解决步骤。
3. **自主学习**：经验/自创技能/教训/画像/自我升级，全透明可撤销（第 7 轮）。
4. **可视化浏览器小鼠标**：可见窗口、Agent 光标移动/点击涟漪/逐字输入、
   目标高亮、仪表盘步骤同步、可暂停/停止、敏感按钮先确认
   （`olaagent browser`，`tests/test_browser_tool.py`）。
5. **国内模型与通道**：16 家国内模型预设 + 飞书/企业微信/钉钉中文向导。
6. **日期版本号**：月.日.0.当天第几版，一眼知新旧，兼容旧 3.x 比对。
7. **106 技能 + 30 插件内置**，开箱即用（第 9 轮）。
8. **浅蓝猫头鹰品牌**：logo/仪表盘/桌面端统一形象，原创代码与文案。

## 诚实差距与补齐路径

| 差距 | 原因 | 补齐路径 |
|---|---|---|
| WhatsApp/微信接收未通 | 需平台开发者资质与审核，非纯代码问题 | 取得资质后按现有通道接口接入；微信可先走企业微信 |
| Discord 接收未通 | Bot Gateway 长连接未实现 | 后续版本补 Gateway 客户端（发送已通） |
| 飞书长连接未内置 | 现为事件回调，需公网地址 | 后续补长连接模式，免公网回调 |
| Bedrock/Vertex 原生直连 | 需 SigV4/OAuth 云凭证签名 | 后续补签名层；现可用兼容网关/自定义端点 |
| 51 家模型未逐家真 Key 实测 | 无各家真实 Key | 用户实测反馈逐家修正；协议已 mock 验证 |
| 社区生态规模 | 新项目，用户与贡献者少 | 开放投稿（CONTRIBUTING 已备）、市场持续扩容 |
| npm/winget/Homebrew 未上架 | 需发 Release 并提交审核 | 打 tag v12.16.0.1 → 传产物 → 替换哈希 → 提交 |
| Windows 真机/桌面 exe 未实测 | 开发环境为 Linux | 需 Windows 真机安装与打包验证 |

## 全量测试汇总（v12.16.0.1）

| 测试文件 | 结果 |
|---|---|
| tests/test_commands.py | 312/312 |
| tests/test_ecosystem.py | 152/152 |
| tests/test_features.py | 78/78 |
| tests/test_v31.py | 62/62 |
| tests/test_v32.py（模型51家/协议/学习） | 32/32 |
| tests/test_node.js | 36/36 |
| olaagent/tests/test_cli.py | 25/25 |
| olaagent/tests/test_e2e.py | 22/22 |
| olaagent/tests/test_structure.py | 32/32 |
| tests/test_browser_tool.py | 4 项（1 跳过：无浏览器环境） |
| **合计** | **755 项，754 通过 + 1 跳过** |
