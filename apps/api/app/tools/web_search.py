# app/tools/web_search.py
"""Web search tool — DuckDuckGo HTML backend.

We hit ``https://html.duckduckgo.com/html/`` which is the no-JS endpoint
and returns server-rendered results. No API key needed. The endpoint
rate-limits anonymous traffic, so we keep the result list small and
include a polite User-Agent.

Returns: list of {title, url, snippet}. If DDG returns zero results
(common for very specific or non-English queries), returns an empty
list rather than a fake result.
"""
from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

DDG_URL = "https://html.duckduckgo.com/html/"
DEFAULT_TIMEOUT = 10.0
MAX_RESULTS = 5
USER_AGENT = (
    "Mozilla/5.0 (compatible; JlmlhAgent/0.1; +https://github.com/h-jlmlh/jlmlh)"
)


def _parse_results(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    out: list[dict[str, str]] = []
    # DDG's result rows use class="result" on the outer <div>. Each row
    # has an <a class="result__a"> for the title/href and a
    # <a class="result__snippet"> for the snippet.
    for row in soup.select(".result"):
        a = row.select_one("a.result__a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        href = a.get("href", "")
        # DDG wraps the destination URL in a redirector. The actual URL
        # is the value of the ``uddg=`` query param.
        if "uddg=" in href:
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(href).query)
            real = qs.get("uddg", [""])[0]
            if real:
                href = real
        snippet_el = row.select_one(".result__snippet")
        snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        if title and href:
            out.append({"title": title, "url": href, "snippet": snippet})
        if len(out) >= MAX_RESULTS:
            break
    return out


@tool
async def web_search(query: str, max_results: int = MAX_RESULTS) -> str:
    """Search the web via DuckDuckGo and return the top results.

    Use this when the user asks about current events, recent facts, or
    anything that may have changed since the model's training cutoff.
    Returns a list of {title, url, snippet} dicts as a JSON string. The
    LLM should follow up with ``http_fetch`` on any result it wants to
    read in full.

    Parameters
    ----------
    query : str
        The search query (no special syntax needed; DDG handles it).
    max_results : int
        How many results to return (1-10, default 5).
    """
    if not query or not query.strip():
        return "Error: empty query"

    n = max(1, min(int(max_results), 10))
    try:
        async with httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.post(
                DDG_URL,
                data={"q": query, "kl": "us-en"},
                headers={"Accept-Language": "en-US,en;q=0.9"},
            )
        if resp.status_code >= 400:
            return f"Error: HTTP {resp.status_code} from DuckDuckGo"
        html = resp.text
    except httpx.TimeoutException:
        return f"Error: timeout after {DEFAULT_TIMEOUT}s searching DuckDuckGo"
    except httpx.RequestError as e:
        return f"Error: network error searching DuckDuckGo: {e}"

    results = _parse_results(html)[:n]
    if not results:
        return "No results found."
    import json
    return json.dumps(results, ensure_ascii=False)
