"use strict";
// 二维码生成插件：零依赖纯算法实现 QR 编码，生成可扫的 SVG。
// 实现范围：字节模式（UTF-8）、纠错等级 M、版本 1-10（最多约 213 字节），
// 含 Reed-Solomon 纠错码、8 种掩码按罚分规则选优、格式/版本信息 BCH 编码。
const TOOLS = [{
  name: "qrcode_generate",
  description: "把文本或链接生成二维码 SVG（零依赖、离线可用，最多约 213 字节）",
  parameters: { type: "object",
    properties: { text: { type: "string" }, size: { type: "number" } },
    required: ["text"] },
}];
// 纠错等级 M：每块纠错码字数 / 纠错块数（版本 1-10）
const ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26];
const NUM_BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5];
const ALIGN_CENTERS = { 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
  6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
  10: [6, 28, 50] };
const REMAINDER_BITS = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]; // 版本 1-10

const EXP = new Array(512), LOG = new Array(256);
{
  let x = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = x; LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11D;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
}
function gfMul(a, b) { return a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]]; }
function rsDivisor(degree) {
  const result = new Array(degree - 1).fill(0).concat([1]);
  let root = 1;
  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < result.length; j++) {
      result[j] = gfMul(result[j], root);
      if (j + 1 < result.length) result[j] ^= result[j + 1];
    }
    root = gfMul(root, 0x02);
  }
  return result;
}
function rsRemainder(data, divisor) {
  const result = new Array(divisor.length).fill(0);
  for (const byte of data) {
    const factor = byte ^ result.shift();
    result.push(0);
    divisor.forEach((coef, i) => { result[i] ^= gfMul(coef, factor); });
  }
  return result;
}
function rawDataModules(ver) {
  let result = (16 * ver + 128) * ver + 64;
  if (ver >= 2) {
    const numAlign = Math.floor(ver / 7) + 2;
    result -= (25 * numAlign - 10) * numAlign - 55;
    if (ver >= 7) result -= 36;
  }
  return result;
}
function dataCapacityBits(ver) {
  const total = Math.floor(rawDataModules(ver) / 8);
  return (total - ECC_PER_BLOCK[ver] * NUM_BLOCKS[ver]) * 8;
}
function appendBits(bits, value, length) {
  for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1);
}
function encodeCodewords(data, ver) {
  const bits = [];
  appendBits(bits, 0b0100, 4); // 字节模式
  appendBits(bits, data.length, ver <= 9 ? 8 : 16);
  for (const byte of data) appendBits(bits, byte, 8);
  const capacity = dataCapacityBits(ver);
  appendBits(bits, 0, Math.min(4, capacity - bits.length)); // 终止符
  while (bits.length % 8) bits.push(0);
  let pad = 0xEC;
  while (bits.length < capacity) {
    appendBits(bits, pad, 8);
    pad ^= 0xEC ^ 0x11;
  }
  const codewords = [];
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0;
    for (const bit of bits.slice(i, i + 8)) byte = (byte << 1) | bit;
    codewords.push(byte);
  }
  // 分块、算纠错、交织
  const numBlocks = NUM_BLOCKS[ver], eccLen = ECC_PER_BLOCK[ver];
  const total = Math.floor(rawDataModules(ver) / 8);
  const numShort = numBlocks - (total % numBlocks);
  const shortLen = Math.floor(total / numBlocks);
  const divisor = rsDivisor(eccLen);
  const blocks = [];
  let pos = 0;
  for (let i = 0; i < numBlocks; i++) {
    const dataLen = shortLen - eccLen + (i < numShort ? 0 : 1);
    const blockData = codewords.slice(pos, pos + dataLen);
    pos += dataLen;
    blocks.push([blockData, rsRemainder(blockData, divisor)]);
  }
  const result = [];
  const maxData = Math.max(...blocks.map((b) => b[0].length));
  for (let i = 0; i < maxData; i++)
    for (const [blockData] of blocks)
      if (i < blockData.length) result.push(blockData[i]);
  for (let i = 0; i < eccLen; i++)
    for (const [, ecc] of blocks) result.push(ecc[i]);
  return result;
}
function formatBits(mask) {
  const data = (0b00 << 3) | mask; // 纠错等级 M 的格式位为 00
  let rem = data;
  for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >> 9) * 0x537);
  return ((data << 10) | rem) ^ 0x5412;
}
function versionBits(ver) {
  let rem = ver;
  for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >> 11) * 0x1F25);
  return (ver << 12) | rem;
}
function maskBit(mask, x, y) {
  switch (mask) {
    case 0: return (x + y) % 2 === 0;
    case 1: return y % 2 === 0;
    case 2: return x % 3 === 0;
    case 3: return (x + y) % 3 === 0;
    case 4: return (Math.floor(y / 2) + Math.floor(x / 3)) % 2 === 0;
    case 5: return (x * y) % 2 + (x * y) % 3 === 0;
    case 6: return ((x * y) % 2 + (x * y) % 3) % 2 === 0;
    default: return ((x + y) % 2 + (x * y) % 3) % 2 === 0;
  }
}
class Matrix {
  constructor(ver) {
    this.ver = ver;
    this.size = ver * 4 + 17;
    this.modules = Array.from({ length: this.size },
      () => new Array(this.size).fill(false));
    this.function = Array.from({ length: this.size },
      () => new Array(this.size).fill(false));
  }
  setFunction(x, y, dark) {
    if (0 <= x && x < this.size && 0 <= y && y < this.size) {
      this.modules[y][x] = dark;
      this.function[y][x] = true;
    }
  }
  drawFunctionPatterns() {
    const size = this.size;
    for (let i = 0; i < size; i++) { // 时序图案
      this.setFunction(6, i, i % 2 === 0);
      this.setFunction(i, 6, i % 2 === 0);
    }
    for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]])
      for (let dy = -4; dy <= 4; dy++)
        for (let dx = -4; dx <= 4; dx++) {
          const dist = Math.max(Math.abs(dx), Math.abs(dy));
          this.setFunction(cx + dx, cy + dy, dist !== 2 && dist !== 4);
        }
    const centers = ALIGN_CENTERS[this.ver] || [];
    for (const cy of centers)
      for (const cx of centers) {
        const first = centers[0], last = centers[centers.length - 1];
        if ((cx === first && cy === first) || (cx === first && cy === last) ||
            (cx === last && cy === first)) continue;
        for (let dy = -2; dy <= 2; dy++)
          for (let dx = -2; dx <= 2; dx++)
            this.setFunction(cx + dx, cy + dy,
              Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }
    this.drawFormatBits(0); // 先占位，选好掩码后重画
    if (this.ver >= 7) { // 版本信息
      const bits = versionBits(this.ver);
      for (let i = 0; i < 18; i++) {
        const bit = ((bits >>> i) & 1) === 1;
        this.setFunction(size - 11 + (i % 3), Math.floor(i / 3), bit);
        this.setFunction(Math.floor(i / 3), size - 11 + (i % 3), bit);
      }
    }
  }
  drawFormatBits(mask) {
    const size = this.size, bits = formatBits(mask);
    const bit = (i) => ((bits >>> i) & 1) === 1;
    for (let i = 0; i < 6; i++) this.setFunction(8, i, bit(i));
    this.setFunction(8, 7, bit(6));
    this.setFunction(8, 8, bit(7));
    this.setFunction(7, 8, bit(8));
    for (let i = 9; i < 15; i++) this.setFunction(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i++) this.setFunction(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i++) this.setFunction(8, size - 15 + i, bit(i));
    this.setFunction(8, size - 8, true); // 固定黑模块
  }
  placeData(codewords) {
    const bits = [];
    for (const byte of codewords) appendBits(bits, byte, 8);
    for (let i = 0; i < REMAINDER_BITS[this.ver - 1]; i++) bits.push(0);
    let i = 0;
    for (let right = this.size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      const upward = ((right + 1) & 2) === 0;
      for (let vert = 0; vert < this.size; vert++) {
        const y = upward ? this.size - 1 - vert : vert;
        for (const x of [right, right - 1]) {
          if (!this.function[y][x]) {
            this.modules[y][x] = i < bits.length && bits[i] === 1;
            i++;
          }
        }
      }
    }
  }
  maskedCopy(mask) {
    const rows = this.modules.map((row) => row.slice());
    for (let y = 0; y < this.size; y++)
      for (let x = 0; x < this.size; x++)
        if (!this.function[y][x] && maskBit(mask, x, y))
          rows[y][x] = !rows[y][x];
    const saved = this.modules;
    this.modules = rows;
    this.drawFormatBits(mask);
    const result = this.modules;
    this.modules = saved;
    return result;
  }
}
function penalty(rows) {
  const size = rows.length;
  let score = 0;
  const lines = rows.concat(
    Array.from({ length: size }, (_, x) => rows.map((row) => row[x])));
  for (const line of lines) {
    let runColor = line[0], runLen = 1;
    for (const cell of line.slice(1)) {
      if (cell === runColor) runLen++;
      else {
        if (runLen >= 5) score += 3 + (runLen - 5);
        runColor = cell; runLen = 1;
      }
    }
    if (runLen >= 5) score += 3 + (runLen - 5);
    const text = line.map((c) => (c ? "1" : "0")).join("");
    score += 40 * ((text.split("00001011101").length - 1) +
                   (text.split("10111010000").length - 1));
  }
  for (let y = 0; y < size - 1; y++)
    for (let x = 0; x < size - 1; x++)
      if (rows[y][x] === rows[y][x + 1] && rows[y][x] === rows[y + 1][x] &&
          rows[y][x] === rows[y + 1][x + 1]) score += 3;
  const dark = rows.flat().filter(Boolean).length;
  const total = size * size;
  const k = Math.floor((Math.abs(dark * 20 - total * 10) + total - 1) / total) - 1;
  return score + k * 10;
}
function makeMatrix(data) {
  let ver = 0;
  for (let v = 1; v <= 10; v++) {
    const header = 4 + (v <= 9 ? 8 : 16);
    if (header + data.length * 8 <= dataCapacityBits(v)) { ver = v; break; }
  }
  if (!ver) return null;
  const matrix = new Matrix(ver);
  matrix.drawFunctionPatterns();
  matrix.placeData(encodeCodewords(data, ver));
  let best = 0, bestScore = Infinity;
  for (let mask = 0; mask < 8; mask++) {
    const score = penalty(matrix.maskedCopy(mask));
    if (score < bestScore) { bestScore = score; best = mask; }
  }
  return { rows: matrix.maskedCopy(best), ver };
}
function toSvg(rows, sizePx) {
  const margin = 4; // 静区，保证可扫
  const dim = rows.length + margin * 2;
  const parts = [];
  rows.forEach((row, y) => {
    let x = 0;
    while (x < row.length) {
      if (row[x]) {
        const start = x;
        while (x < row.length && row[x]) x++;
        parts.push("M" + (start + margin) + " " + (y + margin) +
          "h" + (x - start) + "v1h-" + (x - start) + "z");
      } else x++;
    }
  });
  return '<svg xmlns="http://www.w3.org/2000/svg" width="' + sizePx +
    '" height="' + sizePx + '" viewBox="0 0 ' + dim + " " + dim +
    '"><rect width="' + dim + '" height="' + dim +
    '" fill="#fff"/><path d="' + parts.join("") + '" fill="#000"/></svg>';
}
function qrcodeGenerate(args) {
  const text = String(args.text || "");
  if (!text) return "请给我要生成二维码的文本或链接。";
  let sizePx = parseInt(args.size, 10);
  if (!Number.isFinite(sizePx)) sizePx = 256;
  sizePx = Math.max(64, Math.min(2048, sizePx));
  const data = Buffer.from(text, "utf8");
  const made = makeMatrix(data);
  if (!made)
    return "内容太长了：" + data.length + " 字节，本插件最多支持约 213 字节" +
      "（中文约 70 字）。请缩短内容，或改用短链接。";
  const svg = toSvg(made.rows, sizePx);
  return "已生成二维码（版本 " + made.ver + "，纠错等级 M，" +
    made.rows.length + "×" + made.rows.length + " 模块，内容 " +
    data.length + " 字节）。\n" +
    "把下面 SVG 存成 .svg 文件即可用浏览器打开、打印或发给别人扫：\n" +
    "```svg\n" + svg + "\n```";
}
async function callTool(name, args, ctx) {
  if (name === "qrcode_generate") return qrcodeGenerate(args || {});
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
