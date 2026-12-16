# 通道开通指南

olaagent 能在多个地方跟你说话：网页窗口、终端、飞书、Telegram、Discord、企业微信、钉钉。
这篇按通道一步步讲怎么开通。所有凭证只存在你自己电脑的 `config.json` 里，不会上传。

通用命令：

```bash
olaagent channels add            # 中文配置向导（选通道→填凭证→测连接）
olaagent channels add telegram --wizard
olaagent channels doctor         # 逐通道体检（只查配置）
olaagent channels doctor --test  # 体检并真发测试消息验证
olaagent channels test wecom     # 单独测某个 webhook 通道
olaagent message send "你好" --channel dingtalk   # 手动往群里发一条
```

---

## 1. 网页窗口 / 终端（默认，不用开通）

```bash
olaagent dashboard   # 打开网页仪表盘
olaagent chat        # 终端聊天
```

## 2. 飞书群通知（webhook 往群里发消息）

适合：让 ola 把简报、提醒发到飞书群。

1. 打开飞书群 → 右上角「设置」→「群机器人」→「添加机器人」→「自定义机器人」。
2. 起个名字（如 ola），点添加，复制生成的 **webhook 地址**。
3. 在电脑上运行 `olaagent channels add feishu_webhook --wizard`，粘贴地址。
4. 向导里选「现在测一下」，群里收到测试消息就是通了。

注意：自定义机器人只能发消息，不能收消息；想在飞书里对话用下一节的飞书机器人。

## 3. 飞书机器人（在飞书里发消息让 ola 干活）

适合：在飞书私聊/群里 @ola，它回复并干活。

1. 打开 [飞书开放平台](https://open.feishu.cn) →「开发者后台」→「创建企业自建应用」。
2. 在应用里开通「机器人」能力；「权限管理」里开通接收消息、发送消息相关权限
   （`im:message`、`im:message:send_as_bot` 等），并发布应用、把机器人拉进群或开启私聊。
3. 「凭证与基础信息」页复制 **App ID** 和 **App Secret**。
4. 运行 `olaagent channels add feishu_bot --wizard`，填 App ID/Secret；
   如果在「事件与回调」里设了 Verification Token，也一并填上。
5. 配置事件订阅，二选一：
   - **事件回调（HTTP）**：订阅 `im.message.receive_v1` 事件，请求地址填
     `https://你的公网地址/channels/feishu/event`。ola 服务默认只监听本机
     `127.0.0.1:8765`，需要内网穿透（如 cpolar/frp）把 8765 端口暴露到公网，
     地址就是 `https://穿透域名/channels/feishu/event`。保存时飞书会发
     url_verification 挑战，ola 会自动应答。
   - **长连接模式**：飞书开放平台支持用 SDK 长连接接收事件，不需要公网地址。
     当前版本内置的是事件回调接收；用长连接时需要另跑飞书官方 SDK 把事件
     转发到本机 `/channels/feishu/event`，或等后续版本内置长连接。
6. 先启动服务 `olaagent gateway start`，再到飞书里给机器人发一句话测试。
7. 体检：`olaagent channels doctor --test` 会验证凭证能不能拿到访问令牌。

安全提示：事件回调地址暴露到公网时，务必设置 Verification Token，
否则任何人都能伪造消息。穿透工具的域名不要公开分享。

## 4. Telegram 机器人（长轮询收发，不需要公网）

适合：手机 Telegram 里随时指挥电脑上的 ola。

1. 在 Telegram 里搜索 **@BotFather**，发送 `/newbot`。
2. 按提示给机器人起名字和用户名（必须以 `bot` 结尾），拿到 **Bot Token**
   （形如 `123456:ABC-DEF...`）。
3. 运行 `olaagent channels add telegram --wizard`，粘贴 Token。
4. 启动服务 `olaagent gateway start`（或 `olaagent start`），它会自动长轮询收消息。
5. 在 Telegram 里给你的机器人发 `/start`，它回你就是通了。

### 配对白名单（推荐）

默认任何知道机器人用户名的人都能跟它聊天。设置白名单后，只有配对过的会话能用：

1. 先随便配对一次把自己加进白名单，或直接在配置里填你的 chat id。
2. 之后陌生人发 `/start` 会收到一个 6 位配对码。
3. 你在电脑上运行 `olaagent channels pair telegram <配对码>` 批准，
   对方就能聊天了；没批准的只会收到配对提示，不会执行任何指令。

注意：国内网络连 Telegram 需要能访问 `api.telegram.org` 的网络环境。

## 5. Discord（webhook 发消息；Bot 接收预留）

适合：把通知发到 Discord 频道。

1. Discord 服务器 → 目标频道「编辑频道」→「整合」→「Webhook」→「新建 Webhook」。
2. 复制 **Webhook URL**。
3. 运行 `olaagent channels add discord --wizard`，粘贴 URL（Bot Token 可先跳过）。
4. 测试：`olaagent channels test discord`。

诚实说明：Discord 接收消息需要 Bot Gateway 长连接（WebSocket），当前版本
支持 webhook 发送，Bot Token 可以先存本机，Gateway 接收在路线图上。

## 6. 企业微信群通知（webhook）

适合：把简报/提醒发到企业微信群。

1. 企业微信群 → 右上角「…」→「群机器人」→「添加机器人」。
2. 复制 **webhook 地址**（形如 `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...`）。
3. 运行 `olaagent channels add wecom --wizard`，粘贴地址。
4. 测试：`olaagent channels test wecom`。

## 7. 钉钉群通知（webhook，支持加签）

适合：把简报/提醒发到钉钉群。

1. 钉钉群 →「群设置」→「智能群助手」→「添加机器人」→「自定义」。
2. 安全设置建议选「加签」，复制 **webhook 地址** 和 **加签密钥**（SEC 开头）。
   也可以选「自定义关键词」，但消息里必须带关键词，ola 的消息不一定带，推荐加签。
3. 运行 `olaagent channels add dingtalk --wizard`，填 webhook 和加签密钥。
4. 测试：`olaagent channels test dingtalk`。

## 8. WhatsApp / 微信（预留）

这两个通道需要平台资质与审核（WhatsApp Business 账号、公众号/企业微信应用），
当前版本提供配置入口（`olaagent channels add whatsapp --wizard`），
凭证可先存本机，收发链路待接入，状态会在 `channels doctor` 里诚实标注。

---

## 常见问题

- **填了凭证还是不通**：先跑 `olaagent channels doctor --test`，它会逐项告诉你
  哪一步不对，并给出解决办法。
- **webhook 地址粘贴错了**：重新运行 `olaagent channels add <通道> --wizard` 覆盖即可。
- **想关掉某个通道**：`olaagent channels remove <通道id>`；
  清除凭证：`olaagent channels logout <通道id>`。
- **凭证安全**：所有 token 只存本机 `config.json`（权限 600），
  显示时只露后 4 位；不要把 config.json 发给别人。
