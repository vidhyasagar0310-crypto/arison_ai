from __future__ import annotations

import html
import re
from urllib.parse import urlparse

import httpx

from app.tools.sandbox import WorkspaceSandbox

_STRIP_BLOCKS_RE = re.compile(r"<(script|style|nav|footer|header|noscript|svg)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_HEADING_RE = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_BREAK_RE = re.compile(r"</?(p|div|li|br|tr|section|article)[^>]*>", re.IGNORECASE)
_ALL_TAGS_RE = re.compile(r"<[^>]+>")
_BLOCKED_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "169.254.169.254"})


def html_to_clean_markdown(raw_html: str, max_chars: int = 12000) -> str:
    cleaned = _STRIP_BLOCKS_RE.sub("", raw_html)
    cleaned = _HEADING_RE.sub(lambda m: f"\n{'#' * int(m.group(1))} {_ALL_TAGS_RE.sub('', m.group(2)).strip()}\n", cleaned)
    cleaned = _BLOCK_BREAK_RE.sub("\n", cleaned)
    cleaned = html.unescape(_ALL_TAGS_RE.sub("", cleaned))
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    text = "\n".join(line for line in lines if line)
    return text[:max_chars]


def fetch_url(sandbox: WorkspaceSandbox, url: str, max_chars: int = 12000) -> str:
    """Tier 1 read-only webpage fetcher returning clean Markdown/text (capped at 12,000 chars)."""
    _ = sandbox
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return f"Invalid URL (must be http/https): {url}"
    host = (parsed.hostname or "").lower()
    if host in _BLOCKED_HOSTS or host.startswith("127."):
        return f"Blocked local/internal host: {host}"

    headers = {"User-Agent": "Mozilla/5.0 (compatible; ArisonOS/2.0)"}
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url.strip(), headers=headers)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "").lower()
            raw = resp.text
    except httpx.HTTPError as exc:
        return f"Failed fetching {url}: {exc}"

    if "html" in content_type or "<html" in raw[:500].lower():
        return html_to_clean_markdown(raw, max_chars=max_chars)
    return raw[:max_chars]
