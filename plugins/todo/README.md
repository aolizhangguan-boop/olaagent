# 待办清单

记待办、看清单、勾完成。数据存在本机 `data/plugin-data/todo/todos.json`，
Python/Node 双版共用同一份。

## 安装
`olaagent plugins install todo`

## 用法
- 「记一下：明天交水电费」→ todo_add
- 「我还有什么没做」→ todo_list
- 「水电费交了」→ todo_done（按 id 或内容匹配）
- 「把那条删掉」→ todo_remove
