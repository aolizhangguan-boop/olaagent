# -*- coding: utf-8 -*-
"""成语词典插件。离线可用。"""
TOOLS = [
    {
        "name": "idiom_lookup",
        "description": "查询成语的拼音和释义（支持模糊搜索）",
        "parameters": {
            "type": "object",
            "properties": {
                "word": {
                    "type": "string",
                    "description": "成语或关键词，如 画龙点睛"
                }
            },
            "required": [
                "word"
            ]
        }
    },
    {
        "name": "idiom_random",
        "description": "随机来一个成语学习",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    }
]
import json
import random

IDIOMS = json.loads("""[{"word": "画龙点睛", "pinyin": "huà lóng diǎn jīng", "meaning": "画龙时最后点上眼睛。比喻写文章或讲话时，在关键处用一两句点明要旨，使内容生动有力。"}, {"word": "守株待兔", "pinyin": "shǒu zhū dài tù", "meaning": "守着树桩等兔子撞上来。比喻不主动努力，心存侥幸，指望意外收获。"}, {"word": "亡羊补牢", "pinyin": "wáng yáng bǔ láo", "meaning": "羊丢了再修补羊圈。比喻出了问题后及时补救，还不算晚。"}, {"word": "掩耳盗铃", "pinyin": "yǎn ěr dào líng", "meaning": "捂住耳朵偷铃铛。比喻自己欺骗自己，明明掩盖不住却偏要掩盖。"}, {"word": "刻舟求剑", "pinyin": "kè zhōu qiú jiàn", "meaning": "在船上刻记号找掉进水里的剑。比喻拘泥成法，不知道情况已经变化。"}, {"word": "叶公好龙", "pinyin": "yè gōng hào lóng", "meaning": "叶公表面喜欢龙，真龙来了却吓跑了。比喻口头上说喜欢某事物，实际上并不真喜欢。"}, {"word": "狐假虎威", "pinyin": "hú jiǎ hǔ wēi", "meaning": "狐狸借老虎的威势吓唬百兽。比喻倚仗别人的势力欺压人。"}, {"word": "井底之蛙", "pinyin": "jǐng dǐ zhī wā", "meaning": "井底的青蛙只能看到井口大的一块天。比喻见识短浅的人。"}, {"word": "对牛弹琴", "pinyin": "duì niú tán qín", "meaning": "对着牛弹琴，牛听不懂。比喻对不懂道理的人讲道理，白费口舌。"}, {"word": "杯弓蛇影", "pinyin": "bēi gōng shé yǐng", "meaning": "把映在酒杯里的弓影误认为蛇。比喻疑神疑鬼，自相惊扰。"}, {"word": "塞翁失马", "pinyin": "sài wēng shī mǎ", "meaning": "边塞老翁丢了马，后来反而得了好马。比喻坏事在一定条件下可以变成好事。"}, {"word": "愚公移山", "pinyin": "yú gōng yí shān", "meaning": "愚公决心挖走挡路的两座大山。比喻有毅力、不怕困难，坚持到底。"}, {"word": "精卫填海", "pinyin": "jīng wèi tián hǎi", "meaning": "精卫鸟衔石子想填平大海。比喻意志坚决，不畏艰难。"}, {"word": "卧薪尝胆", "pinyin": "wò xīn cháng dǎn", "meaning": "睡在柴草上，尝苦胆。形容刻苦自励，发愤图强。"}, {"word": "破釜沉舟", "pinyin": "pò fǔ chén zhōu", "meaning": "砸锅沉船，表示不留退路。比喻下定决心，不顾一切干到底。"}, {"word": "纸上谈兵", "pinyin": "zhǐ shàng tán bīng", "meaning": "在纸面上谈论打仗。比喻空谈理论，不能解决实际问题。"}, {"word": "望梅止渴", "pinyin": "wàng méi zhǐ kě", "meaning": "望着梅子流口水，暂时解渴。比喻用空想安慰自己。"}, {"word": "三顾茅庐", "pinyin": "sān gù máo lú", "meaning": "刘备三次到茅庐请诸葛亮出山。比喻真心诚意，一再邀请。"}, {"word": "乐不思蜀", "pinyin": "lè bù sī shǔ", "meaning": "快乐得不想回蜀国。比喻在新环境中得到乐趣，不再想回到原来环境中去。"}, {"word": "胸有成竹", "pinyin": "xiōng yǒu chéng zhú", "meaning": "画竹子之前心里已经有了竹子的完整形象。比喻做事之前已有通盘的考虑。"}, {"word": "一目十行", "pinyin": "yī mù shí háng", "meaning": "一眼看十行。形容读书速度非常快。"}, {"word": "温故知新", "pinyin": "wēn gù zhī xīn", "meaning": "温习旧知识，得到新的理解和体会。"}, {"word": "学无止境", "pinyin": "xué wú zhǐ jìng", "meaning": "学习没有尽头，要不断努力。"}, {"word": "持之以恒", "pinyin": "chí zhī yǐ héng", "meaning": "长久地坚持下去。"}, {"word": "全力以赴", "pinyin": "quán lì yǐ fù", "meaning": "把全部力量都投入进去。"}, {"word": "一丝不苟", "pinyin": "yī sī bù gǒu", "meaning": "连一根丝都不马虎。形容办事认真细致，一点儿不马虎。"}, {"word": "精益求精", "pinyin": "jīng yì qiú jīng", "meaning": "已经很好了，还要求更好。"}, {"word": "独一无二", "pinyin": "dú yī wú èr", "meaning": "只有这一个，没有别的可以相比。形容十分稀少。"}, {"word": "五颜六色", "pinyin": "wǔ yán liù sè", "meaning": "形容色彩繁多，非常好看。"}, {"word": "千方百计", "pinyin": "qiān fāng bǎi jì", "meaning": "想尽或用尽一切办法。"}, {"word": "万众一心", "pinyin": "wàn zhòng yī xīn", "meaning": "千万人一条心。形容团结一致。"}, {"word": "心想事成", "pinyin": "xīn xiǎng shì chéng", "meaning": "心里想到的事都能成功。多用作祝福语。"}, {"word": "马到成功", "pinyin": "mǎ dào chéng gōng", "meaning": "战马一到就取得胜利。形容事情顺利，一开始就取得成功。"}, {"word": "龙马精神", "pinyin": "lóng mǎ jīng shén", "meaning": "像龙马一样精神抖擞。形容人精神旺盛。"}, {"word": "春暖花开", "pinyin": "chūn nuǎn huā kāi", "meaning": "春天气候温暖，百花盛开。形容美好的景象。"}, {"word": "日积月累", "pinyin": "rì jī yuè lěi", "meaning": "一天一天、一月一月地积累。形容长时间不断积累。"}]""")


def _show(it):
    return "「%s」%s\n释义：%s" % (it["word"], it["pinyin"], it["meaning"])


def call_tool(name, args, ctx):
    args = args or {}
    if name == "idiom_random":
        return _show(random.choice(IDIOMS))
    if name == "idiom_lookup":
        word = str(args.get("word", "")).strip()
        if not word:
            return "请给我要查的成语，如 画龙点睛。"
        exact = [i for i in IDIOMS if i["word"] == word]
        if exact:
            return _show(exact[0])
        hits = [i for i in IDIOMS
                if word in i["word"] or word in i["meaning"]]
        if hits:
            return "没找到「%s」，相近的有：\n%s" % (
                word, "\n\n".join(_show(i) for i in hits[:5]))
        return ("词典里还没有「%s」（内置 %d 个常用成语），"
                "可以试试 idiom_random 随机学一个。" % (word, len(IDIOMS)))
    return "未知工具：%s" % name
