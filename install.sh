#!/usr/bin/env bash
# olaagent 一行命令安装（macOS / Linux）
#   curl -fsSL https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.sh | bash
# 适应所有环境：有 Python 用 Python 版，没有 Python 有 Node 用 Node 版，
# 两者都没有会中文引导装一个（二选一）。
set -e
echo ""
echo "  olaagent 安装"

HAS_PYTHON=""
if command -v python3 >/dev/null 2>&1; then HAS_PYTHON="python3";
elif command -v python >/dev/null 2>&1; then HAS_PYTHON="python"; fi
HAS_NODE=""
if command -v node >/dev/null 2>&1; then HAS_NODE="node"; fi

if [ -n "$HAS_PYTHON" ]; then
  RUNTIME="python"; echo "  检测到 Python，用 Python 版。"
elif [ -n "$HAS_NODE" ]; then
  RUNTIME="node"; echo "  没检测到 Python，检测到 Node.js，用 Node 版（功能一样）。"
else
  echo "  这台电脑还没装 Python，也没装 Node.js。ola 需要其中一个才能醒来，装哪个都行："
  echo "    选 Python：去 https://www.python.org/downloads/ 下载安装"
  echo "               （macOS 也可以用 Homebrew：brew install python3）"
  echo "    选 Node.js：去 https://nodejs.org/ 下载 LTS 版安装"
  echo "               （macOS 也可以用 Homebrew：brew install node）"
  echo "  装完任何一个，再运行一次这行安装命令就行。"
  exit 1
fi

echo "  正在从 GitHub 下载最新版，请稍等..."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL "https://codeload.github.com/aolizhangguan-boop/olaagent/tar.gz/refs/heads/main" -o "$TMP/olaagent.tar.gz"
tar -xzf "$TMP/olaagent.tar.gz" -C "$TMP"
SRC="$TMP/olaagent-main/olaagent"
NODE_SRC="$TMP/olaagent-main/node"
DEST="$HOME/.local/share/olaagent"
mkdir -p "$DEST" "$HOME/.local/bin"
# 升级保留配置和记忆：只覆盖程序文件
cp -R "$SRC/olaagent" "$SRC/tests" "$DEST/" 2>/dev/null || cp -R "$SRC/." "$DEST/"
if [ -d "$NODE_SRC" ]; then
  rm -rf "$DEST/node"
  cp -R "$NODE_SRC" "$DEST/node"
fi
for f in agent.py VERSION ARCHITECTURE.md CHANGELOG.md README.txt; do
  [ -f "$SRC/$f" ] && cp "$SRC/$f" "$DEST/"
done
for f in identity.md owner.md memory.md; do
  [ -f "$DEST/$f" ] || cp "$SRC/$f" "$DEST/" 2>/dev/null || true
done
[ -d "$DEST/abilities" ] || cp -R "$SRC/abilities" "$DEST/"
[ -d "$DEST/workspace" ] || cp -R "$SRC/workspace" "$DEST/"
# 技能与插件生态：技能库/市场索引/内置插件/文档，升级时覆盖为最新版
for d in skills-library registry plugins docs; do
  if [ -d "$TMP/olaagent-main/$d" ]; then
    rm -rf "$DEST/$d"
    cp -R "$TMP/olaagent-main/$d" "$DEST/$d"
  fi
done

# 命令垫片：运行时自适应（以后装了 Python 会自动切 Python 版，也可 OLA_RUNTIME 强制）
cat > "$HOME/.local/bin/olaagent" <<EOF
#!/usr/bin/env bash
if [ "\$OLA_RUNTIME" = "node" ]; then
  exec node "$DEST/node/agent.js" "\$@"
fi
if [ "\$OLA_RUNTIME" != "python" ] && ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
  exec node "$DEST/node/agent.js" "\$@"
fi
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DEST/agent.py" "\$@"
fi
exec python "$DEST/agent.py" "\$@"
EOF
chmod +x "$HOME/.local/bin/olaagent"
echo "  安装完成。接下来进入配置向导（选模型/通道/版本）。"
echo "  如果终端敲 olaagent 没反应，把 ~/.local/bin 加进 PATH 后新开终端。"
if [ "$RUNTIME" = "node" ]; then
  node "$DEST/node/agent.js" setup
else
  "$HAS_PYTHON" "$DEST/agent.py" setup
fi
