# 重型版能力清单（12.16.0.11）

ola 要的是重型版、像龙虾那样。这一版把子代理、自动化、安全、语义记忆、
联网搜索先行做实，其余清单逐项补齐。双运行时（Python/Node）一致。

## 1. 子代理编排

- `spawn_subagent`：可见/隐藏（visibility）、并行（最多 3 个真后台线程，
  超出排队）、可覆盖 model/provider/thinking、可指定 agent。
- `collect_subagents`：汇总结果（完成/失败/进行中 + 每条摘要），可 wait 等完。
- 会话：分组（group）、归档/取消归档、置顶、跨会话全文搜索
  （标题+全部消息，含归档，带命中片段）。
- 终端：`agents spawn --hidden --model x --thinking high`、
  `agents collect`、`sessions group|groups|pin|archive|search`。
- 界面：会话侧栏分组折叠、任务看板五列、进度卡片、提问卡片。

## 2. 高级自动化

- cron 表达式 + 时区（`--tz Asia/Shanghai`，无 tzdata 时支持 UTC+8）。
- 触发方式：`cron` 表达式、`at`（HH:MM 每日或 ISO 一次性）、
  `every`（分钟/秒）、`stream`（文件/网址/命令输出内容变化触发）。
- watcher：文件/网页变化、条件正则 `condition_regex`、条件脚本
  `condition_script`（stdin 读触发文本，退出码 0 才触发，危险命令拒绝）、
  去重窗口 `dedupe_window_seconds`、自适应 pacing（久无变化自动拉长
  检查间隔，变化后恢复）。
- 投递失败：告警按通道路由逐个投递、指数退避重试，仍失败写死信
  （automation_summary 的 dead_letters 可查）。

## 3. 通道深度

- 飞书：双向事件/话题/卡片按钮/图片文件 + pin/unpin、reaction、
  群成员查询、群信息查询。
- Telegram：文本/按钮/图片/文件/语音/动画、pin、编辑消息、callback。
- Discord：Bot 网关长连接接收 + REST 发送/reaction/pin/历史消息。
- 企业微信/钉钉：群 webhook 发送（接收需企业应用回调资质）。
- WhatsApp/微信：资质限制，替代方案飞书/企业微信/Telegram。

## 4. 安全体系

- Secrets 保险箱：`secrets vault set 名字` 掩码录入，加密存
  `data/vault.json`；config 里只写 `secret://名字` 引用，运行时才解密，
  明文不落 config；`secrets vault list` 只看掩码。
- exec 审批：`approvals exec allow-once <命令>` 只放行一次、
  `allow-always` 长期白名单；提问卡片可点「允许一次/总是允许/拒绝」。
  危险命令永远确认，不能预批准。
- 出网 allowlist：`config set egress_mode=allowlist` +
  `egress_allowlist=example.com,*.bing.com`，web_search/web_fetch
  只放行名单域名（本机永远放行）。
- 按 agent 工具策略：`approvals tools --agent <id> set mouse_click deny`，
  agent 专属优先于全局，支持通配。
- 技能安全审计：`skills audit` 扫描技能/插件的执行命令/删文件/
  读凭证/联网外发/改系统/混淆代码模式；`security audit` 汇总检查。

## 5. 语义记忆

- TF-IDF + 关键词 + 同义词扩展（电脑/计算机、偏好/喜欢等双向）+
  本地零依赖哈希嵌入向量（256 维，词+字 ngram）余弦相似度混合排序。
- 每日笔记 `memory/*.md`、分层整理（长期/主人/每日/会话/经验/教训/本事）、
  索引落 `data/memory_index.json`（含 embedding）。

## 6. 模型路由

- 按 agent 配模型：`agents set-model <id> <模型> --provider x --thinking high`。
- 子代理模型覆盖：spawn 时 model/provider/thinking 优先于 agent 配置。
- thinking 档位 off/low/medium/high/auto：映射温度/输出上限/
  OpenAI reasoning_effort、Anthropic thinking budget、Gemini 输出上限。
  全局 `config set thinking=high`。

## 7. 界面

- 会话侧栏分组折叠、归档开关、置顶、移动分组。
- 任务看板：排队/运行中/已完成/失败/已取消五列 + collect 汇总。
- 进度卡片：运行中子代理实时进度。
- 提问卡片：待批准动作醒目显示，允许一次/总是允许/拒绝。

## 8. 联网搜索

- `web_search`：DuckDuckGo 免费源开箱可用；可配 Brave/Tavily/SerpApi/
  custom（`config set search_provider=brave search_api_key=...`，
  Key 可用保险箱引用）。
- `web_fetch`：抓取结果页转文本（受出网 allowlist 约束）。

## 9. 媒体与文档

- `generate_image`：OpenAI 兼容图像接口，保存 workspace/images。
- `text_to_speech` / `send_voice_message`：TTS 合成并可发飞书/Telegram 语音。
- `read_document` / `write_document`：零依赖 docx/xlsx 读写
  （zip+XML），txt/md/csv 直接读写。

## 10. setup 重型预设

向导第 11 步选重型版：自动装常用技能插件（每日简报/英语陪练/文件整理/
联网研究/写作/代码 + 计算器/笔记/待办/天气/日历/RSS/网页标题）、
开联网搜索与 thinking auto，并提醒补备用模型与通道。装完即重型可用。

## 诚实限制

- 哈希嵌入不是神经网络语义模型；同义词表是内置常用词，冷门同义靠 TF-IDF。
- 飞书长连接未内置（事件回调需公网/内网穿透）；WhatsApp/微信受资质限制。
- 图像/TTS 需配置对应接口与 Key（浏览器朗读零配置但不生成文件）。
- Windows/macOS 真机桌面与通道机器人仍待实测。
