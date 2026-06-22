# app/tools/http_fetch.py
"""HTTP fetch tool — fetch a URL and return readable text.

Uses httpx for the request (already a dep) and BeautifulSoup to strip
scripts/styles and surface the title + main body. We don't try to
faithfully convert to markdown — the LLM is good enough at extracting
the signal from the visible-text dump, and any conversion would lose
information the LLM might want.

The response is truncated to ~5 KB of visible text. Long pages are
truncated mid-paragraph with a marker so the LLM knows the result is
incomplete. We also enforce a hard response size cap (default 200 KB)
to avoid blowing up the context window on a single bad URL.
"""
from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 200_000      # hard cap on raw HTML
MAX_VISIBLE_CHARS = 5_000         # visible text we return to the LLM
DEFAULT_TIMEOUT = 15.0            # seconds
USER_AGENT = "JlmlhAgent/0.1 (+https://github.com/h-jlmlh/jlmlh)"


def _clean_visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    # Drop noisy elements first — easier to control the output than to
    # whitelist. Order matters: remove <script>/<style> before extracting
    # text, otherwise their contents leak into the result.
    for tag in soup(["script", "style", "noscript", "iframe", "svg"]):
        tag.decompose()

    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""

    # Get text with newlines between block-level tags so paragraph
    # boundaries survive. strip=True drops the leading/trailing whitespace
    # inside each block; separator preserves the gaps.
    body = soup.get_text(separator="\n", strip=True)

    # Collapse runs of blank lines (3+ newlines → 2) so the result is
    # readable. Don't be more aggressive than that — a single newline
    # might separate sentences in poorly-formatted pages.
    body = re.sub(r"\n{3,}", "\n\n", body)
    body = body.strip()

    return f"Title: {title}\n\n{body}" if title else body


@tool
async def http_fetch(url: str, max_chars: int = MAX_VISIBLE_CHARS) -> str:
    """Fetch a URL and return its visible text content.

    Use this when the user asks about a specific webpage, or when a web
    search result looks relevant and you need the actual page contents.
    Returns up to ``max_chars`` of visible text (default 5000). Returns
    an error string (not an exception) on network or HTTP errors so the
    LLM can decide to retry, fetch a different URL, or fall back.

    Parameters
    ----------
    url : str
        A fully-qualified http(s) URL.
    max_chars : int
        Soft cap on the returned text length.
    """
    if not url or not url.startswith(("http://", "https://")):
        return f"Error: invalid URL {url!r} (must start with http:// or https://)"

    try:
        async with httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url)
        if resp.status_code >= 400:
            return f"Error: HTTP {resp.status_code} fetching {url}"
        # Truncate at the byte level first; the visible-text cap comes
        # later. We do this because BeautifulSoup is slow on multi-MB
        # pages and most of the content would be discarded anyway.
        raw = resp.content[:MAX_RESPONSE_BYTES]
        try:
            html = raw.decode(resp.encoding or "utf-8", errors="replace")
        except LookupError:
            html = raw.decode("utf-8", errors="replace")
    except httpx.TimeoutException:
        return f"Error: timeout after {DEFAULT_TIMEOUT}s fetching {url}"
    except httpx.RequestError as e:
        return f"Error: network error fetching {url}: {e}"

    text = _clean_visible_text(html)
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n[truncated to {max_chars} chars]"
    return text
