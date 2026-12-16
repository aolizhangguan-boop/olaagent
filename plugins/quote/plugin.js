"use strict";
// 名言一句插件。离线可用。
const TOOLS = [
    {
        "name": "quote_random",
        "description": "随机一句名言",
        "parameters": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "可选，分类：励志/学习/人生/友谊/处世"
                },
                "count": {
                    "type": "integer",
                    "description": "可选，条数，默认 1，最多 5"
                }
            },
            "required": []
        }
    }
];
const QUOTES = [{"category": "励志", "text": "有志者事竟成。", "author": "《后汉书》"}, {"category": "励志", "text": "天行健，君子以自强不息。", "author": "《周易》"}, {"category": "励志", "text": "千里之行，始于足下。", "author": "老子"}, {"category": "励志", "text": "不积跬步，无以至千里。", "author": "荀子"}, {"category": "励志", "text": "宝剑锋从磨砺出，梅花香自苦寒来。", "author": "《警世贤文》"}, {"category": "励志", "text": "长风破浪会有时，直挂云帆济沧海。", "author": "李白"}, {"category": "学习", "text": "学而不思则罔，思而不学则殆。", "author": "孔子"}, {"category": "学习", "text": "温故而知新，可以为师矣。", "author": "孔子"}, {"category": "学习", "text": "书山有路勤为径，学海无涯苦作舟。", "author": "韩愈（传）"}, {"category": "学习", "text": "读书破万卷，下笔如有神。", "author": "杜甫"}, {"category": "学习", "text": "三人行，必有我师焉。", "author": "孔子"}, {"category": "学习", "text": "知之者不如好之者，好之者不如乐之者。", "author": "孔子"}, {"category": "人生", "text": "路漫漫其修远兮，吾将上下而求索。", "author": "屈原"}, {"category": "人生", "text": "山重水复疑无路，柳暗花明又一村。", "author": "陆游"}, {"category": "人生", "text": "不畏浮云遮望眼，自缘身在最高层。", "author": "王安石"}, {"category": "人生", "text": "欲穷千里目，更上一层楼。", "author": "王之涣"}, {"category": "人生", "text": "人生自古谁无死，留取丹心照汗青。", "author": "文天祥"}, {"category": "人生", "text": "会当凌绝顶，一览众山小。", "author": "杜甫"}, {"category": "友谊", "text": "海内存知己，天涯若比邻。", "author": "王勃"}, {"category": "友谊", "text": "桃花潭水深千尺，不及汪伦送我情。", "author": "李白"}, {"category": "友谊", "text": "莫愁前路无知己，天下谁人不识君。", "author": "高适"}, {"category": "友谊", "text": "君子之交淡如水。", "author": "庄子"}, {"category": "处世", "text": "己所不欲，勿施于人。", "author": "孔子"}, {"category": "处世", "text": "与朋友交，言而有信。", "author": "子夏"}, {"category": "处世", "text": "满招损，谦受益。", "author": "《尚书》"}, {"category": "处世", "text": "不以规矩，不能成方圆。", "author": "孟子"}];
async function callTool(name, args, ctx) {
  args = args || {};
  if (name !== "quote_random") return "未知工具：" + name;
  const category = String(args.category || "").trim();
  let pool = QUOTES;
  if (category) {
    pool = QUOTES.filter(q => q.category === category);
    if (!pool.length) {
      const cats = [...new Set(QUOTES.map(q => q.category))].sort().join("、");
      return "没有「" + category + "」这个分类，现有分类：" + cats;
    }
  }
  let count = parseInt(args.count, 10);
  if (isNaN(count)) count = 1;
  count = Math.max(1, Math.min(5, count));
  const copy = pool.slice();
  const picked = [];
  for (let i = 0; i < Math.min(count, copy.length); i++)
    picked.push(copy.splice(Math.floor(Math.random() * copy.length), 1)[0]);
  return picked.map(q => "「" + q.text + "」——" + q.author +
    "（" + q.category + "）").join("\n");
}
module.exports = { tools: TOOLS, callTool };
