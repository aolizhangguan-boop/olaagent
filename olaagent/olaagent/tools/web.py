# -*- coding: utf-8 -*-
"""网页工具：抓取一个网址并转成可读文本。"""
import re
import urllib.request
from html.parser import HTMLParser


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def tool_fetch_url(args, cfg=None):
    url = str(args.get("url", "")).strip()
    if not re.match(r"^https?://", url):
        return "只支持 http/https 网址。"
    try:
        from ..core.config import egress_allowed, load_config
        ok, reason = egress_allowed(url, cfg or load_config())
        if not ok:
            return reason
    except Exception:
        pass
    req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(2000000)
            charset = resp.headers.get_content_charset() or "utf-8"
    except Exception as e:
        return "抓取网页失败：%s" % e
    text = raw.decode(charset, errors="replace")
    if "<html" in text[:2000].lower() or "<body" in text[:5000].lower():
        parser = _TextExtractor()
        try:
            parser.feed(text)
            text = "\n".join(parser.parts)
        except Exception:
            pass
    limit = int(args.get("max_chars") or 8000)
    return text[:limit] if text else "（网页没有可读文本）"


# ---------- 联网搜索 web_search / web_fetch ----------
def _http_get(url, headers=None, timeout=20):
    from ..core.config import egress_allowed, load_config
    ok, reason = egress_allowed(url, load_config())
    if not ok:
        raise RuntimeError(reason)
    req = urllib.request.Request(
        url, headers=dict({"User-Agent": "OlaAgent/1.0"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def _http_post_json(url, payload, headers=None, timeout=20):
    import json as _json
    from ..core.config import egress_allowed, load_config
    ok, reason = egress_allowed(url, load_config())
    if not ok:
        raise RuntimeError(reason)
    req = urllib.request.Request(
        url, data=_json.dumps(payload).encode("utf-8"),
        headers=dict({"User-Agent": "OlaAgent/1.0",
                      "Content-Type": "application/json"}, **(headers or {})),
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return _json.loads(resp.read().decode("utf-8", errors="replace"))


def parse_duckduckgo_html(html_text, limit=8):
    """解析 DuckDuckGo lite/html 结果（免费源，无需 Key）。"""
    import html as _html
    from urllib.parse import parse_qs, unquote, urlparse
    results = []
    # lite 版: <a rel="nofollow" href="..." class='result-link'>标题</a>
    pattern = re.compile(
        r'<a[^>]+class=[\'"]result-link[\'"][^>]*href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>'
        r'|<a[^>]+href=[\'"]([^\'"]+)[\'"][^>]+class=[\'"]result-link[\'"][^>]*>(.*?)</a>'
        r'|<a[^>]+class=[\'"]result__a[\'"][^>]*href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>',
        re.I | re.S)
    snippets = re.findall(
        r'class=[\'"]result-snippet[\'"][^>]*>(.*?)</(?:td|a|div)>',
        html_text, flags=re.I | re.S)
    for i, m in enumerate(pattern.finditer(html_text)):
        url = m.group(1) or m.group(3) or m.group(5) or ""
        title = re.sub(r"<[^>]+>", "", m.group(2) or m.group(4) or m.group(6) or "")
        url = _html.unescape(url)
        if "duckduckgo.com/l/" in url or url.startswith("//duckduckgo"):
            qs = parse_qs(urlparse("https:" + url if url.startswith("//")
                                   else url).query)
            url = unquote((qs.get("uddg") or [url])[0])
        snippet = ""
        if i < len(snippets):
            snippet = _html.unescape(re.sub(r"<[^>]+>", "", snippets[i])).strip()
        results.append({"title": _html.unescape(title).strip(),
                        "url": url, "snippet": snippet})
        if len(results) >= limit:
            break
    return results


def web_search(query, limit=8, cfg=None):
    """联网搜索，返回 [{title,url,snippet}]。
    provider: duckduckgo(免费) / brave / tavily / serpapi / custom。"""
    from urllib.parse import quote_plus
    from ..core.config import load_config
    cfg = cfg or load_config()
    query = str(query or "").strip()
    if not query:
        raise ValueError("没说搜什么")
    limit = max(1, min(20, int(limit or 8)))
    provider = str(cfg.get("search_provider") or "duckduckgo").lower()
    key = cfg.get("search_api_key") or ""
    if provider == "brave":
        if not key:
            raise RuntimeError("Brave 搜索没配 Key：config set search_api_key=...，或 search_provider=duckduckgo 用免费源")
        import json as _json
        text = _http_get(
            "https://api.search.brave.com/res/v1/web/search?q=%s&count=%d"
            % (quote_plus(query), limit),
            headers={"X-Subscription-Token": key, "Accept": "application/json"})
        data = _json.loads(text)
        return [{"title": r.get("title", ""), "url": r.get("url", ""),
                 "snippet": re.sub(r"<[^>]+>", "", r.get("description", ""))}
                for r in (data.get("web") or {}).get("results") or []][:limit]
    if provider == "tavily":
        if not key:
            raise RuntimeError("Tavily 搜索没配 Key：config set search_api_key=...，或 search_provider=duckduckgo 用免费源")
        data = _http_post_json("https://api.tavily.com/search",
                               {"api_key": key, "query": query,
                                "max_results": limit})
        return [{"title": r.get("title", ""), "url": r.get("url", ""),
                 "snippet": r.get("content", "")}
                for r in data.get("results") or []][:limit]
    if provider == "serpapi":
        if not key:
            raise RuntimeError("SerpApi 搜索没配 Key：config set search_api_key=...，或 search_provider=duckduckgo 用免费源")
        import json as _json
        text = _http_get("https://serpapi.com/search.json?engine=google&q=%s&api_key=%s"
                         % (quote_plus(query), quote_plus(key)))
        data = _json.loads(text)
        return [{"title": r.get("title", ""), "url": r.get("link", ""),
                 "snippet": r.get("snippet", "")}
                for r in data.get("organic_results") or []][:limit]
    if provider == "custom":
        base = str(cfg.get("search_base_url") or "").rstrip("/")
        if not base:
            raise RuntimeError("custom 搜索没配 search_base_url（GET ?q= 返回 JSON 列表或 {results:[]}）")
        import json as _json
        headers = {"Authorization": "Bearer " + key} if key else {}
        data = _json.loads(_http_get(base + "?q=" + quote_plus(query), headers))
        rows = data if isinstance(data, list) else data.get("results") or []
        return [{"title": r.get("title", ""), "url": r.get("url") or r.get("link", ""),
                 "snippet": r.get("snippet") or r.get("content", "")}
                for r in rows][:limit]
    # duckduckgo 免费源
    html_text = _http_get("https://lite.duckduckgo.com/lite/?q=" + quote_plus(query))
    results = parse_duckduckgo_html(html_text, limit)
    if not results:
        html_text = _http_get("https://html.duckduckgo.com/html/?q=" + quote_plus(query))
        results = parse_duckduckgo_html(html_text, limit)
    return results


def tool_web_search(args, cfg=None):
    query = str(args.get("query") or args.get("q") or "").strip()
    if not query:
        return "没说搜什么（给 query）。"
    try:
        results = web_search(query, int(args.get("limit") or 8), cfg=cfg)
    except Exception as e:
        return "联网搜索失败：%s" % e
    if not results:
        return "没搜到「%s」的结果，换个关键词试试。" % query
    lines = ["搜索「%s」结果：" % query]
    for i, r in enumerate(results, 1):
        lines.append("%d. %s\n   %s%s" % (
            i, r["title"] or r["url"], r["url"],
            ("\n   " + r["snippet"][:300]) if r.get("snippet") else ""))
    return "\n".join(lines)


def tool_web_fetch(args, cfg=None):
    return tool_fetch_url(args, cfg=cfg)
