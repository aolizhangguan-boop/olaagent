# olaagent 命令全集

Python 版与 Node 版命令完全一致，中文帮助：`olaagent help`。
共 **64 个顶层命令 + 177 个子命令/选项**。版本号按日期命名：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增）。

全局选项（放在命令前面）：

| 选项 | 说明 |
|---|---|
| `--profile <名字>` | 隔离配置目录（多套配置互不干扰） |
| `--dev` | 开发模式（端口 8766，日志更详细） |
| `--log-level <级别>` | debug / info / warn / error |
| `--no-color` | 输出不要颜色 |
| `-V` / `--version` | 显示版本 |
| `--help` | 显示帮助 |
| `completion powershell\|bash` | 生成终端补全脚本 |

## 命令表

### 安装配置
| 命令 | 说明 |
|---|---|
| `onboard` / `setup` / `configure` / `install` | 配置向导：服务商/模型/Key/通道凭证/版本通道/名字/自由度/备用模型/语音/主题快捷键自启 |
| `config get\|set\|unset\|patch\|file\|schema\|validate` | 查看/修改/校验配置（Key 掩码） |
| `doctor [--fix\|--lint\|--deep\|--net]` | 自检与修复 |
| `update [status\|--dry-run\|--yes\|--channel stable\|beta]` | 从 GitHub 查新版/预览/一键更新（全程进度输出；GitHub 不通自动切国内镜像 gh-proxy/jsDelivr；保留配置记忆数据）/切换版本通道 |
| `backup create\|verify\|restore` | 备份/校验/恢复（zip） |
| `reset [--yes]` | 重置配置与会话（先自动备份） |
| `uninstall [--yes]` | 卸载说明/清除本机配置数据 |
| `migrate list\|plan\|apply <文件>` | 从 markdown 记忆/通用 JSON 配置导入 |

### 聊天窗口
| 命令 | 说明 |
|---|---|
| `chat` / `tui` / `terminal` | 终端聊天窗口 |
| `dashboard [--no-open]` | 打开网页仪表盘窗口（确保服务在运行） |
| `start` | 前台启动服务并打开仪表盘 |
| `agent -m "一句话" [--json] [--image 图片]` | 一句话执行（可带图片，多模态模型看图） |
| `--agent <id> chat` | 和指定智能体聊天（各自记忆/配置隔离） |
| `infer "一句话"` | 文本推理一句话 |
| `resume [对话id]` | 列出/恢复历史对话继续聊 |
| `message send\|list` | 发消息（可 `--channel feishu`）/看最近消息 |
| `attach` / `connect` | 打印接入信息（仪表盘/API/MCP 客户端配置） |
| 聊天内 `/stop` | 停止当前任务（杀正在执行的命令进程树，立即能发新消息） |
| 聊天内 `/restart` | 重启 Agent 服务（几秒后自动回来） |

### 服务
| 命令 | 说明 |
|---|---|
| `stop` | 关闭 Agent 服务（同 gateway stop） |
| `restart` | 重启 Agent 服务（同 gateway restart） |
| `gateway run` | 前台运行本地服务 |
| `gateway start\|stop\|restart\|status` | 后台服务启停（pid 文件） |
| `gateway install\|uninstall` | 开机自启（Windows 任务计划/macOS LaunchAgent/Linux systemd） |
| `gateway health\|probe\|call\|discover` | 健康检查/探测/远程调用/服务发现 |
| `gateway auth-token [rotate]` | 本地服务令牌 |
| `gateway usage-cost` | 用量粗算（非账单） |
| `daemon ...` | gateway 的别名 |
| `status [--all\|--deep\|--usage\|--json]` | 总览：版本/运行时/服务/模型/通道 |
| `health` | 服务健康状态 |
| `logs [--follow\|--limit n\|--json]` | 看服务日志（data/logs/olaagent.log） |
| `system heartbeat last\|enable\|disable\|run` | 主动心跳（定时检查提醒/通道/HEARTBEAT.md 清单） |
| `system event <话>` / `system presence` | 记录系统事件/在线状态 |
| `triage` | 生成诊断包（配置掩码，不含 Key 明文） |

### 通道与设备
| 命令 | 说明 |
|---|---|
| `channels add [通道] [--wizard]\|remove\|list\|status` | 通道中文配置向导（分步说明/掩码凭证/测连接）/开关与状态 |
| `channels login\|logout` | 飞书/Telegram/Discord/WhatsApp/微信凭证存取（本机） |
| `channels logs\|capabilities\|resolve\|dead-letters\|doctor [--test]\|pair telegram <码>\|test <通道>` | 通道日志/能力/名称解析/投递失败/逐通道体检/Telegram 配对批准/webhook 真发测试 |
| `pairing list\|approve <配对码>` | 设备配对 |
| `devices list\|approve\|reject\|revoke\|rotate` | 设备管理 |
| `qr` | 终端打印配对信息与 ASCII 图案 |
| `nodes list` / `node list\|run <话>` | 节点列表/在节点上执行 |
| `directory list` | 通道/智能体/设备目录 |

### 模型与记忆
| 命令 | 说明 |
|---|---|
| `models list [关键词]\|status\|set <模型>` | 51 家服务商分组列表（国内16/国际25/本地6/云平台3/自定义）/状态/切换，详见 docs/providers.md |
| `models fallbacks\|aliases\|auth\|scan [--all]` | 备用链（主模型失败自动切换，支持 服务商:模型）/别名解析/鉴权状态/51 家服务商清单+本地服务探测（Ollama/LM Studio/vLLM 等） |
| `agents list\|add\|delete\|bind\|unbind\|bindings\|set-identity\|route\|spawn\|tasks\|cancel\|goals` | 多智能体管理/路由/子代理后台任务/目标跟踪 |
| `memory status\|search\|index\|daily\|organize\|forget\|reset` | 记忆混合检索（TF-IDF+关键词）/每日笔记/分层整理 |
| `learn status\|on\|off\|review\|forget <id>\|approve <技能>\|consolidate\|upgrade-check\|upgrade` | 自主学习：经验/教训/自创技能/画像整理/自我升级（详见 docs/self-learning.md） |
| `sessions list\|create\|search\|rename\|delete\|show\|tail\|export\|archive\|cleanup` | 多会话管理 |

### 自动化
| 命令 | 说明 |
|---|---|
| `cron add\|list\|edit\|run\|runs\|enable\|disable\|rm\|status\|watchers` | 定时任务（cron 表达式 `--expr "0 9 * * 1-5"` / `--every` / `--at`，动作 message/command/notify，`--alert` 失败告警）+ 文件/网页 watcher |
| `automations ...` | cron 的别名 |
| `hooks list\|add\|remove\|trigger` | 事件钩子（动作可加 command:/message: 前缀） |
| `webhooks list\|add\|remove` | webhook 接收触发（`--token/--action-type/--action/--alert`，外部 POST 到 `/hooks/<名字>`） |

### 技能、插件与 MCP
| 命令 | 说明 |
|---|---|
| `skills search\|install\|update\|list\|info\|check\|verify\|library\|remove` | 技能市场（106 个内置技能，registry/skills.json 索引）：搜索/安装到 abilities/离线优先/更新/卸载 |
| `plugins list\|search\|inspect\|install\|uninstall\|update\|enable\|disable\|doctor\|init\|tools` | 插件市场（30 个内置插件，registry/plugins.json 索引）：安装/启停/工具注册进大脑/doctor 加载检查 |
| `mcp add <名字> <命令...>` / `mcp add <名字> --url <地址>` | 添加 MCP 服务器（stdio/HTTP） |
| `mcp list\|show\|probe\|tools\|call\|login\|remove` | MCP 管理与手动调用 |
| `mcp serve` | 把 olaagent 自己的工具以 MCP stdio 协议暴露给外部客户端 |

### 安全
| 命令 | 说明 |
|---|---|
| `security audit` | 安全审计（加密/工具策略/白名单/webhook token/自动化真检查） |
| `approvals get` / `approvals allowlist add\|remove` / `approvals tools list\|set\|unset` | 命令审批/白名单/按工具 allow-ask-deny 策略 |
| `exec-policy [confirm\|allowlist\|deny]` | 命令执行策略 |
| `sandbox list\|recreate\|explain` | 电脑操控权限说明（自由度/文件权限） |
| `secrets status\|encrypt\|reload\|audit\|configure` | 凭证加密状态/明文迁移/审计（不显示明文） |

### 其它
| 命令 | 说明 |
|---|---|
| `browser status\|open\|doctor` | 可视化浏览器自动化状态/打开/自检（Agent 光标） |
| `usage [--json]` | 用量统计（token/模型/估算费用） |
| `docs [关键词]` | 本地文档列表/搜索 |
| `completion powershell\|bash` | 终端补全脚本 |
| `storage status` | 存储占用 |
| `transcripts list` | 对话记录列表 |
| `users list` | 用户列表（单机版） |
| `version` / `help` | 版本/帮助 |

## 10 轮对齐对比记录

对照同类智能体 CLI 的公开命令参考，逐类别核对 olaagent 是否对齐。
结论口径：每一类都已对齐实现；个别能力受单机形态限制，用等价方案实现并诚实标注。

| 轮次 | 类别 | 对齐结果 |
|---|---|---|
| 1 | 安装配置 | onboard/setup/configure/config 全子命令/doctor/update/backup/reset/uninstall/migrate 全部对齐；migrate 支持 markdown 记忆与通用 JSON 导入 |
| 2 | 聊天窗口 | tui/chat/terminal/agent/resume/message/dashboard/attach 全部对齐；另有 start 前台启动 |
| 3 | 服务管理 | gateway 全子命令（run/install/uninstall/start/stop/restart/status/health/probe/call/discover/auth-token/usage-cost）+ daemon 别名 + status/health/logs/system/triage 全部对齐 |
| 4 | 通道设备 | channels 全子命令/pairing/devices/qr/nodes/node/directory 全部对齐；qr 为终端配对信息+ASCII 图案（非标准二维码编码，配对码可手动输入，属等价方案）；飞书双向原生+Telegram 深化+Discord 网关接收+企业微信/钉钉 webhook |
| 5 | 模型 | models 全子命令 + agents 管理全部对齐；51 家服务商预设（Claude/Gemini 原生协议，其余 OpenAI 兼容），scan 真探测本地服务，备用链跨服务商真切换 |
| 6 | 记忆会话 | memory/sessions 全子命令对齐；TF-IDF 混合检索/每日笔记/分层整理，会话搜索重命名删除 |
| 7 | 自动化 | cron/automations/hooks/webhooks 全部对齐；cron 表达式/间隔/每日、watcher、webhook 触发、失败告警，服务运行时自动触发 |
| 8 | 技能插件 | skills/plugins 全子命令对齐；内置市场：106 个技能（skills-library/）+ 30 个双语言代码插件（plugins/，工具注册进大脑），registry 索引搜索/安装，离线优先、GitHub raw 兜底 |
| 9 | MCP | 客户端（stdio+HTTP，工具注册进大脑工具表）与服务端（mcp serve）双向对齐，mock 服务器端到端测试通过 |
| 10 | 安全与其它 | security/approvals/exec-policy/sandbox/secrets/browser/docs/completion/connect/storage/transcripts/users 全部对齐 |

最终结论：命令体系已对齐，64 个顶层命令 + 177 个子命令/选项（新增 learn 自主学习），
Python 与 Node 双版一致。诚实标注的等价/限制：qr 为 ASCII 配对图案、
update 已接 GitHub 真更新（查版/dry-run/一键覆盖保留数据）。

## 12 项能力补齐状态

| # | 能力 | 状态 |
|---|---|---|
| 1 | 通道真接入 | 飞书双向原生、Telegram 深化、Discord 网关接收已实现（mock 测试通过）；WhatsApp/微信资质限制并给替代方案 |
| 2 | 浏览器操作 | 可视化 CDP 自动化：可见窗口、Agent 光标覆盖层、平滑移动/点击涟漪/逐字输入、高亮目标、仪表盘步骤同步+暂停/停止、敏感按钮确认；无 Edge/Chrome 时中文报错 |
| 3 | 开机自启 | gateway install/uninstall：Windows 计划任务、macOS launchd、Linux systemd user |
| 4 | 用量统计 | 每次大脑调用记录 token/模型/估算费用，usage 命令 + 仪表盘展示 |
| 5 | 备份恢复 | backup create/verify/restore 全链路测试通过 |
| 6 | 语音 | 仪表盘语音输入（浏览器识别）+ 朗读（speechSynthesis）；STT Whisper 兼容接口层（stt_base_url 配置） |
| 7 | 看图 | 网页发图 + agent --image；多模态模型传图，非多模态中文提示 |
| 8 | 多智能体 | agents add 隔离目录、bind/route 路由、spawn 子代理后台并行、goals 目标跟踪 |
| 9 | 主动心跳 | system heartbeat 定时检查提醒/通道/HEARTBEAT.md 并通知 |
| 10 | 技能/插件市场 | 内置市场 106 技能 + 30 插件（registry 索引、搜索/安装/更新/启停/doctor）；另可 skills install github:用户/仓库/路径、plugins install npm:包名 / github:用户/仓库 |
| 11 | 发布渠道 | packaging/ 下 winget/Scoop/Homebrew 清单 + Dockerfile/docker-compose（哈希占位，发布时替换） |
| 12 | 桌面端 exe | electron-builder NSIS+portable 配置完整，新版 logo，打包步骤见 README（需 Windows 真机打包） |


## 电脑操控（大脑工具，聊天里直接说目标就行）

文件全盘（`list_files/read_file/write_file/make_folder/move_file/copy_file/
delete_file/search_files/open_file`，路径可用「桌面/名字」等别名或绝对路径）、
命令与进程（`run_command/list_processes/kill_process`）、桌面
（`screenshot_screen/mouse_move/mouse_click/mouse_drag/keyboard_type/
keyboard_hotkey/open_app/open_target/wait_window/visual_click/
takeover_status/list_windows/focus_window/clipboard_get/
clipboard_set/system_info/set_volume/set_brightness`）、自我更新
（`check_update/self_update`）。自由度三档默认高：
`olaagent config set freedom=high|medium|low`，仪表盘「电脑」页可切换并
查看实时截图、鼠标/目标位置、当前步骤，并可暂停/恢复/停止接管。
可靠接管顺序：open_target 路径直达 → 快捷键 → visual_click 截图定位验证重试。
详见 [docs/computer-control.md](docs/computer-control.md)。

## 客户端与大脑新工具

桌面客户端/仪表盘：对话列表、真流式、Markdown/代码复制、模型切换、任务页
（子代理/目标/自动化）、市场、学习、电脑记录、完整设置、深浅色、托盘、
Alt+Space 快捷键、开机自启、窗口记忆、一键更新。打包：
`cd desktop && npm install && npm run dist:win`（NSIS+portable，需 Windows 验证）。

大脑新工具：`search_memory`、`spawn_subagent`、`list_subagents`、
`collect_subagents`、`search_sessions`、`create_goal`、`list_goals`、
`update_goal`、`web_search`、`web_fetch`、`generate_image`、
`text_to_speech`、`send_voice_message`、`read_document`、`write_document`
（另有电脑操控与 check/self update）。重型命令：`agents set-model/collect`、
`sessions group/groups/pin/archive`、`cron add --tz/--trigger stream`、
`secrets vault`、`approvals exec allow-once|allow-always`、
`approvals tools --agent`、`skills audit`。详见 docs/heavy.md。
