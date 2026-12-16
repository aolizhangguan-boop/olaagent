# MCP 接入指南
> 把外部 MCP 工具服务器接进 olaagent，或把 olaagent 自己的工具
> 暴露给外部客户端。

## 说明
MCP（Model Context Protocol）是给 AI 接外部工具的标准接
口。olaagent 双向支持：
作为客户端接入别人的 MCP 服务器（文件系统、数据库、搜索等），
工具会注册进大脑工具表直接调用；
作为服务端用 `olaagent mcp serve` 把自己的工具暴露给外部 MC
P 客户端。
适合想扩展 ola 能力、或把 ola 嵌进其它工具链的用户。

## 触发场景
- 怎么给 olaagent 接一个文件系统的 MCP
- 我有个 MCP 服务器地址，怎么连上
- 接上了吗，现在有哪些 MCP 工具能用
- 怎么让别的客户端调用 olaagent 的工具
- MCP 连不上，帮我排查一下

## 步骤
1. 先问清接入方向：接外部服务器进来（客户端模式），还是把 olaagent 暴露出去（
  服务端模式）；再问服务器类型是本地命令（stdio）还是远程地址（HTTP）。
2. 客户端-本地命令型：用 run_command 执行添加命令，
  格式 `olaagent mcp add <名字> <启动命令...>`，
  例如接入文件系统服务器并限定可访问目录。
3. 客户端-远程型：执行 `olaagent mcp add <名字> --url <地
  址>`；需要登录的服务再执行 `olaagent mcp login` 按提示完成授
  权，凭证不要写进聊天记录。
4. 添加后立刻验证：`olaagent mcp list` 看服务器在不在、
  状态是否正常；`olaagent mcp tools` 列出它提供的全部工具，
  确认工具已注册进大脑。
5. 手动试调一个只读工具验证链路：`olaagent mcp call <名字> <工具
  名> '<JSON参数>'`，参数必须是合法 JSON，单引号包住避免 shell 
  转义问题。
6. 验证通过后告诉用户：以后正常聊天时 ola 会自动选用这些工具，
  不需要每次手动 call；举一个具体例子说明它现在能多做什么。
7. 服务端模式：执行 `olaagent mcp serve`，
  olaagent 以 MCP stdio 协议暴露自己的工具；
  把启动命令写进外部客户端的 MCP 配置里（见示例），并说明该进程需保持运行。
8. 排查连不上：先 `olaagent mcp probe` 探测，
  再查三件事——命令/地址是否写错、本地命令依赖（如 npx、node）是否安装、
  远程服务是否需要登录或已过期；按报错原文报告，不要猜。
9. 不再使用的服务器用 `olaagent mcp remove <名字>` 移除，
  移除前先 `olaagent mcp show <名字>` 确认删的是哪一个；
  配置变更记录用 write_file 存到 workspace/mcp/接入记录.m
  d 方便回溯。

## 示例
用户：给 olaagent 接文件系统 MCP，只让它看我的 Documents
ola：
执行这一条（目录限定在 ~/Documents，超出范围它看不到）：
```bash
olaagent mcp add 文件系统 npx -y @modelcontextprotocol/server-filesystem ~/Documents
olaagent mcp list    # 确认「文件系统」状态正常
olaagent mcp tools   # 应能看到 read_file、list_directory 等工具
```
手动验证一次只读调用：
```bash
olaagent mcp call 文件系统 read_file '{"path":"a.txt"}'
```
远程服务则这样接：
```bash
olaagent mcp add 远程服务 --url https://example.com/mcp
```
反过来，让外部客户端用 olaagent 的工具：
```bash
olaagent mcp serve
```
外部客户端配置里填：
```json
{
  "mcpServers": {
    "olaagent": { "command": "olaagent", "args": ["mcp", "serve"] }
  }
}
```
接好后你直接说「读一下 Documents 里的 a.txt」就行，我会自动调用。

## 注意
- MCP 服务器等于给 AI 开了新权限：只接可信来源，文件类服务器务必限定目录，
  不要把整个磁盘或含密钥的目录暴露出去。
- 远程 MCP 的 Token/密钥不要发到聊天里、不要写进公开仓库；
  怀疑泄露立即在服务端撤销并重新登录。
- 手动 `mcp call` 写操作（删文件、改数据）前先确认参数无误，
  call 没有撤销键。
- 工具列表为空或 probe 失败时如实报告报错，不要假装接上了。
