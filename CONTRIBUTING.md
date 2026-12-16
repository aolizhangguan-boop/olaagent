# 参与贡献

欢迎给 olaagent 提 Issue 和 Pull Request。

## 开发环境

- Python 3.8+ 或 Node.js 16+（双运行时，任选其一即可开发对应版本）
- 零第三方依赖：Python 版只用标准库，Node 版只用标准库，请保持这个原则

## 跑测试

```bash
# Python 版
python3 -m pytest olaagent/tests/   # 或直接 python3 olaagent/tests/test_e2e.py

# Node 版
node tests/test_node.js
```

## 提 PR 前请确认

1. Python 与 Node 双版命令一致（改命令时两边一起改，同步 COMMANDS.md 与帮助文本）
2. 不提交 config.json、data/、memory.md 等用户数据与任何密钥
3. 界面与提示用中文、说人话；新功能附测试
4. 不引入第三方依赖
