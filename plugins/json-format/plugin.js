"use strict";
// JSON格式化插件。离线可用。
const TOOLS = [
    {
        "name": "json_format",
        "description": "格式化/压缩/校验 JSON",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "JSON 文本"
                },
                "mode": {
                    "type": "string",
                    "description": "模式：format 美化（默认）/ minify 压缩 / validate 只校验"
                },
                "indent": {
                    "type": "integer",
                    "description": "美化缩进空格数，默认 2"
                }
            },
            "required": [
                "text"
            ]
        }
    }
];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "json_format") return "未知工具：" + name;
  const text = String(args.text || "").trim();
  if (!text) return "请给我要处理的 JSON 文本。";
  const mode = String(args.mode || "format").trim().toLowerCase() || "format";
  let data;
  try {
    data = JSON.parse(text);
  } catch (e) {
    return "❌ JSON 不合法：" + e.message;
  }
  if (mode === "validate") {
    const kind = Array.isArray(data) ? "数组" :
      data !== null && typeof data === "object" ? "对象" : typeof data;
    return "✅ JSON 合法，顶层是" + kind + "。";
  }
  if (mode === "minify") return JSON.stringify(data);
  let indent = parseInt(args.indent, 10);
  if (isNaN(indent)) indent = 2;
  indent = Math.max(0, Math.min(8, indent));
  return JSON.stringify(data, null, indent);
}
module.exports = { tools: TOOLS, callTool };
