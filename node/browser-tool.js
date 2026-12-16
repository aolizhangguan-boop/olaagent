'use strict';
/*
 * 浏览器操作工具（Node 版）：CDP 协议驱动系统 Edge/Chrome，零第三方依赖。
 * 纯标准库 net/crypto/http/child_process；最小 WebSocket 客户端
 * （握手、masked 发送、分片/大帧解析、ping/pong）。
 * 默认可见窗口，OLA_BROWSER_HEADLESS=1 才无头；OLA_BROWSER_EXE 指定浏览器。
 * 页面注入 ola 光标覆盖层（平滑移动/点击涟漪/高亮停留/逐字打字）；
 * 敏感点击返回以「需要确认：」开头的字符串，confirmed=true 才执行；
 * 步骤状态写入 data/browser_state.json（OLA_AGENT_HOME 或参数 appHome 推导）。
 * 所有导出函数返回 Promise<string>，异常转中文说明，不抛异常。
 */
const net = require('net');
const crypto = require('crypto');
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const CURSOR_JS = "\n(function () {\n  if (window.__olaAgentReady) return true;\n  window.__olaAgentReady = true;\n  var style = document.createElement('style');\n  style.id = 'ola-agent-cursor-style';\n  style.textContent =\n    '#ola-agent-cursor{position:fixed;left:40px;top:40px;z-index:2147483647;' +\n    'pointer-events:none;transition:left .45s cubic-bezier(.25,.8,.35,1),' +\n    'top .45s cubic-bezier(.25,.8,.35,1);filter:drop-shadow(0 2px 4px rgba(0,0,0,.35));}' +\n    '#ola-agent-cursor .ola-label{display:inline-block;margin-left:14px;margin-top:16px;' +\n    'background:#4aa8e8;color:#fff;font:12px/1.4 sans-serif;padding:1px 8px;' +\n    'border-radius:9px;white-space:nowrap;}' +\n    '.ola-ripple{position:fixed;z-index:2147483646;pointer-events:none;' +\n    'border:3px solid #4aa8e8;border-radius:50%;width:14px;height:14px;' +\n    'margin:-7px 0 0 -7px;animation:ola-ripple-anim .6s ease-out forwards;}' +\n    '@keyframes ola-ripple-anim{from{transform:scale(.4);opacity:.95}' +\n    'to{transform:scale(3.2);opacity:0}}' +\n    '.ola-highlight{outline:3px solid #7ec3f2 !important;outline-offset:2px;' +\n    'box-shadow:0 0 0 5px rgba(126,195,242,.35) !important;}' +\n    '#ola-agent-tip{position:fixed;z-index:2147483647;pointer-events:none;' +\n    'background:#2b7fc4;color:#fff;font:13px/1.5 sans-serif;padding:2px 10px;' +\n    'border-radius:6px;display:none;}';\n  (document.head || document.documentElement).appendChild(style);\n  var cur = document.createElement('div');\n  cur.id = 'ola-agent-cursor';\n  cur.innerHTML =\n    '<svg width=\"26\" height=\"26\" viewBox=\"0 0 24 24\">' +\n    '<path d=\"M4 2 L20 12 L12.5 13.5 L16 21 L13 22.5 L9.5 15 L4 19 Z\" ' +\n    'fill=\"#2b7fc4\" stroke=\"#ffffff\" stroke-width=\"1.6\"/></svg>' +\n    '<span class=\"ola-label\">\\uD83E\\uDD89 ola</span>';\n  var tip = document.createElement('div');\n  tip.id = 'ola-agent-tip';\n  (document.body || document.documentElement).appendChild(cur);\n  (document.body || document.documentElement).appendChild(tip);\n  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }\n  window.__olaSleep = sleep;\n  window.__olaMove = async function (x, y) {\n    cur.style.left = x + 'px'; cur.style.top = y + 'px';\n    await sleep(480);\n  };\n  window.__olaRipple = function (x, y) {\n    var r = document.createElement('div');\n    r.className = 'ola-ripple';\n    r.style.left = x + 'px'; r.style.top = y + 'px';\n    (document.body || document.documentElement).appendChild(r);\n    setTimeout(function () { r.remove(); }, 700);\n  };\n  var highlighted = null;\n  window.__olaHighlight = function (el, label) {\n    if (highlighted) highlighted.classList.remove('ola-highlight');\n    highlighted = el;\n    if (el) el.classList.add('ola-highlight');\n    if (el && label) {\n      var rect = el.getBoundingClientRect();\n      tip.textContent = label;\n      tip.style.display = 'block';\n      tip.style.left = Math.max(4, rect.left) + 'px';\n      tip.style.top = Math.max(4, rect.top - 30) + 'px';\n    } else { tip.style.display = 'none'; }\n  };\n  window.__olaClearHighlight = function () {\n    if (highlighted) highlighted.classList.remove('ola-highlight');\n    highlighted = null; tip.style.display = 'none';\n  };\n  window.__olaDescribe = function (el) {\n    var rect = el.getBoundingClientRect();\n    return {\n      text: (el.innerText || el.value || el.getAttribute('aria-label') || '')\n        .trim().slice(0, 120),\n      tag: el.tagName.toLowerCase(),\n      type: el.getAttribute('type') || '',\n      id: el.id || '', name: el.getAttribute('name') || '',\n      aria: el.getAttribute('aria-label') || '',\n      title: el.getAttribute('title') || '',\n      placeholder: el.getAttribute('placeholder') || '',\n      x: Math.round(rect.left + rect.width / 2),\n      y: Math.round(rect.top + rect.height / 2)\n    };\n  };\n  window.__olaFind = function (selector, text) {\n    if (selector) {\n      try { var bySel = document.querySelector(selector); if (bySel) return bySel; }\n      catch (e) { return null; }\n      if (!text) return null;\n    }\n    if (text) {\n      var want = String(text).trim();\n      var cands = document.querySelectorAll(\n        'a,button,input,textarea,select,label,[role=\"button\"],[onclick]');\n      var i, el, t;\n      for (i = 0; i < cands.length; i++) {\n        el = cands[i];\n        t = (el.innerText || el.value || el.getAttribute('aria-label') ||\n             el.getAttribute('placeholder') || '').trim();\n        if (t === want) return el;\n      }\n      for (i = 0; i < cands.length; i++) {\n        el = cands[i];\n        t = (el.innerText || el.value || el.getAttribute('aria-label') ||\n             el.getAttribute('placeholder') || '').trim();\n        if (t && t.indexOf(want) >= 0) return el;\n      }\n      var all = document.querySelectorAll('div,span,li,td,p,h1,h2,h3');\n      var best = null;\n      for (i = 0; i < all.length; i++) {\n        el = all[i];\n        t = (el.innerText || '').trim();\n        if (t === want && (!best || el.children.length < best.children.length)) best = el;\n      }\n      return best;\n    }\n    return null;\n  };\n  window.__olaType = async function (el, value) {\n    el.focus();\n    var proto = el.tagName === 'TEXTAREA'\n      ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;\n    var setter = Object.getOwnPropertyDescriptor(proto, 'value');\n    function setVal(v) {\n      if (setter && setter.set) setter.set.call(el, v); else el.value = v;\n    }\n    setVal('');\n    el.dispatchEvent(new Event('input', { bubbles: true }));\n    var chars = Array.from(String(value));\n    var gap = chars.length > 120 ? 8 : 45;\n    var cur2 = '';\n    for (var i = 0; i < chars.length; i++) {\n      cur2 += chars[i];\n      setVal(cur2);\n      el.dispatchEvent(new InputEvent('input',\n        { bubbles: true, data: chars[i], inputType: 'insertText' }));\n      await sleep(gap);\n    }\n    el.dispatchEvent(new Event('change', { bubbles: true }));\n    return window.__olaDescribe(el);\n  };\n  return true;\n})()\n";

const SENSITIVE_KEYWORDS = [
  '提交', '支付', '付款', '删除', '确认订单', '确认支付', '下单', '购买',
  '转账', '提现', '注销', '清空',
  'submit', 'pay', 'payment', 'delete', 'checkout', 'place order',
  'confirm order', 'buy now', 'remove account',
];

const NO_BROWSER_MSG =
  '未找到浏览器：没有检测到 Microsoft Edge 或 Google Chrome。' +
  '请先安装 Edge 或 Chrome（Windows 通常自带 Edge），' +
  '或设置环境变量 OLA_BROWSER_EXE 指向浏览器程序路径后重试。';

// ---------------------------------------------------------------- 路径/状态
const session = { proc: null, client: null, port: null, userDataDir: null, url: '', title: '' };
const state = { step: '完成', detail: '尚未开始', running: false, url: '', paused: false, stopped: false, updated_at: '' };
const flags = { paused: false, stopped: false };
let lastAppHome = null;

function appHome(args) {
  if (args && (args.appHome || args._appHome || args.app_home)) {
    lastAppHome = String(args.appHome || args._appHome || args.app_home);
    return lastAppHome;
  }
  if (process.env.OLA_AGENT_HOME) return process.env.OLA_AGENT_HOME;
  if (lastAppHome) return lastAppHome;
  // node/ 在仓库根下，应用根目录是同级的 olaagent/（含 workspace/ 与 data/）
  return path.join(__dirname, '..', 'olaagent');
}

function sessionAlive() {
  return !!(session.proc && session.proc.exitCode === null && !session.proc.killed && session.client);
}

function setState(step, detail, args) {
  state.step = step;
  state.detail = detail || '';
  state.running = sessionAlive();
  state.url = session.url || '';
  state.paused = flags.paused;
  state.stopped = flags.stopped;
  state.updated_at = new Date().toISOString().slice(0, 19);
  try {
    const dataDir = path.join(appHome(args), 'data');
    fs.mkdirSync(dataDir, { recursive: true });
    const target = path.join(dataDir, 'browser_state.json');
    const tmp = target + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(state, null, 2), 'utf8');
    fs.renameSync(tmp, target);
  } catch (e) { /* 状态写入失败不影响操作本身 */ }
  return Object.assign({}, state);
}

function statusObj() {
  state.running = sessionAlive();
  state.url = session.url || '';
  state.paused = flags.paused;
  state.stopped = flags.stopped;
  return Object.assign({}, state);
}

async function browserStatus(args) { return JSON.stringify(statusObj()); }
async function browserStop(args) {
  flags.stopped = true;
  setState('已停止', '用户停止了浏览器操作', args || {});
  return '已停止浏览器操作（浏览器窗口保持打开，恢复后可继续）。';
}
async function browserPause(args) {
  flags.paused = true;
  setState('等待', '已暂停', args || {});
  return '已暂停浏览器操作。';
}
async function browserResume(args) {
  flags.paused = false;
  flags.stopped = false;
  setState('完成', '已恢复，可继续操作', args || {});
  return '已恢复浏览器操作。';
}

function flagBlock() {
  if (flags.stopped) return '已停止：浏览器操作已被停止，恢复后（browserResume）再继续。';
  if (flags.paused) return '已暂停：浏览器操作已暂停，恢复后（browserResume）再继续。';
  return null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- 找浏览器
function isFile(p) {
  try { return fs.statSync(p).isFile(); } catch (e) { return false; }
}

function findBrowser() {
  const env = process.env.OLA_BROWSER_EXE;
  if (env) return isFile(env) ? env : null;
  const candidates = [];
  if (process.platform === 'win32') {
    const roots = [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA];
    const rels = [
      'Microsoft\\Edge\\Application\\msedge.exe',
      'Google\\Chrome\\Application\\chrome.exe',
      'Chromium\\Application\\chrome.exe',
    ];
    for (const root of roots) {
      if (root) for (const rel of rels) candidates.push(path.join(root, rel));
    }
  } else if (process.platform === 'darwin') {
    candidates.push(
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium');
  }
  for (const p of candidates) if (isFile(p)) return p;
  const names = ['microsoft-edge', 'microsoft-edge-stable', 'google-chrome',
    'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome', 'msedge'];
  const dirs = (process.env.PATH || '').split(path.delimiter);
  for (const name of names) {
    for (const dir of dirs) {
      if (!dir) continue;
      const p = path.join(dir, process.platform === 'win32' ? name + '.exe' : name);
      if (isFile(p)) return p;
    }
  }
  return null;
}

// ---------------------------------------------------------------- CDP 客户端
class CdpClient {
  constructor(wsUrl, timeoutMs) {
    this.wsUrl = wsUrl;
    this.timeoutMs = timeoutMs || 30000;
    this.nextId = 0;
    this.pending = new Map();
    this.buffer = Buffer.alloc(0);
    this.fragParts = [];
    this.handshaked = false;
    this._handshakeBuf = Buffer.alloc(0);
    this._ready = new Promise((resolve, reject) => {
      this._resolveReady = resolve;
      this._rejectReady = reject;
    });
    const u = new URL(wsUrl);
    if (u.protocol !== 'ws:') throw new Error('不是 ws 地址：' + wsUrl);
    const host = u.hostname || '127.0.0.1';
    const port = Number(u.port || 80);
    const reqPath = (u.pathname || '/') + u.search;
    this.key = crypto.randomBytes(16).toString('base64');
    this.sock = net.createConnection(port, host, () => {
      this.sock.write(
        'GET ' + reqPath + ' HTTP/1.1\r\n' +
        'Host: ' + host + ':' + port + '\r\n' +
        'Upgrade: websocket\r\nConnection: Upgrade\r\n' +
        'Sec-WebSocket-Key: ' + this.key + '\r\n' +
        'Sec-WebSocket-Version: 13\r\n\r\n');
    });
    this.sock.setTimeout(this.timeoutMs);
    this.sock.on('data', (chunk) => this._onData(chunk));
    this.sock.on('error', (err) => {
      if (!this.handshaked) this._rejectReady(new Error('浏览器连接失败：' + err.message));
      this._failAll(new Error('浏览器连接已断开：' + err.message));
    });
    this.sock.on('timeout', () => {
      // 单次调用有自己的超时；这里只兜底握手阶段
      if (!this.handshaked) {
        this._rejectReady(new Error('浏览器连接超时'));
        this.sock.destroy();
      }
    });
  }

  ready() { return this._ready; }

  _failAll(err) {
    for (const entry of this.pending.values()) {
      clearTimeout(entry.timer);
      entry.reject(err);
    }
    this.pending.clear();
  }

  _onData(chunk) {
    if (!this.handshaked) {
      this._handshakeBuf = Buffer.concat([this._handshakeBuf, chunk]);
      const idx = this._handshakeBuf.indexOf('\r\n\r\n');
      if (idx < 0) return;
      const head = this._handshakeBuf.slice(0, idx).toString('utf8');
      const rest = this._handshakeBuf.slice(idx + 4);
      if (!/^HTTP\/1\.1 101/.test(head)) {
        this._rejectReady(new Error('WebSocket 握手失败：' + head.split('\r\n')[0]));
        this.sock.destroy();
        return;
      }
      const expect = crypto.createHash('sha1')
        .update(this.key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
        .digest('base64');
      if (head.indexOf(expect) < 0) {
        this._rejectReady(new Error('WebSocket 握手校验失败'));
        this.sock.destroy();
        return;
      }
      this.handshaked = true;
      this.sock.setTimeout(0);
      this._resolveReady();
      if (rest.length) this._onFrames(rest);
      return;
    }
    this._onFrames(chunk);
  }

  _onFrames(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    for (;;) {
      if (this.buffer.length < 2) return;
      const b0 = this.buffer[0];
      const b1 = this.buffer[1];
      const fin = !!(b0 & 0x80);
      const opcode = b0 & 0x0f;
      const masked = !!(b1 & 0x80);
      let length = b1 & 0x7f;
      let offset = 2;
      if (length === 126) {
        if (this.buffer.length < offset + 2) return;
        length = this.buffer.readUInt16BE(offset);
        offset += 2;
      } else if (length === 127) {
        if (this.buffer.length < offset + 8) return;
        length = Number(this.buffer.readBigUInt64BE(offset));
        offset += 8;
      }
      let mask = null;
      if (masked) {
        if (this.buffer.length < offset + 4) return;
        mask = this.buffer.slice(offset, offset + 4);
        offset += 4;
      }
      if (this.buffer.length < offset + length) return;
      let payload = this.buffer.slice(offset, offset + length);
      this.buffer = this.buffer.slice(offset + length);
      if (mask) {
        payload = Buffer.from(payload);
        for (let i = 0; i < payload.length; i++) payload[i] ^= mask[i % 4];
      }
      if (opcode === 0x9) { this._sendFrame(0xa, payload); continue; }
      if (opcode === 0xa) continue;
      if (opcode === 0x8) {
        this._failAll(new Error('浏览器关闭了连接'));
        continue;
      }
      if (opcode === 0x1 || opcode === 0x2) this.fragParts = [payload];
      else if (opcode === 0x0) this.fragParts.push(payload);
      if (fin && this.fragParts.length) {
        const text = Buffer.concat(this.fragParts).toString('utf8');
        this.fragParts = [];
        this._onMessage(text);
      }
    }
  }

  _onMessage(text) {
    let msg;
    try { msg = JSON.parse(text); } catch (e) { return; }
    if (msg.id === undefined || !this.pending.has(msg.id)) return;
    const entry = this.pending.get(msg.id);
    this.pending.delete(msg.id);
    clearTimeout(entry.timer);
    if (msg.error) entry.reject(new Error('CDP ' + entry.method + ' 出错：' + JSON.stringify(msg.error)));
    else entry.resolve(msg.result || {});
  }

  _sendFrame(opcode, payload) {
    if (typeof payload === 'string') payload = Buffer.from(payload, 'utf8');
    const mask = crypto.randomBytes(4);
    const length = payload.length;
    let header;
    if (length < 126) {
      header = Buffer.alloc(2);
      header[1] = 0x80 | length;
    } else if (length < 65536) {
      header = Buffer.alloc(4);
      header[1] = 0x80 | 126;
      header.writeUInt16BE(length, 2);
    } else {
      header = Buffer.alloc(10);
      header[1] = 0x80 | 127;
      header.writeBigUInt64BE(BigInt(length), 2);
    }
    header[0] = 0x80 | opcode;
    const masked = Buffer.from(payload);
    for (let i = 0; i < masked.length; i++) masked[i] ^= mask[i % 4];
    this.sock.write(Buffer.concat([header, mask, masked]));
  }

  async call(method, params, timeoutMs) {
    await this.ready();
    const id = ++this.nextId;
    const limit = timeoutMs || this.timeoutMs;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error('浏览器操作超时（' + method + '）'));
      }, limit);
      this.pending.set(id, { resolve, reject, timer, method });
      this._sendFrame(0x1, JSON.stringify({ id, method, params: params || {} }));
    });
  }

  async evaluate(expression, timeoutMs) {
    const result = await this.call('Runtime.evaluate', {
      expression, returnByValue: true, awaitPromise: true,
    }, timeoutMs);
    if (result.exceptionDetails) {
      const d = result.exceptionDetails;
      const text = (d.exception && d.exception.description) || d.text || '页面脚本出错';
      throw new Error('页面脚本出错：' + String(text).slice(0, 300));
    }
    return result.result ? result.result.value : undefined;
  }

  close() {
    try { this._sendFrame(0x8, Buffer.alloc(0)); } catch (e) { /* 忽略 */ }
    try { this.sock.destroy(); } catch (e) { /* 忽略 */ }
  }
}

// ---------------------------------------------------------------- 会话管理
function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

function httpGetJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
        catch (e) { reject(e); }
      });
    });
    req.setTimeout(2000, () => { req.destroy(new Error('timeout')); });
    req.on('error', reject);
  });
}

async function ensureBrowser() {
  if (sessionAlive()) return session.client;
  const exe = findBrowser();
  if (!exe) throw new Error(NO_BROWSER_MSG);
  const port = await freePort();
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'olaagent-browser-'));
  const cmd = [exe,
    '--remote-debugging-address=127.0.0.1',
    '--remote-debugging-port=' + port,
    '--user-data-dir=' + userDataDir,
    '--no-first-run', '--no-default-browser-check',
    '--window-size=1280,900', 'about:blank'];
  if (process.env.OLA_BROWSER_HEADLESS === '1') {
    cmd.splice(1, 0, '--headless=new', '--disable-gpu');
  }
  if (process.env.OLA_BROWSER_NO_SANDBOX === '1' ||
      (typeof process.getuid === 'function' && process.getuid() === 0)) {
    cmd.splice(1, 0, '--no-sandbox', '--disable-dev-shm-usage');
  }
  let proc;
  try {
    proc = spawn(cmd[0], cmd.slice(1), { stdio: 'ignore' });
  } catch (e) {
    fs.rmSync(userDataDir, { recursive: true, force: true });
    throw new Error('启动浏览器失败：' + e.message);
  }
  let wsUrl = null;
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    if (proc.exitCode !== null) break;
    try {
      const targets = await httpGetJson('http://127.0.0.1:' + port + '/json/list');
      for (const t of targets) {
        if (t.type === 'page' && t.webSocketDebuggerUrl) { wsUrl = t.webSocketDebuggerUrl; break; }
      }
      if (wsUrl) break;
    } catch (e) { await sleep(300); }
  }
  if (!wsUrl) {
    try { proc.kill(); } catch (e) { /* 忽略 */ }
    fs.rmSync(userDataDir, { recursive: true, force: true });
    throw new Error('浏览器启动了但连不上调试端口，请关掉浏览器重试，或检查 Edge/Chrome 是否能正常打开。');
  }
  const client = new CdpClient(wsUrl);
  await client.ready();
  session.proc = proc;
  session.client = client;
  session.port = port;
  session.userDataDir = userDataDir;
  for (const [method, params] of [
    ['Page.enable', {}], ['Runtime.enable', {}],
    ['Page.addScriptToEvaluateOnNewDocument', { source: CURSOR_JS }],
  ]) {
    try { await client.call(method, params); } catch (e) { /* 忽略 */ }
  }
  return client;
}

async function injectCursor(client) {
  try { await client.evaluate(CURSOR_JS); } catch (e) { /* 忽略 */ }
}

async function highlightPause() {
  const ms = parseInt(process.env.OLA_BROWSER_HIGHLIGHT_MS || '600', 10);
  if (ms > 0) await sleep(ms);
}

async function locate(client, selector, text) {
  const expr =
    '/*ola:locate*/(async()=>{const el=window.__olaFind(' +
    JSON.stringify(selector || '') + ',' + JSON.stringify(text || '') + ');' +
    'if(!el)return null;' +
    "el.scrollIntoView({behavior:'smooth',block:'center'});" +
    'await window.__olaSleep(380);' +
    'return window.__olaDescribe(el);})()';
  return client.evaluate(expr);
}

async function showTarget(client, info, label) {
  const expr =
    '/*ola:highlight*/(async()=>{const el=window.__olaFind(' +
    JSON.stringify(info._selector || '') + ',' + JSON.stringify(info._text || '') + ');' +
    'if(el)window.__olaHighlight(el,' + JSON.stringify(label) + ');' +
    'await window.__olaMove(' + Math.round(info.x || 0) + ',' + Math.round(info.y || 0) + ');' +
    'return true;})()';
  try { await client.evaluate(expr); } catch (e) { /* 忽略 */ }
  await highlightPause();
}

function isSensitive() {
  const haystack = Array.prototype.slice.call(arguments)
    .map((p) => String(p || '')).join(' ').toLowerCase();
  return SENSITIVE_KEYWORDS.some((kw) => haystack.indexOf(kw.toLowerCase()) >= 0);
}

async function summary(client) {
  const info = (await client.evaluate(
    '/*ola:summary*/(()=>({title:document.title,url:location.href,' +
    "text:(document.body?document.body.innerText:'').slice(0,2000)}))()")) || {};
  session.url = info.url || session.url;
  session.title = info.title || '';
  return info;
}

function errText(e, prefix) {
  const msg = e && e.message ? e.message : String(e);
  return /^(未找到浏览器|浏览器|启动浏览器)/.test(msg) ? msg : prefix + msg;
}

// ---------------------------------------------------------------- 工具函数
async function browserOpen(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const url = String(args.url || '').trim();
  if (!/^(https?|file|data):/.test(url) && url !== 'about:blank') {
    return '网址不对：请给 http/https 开头的完整网址（也支持 file:/data:）。';
  }
  try {
    setState('打开页面', url, args);
    const client = await ensureBrowser();
    const result = await client.call('Page.navigate', { url });
    if (result.errorText) {
      setState('完成', '打开失败', args);
      return '打开页面失败：' + url + '（' + result.errorText + '）';
    }
    session.url = url;
    const deadline = Date.now() + 12000;
    while (Date.now() < deadline) {
      let readyState = null;
      try { readyState = await client.evaluate('/*ola:ready*/document.readyState'); }
      catch (e) { /* 继续等 */ }
      if (readyState === 'complete' || readyState === 'interactive') break;
      await sleep(300);
    }
    await injectCursor(client);
    const info = await summary(client);
    setState('完成', '已打开 ' + (info.title || url), args);
    const text = (info.text || '').trim();
    return '已打开：' + (info.title || '（无标题）') +
      '\nURL：' + (info.url || url) +
      '\n正文摘要：\n' + (text ? text.slice(0, 2000) : '（页面没有可读文本）');
  } catch (e) {
    setState('完成', '打开失败：' + (e.message || e), args);
    return errText(e, '打开页面失败：');
  }
}

async function browserClick(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const selector = String(args.selector || '').trim();
  const text = String(args.text || '').trim();
  if (!selector && !text) {
    return '请告诉我要点击什么：给 text（按钮/链接上的文字）或 selector（CSS 选择器）。';
  }
  const confirmed = args.confirmed === true ||
    ['true', '1', 'yes'].indexOf(String(args.confirmed || '').toLowerCase()) >= 0;
  try {
    const client = await ensureBrowser();
    await injectCursor(client);
    const info = await locate(client, selector, text);
    if (!info) {
      return '没找到要点击的元素：' + (text || selector) +
        '。可以用 browserExtract 先看看页面上有什么。';
    }
    info._selector = selector;
    info._text = text;
    const label = info.text || text || selector;
    setState('点击', label, args);
    await showTarget(client, info, '点击 ' + label);
    if (!confirmed && isSensitive(label, info.aria, info.title, info.name,
        info.id, info.type, text, selector)) {
      setState('等待', '敏感操作需要确认：' + label, args);
      return '需要确认：即将点击「' + label + '」，这看起来是敏感操作' +
        '（提交/支付/删除等），已暂停没有执行。' +
        '请向用户确认，同意后带 confirmed=true 重新调用 browserClick。';
    }
    const expr =
      '/*ola:click*/(()=>{const el=window.__olaFind(' +
      JSON.stringify(selector) + ',' + JSON.stringify(text) + ');' +
      'if(!el)return null;' +
      'window.__olaRipple(' + Math.round(info.x || 0) + ',' + Math.round(info.y || 0) + ');' +
      'el.focus&&el.focus();el.click();window.__olaClearHighlight();' +
      'return window.__olaDescribe(el);})()';
    await client.evaluate(expr);
    await sleep(600);
    await injectCursor(client);
    const info2 = await summary(client);
    setState('完成', '已点击 ' + label, args);
    return '已点击「' + label + '」。当前页面：' + (info2.title || '（无标题）') +
      '（' + (info2.url || session.url) + '）';
  } catch (e) {
    setState('完成', '点击失败：' + (e.message || e), args);
    return errText(e, '点击失败：');
  }
}

async function browserType(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const selector = String(args.selector || '').trim();
  const text = String(args.text || '').trim();
  const value = String(args.value !== undefined ? args.value : (args.content || ''));
  if (!selector && !text) {
    return '请告诉我要往哪个输入框打字：给 selector（CSS 选择器）或 text（占位文字/标签）。';
  }
  try {
    const client = await ensureBrowser();
    await injectCursor(client);
    const info = await locate(client, selector, text);
    if (!info) return '没找到输入框：' + (selector || text) + '。';
    info._selector = selector;
    info._text = text;
    const label = info.placeholder || info.text || selector || text;
    setState('输入', String(label), args);
    await showTarget(client, info, '输入到 ' + label);
    const expr =
      '/*ola:type*/(async()=>{const el=window.__olaFind(' +
      JSON.stringify(selector) + ',' + JSON.stringify(text) + ');' +
      'if(!el)return null;' +
      'const r=await window.__olaType(el,' + JSON.stringify(value) + ');' +
      'window.__olaClearHighlight();return r;})()';
    await client.evaluate(expr, 30000 + value.length * 60);
    setState('完成', '已输入到 ' + label, args);
    return '已在「' + label + '」逐字输入：' + value.slice(0, 100);
  } catch (e) {
    setState('完成', '输入失败：' + (e.message || e), args);
    return errText(e, '输入失败：');
  }
}

const browserFill = browserType;

async function browserScroll(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const selector = String(args.selector || '').trim();
  const text = String(args.text || '').trim();
  const direction = String(args.direction || 'down').trim().toLowerCase();
  const amount = parseInt(args.amount, 10) || 600;
  try {
    const client = await ensureBrowser();
    await injectCursor(client);
    setState('滚动', selector || text || direction, args);
    if (selector || text) {
      const info = await locate(client, selector, text);
      if (!info) return '没找到要滚动到的元素：' + (selector || text) + '。';
      info._selector = selector;
      info._text = text;
      await showTarget(client, info, '滚动到这里');
      await client.evaluate(
        '/*ola:scroll*/(()=>{const el=window.__olaFind(' +
        JSON.stringify(selector) + ',' + JSON.stringify(text) + ');' +
        "if(el)el.scrollIntoView({behavior:'smooth',block:'center'});" +
        'window.__olaClearHighlight();return true;})()');
      setState('完成', '已滚动到 ' + (selector || text), args);
      return '已平滑滚动到「' + (info.text || selector || text) + '」。';
    }
    let expr;
    if (direction === 'top' || direction === 'bottom') {
      expr = "/*ola:scroll*/window.scrollTo({top:" +
        (direction === 'top' ? '0' : 'document.body.scrollHeight') +
        ",behavior:'smooth'});true";
    } else {
      const delta = { down: [0, amount], up: [0, -amount], right: [amount, 0], left: [-amount, 0] }[direction] || [0, amount];
      expr = "/*ola:scroll*/window.scrollBy({left:" + delta[0] + ',top:' + delta[1] +
        ",behavior:'smooth'});true";
    }
    await client.evaluate(expr);
    await sleep(500);
    setState('完成', '已滚动', args);
    const names = { down: '下', up: '上', left: '左', right: '右', top: '页面顶部', bottom: '页面底部' };
    return '已向' + (names[direction] || '下') + '平滑滚动' +
      (direction === 'top' || direction === 'bottom' ? '' : ' ' + amount + ' 像素') + '。';
  } catch (e) {
    setState('完成', '滚动失败：' + (e.message || e), args);
    return errText(e, '滚动失败：');
  }
}

async function browserExtract(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const selector = String(args.selector || '').trim();
  try {
    const client = await ensureBrowser();
    await injectCursor(client);
    if (selector) {
      const text = await client.evaluate(
        '/*ola:extract*/(()=>{const el=document.querySelector(' +
        JSON.stringify(selector) + ');' +
        "return el?(el.innerText||el.textContent||'').trim():null;})()");
      if (text === null || text === undefined) return '没找到元素：' + selector + '。';
      return String(text).slice(0, 8000) || '（该元素没有文本）';
    }
    const info = await summary(client);
    const text = (info.text || '').trim();
    return '标题：' + (info.title || '（无标题）') + '\nURL：' + (info.url || '') +
      '\n' + (text ? text.slice(0, 8000) : '（页面没有可读文本）');
  } catch (e) {
    return errText(e, '提取文本失败：');
  }
}

async function browserWait(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  const selector = String(args.selector || '').trim();
  const text = String(args.text || '').trim();
  try {
    if (selector || text) {
      const client = await ensureBrowser();
      await injectCursor(client);
      let timeout = parseFloat(args.timeout) || 10;
      timeout = Math.max(0.5, Math.min(timeout, 60));
      setState('等待', selector || text, args);
      const deadline = Date.now() + timeout * 1000;
      while (Date.now() < deadline) {
        if (flags.stopped) return '已停止：等待被停止。';
        const found = await client.evaluate(
          '/*ola:wait-check*/!!window.__olaFind(' +
          JSON.stringify(selector) + ',' + JSON.stringify(text) + ')');
        if (found) {
          setState('完成', '元素已出现', args);
          return '已等到元素出现：' + (selector || text) + '。';
        }
        await sleep(300);
      }
      setState('完成', '等待超时', args);
      return '等了 ' + timeout + ' 秒，元素还没出现：' + (selector || text) + '。';
    }
    let seconds = parseFloat(args.seconds);
    if (isNaN(seconds)) seconds = 1;
    seconds = Math.max(0, Math.min(seconds, 60));
    setState('等待', seconds + ' 秒', args);
    const deadline = Date.now() + seconds * 1000;
    while (Date.now() < deadline) {
      if (flags.stopped) return '已停止：等待被停止。';
      await sleep(Math.min(200, Math.max(0, deadline - Date.now())));
    }
    setState('完成', '等待结束', args);
    return '已等待 ' + seconds + ' 秒。';
  } catch (e) {
    return errText(e, '等待失败：');
  }
}

async function browserScreenshot(args) {
  args = args || {};
  const blocked = flagBlock();
  if (blocked) return blocked;
  try {
    const client = await ensureBrowser();
    await injectCursor(client);
    const result = await client.call('Page.captureScreenshot',
      { format: 'png', captureBeyondViewport: false });
    if (!result.data) return '截图失败：浏览器没有返回图片数据。';
    const shotDir = path.join(appHome(args), 'workspace', 'screenshots');
    fs.mkdirSync(shotDir, { recursive: true });
    let name = String(args.filename || '').trim();
    name = name ? path.basename(name).replace(/[^\w.\-]/g, '_') : '';
    const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 15).replace(/(\d{8})(\d{6})/, '$1-$2');
    if (!name) {
      name = 'shot-' + stamp + '.png';
      if (fs.existsSync(path.join(shotDir, name))) {
        name = 'shot-' + stamp + '-' + String(Date.now() % 1000).padStart(3, '0') + '.png';
      }
    } else if (!/\.png$/i.test(name)) {
      name += '.png';
    }
    const target = path.join(shotDir, name);
    fs.writeFileSync(target, Buffer.from(result.data, 'base64'));
    setState('完成', '已截图 ' + name, args);
    return '已截图保存到 workspace/screenshots/' + name + '（' + target + '）';
  } catch (e) {
    return errText(e, '截图失败：');
  }
}

async function browserClose(args) {
  args = args || {};
  const proc = session.proc;
  const client = session.client;
  if (!proc && !client) {
    setState('完成', '浏览器未在运行', args);
    return '浏览器未在运行，不用关闭。';
  }
  if (client) { try { client.close(); } catch (e) { /* 忽略 */ } }
  if (proc) {
    try { proc.kill(); } catch (e) { /* 忽略 */ }
  }
  if (session.userDataDir) {
    try { fs.rmSync(session.userDataDir, { recursive: true, force: true }); } catch (e) { /* 忽略 */ }
  }
  session.proc = null;
  session.client = null;
  session.port = null;
  session.userDataDir = null;
  session.url = '';
  session.title = '';
  setState('完成', '浏览器已关闭', args);
  return '已关闭浏览器。';
}

module.exports = {
  browserOpen, browserClick, browserType, browserFill, browserScroll,
  browserScreenshot, browserExtract, browserWait, browserClose,
  browserStatus, browserStop, browserPause, browserResume,
  findBrowser, CdpClient, CURSOR_JS,
};
