# olaagent 架构说明

这是属于你自己的智能体。这份说明写给你看：看懂它怎么运转，以后自己往上加东西。

## 一句话原理

智能体 = 大脑（大模型）+ 循环（想一步、做一步、看结果、再想）+ 工具（手）+ 记忆 + 通道（耳朵和嘴巴）。
olaagent 把这几样拆成一层一层的文件夹，每层只管自己的事，改一处不牵连全身。

## 目录地图

```
olaagent/                  ← 应用根目录（装到电脑上的就是这一整个文件夹）
├─ agent.py                启动垫片：双击/命令都从这里进，再转到包里
├─ VERSION                 版本号（现在 12.16.1.2，原 12.16.0.11 改名；按日期：月.日.1.序号（ola 定版，12.16.1.1 起，后续 12.16.1.2、12.16.1.3 递增））
├─ identity.md             ola 是谁、什么性格（你能直接改）
├─ owner.md                主人的资料（你能直接改）
├─ memory.md               长期记忆（ola 记住的事都在这，你也能改）
├─ abilities/              本事文件夹：放一个 .md 说明文件，ola 就多学一样本事
├─ workspace/              ola 干活的文件夹（默认高自由也可操作全盘）
├─ data/                   对话记录、提醒、通知（自动生成，不用管）
├─ config.json             设置和加密凭证（自动生成，只在你电脑上）
├─ tests/                  测试：改完代码跑一遍，确认没改坏
└─ olaagent/               程序包（真正的代码，按层分）
   ├─ core/                核心层
   │  ├─ config.py         路径/服务商/凭证加密/自由度/工具策略
   │  ├─ brain.py          大脑调用与真流式（OpenAI/Claude/Gemini）
   │  ├─ loop.py           智能体循环与事件流；审批也在这
   │  ├─ sessions.py       多会话搜索/重命名/删除
   │  ├─ tasks.py          子代理/目标/多智能体路由
   │  ├─ automation.py     cron 表达式/watcher/webhook/失败告警
   │  ├─ takeover.py       可靠接管状态/直达计划/坐标换算/暂停
   │  ├─ memory_search.py  TF-IDF 记忆检索/每日笔记
   │  └─ security.py       安全审计
   ├─ channels/            通道层（ola 的耳朵和嘴巴）
   │  ├─ web.py            网页窗口通道 + 本地服务（只监听 127.0.0.1）
   │  ├─ terminal.py       终端聊天通道
   │  └─ im.py             飞书/Telegram/Discord/企微/钉钉通道
   ├─ tools/               工具层（ola 的手）
   │  ├─ files.py          全盘文件（权限模式+系统目录拦截）
   │  ├─ command.py        运行电脑命令（危险永远确认）
   │  ├─ desktop.py        截图/平滑鼠标/键盘/窗口/视觉定位点击/剪贴板/更新
   │  ├─ web.py            抓网页转文本
   │  ├─ memory_tool.py    记进长期记忆
   │  ├─ reminders.py      创建/查看提醒
   │  ├─ clock.py          看当前时间
   │  ├─ feishu.py         往飞书群发消息
   │  └─ registry.py       工具注册表：有哪些工具、按名字分发
   ├─ memory/store.py      记忆层：读性格/资料/记忆，拼系统提示
   ├─ abilities/loader.py  本事层：加载 abilities/ 里的本事说明
   ├─ scheduler/           调度层：定时提醒后台，到点发通知
   ├─ cli/                 命令行层
   │  ├─ main.py           命令入口：olaagent <命令> 分发
   │  ├─ setup.py          向导：模型/Key/通道/自由度/备用/语音/桌面
   │  ├─ commands.py       models/channels/config/doctor/update
   │  └─ prompts.py        终端提问小工具（菜单、掩码输入）
   └─ ui/                  界面层
      ├─ index.html        客户端界面（对话/流式/任务/市场/学习/电脑/设置）
      └─ page.py           把界面文件读进来
```

## 一句话是怎么被处理的（数据怎么流）

1. 你在窗口或终端发一句话 → 通道层（channels/）收到
2. 核心循环（core/loop.py）把你的话，加上性格+记忆+本事拼成的系统提示
   （memory/store.py），一起交给大脑（core/brain.py）
3. 大脑要么直接回话，要么说“我要用某个工具”
4. 循环去工具层执行；普通操作默认直接做，危险操作或工具策略 ask
   时先弹窗/在终端问你，你点头才执行
5. 工具结果回喂给大脑，大脑接着想下一步，直到事情做完
6. 回复经通道层回到你眼前；对话存进 data/，重要的事记进 memory.md

提醒与自动化是另一条线：scheduler/ 后台检查提醒、cron 表达式与 watcher，
到点/变化时触发动作，失败告警。

## 怎么自己扩展

### 加一个新本事（不用写代码）
往 `abilities/` 文件夹放一个 `.md` 文件，写清“什么时候用、怎么做”，
下次对话 ola 就自动学会。现有的 `英语陪练.md`、`每日简报.md` 就是例子。

### 加一个新工具（写一点代码）
1. 在 `olaagent/tools/` 下新建文件，写一个函数：收参数字典，返回字符串结果
2. 在 `olaagent/tools/registry.py` 的 `execute_tool` 里加一行分发
3. 在 `tool_definitions` 里加一条定义，大脑才知道有这个工具、什么时候用
4. 跑一遍 tests/ 里的测试，确认没改坏

### 加一个新通道（比如以后接微信/Telegram）
1. 在 `olaagent/channels/` 下新建文件
2. 收到消息时调用 `core.loop.start_chat(会话id, 消息文本)`，
   把返回的 `reply` 发回去；返回 `pending_approval` 时要先问 ola 确认命令，
   再调用 `resolve_approval(approval_id, True/False)`
3. 在 `core/config.py` 的 CHANNELS 清单里加一项，向导里就能选了

### 换大脑 / 加服务商
`core/config.py` 的 PROVIDERS 清单里加一项（名字、接口地址、常用模型），
只要接口是 OpenAI 兼容格式，向导和 models 命令会自动出现新选项。

### 改界面长相
改 `olaagent/ui/index.html`，颜色、布局都在里面。ola 喜欢浅蓝，别改成绿色。

## 安全边界（别拆掉）

- 本地服务只监听 127.0.0.1，外面的人连不进来
- 默认高自由可全盘操作；系统关键目录写入拦截，删除进回收站
- 危险命令永远确认，拒绝了不许换说法重试；工具可 allow/ask/deny
- 凭证在本机 config.json 加密保存，界面和命令只显示掩码

## 怎么跑测试

在应用根目录打开终端：

```
python tests/test_e2e.py     网页窗口全链路（22 项）
python tests/test_cli.py     终端命令与向导（25 项）
python tests/test_structure.py  模块结构检查
```

全部显示 PASS 才算没改坏。测试用的是假大脑，不花你的 Key 额度。
