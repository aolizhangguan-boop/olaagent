# -*- coding: utf-8 -*-
"""自主学习系统：经验记忆 / 自创技能 / 纠错教训 / 记忆整理 / 自我升级检查。

设计原则：默认开启，但一切学习成果可见、可撤销、留痕。
- 经验库 data/experience/experience.json（结构化）
- 教训库 data/experience/lessons.json
- 学习日志 data/learning/log.json（每条成果一个 id，可 learn forget 撤销）
- 自创技能 abilities/<名字>/SKILL.md + data/learning/self-skills.json
  （先 pending 待批准，批准后才加载进系统提示）
- 画像整理改 owner.md 前先快照到 data/learning/profile-history.json，可回滚
- config learning=false 时完全不学（不写经验/教训/技能/画像）
"""
import json
import re
import shutil
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .config import (ABILITIES_DIR, APP_HOME, DATA_DIR, LOCK, load_config,
                     load_json, save_json)

EXPERIENCE_DIR = DATA_DIR / "experience"
LEARNING_DIR = DATA_DIR / "learning"
EXPERIENCE_FILE = EXPERIENCE_DIR / "experience.json"
LESSONS_FILE = EXPERIENCE_DIR / "lessons.json"
LOG_FILE = LEARNING_DIR / "log.json"
SELF_SKILLS_FILE = LEARNING_DIR / "self-skills.json"
PROFILE_HISTORY_FILE = LEARNING_DIR / "profile-history.json"
ARCHIVE_DIR = LEARNING_DIR / "archive"
UPGRADE_FILE = LEARNING_DIR / "upgrade.json"

CORRECTION_PATTERNS = (
    "不对", "不是这样", "错了", "应该", "以后别", "别再", "不要再",
    "记住以后", "下次记得", "纠正一下", "我说的是", "搞错了",
)
# 重复流程沉淀技能的门槛：同一工具组合出现 >=3 次
SKILL_REPEAT_THRESHOLD = 3


def learning_enabled(cfg=None):
    cfg = cfg or load_config()
    value = cfg.get("learning", True)
    if isinstance(value, str):
        return value.strip().lower() not in ("off", "false", "0", "no", "关")
    return bool(value)


def _ensure():
    EXPERIENCE_DIR.mkdir(parents=True, exist_ok=True)
    LEARNING_DIR.mkdir(parents=True, exist_ok=True)


def _load_list(path):
    data = load_json(path, [])
    return data if isinstance(data, list) else []


def _log(kind, title, detail, ref_id=""):
    """学习日志：每条成果留痕，返回日志 id（可撤销）。"""
    _ensure()
    entry = {"id": uuid.uuid4().hex[:10], "kind": kind, "title": title,
             "detail": detail, "ref_id": ref_id, "ts": time.time(),
             "undone": False}
    with LOCK:
        log = _load_list(LOG_FILE)
        log.append(entry)
        save_json(LOG_FILE, log[-500:])
    return entry["id"]


def learning_log(limit=50):
    return list(reversed(_load_list(LOG_FILE)[-limit:]))


# ---------- 1. 经验记忆 ----------
def record_experience(task, outcome, tools, success=True):
    """任务结束自动复盘写入经验库；重复流程触发自创技能。"""
    cfg = load_config()
    if not learning_enabled(cfg):
        return None
    task = str(task or "").strip()
    if not task:
        return None
    _ensure()
    entry = {
        "id": uuid.uuid4().hex[:10],
        "task": task[:300],
        "outcome": str(outcome or "")[:500],
        "method": "、".join(tools) if tools else "直接回答",
        "tools": list(tools or []),
        "pitfall": "" if success else "这次没完全成功，下次换方法或先确认",
        "success": bool(success),
        "ts": time.time(),
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    with LOCK:
        items = _load_list(EXPERIENCE_FILE)
        items.append(entry)
        save_json(EXPERIENCE_FILE, items[-1000:])
    _log("experience", "经验：%s" % task[:40],
         "方法：%s；结果：%s" % (entry["method"], entry["outcome"][:120]),
         entry["id"])
    maybe_create_skill(entry)
    return entry


def _keywords(text):
    text = str(text or "").lower()
    words = re.findall(r"[a-z0-9_]{2,}", text)
    han = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(han[i:i + 2]) for i in range(len(han) - 1)]
    return set(words + bigrams)


def search_experience(keyword, limit=5):
    items = [i for i in _load_list(EXPERIENCE_FILE)
             if "猫头鹰" not in str(i)]
    kw = str(keyword or "").strip()
    if not kw:
        return list(reversed(items[-limit:]))
    keys = _keywords(kw)
    scored = []
    for item in items:
        hay = item.get("task", "") + " " + item.get("method", "")
        score = len(keys & _keywords(hay)) + (2 if kw in hay else 0)
        if score:
            scored.append((score, item))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:limit]]


def relevant_experience_text(task):
    """下次类似任务先检索经验，拼进系统提示。"""
    if not learning_enabled():
        return ""
    hits = search_experience(task, limit=3)
    if not hits:
        return ""
    lines = ["# 以前做过类似的事（经验，先参考再动手）"]
    for item in hits:
        lines.append("- 任务：%s；方法：%s；结果：%s%s" % (
            item.get("task", "")[:80], item.get("method", ""),
            item.get("outcome", "")[:120],
            ("；坑：" + item["pitfall"]) if item.get("pitfall") else ""))
    return "\n".join(lines)


# ---------- 2. 自创技能 ----------
def self_skills():
    data = load_json(SELF_SKILLS_FILE, {"skills": []})
    return data.get("skills", []) if isinstance(data, dict) else []


def _save_self_skills(skills):
    _ensure()
    save_json(SELF_SKILLS_FILE, {"skills": skills})


def _skill_name_for(tools, task):
    base = re.sub(r"[^\w\u4e00-\u9fff]+", "", str(task or ""))[:12]
    return ("自创-%s" % base) if base else "自创-%s" % "-".join(tools[:2])


def maybe_create_skill(entry):
    """同一工具组合重复出现 >= 门槛次，自动沉淀成技能（待批准）。"""
    tools = entry.get("tools") or []
    if len(tools) < 1:
        return None
    combo = tuple(sorted(set(tools)))
    items = _load_list(EXPERIENCE_FILE)
    same = [i for i in items
            if tuple(sorted(set(i.get("tools") or []))) == combo]
    if len(same) < SKILL_REPEAT_THRESHOLD:
        return None
    skills = self_skills()
    if any(tuple(sorted(s.get("tools") or [])) == combo for s in skills):
        return None
    name = _skill_name_for(list(combo), entry.get("task"))
    if any(s.get("name") == name for s in skills):
        name = name + "-" + uuid.uuid4().hex[:4]
    skill_dir = ABILITIES_DIR / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    examples = "\n".join("- %s" % i.get("task", "")[:80] for i in same[-3:])
    steps = "\n".join("%d. 调用 %s 完成对应一步，确认结果再继续。"
                      % (i + 1, tool) for i, tool in enumerate(combo))
    text = (
        "# %s\n\n"
        "一句话：ola 自己从重复工作中总结出的流程（自创技能，待主人批准）。\n\n"
        "## 说明\n这个流程已经重复出现 %d 次，自动沉淀成技能，"
        "下次遇到类似任务照着做。\n\n"
        "## 触发场景\n%s\n\n"
        "## 步骤\n%s\n%d. 把结果汇总用中文告诉主人。\n\n"
        "## 示例\n%s\n\n"
        "## 注意事项\n- 危险动作（运行命令/浏览器点击）仍要先请主人确认。\n"
        "- 做不下去时说明卡在哪，不要假装完成。\n"
        % (name, len(same), examples, steps, len(combo) + 1, examples))
    (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
    record = {"id": uuid.uuid4().hex[:10], "name": name,
              "path": "abilities/%s/SKILL.md" % name, "tools": list(combo),
              "status": "pending", "count": len(same), "ts": time.time()}
    skills.append(record)
    _save_self_skills(skills)
    _log("skill", "自创技能（待批准）：%s" % name,
         "流程重复 %d 次自动沉淀，批准后生效" % len(same), record["id"])
    return record


def approve_skill(name_or_id):
    skills = self_skills()
    for skill in skills:
        if name_or_id in (skill.get("name"), skill.get("id")):
            skill["status"] = "approved"
            _save_self_skills(skills)
            _log("skill-approve", "批准自创技能：%s" % skill["name"],
                 "已生效，下次对话自动加载", skill["id"])
            return skill
    return None


def delete_self_skill(name_or_id):
    skills = self_skills()
    kept, removed = [], None
    for skill in skills:
        if name_or_id in (skill.get("name"), skill.get("id")):
            removed = skill
        else:
            kept.append(skill)
    if not removed:
        return None
    skill_dir = ABILITIES_DIR / removed["name"]
    if skill_dir.exists():
        shutil.rmtree(skill_dir, ignore_errors=True)
    _save_self_skills(kept)
    _log("skill-delete", "删除自创技能：%s" % removed["name"], "", removed["id"])
    return removed


def approved_self_skill_texts():
    out = []
    for skill in self_skills():
        if skill.get("status") != "approved":
            continue
        path = ABILITIES_DIR / skill["name"] / "SKILL.md"
        try:
            out.append((skill["name"], path.read_text(encoding="utf-8")))
        except Exception:
            pass
    return out


# ---------- 3. 纠错学习 ----------
def detect_correction(text):
    text = str(text or "")
    return any(p in text for p in CORRECTION_PATTERNS)


def record_lesson(text):
    if not learning_enabled():
        return None
    _ensure()
    entry = {"id": uuid.uuid4().hex[:10], "lesson": str(text).strip()[:300],
             "ts": time.time(),
             "date": datetime.now().strftime("%Y-%m-%d %H:%M")}
    with LOCK:
        items = _load_list(LESSONS_FILE)
        if any(i.get("lesson") == entry["lesson"] for i in items):
            return None
        items.append(entry)
        save_json(LESSONS_FILE, items[-500:])
    _log("lesson", "教训：%s" % entry["lesson"][:40],
         "主人纠正，后续回答遵守", entry["id"])
    return entry


def lessons(limit=10):
    return list(reversed(_load_list(LESSONS_FILE)[-limit:]))


def relevant_lessons_text(task_text, limit=5):
    """按当前任务挑相关教训注入：同类任务先看到上次填错/做错的教训。"""
    if not learning_enabled():
        return ""
    text = str(task_text or "")
    if not text:
        return ""
    from .config import _STALE_LIMIT_RE
    items = [i for i in lessons(50)
             if not _STALE_LIMIT_RE.search(str(i.get("lesson", "")))
             and "猫头鹰" not in str(i.get("lesson", ""))]
    if not items:
        return ""
    # 中文按二元组、英文按词做重叠打分；通道/凭证等关键词额外加权。
    def grams(t):
        t = re.sub(r"\s+", "", t.lower())
        return {t[i:i + 2] for i in range(len(t) - 1)} | set(
            re.findall(r"[a-z0-9_]{3,}", t))
    task_grams = grams(text)
    keywords = ("飞书", "通道", "凭证", "填", "配置", "文件夹", "桌面",
                "打开", "更新", "删除", "发送", "消息")
    scored = []
    for item in items:
        lesson = str(item.get("lesson", ""))
        score = len(task_grams & grams(lesson))
        score += 3 * sum(1 for k in keywords if k in text and k in lesson)
        if score > 0:
            scored.append((score, lesson))
    if not scored:
        return ""
    scored.sort(key=lambda x: -x[0])
    lines = ["# 与本次任务相关的教训（先看完再动手，不要再犯）"]
    lines += ["- %s" % lesson for _score, lesson in scored[:limit]]
    return "\n".join(lines)


def lessons_text():
    if not learning_enabled():
        return ""
    items = lessons(10)
    if not items:
        return ""
    from .config import _STALE_LIMIT_RE
    items = [i for i in items
             if not _STALE_LIMIT_RE.search(str(i.get("lesson", "")))
             and "猫头鹰" not in str(i.get("lesson", ""))]
    if not items:
        return ""
    lines = ["# 主人纠正过的教训（必须遵守，不要再犯）"]
    lines += ["- %s" % i.get("lesson", "") for i in items]
    return "\n".join(lines)


# ---------- 4. 记忆整理（心跳时） ----------
def consolidate_memory(now=None):
    """合并重复记忆、归档过期琐事、提炼偏好画像（留痕可回滚）。"""
    if not learning_enabled():
        return {"skipped": True}
    _ensure()
    now = now or datetime.now()
    result = {"deduped": 0, "archived": 0, "profile": []}
    mem_path = APP_HOME / "memory.md"
    if mem_path.exists():
        lines = mem_path.read_text(encoding="utf-8").splitlines()
        seen, kept, archived = set(), [], []
        cutoff = now - timedelta(days=90)
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("- "):
                if stripped in seen:
                    result["deduped"] += 1
                    continue
                seen.add(stripped)
                m = re.search(r"\[(\d{4}-\d{2}-\d{2})\]", stripped)
                if m:
                    try:
                        when = datetime.strptime(m.group(1), "%Y-%m-%d")
                        if when < cutoff and not any(
                                k in stripped for k in
                                ("喜欢", "不喜欢", "希望", "习惯", "重要")):
                            archived.append(line)
                            continue
                    except Exception:
                        pass
            kept.append(line)
        if result["deduped"] or archived:
            mem_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
        if archived:
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
            archive = ARCHIVE_DIR / ("memory-archive-%s.md"
                                     % now.strftime("%Y%m%d"))
            with archive.open("a", encoding="utf-8") as f:
                f.write("\n".join(archived) + "\n")
            result["archived"] = len(archived)
    # 偏好画像：从记忆+教训提炼喜欢/不喜欢/希望，写入 owner.md 自动画像区
    prefs = []
    sources = []
    if mem_path.exists():
        sources.append(mem_path.read_text(encoding="utf-8"))
    sources += [i.get("lesson", "") for i in _load_list(LESSONS_FILE)]
    for text in sources:
        for line in str(text).splitlines():
            line = line.strip().lstrip("- ").strip()
            line = re.sub(r"^\[\d{4}-\d{2}-\d{2}\]\s*", "", line)
            if any(k in line for k in ("喜欢", "不喜欢", "希望", "习惯")) \
                    and 4 <= len(line) <= 80 and line not in prefs:
                prefs.append(line)
    prefs = prefs[:20]
    owner_path = APP_HOME / "owner.md"
    owner = owner_path.read_text(encoding="utf-8") if owner_path.exists() else ""
    marker = "## 自动画像（学习系统整理，可回滚）"
    section = marker + "\n" + ("\n".join("- %s" % p for p in prefs)
                               if prefs else "- （暂无）") + "\n"
    if marker in owner:
        new_owner = re.sub(re.escape(marker) + r".*?(?=\n## |\Z)",
                           section.rstrip() + "\n", owner, flags=re.S)
    else:
        new_owner = owner.rstrip() + "\n\n" + section
    if prefs and new_owner != owner:
        history = _load_list(PROFILE_HISTORY_FILE)
        history.append({"id": uuid.uuid4().hex[:10], "ts": time.time(),
                        "before": owner, "prefs": prefs})
        save_json(PROFILE_HISTORY_FILE, history[-50:])
        owner_path.write_text(new_owner, encoding="utf-8")
        result["profile"] = prefs
        _log("profile", "主人画像更新（%d 条偏好）" % len(prefs),
             "；".join(prefs[:3]), history[-1]["id"])
    if result["deduped"] or result["archived"]:
        _log("consolidate", "记忆整理",
             "去重 %d 条，归档过期 %d 条（归档不删除）"
             % (result["deduped"], result["archived"]))
    return result


def rollback_profile(history_id=""):
    history = _load_list(PROFILE_HISTORY_FILE)
    if not history:
        return False
    entry = None
    for item in reversed(history):
        if not history_id or item.get("id") == history_id:
            entry = item
            break
    if not entry:
        return False
    (APP_HOME / "owner.md").write_text(entry.get("before", ""),
                                       encoding="utf-8")
    _log("profile-rollback", "画像已回滚", "", entry.get("id", ""))
    return True


# ---------- 5. 自我升级检查 ----------
def upgrade_check():
    """查 GitHub 新版本 + 技能/插件更新，结果存档供仪表盘提示。"""
    from .config import VERSION
    from .updater import check_update
    result = {"current": VERSION, "checked_at": time.time(),
              "has_update": False, "latest": "", "notes": "",
              "error": "", "skills_updatable": 0, "plugins_updatable": 0}
    try:
        info = check_update(timeout=10)
        result.update({k: info.get(k, result.get(k))
                       for k in ("latest", "has_update", "notes", "error")})
    except Exception as e:
        result["error"] = str(e)
    try:
        from . import ecosystem
        from ..abilities.loader import load_ability_texts
        installed = {name for name, _ in load_ability_texts()}
        result["skills_updatable"] = sum(
            1 for e in ecosystem.load_registry("skills")
            if e.get("name") in installed)
        result["plugins_updatable"] = len(ecosystem.load_registry("plugins"))
    except Exception:
        pass
    _ensure()
    save_json(UPGRADE_FILE, result)
    return result


def backup_before_upgrade():
    """升级前自动备份用户数据，返回备份目录。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = LEARNING_DIR / "backups" / stamp
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "memory.md", "owner.md", "identity.md"):
        src = APP_HOME / name
        if src.exists():
            shutil.copy(src, dest / name)
    for dirname in ("abilities", "data"):
        src = APP_HOME / dirname
        if src.exists():
            shutil.copytree(src, dest / dirname,
                            ignore=shutil.ignore_patterns("__pycache__"),
                            dirs_exist_ok=True)
    _log("backup", "升级前自动备份", str(dest))
    return str(dest)


# ---------- 6/7. 状态与撤销 ----------
def learning_status():
    cfg = load_config()
    experiences = _load_list(EXPERIENCE_FILE)  # 各读一次，别重复解析
    lessons = _load_list(LESSONS_FILE)
    return {
        "enabled": learning_enabled(cfg),
        "experience_count": len(experiences),
        "lesson_count": len(lessons),
        "experiences": list(reversed(experiences[-50:])),
        "lessons": list(reversed(lessons[-50:])),
        "self_skills": self_skills(),
        "recent": learning_log(20),
        "upgrade": load_json(UPGRADE_FILE, {}),
    }


def undo_learning(log_id):
    """撤销一条学习成果：经验/教训删除、自创技能删除、画像回滚。"""
    with LOCK:
        log = _load_list(LOG_FILE)
        entry = None
        for item in log:
            if item.get("id") == log_id and not item.get("undone"):
                entry = item
                break
        if not entry:
            return None
        entry["undone"] = True
        save_json(LOG_FILE, log)
    kind, ref = entry.get("kind"), entry.get("ref_id")
    if kind == "experience":
        items = [i for i in _load_list(EXPERIENCE_FILE)
                 if i.get("id") != ref]
        save_json(EXPERIENCE_FILE, items)
    elif kind == "lesson":
        items = [i for i in _load_list(LESSONS_FILE) if i.get("id") != ref]
        save_json(LESSONS_FILE, items)
    elif kind in ("skill", "skill-approve"):
        delete_self_skill(ref)
    elif kind == "profile":
        rollback_profile(ref)
    return entry
