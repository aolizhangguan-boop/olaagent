"use strict";
// 颜色转换插件。离线可用。
const TOOLS = [
    {
        "name": "color_convert",
        "description": "转换颜色格式",
        "parameters": {
            "type": "object",
            "properties": {
                "color": {
                    "type": "string",
                    "description": "颜色，如 #87CEEB、rgb(135,206,235)、hsl(197,71%,73%)"
                }
            },
            "required": [
                "color"
            ]
        }
    }
];
function parseColor(text) {
  const s = text.trim().toLowerCase();
  let m = /^#?([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/.exec(s);
  if (m) {
    let h = m[1];
    if (h.length === 3) h = h.split("").map(c => c + c).join("");
    return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16));
  }
  m = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+[\d.]+%?)?\s*\)$/.exec(s);
  if (m) return [1, 2, 3].map(i => Math.max(0, Math.min(255, +m[i])));
  m = /^hsla?\(\s*([\d.]+)(?:deg)?[,\s]+([\d.]+)%[,\s]+([\d.]+)%(?:[,\s/]+[\d.]+%?)?\s*\)$/.exec(s);
  if (m) {
    const h = ((+m[1]) % 360) / 360, sat = +m[2] / 100, light = +m[3] / 100;
    const f = n => {
      const k = (n + h * 12) % 12;
      const a = sat * Math.min(light, 1 - light);
      return Math.round(255 * (light - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))));
    };
    return [f(0), f(8), f(4)];
  }
  return null;
}
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "color_convert") return "未知工具：" + name;
  const raw = String(args.color || "").trim();
  const rgb = raw ? parseColor(raw) : null;
  if (!rgb)
    return "看不懂这个颜色：" + raw + "（例子：#87CEEB、rgb(135,206,235)、hsl(197,71%,73%)）";
  const [r, g, b] = rgb.map(v => v / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  const light = (max + min) / 2;
  const satHsl = d === 0 ? 0 : d / (1 - Math.abs(2 * light - 1));
  const satHsv = max === 0 ? 0 : d / max;
  const hex = "#" + rgb.map(v => v.toString(16).padStart(2, "0")).join("").toUpperCase();
  const luminance = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
  return [
    "HEX：" + hex,
    "RGB：rgb(" + rgb.join(", ") + ")",
    "HSL：hsl(" + Math.round(h) + ", " + Math.round(satHsl * 100) + "%, " +
      Math.round(light * 100) + "%)",
    "HSV：hsv(" + Math.round(h) + ", " + Math.round(satHsv * 100) + "%, " +
      Math.round(max * 100) + "%)",
    "明暗：" + (luminance > 160 ? "偏浅" : luminance > 90 ? "中等" : "偏深") +
      "，建议配" + (luminance > 140 ? "深色" : "白色") + "字",
  ].join("\n");
}
module.exports = { tools: TOOLS, callTool };
