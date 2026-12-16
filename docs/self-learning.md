# 自主学习：ola 怎么自己学、你怎么管它

olaagent 有一套自主学习系统，像 Hermes agent 那样：自己学、自己记、自己升级。
**默认开启，但一切学习成果可见、可撤销、留痕**，绝不偷偷改你的资料。

## 它学什么

### 1. 经验记忆
每次任务结束自动复盘：做成了什么、用了什么方法（调了哪些工具）、踩了什么坑，
写入经验库 `data/experience/experience.json`。下次遇到类似任务，
它会先检索经验再动手。`olaagent memory search <关键词>` 也能搜经验。

### 2. 自创技能
同一种工作流程重复出现 3 次，它会自动沉淀成一个新技能，
写到 `abilities/<名字>/SKILL.md`。新技能先是「待批准」状态，
**你批准后才生效**：

```bash
olaagent skills list          # 自创技能会标注「自创，待批准」
olaagent learn approve <名字> # 批准生效
```

仪表盘「学习」页也能批准/删除。

### 3. 纠错学习
你纠正它时（说「不对」「应该…」「以后别…」），它自动记入教训库
`data/experience/lessons.json`，之后的回答会遵守这些教训。
`olaagent doctor` 和仪表盘都能看到教训条数。

### 4. 记忆整理
心跳时定期整理：合并重复记忆、把 90 天前的过期琐事归档
（`data/learning/archive/`，归档不删除）、从记忆和教训里提炼你的偏好画像
写入 `owner.md` 的「自动画像」区。**改之前先快照**，
`data/learning/profile-history.json` 留痕，可回滚。

### 5. 自我升级
心跳时每天检查一次 GitHub 新版本和技能/插件更新，
有新版会在仪表盘「学习」页和通知里提示。升级前自动备份用户数据，
失败可从备份恢复：

```bash
olaagent learn upgrade-check  # 查新版
olaagent learn upgrade        # 备份 + 一键升级
```

## 你怎么管它

```bash
olaagent learn status         # 学习状态：经验/教训/自创技能/升级
olaagent learn review         # 最近学了什么（每条有 id）
olaagent learn forget <id>    # 撤销某条学习成果
olaagent learn approve <技能> # 批准自创技能
olaagent learn consolidate    # 立刻整理一次记忆
olaagent learn off            # 关闭学习（不再写经验/教训/技能）
olaagent learn on             # 重新开启
olaagent config set learning=off   # 同上，配置写法
```

仪表盘「学习」页有同样的开关、批准/删除、撤销、整理、查升级按钮。

## 数据在哪

| 内容 | 位置 |
|---|---|
| 经验库 | `data/experience/experience.json` |
| 教训库 | `data/experience/lessons.json` |
| 学习日志（留痕） | `data/learning/log.json` |
| 自创技能登记 | `data/learning/self-skills.json` + `abilities/<名字>/SKILL.md` |
| 画像历史（回滚） | `data/learning/profile-history.json` |
| 归档记忆 | `data/learning/archive/` |
| 升级备份 | `data/learning/backups/` |

全部在本机，不上传。学习关闭后，它不会再写任何学习数据；
已经学到的成果保留，你可以逐条撤销。
