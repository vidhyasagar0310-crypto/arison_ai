from __future__ import annotations

import html
import os
import re
from urllib.parse import quote_plus

import httpx

from app.tools.sandbox import WorkspaceSandbox

_RESULT_LINK_RE = re.compile(r'<a[^>]+class="result__a"[^>]+href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.IGNORECASE | re.DOTALL)
_SNIPPET_RE = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(?P<snippet>.*?)</a>|<div[^>]+class="result__snippet"[^>]*>(?P<snippet2>.*?)</div>', re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_html(raw: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub("", raw)).split())


def _search_tavily(query: str, max_results: int, api_key: str) -> str:
    with httpx.Client(timeout=12.0) as client:
        resp = client.post("https://api.tavily.com/search", json={"api_key": api_key, "query": query, "max_results": max_results})
        resp.raise_for_status()
        results = resp.json().get("results", [])
    return "\n".join(f"{i}. {r.get('title', '')} ({r.get('url', '')})\n   {r.get('content', '')[:300]}" for i, r in enumerate(results[:max_results], 1)) or f"No Tavily results for: {query}"


def _search_brave(query: str, max_results: int, api_key: str) -> str:
    with httpx.Client(timeout=12.0) as client:
        resp = client.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": max_results}, headers={"X-Subscription-Token": api_key, "Accept": "application/json"})
        resp.raise_for_status()
        results = resp.json().get("web", {}).get("results", [])
    return "\n".join(f"{i}. {r.get('title', '')} ({r.get('url', '')})\n   {r.get('description', '')[:300]}" for i, r in enumerate(results[:max_results], 1)) or f"No Brave results for: {query}"


def web_search(sandbox: WorkspaceSandbox, query: str, max_results: int = 5) -> str:
    """Tier 1 web search: uses Tavily or Brave if API key is configured, else zero-key DuckDuckGo."""
    _ = sandbox
    cleaned_query = query.strip()
    if not cleaned_query:
        return "Empty search query"

    try:
        if tavily_key := os.getenv("TAVILY_API_KEY", "").strip():
            return _search_tavily(cleaned_query, max_results, tavily_key)
        if brave_key := os.getenv("BRAVE_API_KEY", "").strip():
            return _search_brave(cleaned_query, max_results, brave_key)

        url = f"https://html.duckduckgo.com/html/?q={quote_plus(cleaned_query)}"
        headers = {"User-Agent": "Mozilla/5.0 (compatible; ArisonOS/2.0)"}
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            body = resp.text
    except httpx.HTTPError as exc:
        return f"Web search failed: {exc}"

    links = list(_RESULT_LINK_RE.finditer(body))
    snippets = list(_SNIPPET_RE.finditer(body))
    if not links:
        return f"No web results found for: {cleaned_query}"
    lines: list[str] = []
    for idx, match in enumerate(links[:max_results]):
        title = _clean_html(match.group("title"))
        href = html.unescape(match.group("url"))
        snippet = _clean_html(snippets[idx].group("snippet") or snippets[idx].group("snippet2") or "") if idx < len(snippets) else ""
        lines.append(f"{idx + 1}. {title} ({href})\n   {snippet}")
    return "\n".join(lines)
