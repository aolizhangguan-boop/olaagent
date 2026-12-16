"use strict";
// 汇率换算插件：内置静态参考汇率离线可用，可选免费接口查实时汇率。
// 内置汇率是约数（以 1 美元为基准，约 2025 年水平），不是实时汇率，不能用于交易结算。
const https = require("https");
const TOOLS = [{
  name: "currency_convert",
  description: "货币换算，如 100 美元换人民币；默认内置参考汇率（非实时），live=true 尝试免费接口查实时汇率",
  parameters: { type: "object",
    properties: { amount: { type: "number" }, from: { type: "string" },
      to: { type: "string" }, live: { type: "boolean" } },
    required: ["amount", "from", "to"] },
}];
// 1 美元 = 多少该货币（静态参考值，非实时）
const RATES = { USD: 1.0, CNY: 7.20, EUR: 0.92, GBP: 0.79, JPY: 155.0,
  HKD: 7.80, TWD: 32.5, KRW: 1380.0, AUD: 1.52, CAD: 1.36, SGD: 1.34,
  THB: 35.5, VND: 25400.0, INR: 84.0, CHF: 0.88, NZD: 1.67, MYR: 4.70,
  PHP: 58.0, IDR: 15800.0, RUB: 90.0, AED: 3.67 };
const NAMES = { USD: "美元", CNY: "人民币", EUR: "欧元", GBP: "英镑",
  JPY: "日元", HKD: "港币", TWD: "台币", KRW: "韩元", AUD: "澳元",
  CAD: "加元", SGD: "新加坡元", THB: "泰铢", VND: "越南盾", INR: "印度卢比",
  CHF: "瑞士法郎", NZD: "新西兰元", MYR: "马来西亚林吉特", PHP: "菲律宾比索",
  IDR: "印尼盾", RUB: "卢布", AED: "阿联酋迪拉姆" };
const ALIASES = { "美元": "USD", "人民币": "CNY", "元": "CNY", "欧元": "EUR",
  "英镑": "GBP", "日元": "JPY", "港币": "HKD", "港元": "HKD", "台币": "TWD",
  "新台币": "TWD", "韩元": "KRW", "澳元": "AUD", "澳大利亚元": "AUD",
  "加元": "CAD", "加拿大元": "CAD", "新加坡元": "SGD", "新币": "SGD",
  "泰铢": "THB", "越南盾": "VND", "卢比": "INR", "印度卢比": "INR",
  "瑞士法郎": "CHF", "新西兰元": "NZD", "林吉特": "MYR", "马币": "MYR",
  "比索": "PHP", "印尼盾": "IDR", "卢布": "RUB", "迪拉姆": "AED", "RMB": "CNY" };
function codeOf(value) {
  const text = String(value || "").trim();
  if (ALIASES[text]) return ALIASES[text];
  const code = text.toUpperCase();
  return RATES[code] !== undefined ? code : null;
}
function liveRates() {
  return new Promise((resolve, reject) => {
    https.get("https://api.frankfurter.app/latest?from=USD",
      { headers: { "User-Agent": "OlaAgent/1.0" } }, (resp) => {
        let body = "";
        resp.on("data", (c) => body += c);
        resp.on("end", () => {
          try {
            const data = JSON.parse(body);
            const rates = Object.assign({}, RATES);
            for (const [code, value] of Object.entries(data.rates || {})) {
              if (rates[code] !== undefined && typeof value === "number" && value > 0)
                rates[code] = value;
            }
            rates.USD = 1.0;
            resolve({ rates, date: data.date || "" });
          } catch (e) { reject(e); }
        });
      }).on("error", reject);
  });
}
async function currencyConvert(args) {
  const amount = Number(args.amount);
  if (!Number.isFinite(amount)) return "请给我要换算的金额（数字）。";
  const src = codeOf(args.from), dst = codeOf(args.to);
  if (!src || !dst) {
    const known = Object.keys(RATES).sort()
      .map((c) => NAMES[c] + "(" + c + ")").join("、");
    return "不认识这个货币。支持：" + known;
  }
  let rates = RATES;
  let note = "内置参考汇率（非实时，仅供估算）";
  if (args.live) {
    try {
      const live = await liveRates();
      rates = live.rates;
      note = "实时汇率（Frankfurter 免费接口，" + (live.date || "今日") + "）";
      for (const c of [src, dst]) {
        if (["TWD", "VND", "AED", "RUB"].includes(c))
          note += "；" + NAMES[c] + " 接口不支持，该货币仍用内置参考值";
      }
    } catch (e) {
      note = "联网查实时汇率失败（" + e.message + "），已回退内置参考汇率（非实时）";
    }
  }
  const result = amount / rates[src] * rates[dst];
  const rate = rates[dst] / rates[src];
  const fmt = result.toLocaleString("en-US",
    { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return amount + " " + NAMES[src] + "（" + src + "）≈ " + fmt + " " +
    NAMES[dst] + "（" + dst + "），汇率 1 " + src + " ≈ " +
    Math.round(rate * 1e6) / 1e6 + " " + dst + "。" + note + "。";
}
async function callTool(name, args, ctx) {
  if (name === "currency_convert") return currencyConvert(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
