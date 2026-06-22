# app/tools/knowledge_base.py
"""Knowledge base search tool — calls an external RAG API.

The endpoint contract:
- Request:  POST {kb_api_url}  body: {"query": str, "top_k": int}
- Auth:     Authorization: Bearer {kb_api_key}  (only if api_key set)
- Response: any of the following shapes (auto-detected):
    - {"results": [{"content": str, "score"?: float, "source"?: str}, ...]}
    - {"documents": [{"content": str, "metadata"?: dict}, ...]}
    - {"data": {"items": [{"content": str}, ...]}}

The tool normalizes the response to a list of {content, source?} and
serializes as JSON for the LLM. The chat jlmlh in chat_agent treats
all tools uniformly, so no special integration is needed.

If ``kb_api_url`` is empty, the tool is a no-op that tells the LLM the
KB isn't configured. We keep the tool always-registered so a template
can opt into the KB simply by enabling the configuration field.
"""
from __future__ import annotations

import json
import logging

import httpx
from langchain_core.tools import tool

from app.core.config import settings

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 10.0
DEFAULT_TOP_K = 5


def _normalize_results(payload: object) -> list[dict[str, object]]:
    """Pick the first list-of-strings-shaped result out of a KB response.

    Tries the three shapes documented in the module docstring. Falls
    back to a flat list of {content} dicts if the response is a list
    directly. Returns an empty list if nothing matched.
    """
    if isinstance(payload, list):
        out: list[dict[str, object]] = []
        for item in payload:
            if isinstance(item, dict) and "content" in item:
                out.append({
                    "content": str(item.get("content", "")),
                    "source": item.get("source") or item.get("metadata", {}).get("source"),
                })
            elif isinstance(item, str):
                out.append({"content": item})
        return out

    if not isinstance(payload, dict):
        return []

    for key in ("results", "documents"):
        arr = payload.get(key)
        if isinstance(arr, list):
            return _normalize_results(arr)

    data = payload.get("data")
    if isinstance(data, dict):
        items = data.get("items")
        if isinstance(items, list):
            return _normalize_results(items)
    if isinstance(data, list):
        return _normalize_results(data)

    return []


@tool
async def search_knowledge_base(query: str, top_k: int = DEFAULT_TOP_K) -> str:
    """Search the configured knowledge base for content matching ``query``.

    Use this when the user asks about internal documentation, company
    policies, or any topic that the knowledge base might cover. Returns
    the top ``top_k`` results as a JSON string of {content, source?}
    objects. If the KB isn't configured (no ``KB_API_URL`` set), returns
    a message explaining that.

    Parameters
    ----------
    query : str
        The search query — natural language, no special syntax.
    top_k : int
        How many results to return (1-20, default 5).
    """
    if not query or not query.strip():
        return "Error: empty query"

    if not settings.kb_api_url:
        return ("Knowledge base is not configured. "
                "Set KB_API_URL in the environment to enable KB search.")

    n = max(1, min(int(top_k), 20))
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.kb_api_key:
        headers["Authorization"] = f"Bearer {settings.kb_api_key}"

    try:
        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.post(
                settings.kb_api_url,
                json={"query": query, "top_k": n},
                headers=headers,
            )
        if resp.status_code >= 400:
            return f"Error: HTTP {resp.status_code} from knowledge base"
        payload = resp.json()
    except httpx.TimeoutException:
        return f"Error: timeout after {DEFAULT_TIMEOUT}s contacting knowledge base"
    except httpx.RequestError as e:
        return f"Error: network error contacting knowledge base: {e}"
    except json.JSONDecodeError:
        return "Error: knowledge base returned non-JSON response"

    results = _normalize_results(payload)
    if not results:
        return "No results found in the knowledge base."
    return json.dumps(results[:n], ensure_ascii=False)
