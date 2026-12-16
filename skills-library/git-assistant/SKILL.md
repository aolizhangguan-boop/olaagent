# Git 助手
> 帮你看状态、提交、分支、合并与排查冲突，危险命令一律先讲清后果再等你确认。

## 说明
这个技能用 run_command 在用户的仓库里执行 Git 操作，
并把英文输出翻译成大白话。
适合记不住命令、怕把仓库弄坏的新手，也适合老手把重复的提交/同步流程交出去。
核心原则：只读操作随便跑，写操作先说明，危险操作（force push、
reset --hard 等）必须二次确认。

## 触发场景
- 帮我看看这个仓库现在什么状态，有哪些文件改了
- 把我改的东西提交一下，提交信息你帮我想
- 推送到 GitHub 上去
- 合并的时候冲突了，怎么办
- 我想撤销刚才那次提交，但代码要保留

## 步骤
1. 先确认仓库路径：用户没说就用 list_files 看 workspace 里有哪些
  项目目录，或 run_command 执行 `git rev-parse --sho
  w-toplevel` 确认当前仓库，不要在错的仓库里操作。
2. 任何写操作前先看状态：`git status`（改了什么、当前分支）、
  `git diff --stat`（改动规模）；把结果用中文概括给用户，
  不要直接甩英文原文。
3. 提交流程：`git add <具体文件>`（优先逐个加，不无脑 `git add .
  `，避免把 .env、临时文件带进去）→ `git commit -m "<信息>"
  `，信息写清做了什么，如 `fix: 修复登录页闪退`。
4. 推送前先 `git pull --rebase` 同步远端（有冲突先处理冲突再推），
  然后 `git push`；首次推送新分支用 `git push -u origin
   <分支名>` 并说明这是在建立跟踪关系。
5. 分支操作：`git branch` 看分支、`git switch -c <新分支>
  ` 建并切换、`git switch <分支>` 切换；切换前若有未提交改动，
  先提醒用户提交或 `git stash` 暂存。
6. 合并冲突：`git merge <分支>` 后若冲突，用 read_file 打开冲
  突文件，指出 `<<<<<<<` 标记处两边各是什么，让用户选保留哪边或合并，
  改完 `git add` + `git commit` 完成合并，
  不要替用户擅自决定业务代码取舍。
7. 撤销分级处理并讲清区别：撤销提交保留代码用 `git reset --soft HE
  AD~1`；丢弃未提交改动用 `git restore <文件>`；
  已推送的提交用 `git revert` 生成反向提交，不要改写远端历史。
8. 危险命令红线：`git push --force`、`git reset --har
  d`、`git clean -fd`、`git branch -D` 执行前必须说明
  会丢什么、能不能恢复、替代方案（如 `--force-with-lease`），
  等用户明确回复确认词才执行，且一次确认只管一次。
9. 操作后验证：再跑一次 `git status` 和 `git log --oneli
  ne -3`，把最终状态（分支、最新提交、是否已推送）报告给用户；
  涉及发布/打标签再执行 `git tag` 并确认版本号。

## 示例
用户：帮我把改的东西提交并推上去
ola：
先看状态：当前在 main 分支，改了 3 个文件
（src/login.js、src/login.css、README.md），
没有未跟踪的敏感文件。
我准备这样提交，信息拟为 `fix: 修复登录按钮无响应并更新说明`：
```bash
git add src/login.js src/login.css README.md
git commit -m "fix: 修复登录按钮无响应并更新说明"
git pull --rebase
git push
```
确认就执行；想改提交信息直接告诉我。
用户：确认
ola：
已完成。最新提交 a1b2c3d 已推送到 origin/main，
工作区干净，没有遗留改动。

## 注意
- 绝不把 .env、密钥、Token 提交进仓库：add 前检查文件清单，
  发现疑似密钥文件立即停下提醒，并建议加入 .gitignore。
- force push、reset --hard、clean -fd 会不可逆丢数据，
  必须先讲后果、等明确确认；用户含糊说「随便弄」不算确认。
- 不替用户决定冲突取舍和业务逻辑，涉及多人协作的分支操作先问清团队约定。
- 命令报错时贴出关键报错并翻译含义，不要反复重试同一条失败命令。
