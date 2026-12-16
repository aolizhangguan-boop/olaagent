#!/usr/bin/env node
// olaagent 入口垫片：适应所有环境。
// 有 Python 用 Python 版，没有 Python 用 Node 版（纯标准库，零依赖），
// 两版共用同一份配置/记忆/会话。可用 OLA_RUNTIME=python|node 强制指定。
const { spawnSync } = require("child_process");
const path = require("path");
const fs = require("fs");

const root = path.join(__dirname, "..");
// 仓库/npm 布局：<根>/olaagent/agent.py + <根>/node/agent.js
// 安装后布局：<安装目录>/agent.py + <安装目录>/node/agent.js，垫片可能在安装目录里
function firstExisting(candidates) {
  for (const c of candidates) if (fs.existsSync(c)) return c;
  return candidates[0];
}
const agentPy = firstExisting([
  path.join(root, "olaagent", "agent.py"),
  path.join(root, "agent.py"),
  path.join(__dirname, "agent.py"),
]);
const agentJs = firstExisting([
  path.join(root, "node", "agent.js"),
  path.join(__dirname, "node", "agent.js"),
]);

function probePython() {
  const candidates = process.platform === "win32"
    ? [["py", ["-3"]], ["python", []], ["python3", []]]
    : [["python3", []], ["python", []]];
  for (const [cmd, pre] of candidates) {
    try {
      const r = spawnSync(cmd, [...pre, "--version"], { encoding: "utf8" });
      if (r.error || r.status !== 0) continue;
      const out = String(r.stdout || "") + String(r.stderr || "");
      const m = out.match(/Python\s+(\d+)\.(\d+)/);
      if (m && (parseInt(m[1], 10) > 3 || (parseInt(m[1], 10) === 3 && parseInt(m[2], 10) >= 8))) {
        return [cmd, pre];
      }
    } catch (_) { /* 继续试下一个 */ }
  }
  return null;
}

function run(cmd, args) {
  const r = spawnSync(cmd, args, { stdio: "inherit" });
  if (r.error) return null;
  return r.status === null ? 1 : r.status;
}

const forced = String(process.env.OLA_RUNTIME || "").toLowerCase();
const args = process.argv.slice(2);

if (forced === "node") {
  process.exit(run(process.execPath, [agentJs, ...args]) ?? 1);
}

const python = probePython();
if (python) {
  process.exit(run(python[0], [...python[1], agentPy, ...args]) ?? 1);
}

if (forced === "python") {
  console.error("你的电脑还没装 Python（OLA_RUNTIME=python 指定要用 Python 版）。");
  console.error("装 Python：https://www.python.org/downloads/（记得勾选 Add python.exe to PATH）");
  console.error("或者去掉 OLA_RUNTIME，ola 会自动用 Node 版，一样能用。");
  process.exit(1);
}

// 没有 Python：用 Node 版，功能一样，配置和记忆共用
process.exit(run(process.execPath, [agentJs, ...args]) ?? 1);
