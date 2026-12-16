"use strict";
// Base64编解码插件。离线可用。
const TOOLS = [
    {
        "name": "base64_encode",
        "description": "把文本编码为 Base64",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "要编码的文本"
                },
                "url_safe": {
                    "type": "boolean",
                    "description": "是否用 URL 安全字符（- 和 _），默认 false"
                }
            },
            "required": [
                "text"
            ]
        }
    },
    {
        "name": "base64_decode",
        "description": "把 Base64 解码回文本",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "要解码的 Base64 字符串"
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
  const text = String(args.text || "");
  if (name === "base64_encode") {
    if (!text) return "请给我要编码的文本。";
    let out = Buffer.from(text, "utf8").toString("base64");
    if (args.url_safe) out = out.replace(/\+/g, "-").replace(/\//g, "_");
    return out;
  }
  if (name === "base64_decode") {
    let cleaned = text.replace(/\s/g, "");
    if (!cleaned) return "请给我要解码的 Base64 字符串。";
    if (!/^[A-Za-z0-9+/=_-]+$/.test(cleaned))
      return "解码失败：这不是合法的 Base64（或解出来不是 UTF-8 文本）。";
    cleaned = cleaned.replace(/-/g, "+").replace(/_/g, "/");
    while (cleaned.length % 4) cleaned += "=";
    try {
      const buf = Buffer.from(cleaned, "base64");
      const out = buf.toString("utf8");
      if (Buffer.from(out, "utf8").toString("base64").replace(/=+$/, "") !==
          cleaned.replace(/=+$/, ""))
        return "解码失败：这不是合法的 Base64（或解出来不是 UTF-8 文本）。";
      return out;
    } catch (_) {
      return "解码失败：这不是合法的 Base64（或解出来不是 UTF-8 文本）。";
    }
  }
  return "未知工具：" + name;
}
module.exports = { tools: TOOLS, callTool };
