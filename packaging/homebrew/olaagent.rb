# olaagent Homebrew formula
#
# ⚠️ 发布占位：url 指向尚未打出的 v12.16.0.11 tag 的 GitHub tarball，sha256 为全零占位。
#    正式发布时必须：1) 先给仓库打 tag v12.16.0.11 并推送
#    2) 下载 tarball 计算真实 SHA256 并替换下方全零值，否则 brew 会因校验失败拒绝安装。
#    计算方法：curl -fsSL <url> | shasum -a 256
#
# 运行时二选一说明：olaagent 本体 Python 3.8+ 或 Node.js 16+ 有一个就能跑，
# 但 Homebrew 的 depends_on 表达不了「二选一」，所以本 formula 默认选 Python
# （depends_on "python@3.12"，包装脚本用它跑 olaagent/agent.py）。
# 若想改走 Node：把 depends_on 换成 "node"，包装脚本改为
#   exec "#{Formula["node"].opt_bin}/node" "#{libexec}/bin/olaagent.js" "$@"
# 两条路共用同一份配置和记忆，换运行时不丢数据。
class Olaagent < Formula
  desc "属于你自己的智能体（白底黑图小女孩面对笔记本）：Python/Node 双运行时，支持 MCP"
  homepage "https://github.com/aolizhangguan-boop/olaagent"
  url "https://github.com/aolizhangguan-boop/olaagent/archive/refs/tags/v12.16.0.11.tar.gz"
  # TODO(发布时替换)：下方为全零占位哈希，不是真实 tarball 的 SHA256。
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"
  license "MIT"

  depends_on "python@3.12"

  def install
    # tarball 解开后根目录含 olaagent/（Python 版）、node/（Node 版）、bin/ 等，
    # 整体装进 libexec，再生成一个 bin/olaagent 包装脚本作为命令入口。
    libexec.install Dir["*"]
    (bin/"olaagent").write <<~EOS
      #!/bin/bash
      exec "#{Formula["python@3.12"].opt_bin}/python3" "#{libexec}/olaagent/agent.py" "\$@"
    EOS
    chmod 0755, bin/"olaagent"
  end

  def caveats
    <<~EOS
      先运行 olaagent setup 跟着中文向导配置（选模型、填 API Key），
      再用 olaagent chat（终端聊天）或 olaagent dashboard（网页仪表盘
      http://127.0.0.1:8765，本地服务只监听 127.0.0.1）。

      注意：config.json / memory.md 等数据默认在程序目录内，
      brew upgrade 前建议先 olaagent backup create 备份；
      发布前需在真机验证数据目录可写性（见 packaging/README.md）。
    EOS
  end

  test do
    assert_match "olaagent", shell_output("#{bin}/olaagent help")
  end
end
