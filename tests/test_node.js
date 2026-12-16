#!/usr/bin/env node
// olaagent Node 版端到端测试：mock 大脑 + setup/chat/gateway/status 全流程。
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");
const http = require("http");
const { spawn, spawnSync } = require("child_process");

const ROOT = path.resolve(__dirname, "..");
const AGENT_JS = path.join(ROOT, "node", "agent.js");
const BIN_JS = path.join(ROOT, "bin", "olaagent.js");
const RESULTS = [];
function check(name, cond, extra) {
  RESULTS.push([name, !!cond]);
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && extra ? " | " + String(extra).slice(0, 300) : ""));
}
function runNode(args, opts) {
  // 异步 spawn：mock 大脑在同一进程，同步 spawn 会堵住事件循环导致超时
  opts = opts || {};
  return new Promise(resolve => {
    const child = spawn(process.execPath, [AGENT_JS].concat(args), {
      env: Object.assign({}, process.env, opts.env || {}),
    });
    let stdout = "", stderr = "";
    const timer = setTimeout(() => child.kill("SIGKILL"), 60000);
    child.stdout.on("data", d => { stdout += d; });
    child.stderr.on("data", d => { stderr += d; });
    child.on("error", err => { clearTimeout(timer); resolve({ status: 1, stdout, stderr: stderr + err.message }); });
    child.on("close", code => { clearTimeout(timer); resolve({ status: code, stdout, stderr }); });
    child.stdin.end(opts.input || "");
  });
}
function getJson(url) {
  return new Promise((resolve, reject) => {
    http.get(url, res => {
      const chunks = [];
      res.on("data", c => chunks.push(c));
      res.on("end", () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
        catch (e) { reject(e); }
      });
    }).on("error", reject);
  });
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  // ---- mock 大脑（OpenAI 兼容）----
  const mock = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", c => chunks.push(c));
    req.on("end", () => {
      const send = obj => {
        const body = Buffer.from(JSON.stringify(obj));
        res.writeHead(200, { "Content-Type": "application/json", "Content-Length": body.length });
        res.end(body);
      };
      if (req.url.endsWith("/models")) { send({ data: [{ id: "mock-model" }] }); return; }
      let payload = {};
      try { payload = JSON.parse(Buffer.concat(chunks).toString("utf8")); } catch (_) {}
      const messages = payload.messages || [];
      const last = messages[messages.length - 1] || {};
      const lastUser = [...messages].reverse().find(m => m.role === "user");
      const toolMsg = (calls) => send({ choices: [{ message: { role: "assistant", content: "", tool_calls: calls } }] });
      if (last.role === "tool") {
        send({ choices: [{ message: { role: "assistant",
          content: "工具结果我收到了：" + String(last.content).slice(0, 80) } }] });
        return;
      }
      const text = lastUser ? String(lastUser.content) : "";
      if (text.includes("写文件")) {
        toolMsg([
          { id: "c1", type: "function", function: { name: "write_file",
            arguments: JSON.stringify({ path: "计划.txt", content: "今天学英语" }) } },
          { id: "c2", type: "function", function: { name: "remember",
            arguments: JSON.stringify({ content: "ola 在测试 Node 版" }) } },
        ]);
      } else if (text.includes("运行命令")) {
        toolMsg([{ id: "c3", type: "function", function: { name: "run_command",
          arguments: JSON.stringify({ command: "echo hello-node" }) } }]);
      } else if (text.includes("提醒")) {
        toolMsg([{ id: "c4", type: "function", function: { name: "create_reminder",
          arguments: JSON.stringify({ text: "喝水", delay_minutes: 60 }) } }]);
      } else {
        send({ choices: [{ message: { role: "assistant", content: "你好，我是 ola（Node 版）。" } }] });
      }
    });
  });
  await new Promise(r => mock.listen(0, "127.0.0.1", r));
  const mockPort = mock.address().port;
  const mockBase = "http://127.0.0.1:" + mockPort + "/v1";

  // ---- 临时应用目录（与 Python 版同数据格式）----
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "olaagent-node-test-"));
  for (const f of ["identity.md", "owner.md", "memory.md", "VERSION"]) {
    fs.copyFileSync(path.join(ROOT, "olaagent", f), path.join(home, f));
  }
  fs.cpSync(path.join(ROOT, "olaagent", "abilities"), path.join(home, "abilities"), { recursive: true });
  fs.mkdirSync(path.join(home, "workspace"), { recursive: true });
  fs.mkdirSync(path.join(home, "olaagent", "ui"), { recursive: true });
  fs.copyFileSync(path.join(ROOT, "olaagent", "olaagent", "ui", "index.html"),
    path.join(home, "olaagent", "ui", "index.html"));
  const port = 18765 + Math.floor(Math.random() * 500);
  const env = { OLA_AGENT_HOME: home, OLA_PORT: String(port), OLA_NO_BROWSER: "1" };

  try {
    // version / help
    let r = await runNode(["version"], { env });
    check("Node version", r.status === 0 && r.stdout.includes("olaagent v12.16.0.10"), r.stdout + r.stderr);
    r = await runNode(["--help"], { env });
    check("Node help 分组含 gateway/onboard/dashboard",
      r.stdout.includes("gateway start") && r.stdout.includes("onboard") &&
      r.stdout.includes("dashboard") && r.stdout.includes("logs"), r.stdout);

    // setup 向导（自定义服务商指向 mock，含测连接）
    const setupInput = ["12", mockBase, "mock-model", "sk-test-fake-key", "y", "", "", "", "3", "", "", "", "", ""].join("\n") + "\n";
    r = await runNode(["onboard"], { env, input: setupInput });
    check("Node onboard 向导完成", r.status === 0 && r.stdout.includes("配置好了"), r.stdout + r.stderr);
    check("Node onboard 测连接成功", r.stdout.includes("连接成功"), r.stdout);
    const cfg = JSON.parse(fs.readFileSync(path.join(home, "config.json"), "utf8"));
    check("Node 配置落盘与 Python 同格式",
      cfg.provider === "custom" && cfg.model === "mock-model" &&
      cfg.base_url === mockBase && String(cfg.api_key).startsWith("enc:v2:") && !JSON.stringify(cfg).includes("sk-test-fake-key") &&
      cfg.name === "ola" && cfg.version_channel === "stable" && cfg.freedom === "low", JSON.stringify(cfg));
    check("Node 向导输出不露 Key", !r.stdout.includes("sk-test-fake-key"));

    // doctor / models / channels / config
    r = await runNode(["doctor"], { env });
    check("Node doctor", r.stdout.includes("Node.js") && r.stdout.includes("API Key 已填"), r.stdout);
    r = await runNode(["models"], { env });
    check("Node models", r.stdout.includes("DeepSeek") && r.stdout.includes("mock-model"), r.stdout);
    r = await runNode(["channels"], { env });
    check("Node channels", r.stdout.includes("网页窗口") && r.stdout.includes("终端聊天"), r.stdout);
    r = await runNode(["config"], { env });
    check("Node config 掩码", r.stdout.includes("****-key") && !r.stdout.includes("sk-test-fake-key"), r.stdout);
    r = await runNode(["status"], { env });
    check("Node status 总览", r.stdout.includes("运行时：Node.js") && r.stdout.includes("服务状态"), r.stdout);

    // chat 终端聊天：普通轮 + 写文件/remember + 命令 y 批准 + 命令 n 拒绝 + 提醒
    const chatInput = ["你好", "帮我写文件", "运行命令", "y", "运行命令", "n", "提醒我喝水", "退出"].join("\n") + "\n";
    r = await runNode(["chat"], { env, input: chatInput });
    check("Node chat 普通轮", r.stdout.includes("你好，我是 ola（Node 版）"), r.stdout + r.stderr);
    check("Node chat 写文件工具", fs.existsSync(path.join(home, "workspace", "计划.txt")) &&
      fs.readFileSync(path.join(home, "workspace", "计划.txt"), "utf8").includes("今天学英语"));
    check("Node chat remember 写记忆",
      fs.readFileSync(path.join(home, "memory.md"), "utf8").includes("ola 在测试 Node 版"));
    check("Node chat 命令 y 批准真执行", r.stdout.includes("hello-node"), r.stdout);
    check("Node chat 命令 n 拒绝", r.stdout.includes("拒绝"), r.stdout);
    const reminders = JSON.parse(fs.readFileSync(path.join(home, "data", "reminders.json"), "utf8"));
    check("Node chat 创建提醒", reminders.some(x => x.text === "喝水"), JSON.stringify(reminders));

    // 沙箱拦截（直接调工具层）
    process.env.OLA_AGENT_HOME = home;
    delete require.cache[require.resolve(AGENT_JS)];
    const agent = require(AGENT_JS);
    const blocked = await agent.executeTool("read_file", { path: "../config.json" }, cfg);
    check("Node 沙箱拦截路径穿越", blocked.includes("已拦截"), blocked);
    const status = agent.buildStatus();
    check("Node buildStatus 形状", status.runtime === "node" && status.memory_count >= 1 &&
      status.abilities.length >= 1 && status.health && Array.isArray(status.health.checks),
      JSON.stringify(status));

    // gateway 全流程：start → status → /api/status → dashboard → logs → restart → stop
    r = await runNode(["gateway", "start"], { env });
    check("Node gateway start", r.status === 0 && r.stdout.includes("已在后台启动") &&
      r.stdout.includes("127.0.0.1:" + port), r.stdout + r.stderr);
    r = await runNode(["gateway", "start"], { env });
    check("Node gateway 重复 start 提示已运行", r.stdout.includes("已经在运行"), r.stdout);
    r = await runNode(["gateway", "status"], { env });
    check("Node gateway status", r.status === 0 && r.stdout.includes("运行中") &&
      r.stdout.includes("mock-model"), r.stdout);
    const apiStatus = await getJson("http://127.0.0.1:" + port + "/api/status");
    check("Node /api/status 仪表盘数据", apiStatus.ok && apiStatus.runtime === "node" &&
      apiStatus.model === "mock-model" && apiStatus.memory_count >= 1 &&
      Array.isArray(apiStatus.abilities) && apiStatus.health.ok !== undefined,
      JSON.stringify(apiStatus));
    const health = await getJson("http://127.0.0.1:" + port + "/api/health");
    check("Node /api/health", health.ok === true && health.name === "ola");
    r = await runNode(["dashboard"], { env });
    check("Node dashboard 命令", r.status === 0 && r.stdout.includes("仪表盘"), r.stdout);
    r = await runNode(["logs"], { env });
    check("Node logs", r.stdout.includes("日志") && r.stdout.includes("已经醒了"), r.stdout);
    r = await runNode(["gateway", "restart"], { env });
    check("Node gateway restart", r.status === 0 && r.stdout.includes("已在后台启动"), r.stdout);
    r = await runNode(["gateway", "stop"], { env });
    check("Node gateway stop", r.status === 0 && r.stdout.includes("已停止"), r.stdout);
    await sleep(400);
    r = await runNode(["gateway", "status"], { env });
    check("Node gateway stop 后 status 非零", r.status === 1 && r.stdout.includes("没有运行"), r.stdout);

    // bin 垫片：无 Python 的 PATH 下自动走 Node 版
    const emptyBin = fs.mkdtempSync(path.join(os.tmpdir(), "olaagent-nopy-"));
    r = spawnSync(process.execPath, [BIN_JS, "version"], {
      encoding: "utf8", timeout: 30000,
      env: Object.assign({}, process.env, env, { PATH: emptyBin }),
    });
    check("bin 无 Python 走 Node 版", r.status === 0 && r.stdout.includes("olaagent v12.16.0.10"),
      r.stdout + r.stderr);
    r = spawnSync(process.execPath, [BIN_JS, "doctor"], {
      encoding: "utf8", timeout: 30000,
      env: Object.assign({}, process.env, env, { OLA_RUNTIME: "node" }),
    });
    check("bin OLA_RUNTIME=node 强制 Node 版", r.stdout.includes("Node.js 版本"), r.stdout);
    r = spawnSync(process.execPath, [BIN_JS, "version"], {
      encoding: "utf8", timeout: 30000,
      env: Object.assign({}, process.env, env, { OLA_RUNTIME: "python" }),
    });
    check("bin OLA_RUNTIME=python 走 Python 版", r.status === 0 && r.stdout.includes("olaagent v12.16.0.10"),
      r.stdout + r.stderr);

    // 桌面端文件在位与语法
    const desktopMain = path.join(ROOT, "desktop", "main.js");
    const desktopPkg = JSON.parse(fs.readFileSync(path.join(ROOT, "desktop", "package.json"), "utf8"));
    check("桌面端 main.js 在位", fs.existsSync(desktopMain));
    check("桌面端 package.json electron-builder 配置",
      !!(desktopPkg.devDependencies.electron && desktopPkg.build &&
         desktopPkg.build.win && desktopPkg.scripts["dist:win"]));
    r = spawnSync(process.execPath, ["--check", desktopMain], { encoding: "utf8" });
    check("桌面端 main.js 语法", r.status === 0, r.stderr);
    check("桌面端新版 logo 图标在位",
      fs.existsSync(path.join(ROOT, "desktop", "assets", "icon.ico")) &&
      fs.existsSync(path.join(ROOT, "desktop", "assets", "icon.png")));
  } finally {
    try { await runNode(["gateway", "stop"], { env }); } catch (_) {}
    mock.close();
    fs.rmSync(home, { recursive: true, force: true });
  }

  const passed = RESULTS.filter(x => x[1]).length;
  console.log("\n" + passed + "/" + RESULTS.length + " 通过");
  process.exit(passed === RESULTS.length ? 0 : 1);
}

main().catch(err => { console.error(err); process.exit(1); });
