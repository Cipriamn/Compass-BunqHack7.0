"""Brave Search API client.

Lightweight wrapper around the Brave Web Search REST endpoint.
Inject a different client via ``set_brave_client()`` in tests to
avoid real HTTP calls.
"""

from __future__ import annotations

import httpx

BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
_MAX_RESULTS = 10


class BraveSearchClient:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def search(self, query: str, count: int = 5) -> list[dict]:
        """Return up to ``count`` results as ``{title, url, description}`` dicts."""
        count = max(1, min(count, _MAX_RESULTS))
        resp = httpx.get(
            BRAVE_SEARCH_URL,
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": self._api_key,
            },
            params={"q": query, "count": count},
            timeout=10.0,
        )
        resp.raise_for_status()
        raw = resp.json()
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "description": r.get("description", ""),
            }
            for r in raw.get("web", {}).get("results", [])
        ]


# ---------------------------------------------------------------------------
# Injectable singleton — None means no credentials configured
# ---------------------------------------------------------------------------

_client: BraveSearchClient | None = None


def get_brave_client() -> BraveSearchClient | None:
    """Return the module-level client, lazily constructing it from settings."""
    global _client
    if _client is not None:
        return _client
    from ..config import get_settings

    settings = get_settings()
    if not settings.has_brave_search_credentials():
        return None
    _client = BraveSearchClient(settings.brave_search_api_key_value())
    return _client


def set_brave_client(client: BraveSearchClient | None) -> None:
    """Override the singleton — used in tests and for explicit reset."""
    global _client
    _client = client
