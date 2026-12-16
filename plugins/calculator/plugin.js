"use strict";
// 计算器插件：递归下降解析，安全求值，不执行任意代码。
const TOOLS = [{
  name: "calculator",
  description: "计算数学表达式，如 (128+64)*1.13、sqrt(2)、800*15%",
  parameters: { type: "object",
    properties: { expression: { type: "string" } }, required: ["expression"] },
}];
const FUNCS = { sqrt: Math.sqrt, abs: Math.abs, round: Math.round, sin: Math.sin,
  cos: Math.cos, tan: Math.tan, log: Math.log, log10: Math.log10, exp: Math.exp,
  floor: Math.floor, ceil: Math.ceil, min: Math.min, max: Math.max };
function evaluate(src) {
  let i = 0;
  const peek = () => src[i];
  function parseExpr() {
    let v = parseTerm();
    while (peek() === "+" || peek() === "-") {
      const op = src[i++]; const r = parseTerm();
      v = op === "+" ? v + r : v - r;
    }
    return v;
  }
  function parseTerm() {
    let v = parseFactor();
    while (peek() === "*" || peek() === "/" || peek() === "%") {
      const op = src[i++]; const r = parseFactor();
      if (op === "*") v = v * r;
      else if (op === "/") { if (r === 0) throw new Error("div0"); v = v / r; }
      else v = v % r;
    }
    return v;
  }
  function parseFactor() {
    let v = parseUnary();
    if (src.startsWith("**", i)) { i += 2; v = Math.pow(v, parseFactor()); }
    return v;
  }
  function parseUnary() {
    if (peek() === "-") { i++; return -parseUnary(); }
    if (peek() === "+") { i++; return parseUnary(); }
    return parseAtom();
  }
  function parseAtom() {
    if (peek() === "(") {
      i++; const v = parseExpr();
      if (peek() !== ")") throw new Error("括号不配对");
      i++; return v;
    }
    const num = /^[0-9]*\.?[0-9]+/.exec(src.slice(i));
    if (num) { i += num[0].length; return parseFloat(num[0]); }
    const word = /^[a-zA-Z_][a-zA-Z0-9_]*/.exec(src.slice(i));
    if (word) {
      const name = word[0]; i += name.length;
      if (name === "pi") return Math.PI;
      if (name === "e") return Math.E;
      if (FUNCS[name] && peek() === "(") {
        i++;
        const args = [parseExpr()];
        while (peek() === ",") { i++; args.push(parseExpr()); }
        if (peek() !== ")") throw new Error("括号不配对");
        i++;
        return FUNCS[name](...args);
      }
      throw new Error("不支持的名字 " + name);
    }
    throw new Error("看不懂的字符 " + (peek() || "（结尾）"));
  }
  const v = parseExpr();
  if (i < src.length) throw new Error("表达式没解析完");
  return v;
}
function calculator(args) {
  const expr = String(args.expression || "").trim();
  if (!expr) return "请给我要算的表达式。";
  let cleaned = expr.replace(/×/g, "*").replace(/÷/g, "/").replace(/\^/g, "**")
    .replace(/[,，\s]/g, "");
  cleaned = cleaned.replace(/(\d+(?:\.\d+)?)%(?=$|[+\-*/)])/g, "($1/100)");
  try {
    let v = evaluate(cleaned);
    if (Number.isInteger(v)) v = Math.round(v);
    else v = Math.round(v * 1e10) / 1e10;
    return expr + " = " + v;
  } catch (e) {
    if (e.message === "div0") return "不能除以 0。";
    return "算不了这个表达式：" + expr + "（支持 + - * / 括号 乘方 sqrt/sin/cos/log 百分比）";
  }
}
async function callTool(name, args, ctx) {
  if (name === "calculator") return calculator(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
