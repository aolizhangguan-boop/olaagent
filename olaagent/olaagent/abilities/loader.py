# -*- coding: utf-8 -*-
"""本事加载器：读应用根目录 abilities/ 文件夹里的 .md 说明文件。

想让 ola 多学一样本事，就往 abilities/ 里放一个 .md 文件，
下次对话时会自动加载进系统提示，不用改代码。
"""
from ..core.config import ABILITIES_DIR


def load_ability_texts():
    """返回 [(本事名, 说明全文), ...]，按文件名排序。"""
    texts = []
    if ABILITIES_DIR.exists():
        for f in sorted(ABILITIES_DIR.glob("*.md")):
            try:
                texts.append((f.stem, f.read_text(encoding="utf-8")))
            except Exception:
                pass
    # 自创技能：abilities/<名字>/SKILL.md，批准后才加载
    try:
        from ..core.learning import approved_self_skill_texts
        known = {name for name, _ in texts}
        for name, text in approved_self_skill_texts():
            if name not in known:
                texts.append((name, text))
    except Exception:
        pass
    return texts


