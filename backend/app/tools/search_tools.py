"""Web-search tools powered by the Brave Search API."""

from __future__ import annotations

from typing import Any

from ..integrations.brave_search import get_brave_client
from ._common import err, ok


def web_search(trip_id: int, query: str, count: int = 5) -> dict[str, Any]:
    """Search the web for current information relevant to the trip.

    ``trip_id`` is accepted to match the standard tool signature but is not
    used — web search is not scoped to a specific trip.
    """
    query = query.strip()
    if not query:
        return err("validation_error", "query must not be empty")
    count = max(1, min(count, 10))
    client = get_brave_client()
    if client is None:
        return err(
            "not_configured",
            "Brave Search API key not set — web search is unavailable.",
        )
    try:
        results = client.search(query, count)
        return ok({"query": query, "results": results})
    except Exception as exc:
        return err("search_error", f"Search failed: {exc}")


def find_better_options(
    trip_id: int,
    item_description: str,
    category: str = "shopping",
    max_budget: float | None = None,
    location: str | None = None,
) -> dict[str, Any]:
    """Find better or alternative options for an item the user wants to buy.

    Builds a targeted search query for alternatives that fit the user's budget
    and travel context. Works for clothes, transport, tours, accommodation, etc.
    """
    item_description = item_description.strip()
    if not item_description:
        return err("validation_error", "item_description must not be empty")

    query_parts = [item_description, "alternatives"]
    if location:
        query_parts.append(f"in {location}")
    if max_budget is not None:
        query_parts.append(f"under {max_budget:.0f}")
    if category in ("activities", "tours"):
        query_parts.append("budget options")
    elif category == "transport":
        query_parts.append("cheap options")

    query = " ".join(query_parts)
    client = get_brave_client()
    if client is None:
        return err(
            "not_configured",
            "Brave Search API key not set — shopping advisor is unavailable.",
        )
    try:
        results = client.search(query, 5)
        return ok({"item": item_description, "query": query, "results": results})
    except Exception as exc:
        return err("search_error", f"Search failed: {exc}")
