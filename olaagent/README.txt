olaagent v3 —— 属于你自己的智能体（大工程版）
================================

这是属于你自己的智能体，名字叫 ola，住在你的电脑里。
它能聊天、能动手干活（读写文件、抓网页、记事情、到点提醒），
运行电脑命令之前会先问你，你点头它才做。
大脑、模型、通道、版本通道，都由你在终端里自己选。




1. 把 zip 解压到一个文件夹里（比如桌面上），不要在压缩包里直接打开。
2. 在解压出来的 olaagent 文件夹里打开终端：
按住 Shift 点鼠标右键，选「在此处打开 PowerShell 窗口」
（或者先打开 PowerShell，再 cd 到这个文件夹）。
3. 在终端里运行这一行：

.\安装.bat

也可以直接双击「安装.bat」，效果一样。
4. 安装程序会把 olaagent 装到你电脑的 AppData 里、放好桌面快捷方式、
让终端认识 olaagent 这个命令，然后自动打开配置向导。
5. 配置向导一步步带你选：
第 1 步 选大脑服务商（DeepSeek / 通义千问 / Kimi / 智谱 /
OpenAI 兼容自定义 / Ollama 本地）
第 2 步 选模型
第 3 步 粘贴 API Key（输入时不显示是正常的；Ollama 本地不用 Key）
第 4 步 选通道（网页窗口 / 终端聊天 / 飞书群 webhook / 飞书机器人）
第 5 步 选版本通道（稳定版 / 尝鲜版）
第 6 步 确认名字（默认就叫 ola）
Key 只存在你这台电脑上，不要发给任何人。
6. 装完后新开一个终端（旧终端不认识新命令），敲：

olaagent start

聊天窗口就打开了。或者敲 olaagent chat，直接在终端里聊。




olaagent setup 配置向导：重新选服务商 / 模型 / 通道 / 版本通道
olaagent start 启动 ola，打开聊天窗口
olaagent chat 在终端里和 ola 聊天（运行命令前会问你 y/n）
olaagent config 看当前配置（Key 只显示掩码，不露明文）
olaagent config set model=deepseek-reasoner 这样改单个设置
olaagent models 看可选的服务商和模型
olaagent channels 看通道和开通状态
olaagent doctor 自检：环境、配置、端口、记忆文件
olaagent update 按所选版本通道检查更新
olaagent version 看版本
olaagent --help 看全部命令




双击「启动.bat」也能直接用，不用安装。
区别是：没安装的话，终端里敲 olaagent 命令会不认识，
只能双击启动；安装后任何终端里都能敲命令。




- 你好，你是谁？
- 帮我在 workspace 里写一个文件，名字叫 hello.txt，里面写：你好，我是 ola。
- 记住：我喜欢喝咖啡。——然后关掉重开，再问它：我喜欢喝什么？
- 1分钟后提醒我喝水。
- 教我一句英语：我想学得更快。




在终端运行.\卸载.bat，或者双击「卸载.bat」。
它会先问你要不要保留记忆和配置：保留的话以后重装能接着用，
不保留就全部删干净。桌面快捷方式和 olaagent 命令也会一起移除。




安装程序会一步步告诉你怎么装，并自动打开 Python 下载页面。
安装时记得勾选最下面的「Add python.exe to PATH」，装完重新运行安装。




- 安装.bat / install.ps1 终端安装（装到 AppData、加命令、进配置向导）
- 卸载.bat / uninstall.ps1 卸载（可选择保留记忆）
- 启动.bat 不安装直接双击启动
- agent.py 启动垫片（双击/命令从这里进）
- olaagent/ 程序包：core 核心、channels 通道、tools 工具、memory 记忆、
  abilities 本事加载、scheduler 定时提醒、cli 命令行、ui 界面
- ARCHITECTURE.md 架构说明：每层干什么、怎么自己加新通道/新工具/新本事
- CHANGELOG.md 更新记录；VERSION 版本号
- tests/ 测试：改完代码跑一遍确认没改坏（见 ARCHITECTURE.md）
- identity.md ola 是谁、什么性格（改名字改性格改这里）
- owner.md 主人的资料
- memory.md ola 的长期记忆（它记住的事都在这里，你也能直接改）
- abilities/ ola 的本事文件夹：往里放一个新的.md 文件，它就多学一样本事
- workspace/ ola 干活的工作文件夹（它也能读写桌面、文档等全盘文件）
- data/ 对话记录和提醒（自动生成，不用管）
- config.json 设置和 Key（自动生成，只在你电脑上，别发给别人）




配置向导里选「飞书群 webhook」并填地址后，ola 能往你的飞书群里发消息。
选「飞书机器人」可以先把 App ID / App Secret 存好，
但「你在手机飞书上发消息、电脑上的 ola 收到并干活」这一半还没做，
是下一步（二期）要加的，现在不要指望它能收飞书消息。




- ola 只在你自己的电脑上运行（127.0.0.1），外面的人连不进来。
- 普通命令直接执行，危险命令（格式化、关机等）永远先问你，你拒绝它就不运行。
- 它能操作你整台电脑的文件（含桌面）；自由度可在仪表盘「电脑」页或 config set freedom 调低，危险操作永远先问你。
- Key 和飞书 Secret 只存在本机 config.json，界面和命令里都只显示掩码。
