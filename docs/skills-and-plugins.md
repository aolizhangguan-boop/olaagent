# 技能与插件开发者指南

olaagent 有两层扩展：

- **技能（skills）**：一份 Markdown 说明书，教 ola「遇到这类事按什么步骤做」。
  装进 `abilities/` 后，下次对话自动加载进系统提示。不用写代码。
- **插件（plugins）**：一段代码，给大脑注册新工具（查天气、记待办、算数……）。
  Python 和 Node 双入口，两个运行时共用同一份安装登记和数据。

内置市场：技能库 `skills-library/`（106 个技能）、插件 `plugins/`（30 个插件）、
索引 `registry/skills.json` / `registry/plugins.json`。

## 用户怎么装

```bash
olaagent skills library            # 看技能市场全部技能
olaagent skills search 英语         # 按关键词搜技能（名字/说明/标签）
olaagent skills install 英语陪练    # 按中文名装（也可以用 id：english-coach）
olaagent skills list               # 看已安装技能
olaagent skills info 英语陪练       # 看技能说明和全文
olaagent skills check 英语陪练      # 检查技能文件是否完整
olaagent skills update             # 已安装技能更新到市场最新版
olaagent skills remove 英语陪练      # 卸载技能

olaagent plugins search            # 看插件市场全部插件
olaagent plugins search 天气        # 搜插件
olaagent plugins install weather   # 按 id 装（也可以用中文名：天气查询）
olaagent plugins list              # 看已安装插件
olaagent plugins tools             # 看已开启插件给大脑注册了哪些工具
olaagent plugins disable weather   # 关闭插件（工具立刻下线）
olaagent plugins enable weather    # 重新开启
olaagent plugins doctor            # 检查每个插件能否正常加载
olaagent plugins update weather    # 从市场更新插件
olaagent plugins uninstall weather # 卸载（文件保留在 workspace/plugins/）
```

安装是**离线优先**的：本地有技能库/插件目录就直接复制；
本地没有（比如只装了程序本体）才从 GitHub raw 地址下载。
镜像源可用环境变量换：`OLA_REGISTRY_RAW=https://你的镜像/olaagent/main`。

其它安装方式（原有，继续可用）：

```bash
olaagent skills install github:用户/仓库/路径.md   # 从任意 GitHub 仓库装技能
olaagent skills install ./我的技能.md              # 从本地文件装
olaagent plugins install ./我的插件目录            # 从本地目录装插件
olaagent plugins install npm:包名                  # 从 npm 装插件
olaagent plugins install github:用户/仓库          # 从 GitHub 装插件
```

## 怎么写自己的技能

一个技能就是一个 Markdown 文件。推荐格式（和内置技能库一致）：

```markdown
# 技能中文名
> 一句话说明这个技能干什么

## 说明
解决什么问题、适合谁，2-4 句。

## 触发场景
- 用户会怎么说（3-5 条真实说法）

## 步骤
1. 先问清什么 / 先用什么工具查什么
2. 具体怎么做，写清产出格式、存到 workspace 哪里
3. ……（6-10 步，越具体 ola 做得越稳）

## 示例
用户：……
ola：（给一个具体样例产出，不要只写省略号）

## 注意
- 边界和防坑：抓不到不要编、危险操作先确认、涉及钱/健康提醒核实
```

ola 能调用的工具（在步骤里点名，ola 就会用）：
`get_current_time`、`fetch_url`、`read_file`、`write_file`、`list_files`、
`remember`、`create_reminder`、`list_reminders`、`run_command`（先确认）、
`browser_open` / `browser_click` / `browser_type` / `browser_extract` /
`browser_screenshot`、`send_feishu`（配了飞书时），
以及已开启插件和 MCP 注册的工具。

写好后两种装法：

1. 直接把文件放进应用目录的 `abilities/`，文件名就是技能名；
2. 或 `olaagent skills install ./技能文件.md`。

## 怎么写自己的插件

最快：`olaagent plugins init 我的插件`，会在 `workspace/plugins/` 生成
可运行的双语言脚手架并自动开启，改里面的工具就行。

一个插件目录长这样：

```
my-plugin/
  manifest.json   # 清单：id/名字/版本/说明/工具声明
  plugin.py       # Python 入口
  plugin.js       # Node 入口
  README.md       # 说明
```

`manifest.json`：

```json
{
  "id": "my-plugin",
  "name": "我的插件",
  "version": "1.0.0",
  "description": "一句话说明",
  "author": "你的名字",
  "tags": ["工具"],
  "entry": { "python": "plugin.py", "node": "plugin.js" },
  "tools": [
    {
      "name": "my_tool",
      "description": "工具干什么（大脑靠这句决定要不要调用）",
      "parameters": {
        "type": "object",
        "properties": { "text": { "type": "string", "description": "参数说明" } },
        "required": ["text"]
      }
    }
  ]
}
```

Python 入口（`plugin.py`）：模块级 `TOOLS` + `call_tool(name, args, ctx)`，
或 `register(api)` + `api.add_tool(name, description, parameters, fn)` 二选一。

```python
TOOLS = [{
    "name": "my_tool",
    "description": "工具干什么",
    "parameters": {"type": "object",
                   "properties": {"text": {"type": "string"}},
                   "required": ["text"]},
}]

def call_tool(name, args, ctx):
    if name == "my_tool":
        return "收到：" + str(args.get("text", ""))
    return "未知工具：" + name
```

Node 入口（`plugin.js`）：导出 `tools` + `callTool(name, args, ctx)`（可 async）。

```js
"use strict";
const TOOLS = [{
  name: "my_tool",
  description: "工具干什么",
  parameters: { type: "object",
    properties: { text: { type: "string" } }, required: ["text"] },
}];
async function callTool(name, args, ctx) {
  if (name === "my_tool") return "收到：" + (args.text || "");
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
```

`ctx` 里有什么（双版一致）：

| 字段 | 说明 |
|---|---|
| `app_home` | 应用根目录 |
| `workspace` | workspace 目录（文件沙箱） |
| `data_dir` | data 目录（会话/提醒等） |
| `plugin_dir` | 插件自己的目录 |
| `plugin_data_dir` | 插件专属数据目录 `data/plugin-data/<id>/`，存自己的数据放这里 |
| `config` | 当前配置（注意：含 API Key，不要外传、不要写进日志） |

规则：

- 工具名全局唯一，建议带插件前缀；重名工具会被跳过，`plugins doctor` 会报。
- 工具返回字符串（或可 JSON 化的对象）；报错就返回一句人话，不要抛异常崩掉对话。
- 需要联网的工具，失败时明确说失败，不要编结果。
- 插件代码在本机以你的权限运行——只装你信任的插件（见 SECURITY.md）。

装自己的插件：`olaagent plugins install ./my-plugin`，
然后 `olaagent plugins tools` 确认工具注册上了，再去聊天里试。

## 怎么投稿进内置市场

1. 技能：把 `skills-library/<英文id>/SKILL.md` 按上面格式写好；
   插件：把 `plugins/<英文id>/` 四个文件写好（双入口都要能跑）。
2. 在 `registry/skills.json` 或 `registry/plugins.json` 加一条索引：
   `id / name / description / version / author / path / tags`
   （插件再加 `tools` 工具名列表和 `files` 文件列表，在线安装靠它下载）。
3. 提 Pull Request。审核标准：步骤具体、示例真实、双版一致、
   不收集用户数据、不硬编码任何 Key。

## 内置插件一览

| 插件 | id | 工具 |
|---|---|---|
| 天气查询 | weather | weather_query（Open-Meteo 免费接口，不用 Key） |
| 计算器 | calculator | calculator（安全求值，不执行任意代码） |
| 待办清单 | todo | todo_add / todo_list / todo_done / todo_remove |
| 笔记 | notes | note_add / note_list / note_search / note_delete |
| 番茄钟 | pomodoro | pomodoro_start / pomodoro_status / pomodoro_cancel |
| 单位换算 | unit-converter | unit_convert（支持斤、亩、公里等中文单位） |
