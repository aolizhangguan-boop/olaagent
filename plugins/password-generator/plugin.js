"use strict";
// 密码生成插件：用 crypto 安全随机数生成强密码，纯本地不联网。
const crypto = require("crypto");
const TOOLS = [{
  name: "password_generate",
  description: "生成安全随机密码，可选长度/符号/易读模式/个数，并估算强度",
  parameters: { type: "object",
    properties: { length: { type: "number" }, symbols: { type: "boolean" },
      readable: { type: "boolean" }, count: { type: "number" } },
    required: [] },
}];
const SYMBOLS = "!@#$%^&*()-_=+[]{};:,.<>?";
// 易读模式去掉易混淆字符（0/O、1/l/I），辅音元音交替好读
const CONSONANTS = "bcdfghjkmnpqrstvwxz";
const VOWELS = "aeiou";
const LOWER = "abcdefghijklmnopqrstuvwxyz";
const UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
const DIGITS = "0123456789";
function clamp(value, def, low, high) {
  const n = parseInt(value, 10);
  return Number.isFinite(n) ? Math.max(low, Math.min(high, n)) : def;
}
function pick(pool) { return pool[crypto.randomInt(pool.length)]; }
function one(length, symbols, readable) {
  if (readable) {
    const tail = symbols ? 2 : 1; // 末尾数字(+符号)
    const coreLen = Math.max(2, length - tail);
    let pwd = "";
    for (let i = 0; i < coreLen; i++)
      pwd += pick(i % 2 === 0 ? CONSONANTS : VOWELS);
    pwd = pwd[0].toUpperCase() + pwd.slice(1) + pick(DIGITS);
    if (symbols) pwd += pick(SYMBOLS);
    let entropy = coreLen * Math.log2((CONSONANTS.length + VOWELS.length) / 2)
      + Math.log2(10);
    if (symbols) entropy += Math.log2(SYMBOLS.length);
    return { pwd, entropy };
  }
  const classes = [LOWER, UPPER, DIGITS];
  if (symbols) classes.push(SYMBOLS);
  const pool = classes.join("");
  let pwd;
  do { // 保证每类字符至少出现一个
    pwd = "";
    for (let i = 0; i < length; i++) pwd += pick(pool);
  } while (!classes.every((cls) => [...pwd].some((c) => cls.includes(c))));
  return { pwd, entropy: length * Math.log2(pool.length) };
}
function passwordGenerate(args) {
  const length = clamp(args.length, 16, 4, 128);
  const count = clamp(args.count, 1, 1, 20);
  const symbols = args.symbols !== false;
  const readable = Boolean(args.readable);
  const lines = [];
  let entropy = 0;
  for (let i = 0; i < count; i++) {
    const r = one(length, symbols, readable);
    lines.push(r.pwd);
    entropy = r.entropy;
  }
  const level = entropy >= 100 ? "很强" : entropy >= 75 ? "强"
    : entropy >= 50 ? "中等" : "偏弱，建议加长";
  const mode = readable ? "易读模式" : symbols ? "含符号" : "不含符号";
  return "生成 " + count + " 个密码（长度 " + length + "，" + mode +
    "，估算强度约 " + Math.round(entropy) + " 位熵，" + level + "）：\n" +
    lines.join("\n") +
    "\n提醒：每个账号用不同密码，存进密码管理器，不要发给别人或截图保存。";
}
async function callTool(name, args, ctx) {
  if (name === "password_generate") return passwordGenerate(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
