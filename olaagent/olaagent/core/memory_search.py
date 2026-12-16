# -*- coding: utf-8 -*-
"""记忆检索：本地 TF-IDF + 关键词混合搜索，零依赖。

分层：长期记忆 memory.md / 主人资料 owner.md / 每日笔记 memory/*.md /
会话 / 经验 / 教训 / 本事。中文用单字+二元组，英文用词形；
精确短语命中额外加权。索引可落 data/memory_index.json。
"""
import hashlib
import math
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from .config import APP_HOME, DATA_DIR, LOCK, load_json, save_json

DAILY_DIR = APP_HOME / "memory"
INDEX_FILE = DATA_DIR / "memory_index.json"


def tokenize(text):
    text = str(text or "").lower()
    tokens = re.findall(r"[a-z0-9][a-z0-9_.-]{1,}", text)
    han = re.findall(r"[\u4e00-\u9fff]", text)
    tokens.extend(han)
    tokens.extend("".join(han[i:i + 2]) for i in range(len(han) - 1))
    tokens.extend("".join(han[i:i + 3]) for i in range(len(han) - 2))
    return tokens


# 同义词组：查询/文档双向扩展，弥补纯词面 TF-IDF 的语义鸿沟。
SYNONYM_GROUPS = [
    ("电脑", "计算机", "pc", "computer", "机器"),
    ("手机", "电话", "phone", "mobile"),
    ("更新", "升级", "update", "upgrade", "新版"),
    ("文件夹", "目录", "folder", "directory"),
    ("桌面", "desktop"),
    ("浏览器", "browser", "网页", "web"),
    ("模型", "model", "大脑", "llm"),
    ("记忆", "memory", "记住", "记性"),
    ("学习", "learn", "learning", "学会"),
    ("英语", "english", "英文"),
    ("通道", "channel", "飞书", "telegram", "discord"),
    ("命令", "command", "终端", "terminal", "shell"),
    ("文件", "file", "文档", "document"),
    ("图片", "image", "照片", "photo", "截图", "screenshot"),
    ("语音", "voice", "tts", "朗读", "说话"),
    ("搜索", "search", "查找", "检索", "find"),
    ("任务", "task", "目标", "goal"),
    ("子代理", "subagent", "代理", "agent"),
    ("安全", "security", "权限", "permission", "审批"),
    ("密码", "password", "密钥", "key", "凭证", "secret"),
    ("喜欢", "偏好", "preference", "like", "爱"),
    ("讨厌", "不喜欢", "dislike", "hate"),
    ("开心", "高兴", "happy", "快乐"),
    ("生气", "angry", "愤怒"),
    ("耐心", "patient", "patience"),
    ("忘记", "忘", "forget", "forgot"),
    ("提醒", "reminder", "闹钟", "定时"),
    ("备份", "backup", "恢复", "restore"),
    ("技能", "skill", "插件", "plugin"),
    ("市场", "market", "商店", "store"),
]
_SYNONYMS = {}
for _group in SYNONYM_GROUPS:
    for _word in _group:
        _SYNONYMS.setdefault(_word, set()).update(
            w for w in _group if w != _word)


def expand_synonyms(text):
    text = str(text or "").lower()
    extra = []
    for word, synonyms in _SYNONYMS.items():
        if word in text:
            extra.extend(sorted(synonyms))
    return extra


def embed_text(text, dims=256):
    """本地零依赖哈希嵌入：词+字 ngram 哈希到向量，余弦即语义相似度。
    不是神经网络嵌入，但同义词扩展+ngram 能跨词面命中。"""
    vec = [0.0] * dims
    tokens = tokenize(text) + expand_synonyms(text)
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace") \
            if path.exists() else ""
    except Exception:
        return ""


def _line_docs(source, title, text):
    docs = []
    for line in str(text or "").splitlines():
        clean = line.strip().lstrip("-# ").strip()
        if len(clean) >= 2:
            docs.append({"source": source, "title": title, "text": clean,
                         "ts": 0})
    return docs


def collect_documents():
    docs = []
    docs.extend(_line_docs("长期记忆", "memory.md", _read(APP_HOME / "memory.md")))
    docs.extend(_line_docs("主人资料", "owner.md", _read(APP_HOME / "owner.md")))
    if DAILY_DIR.exists():
        for path in sorted(DAILY_DIR.glob("*.md")):
            docs.extend(_line_docs("每日笔记", path.name, _read(path)))
    sessions = load_json(DATA_DIR / "sessions.json", {})
    if isinstance(sessions, dict):
        for sess in sessions.values():
            for msg in sess.get("messages") or []:
                text = str(msg.get("content") or "").strip()
                if len(text) >= 2:
                    docs.append({"source": "会话",
                                 "title": sess.get("title", "对话"),
                                 "text": text[:1000],
                                 "ts": msg.get("ts", 0)})
    experience = load_json(DATA_DIR / "experience" / "experience.json", [])
    if isinstance(experience, list):
        for item in experience:
            text = "；".join(x for x in (
                item.get("task", ""), item.get("method", ""),
                item.get("outcome", ""), item.get("pitfall", "")) if x)
            if text:
                docs.append({"source": "经验", "title": item.get("task", "")[:60],
                             "text": text, "ts": item.get("ts", 0)})
    lessons = load_json(DATA_DIR / "experience" / "lessons.json", [])
    if isinstance(lessons, list):
        for item in lessons:
            if item.get("lesson"):
                docs.append({"source": "教训", "title": "主人纠正",
                             "text": item["lesson"], "ts": item.get("ts", 0)})
    abilities = APP_HOME / "abilities"
    if abilities.exists():
        for path in sorted(abilities.rglob("*.md")):
            text = _read(path)
            if text:
                docs.append({"source": "本事", "title": path.stem,
                             "text": text[:3000], "ts": 0})
    return docs


def build_index():
    docs = collect_documents()
    vectors = []
    document_frequency = Counter()
    tokenized = []
    for doc in docs:
        counts = Counter(tokenize(doc["title"] + " " + doc["text"]))
        tokenized.append(counts)
        document_frequency.update(counts.keys())
    total = max(1, len(docs))
    for doc, counts in zip(docs, tokenized):
        vector = {}
        norm = 0.0
        for token, count in counts.items():
            idf = math.log((total + 1) / (document_frequency[token] + 1)) + 1
            weight = (1 + math.log(count)) * idf
            vector[token] = round(weight, 6)
            norm += weight * weight
        vectors.append({"source": doc["source"], "title": doc["title"],
                        "text": doc["text"], "ts": doc.get("ts", 0),
                        "vector": vector,
                        "embedding": embed_text(doc["title"] + " " + doc["text"]),
                        "norm": math.sqrt(norm) or 1.0})
    index = {"built_at": time.time(), "embedding": "hash-ngram-256+synonyms",
             "documents": vectors,
             "document_frequency": dict(document_frequency)}
    save_json(INDEX_FILE, index)
    return index


def search_memory(query, limit=10):
    query = str(query or "").strip()
    if not query:
        return []
    docs = collect_documents()
    if not docs:
        return []
    tokenized = [Counter(tokenize(d["title"] + " " + d["text"]))
                 for d in docs]
    df = Counter()
    for counts in tokenized:
        df.update(counts.keys())
    total = len(docs)

    def vector(counts):
        out, norm = {}, 0.0
        for token, count in counts.items():
            idf = math.log((total + 1) / (df.get(token, 0) + 1)) + 1
            weight = (1 + math.log(count)) * idf
            out[token] = weight
            norm += weight * weight
        return out, math.sqrt(norm) or 1.0

    query_counts = Counter(tokenize(query))
    for synonym in expand_synonyms(query):
        for token in tokenize(synonym):
            query_counts[token] += 0.6
    query_vector, query_norm = vector(query_counts)
    query_embedding = embed_text(query)
    now = time.time()
    results = []
    for doc, counts in zip(docs, tokenized):
        doc_vector, doc_norm = vector(counts)
        dot = sum(weight * doc_vector.get(token, 0)
                  for token, weight in query_vector.items())
        score = dot / (query_norm * doc_norm) if dot else 0
        # 向量语义分：哈希嵌入余弦（同义词+ngram），与 TF-IDF 混合
        semantic = _cosine(query_embedding,
                           embed_text(doc["title"] + " " + doc["text"]))
        if semantic > 0.12:
            score += 0.45 * semantic
        haystack = (doc["title"] + " " + doc["text"]).lower()
        if query.lower() in haystack:
            score += 0.35
        # 关键词覆盖率补强：长中文问题也能命中同义片段
        query_tokens = set(tokenize(query))
        if query_tokens:
            score += 0.25 * len(query_tokens & set(counts)) / len(query_tokens)
        if score > 0 and doc.get("ts"):
            age_days = max(0, (now - float(doc["ts"])) / 86400)
            score += 0.03 / (1 + age_days / 30)
        if score >= 0.05:
            results.append({"source": doc["source"], "title": doc["title"],
                            "text": doc["text"][:500],
                            "score": round(score, 4),
                            "ts": doc.get("ts", 0)})
    results.sort(key=lambda x: -x["score"])
    # 去掉完全重复文本，保留最高分来源
    seen, unique = set(), []
    for item in results:
        key = item["text"].strip()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def relevant_memory_text(query, limit=5):
    hits = [h for h in search_memory(query, limit=limit + 3)
            if h["source"] not in ("长期记忆", "主人资料")][:limit]
    if not hits:
        return ""
    lines = ["# 相关记忆检索（TF-IDF 混合搜索，仅供参考）"]
    for hit in hits:
        lines.append("- [%s/%s] %s" % (
            hit["source"], hit["title"], hit["text"][:180]))
    return "\n".join(lines)


def append_daily_note(content, day=None):
    day = day or datetime.now().strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)):
        raise ValueError("日期格式要 YYYY-MM-DD")
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    path = DAILY_DIR / (str(day) + ".md")
    stamp = datetime.now().strftime("%H:%M")
    with LOCK:
        old = _read(path) or "# %s 每日笔记\n" % day
        if not old.endswith("\n"):
            old += "\n"
        path.write_text(old + "- [%s] %s\n" % (stamp, str(content).strip()),
                        encoding="utf-8")
    return str(path)


def list_daily_notes():
    if not DAILY_DIR.exists():
        return []
    return [{"date": p.stem, "path": str(p),
             "lines": len([l for l in _read(p).splitlines()
                           if l.strip().startswith("- ")])}
            for p in sorted(DAILY_DIR.glob("*.md"), reverse=True)]


def organize_memory():
    """分层整理：长期记忆去重归档 + 每日笔记就位 + 重建检索索引。"""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    today = DAILY_DIR / (datetime.now().strftime("%Y-%m-%d") + ".md")
    if not today.exists():
        today.write_text("# %s 每日笔记\n" % today.stem, encoding="utf-8")
    consolidated = {}
    try:
        from .learning import consolidate_memory
        consolidated = consolidate_memory() or {}
    except Exception as e:
        consolidated = {"error": str(e)}
    index = build_index()
    by_source = Counter(d["source"] for d in index["documents"])
    return {"ok": True, "documents": len(index["documents"]),
            "layers": dict(by_source), "daily_notes": list_daily_notes(),
            "consolidated": consolidated, "index": str(INDEX_FILE)}
