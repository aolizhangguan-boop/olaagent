# olaagent 更新记录

## v12.16.0.6 黑客主题控制台版

- **修左侧导航为空/点不进去**：侧栏折叠阈值从 900px 降到 720px，
  顶栏侧栏开关常驻，普通窗口宽度下侧栏常显；初始化不再被模型
  加载阻塞，会话列表与能力库先并行加载；能力库加载失败不再
  误标记为已加载，点「能力库」自动重试，徽章显示真实总数
  （106 技能 + 30 插件）。
- **原创命名与图标**：导航改咱们自己的名字——对话 / 控制台 /
  能力库 / 自动任务 / 学习中心 / 电脑接管 / 任务看板 / 设置，
  图标全部原创线条 SVG；去掉重复的双入口；市场页签改
  能力扩展 / 技能库 / 我的本事。不照抄任何现成产品的按钮与子菜单。
- **黑客主题（默认）**：纯黑底、发光蓝色（cyan/浅蓝）强调、终端
  等宽字体点缀、细网格 + 扫描线微效果、导航激活蓝光描边；
  不用绿色。深浅切换保留，浅色仍可手动切。
- **真实模型检测**：模型列表不再写死——填 Key/选服务商后调用其
  /models 接口（OpenAI 兼容、Claude、Gemini、Ollama /api/tags）
  拉真实模型（如 DeepSeek 的新模型）填充下拉，带 6 小时缓存与
  「检测真实模型」刷新按钮；拉不到才回退预置清单并标注来源。
  Key 保存前真验证：无效（401/403）明确提示重填且不保存，
  Key 里的空格自动清除。
- **黑客思考面板**：蓝光边框、思考中脉冲动画与打字点、思考内容
  流式显示可折叠、思考用时显示，结束自动收起成「已思考 X 秒」
  可点开；模型返回 reasoning（DeepSeek/Claude thinking/Gemini
  thought）真显示，没有时显示阶段进度。
- **直角终端风**：输入框、消息卡、按钮、侧栏项整体直角/极小
  圆角，蓝光边框，不用大圆角。
- **语言切换**：简体中文 / English（结构可扩展），左下角所有者
  区域旁点开选择，设置页同步；导航/按钮/能力库/设置/思考面板/
  进度条文案全走语言包，动态内容自动翻译；选择存本机+配置，
  重启不丢，三处 UI 同步。
- **三处 UI 同步**：网页仪表盘、Windows 桌面客户端、Node 镜像
  共用同一套 index.html 与接口，logo/导航/能力库/停止键/进度条/
  思考面板/模型检测全一致。
- **新 logo**：黑底发光蓝线条小女孩（戴耳机面对笔记本），装入
  侧栏左上、favicon、聊天头像、桌面客户端与安装器图标；
  白底黑图版退为备用。停止按钮、运行进度条、能力库搜索分类保留。

## v12.16.0.5 Key 不丢 + 能力训练 + 停止/进度版

- **修复重启服务后重填模型 Key**：旧加密（enc:v1）派生依赖机器标识+
  主机名+用户名+用户目录，启动上下文不同（前台/gateway/管理员）就
  解不开、误判没填，普通保存还会把密文覆盖成空导致永久丢失。
  新 enc:v2 用安装时生成一次、存在 data/.machine-secret 的安装密钥，
  与启动上下文无关；旧密文多候选解密恢复后自动迁移；内存为空但
  磁盘有密文时普通保存原样保留，只有显式清除才删；桌面打包版
  播种 config 与安装密钥成对复制。更新保留 config 与 data/。
- **通道配置防错（飞书填错根因修复）**：通道名别名归一
  （feishu/lark/飞书→feishu_bot 等），已有错位凭证自动迁移，
  channels doctor 检测错位并提示；大脑新增专用工具
  configure_channel / channel_status，不许自由发挥写 config；
  填写走结构化流程：字段格式校验（飞书 App ID 必须 cli_ 开头、
  Secret 长度、Telegram Token 格式、webhook 防填串）、掩码确认、
  保存后真验证（换 token/getMe/发测试消息），失败回滚不覆盖
  旧的正确配置。CLI 向导、channels login、网页设置同步校验。
- **能力训练包（帮弱模型干对活）**：干活规矩系统提示（先计划后
  执行、每步验证、填表单逐字段核对、出错自查重试、不许编造成功、
  完成前自检带证据）+ 典型任务 few-shot（建文件夹/填飞书/打开
  程序/查更新）；工具参数校验失败把正确格式喂回模型重试；填错
  自动记教训，下次同类任务相关教训注入提示；设置页/向导按用途
  推荐干活强模型与聊天模型，thinking auto 参数调稳。
- **停止按钮**：运行中发送键变红色停止键（脉冲动画），点击真取消：
  中断模型流、停工具循环、清待批准、联动取消子代理，输入框立即
  恢复可发；新对话随时可用不被运行状态锁死。双版
  POST /api/chat/cancel。
- **运行进度条**：聊天运行时输入卡顶部（停止按钮旁同步）显示当前
  阶段（思考中/等待模型/调用工具 X/整理回复/等待确认）、第几步、
  已用时间、工具计数；进度条真接后端 progress 事件流（有计划按
  完成比例填充，无计划流式滑动动画）；多步任务计划清单逐项打勾
  （○ 待办 / ▶ 进行中 / ✓ 完成 / ✗ 失败），完成/停止后自动收起。

## v12.16.0.4 控制台 UI 重做版

- **仪表盘重做为专业控制台**（原创实现，浅色极简）：米白/暖灰底、细线条、
  多留白；左侧浅色侧边栏（logo+名字、搜索、新建，导航 首页/仪表盘/
  自动化/插件/市场/学习/电脑/任务/设置，会话分组折叠/置顶/归档，
  底部所有者栏）；顶部细栏（workspace 路径、连接状态点、版本与更新
  提示、深浅色切换）；聊天区文档式排版（消息不做大气泡、标题粗、
  代码灰底小块带高亮复制、工具调用折叠卡片、流式打字）；底部悬浮
  大圆角输入卡（＋附件、权限模式「默认（完全访问）」、模型选择、
  thinking 档位、语音、发送）。状态页系统概览卡片网格实时刷新。
  深色主题保留可切换，默认浅色。窄屏侧栏折叠为抽屉。
  Python 网页 / Node 镜像 / Electron 桌面端共用同一套 index.html。
- **市场页重做**：顶部页签「插件 / Skills / 技能工坊」，大标题+副标题、
  整行搜索框、分类 chips（全部/精选/热门/通道/模型/记忆/语音/网页/
  电脑操控/媒体/安全/文档/效率/自动化/研究等，带数量）、「精选」
  「热门」分区卡片网格（图标+名称+作者+简介+标签+安装按钮，已装显示
  已安装/卸载）、查看全部。106 技能+30 插件真实目录填充，搜索与
  分类筛选真能用；新增卸载接口（双版真删文件/注销插件）。
- **旧形象残留清干净**：memory.md/owner.md/教训库里的猫头鹰说法一并
  清理（此前只清 identity，真机问候语仍自称猫头鹰）；清理改为每进程
  幂等跑一次，已迁移用户也能清；注入系统提示前 owner/memory/教训
  同步过滤。名字（如小太阳）是用户配置，保留不动。

## v12.16.0.3 升级迁移修复版（真机缺陷紧急修复）

- **修复升级后仍拒绝操作桌面**：更新保留了 config.json/identity.md/
  memory.md/教训库，老自由度（low/sandbox）与旧说法「文件只能放在
  workspace」压住了 0.2 的新能力，真机实测升级后仍拒绝在桌面建文件夹、
  自称浅蓝猫头鹰。本版首次启动自动迁移（只跑一次）：自由度升到
  high、文件权限 full、确认策略 dangerous 并落盘；identity.md 里的
  猫头鹰换成白底黑图小女孩；memory.md 与教训库里过期能力限制记录清理。
  之后用户主动改自由度会置 `freedom_migrated` 标记，迁移不再覆盖。
- **大脑硬规则**：系统提示末尾新增最高优先级规则——能访问全盘含桌面，
  禁止声称活动范围只有 workspace，历史对话/记忆/教训里的旧限制已失效；
  桌面建文件夹/写文件必须直接调用 make_folder/write_file 执行，
  不许口头拒绝。注入 identity/memory/教训前先过滤旧限制与猫头鹰身份。
- **工具描述**：make_folder/write_file 明确「全盘任意位置含桌面，
  path=桌面/名字，不要口头拒绝」。README.txt 旧沙箱说法同步更正。
- Python/Node 双版一致；新增 tests/test_migration.py 回归测试
  （模拟老配置升级：迁移 high/full、桌面建文件夹成功、提示无旧限制、
  用户主动改低不被覆盖）。

## v12.16.0.2 电脑操控 + 正式客户端 + 通道/自动化/安全补齐版

- **真能操作电脑了**：文件工具从 workspace 沙箱升级为全盘
  （list/read/write/make_folder/move/copy/delete/search/open，
  路径可用「桌面/奥拉」等中文别名或绝对路径）；命令执行支持任意命令/
  工作目录/超时/后台/进程列表/结束进程；新增桌面工具：全屏截图、
  鼠标移动/点击/拖拽、键盘输入/快捷键、打开程序、列/切窗口、剪贴板、
  系统信息、音量/亮度（Windows PowerShell+user32、macOS osascript、
  Linux scrot/xdotool/xclip，零依赖；无图形环境中文说明）。
- **可靠电脑接管**：能直达不点击——open_target 按路径/程序名/网址直达
  （桌面文件夹 explorer 路径、记事本 start、浏览器 URL），打开后等待窗口；
  快捷键优先（含 Win+E 真按键）；必须点击时 visual_click 截图→多模态定位→
  坐标按分辨率/多屏原点/DPI 换算→平滑移动悬停→点击→截图验证→最多重试3次；
  仪表盘/客户端实时截图流、鼠标/目标标记、当前步骤、暂停/恢复/停止接管。
- **默认高自由**：`freedom=high`（文件全盘、普通操作直接做、危险才问），
  中/低两档可选（setup 向导第 7 步、仪表盘「电脑」页、config set freedom）。
  自主多步任务上限 12→30 步，自己规划连续执行、失败换方法重试。
  安全底线保留：危险命令清单永远确认、系统关键目录写入拦截、
  删除默认进回收站、全部操作留痕（仪表盘「电脑」页可查）。
- **自我更新认知**：大脑新增 check_update/self_update 工具，系统提示注入
  当前版本号/仓库/更新方式/电脑操控能力清单；问它「你可以更新吗」
  它会自己查 GitHub 并报最新版号。仪表盘状态页显示当前版本与新版提示，
  聊天支持 Markdown 渲染（粗体/列表/代码块/链接，防 XSS）。
- **正式客户端**：左侧对话新建/搜索/删除/重命名、真流式输出、Markdown/
  代码高亮复制、模型切换、任务页（子代理/目标/自动化）、市场/学习/电脑/
  完整设置、首次配置向导、深浅色；Electron 托盘、Alt+Space 可改快捷键、
  开机自启、窗口记忆、单实例、关窗最小化、NSIS+portable 打包配置、
  客户端内检查并一键更新。终端安装与客户端安装双通道。
- **新 logo 定版**：白底黑图小女孩面对笔记本，替换 UI/favicon、桌面图标、
  安装器内嵌 ico 与全部 b64 资源，restore-assets 验证一致。
- **通道深度**：飞书双向原生（加密事件/话题/卡片按钮/图片文件）、
  Telegram 按钮/图片/文件/命令、Discord Bot 网关长连接接收；企微/钉钉
  webhook 发送，WhatsApp/微信资质限制与替代方案写清。
- **多会话与子代理**：sessions 搜索/重命名/删除，子代理后台并行/进度/
  取消，goal 跟踪，多智能体 @/绑定路由。
- **自动化**：cron 表达式、文件/网页 watcher、webhook token 触发、
  hooks trigger、失败告警。
- **权限安全**：凭证本机密钥派生加密+掩码、按工具 allow/ask/deny、
  工具策略过滤、安全审计真检查。
- **记忆检索**：本地 TF-IDF+关键词混合搜索、每日笔记、分层整理、
  相关记忆注入对话。
- **setup 不再空配置**：向导引导备用模型、通道凭证、语音、主题/快捷键/自启。
- **重型版做实**：子代理可见/隐藏/collect/看板/会话分组归档跨会话搜索；
  cron 时区/at/every/stream、watcher 条件脚本去重自适应 pacing、投递重试死信；
  飞书 pin/reaction/成员、Telegram 语音动画、Discord reaction/pin；
  Secrets 保险箱引用、exec allow-once/always、出网 allowlist、按 agent
  工具策略、技能安全审计；语义记忆同义词+向量嵌入；按 agent/子代理模型
  路由与 thinking 档位；会话分组侧栏/看板/进度卡/提问卡；web_search
  （DDG 免费/Brave/Tavily/SerpApi）+web_fetch；图像生成/TTS 语音/
  docx/xlsx 读写；setup 重型预设装常用技能插件。见 docs/heavy.md。
- 注：国内镜像改动本版未包含（安装仍走 GitHub 官方源），不要误以为已加。

## v12.16.0.1 模型大扩容 + 自主学习 + 技能插件扩容版

- **版本号改为按日期命名**：月.日.0.当天第几版（12.16.0.1 = 12 月 16 日
  当天第 1 版），以后如 12.20.0.1；update 比对兼容旧 3.x，不报错。
- **模型服务商 13 → 51 家预设**（统一注册表 olaagent/providers.json，
  Python/Node 共用）：国内 16（DeepSeek/通义/Kimi/智谱/硅基流动/火山/百度/
  腾讯混元/讯飞星火/MiniMax/阶跃/零一/百川/商汤/昆仑万维/魔搭）、
  国际 25（OpenAI/Claude/Gemini/Grok/Groq/Cerebras/Mistral/OpenRouter/
  Together/Fireworks/Perplexity/Cohere/AI21/Replicate/HuggingFace/NVIDIA NIM/
  SambaNova/Hyperbolic/Novita/Lepton/DeepInfra/GitHub Models 等）、
  本地 6（Ollama/LM Studio/vLLM/LocalAI/Jan/text-generation-webui）、
  云平台 3（Azure OpenAI/AWS Bedrock/Google Vertex，后两者需云凭证，
  原生签名未内置、诚实标注并给替代方案）、自定义 1。
  Claude 走 Anthropic 原生协议、Gemini 走原生协议（含工具调用转换），
  其余 OpenAI 兼容；setup 向导可输入关键词搜索服务商，models list 分组
  展示，models scan 探测本地服务，备用链可跨服务商（自动用对应环境变量
  Key），用量价格表覆盖主要服务商。名单与申请 Key 地址见 docs/providers.md。
- **自主学习系统**（双版一致，默认开启、可关、全透明）：任务后自动复盘写
  经验库、类似任务先检索经验；重复流程自动沉淀自创技能（待批准才生效，
  仪表盘可批准/删除）；用户纠正自动记教训并遵守；心跳定期整理记忆
  （去重/过期归档/提炼主人画像，改动留痕可回滚）；定期查新版本与
  技能/插件更新，升级前自动备份；仪表盘新增「学习」页，learn 命令
  status/on/off/review/forget/approve/consolidate/upgrade。见
  docs/self-learning.md。
- **技能 30 → 106 个**（办公/学习/生活/创作/技术/商业/效率等类别铺满，
  每技能含触发场景/具体步骤/示例/注意事项），**插件 10 → 30 个**
  （新增日历提醒/倒数日/抽奖/骰子/IP与域名查询/网页标题/RSS/Markdown转HTML/
  JSON格式化/Base64/颜色转换/BMI/房贷/个税/油耗/世界时钟/节假日/成语/名言，
  双语言真可运行，需网络的已标注）。注册表/市场/仪表盘同步。
- 命令 61 → 62 个顶层（新增 learn），子命令 151 → 160。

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
