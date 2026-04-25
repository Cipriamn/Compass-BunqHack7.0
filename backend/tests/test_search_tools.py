"""Unit tests for web_search tool.

All tests use set_brave_client() to inject a mock — no real HTTP calls are made.
The autouse fixture resets the singleton after every test.
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from app.integrations.brave_search import set_brave_client
from app.tools.search_tools import web_search


@pytest.fixture(autouse=True)
def _reset_brave_client():
    """Ensure the brave client singleton is cleared after every test."""
    yield
    set_brave_client(None)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_web_search_returns_results():
    mock_client = MagicMock()
    mock_client.search.return_value = [
        {
            "title": "Japan Visa Guide",
            "url": "https://example.com/japan-visa",
            "description": "UK citizens do not need a visa for Japan stays up to 90 days.",
        }
    ]
    set_brave_client(mock_client)

    result = web_search(1, "Japan visa requirements UK citizens 2025")

    assert result["ok"] is True
    assert result["data"]["query"] == "Japan visa requirements UK citizens 2025"
    assert len(result["data"]["results"]) == 1
    assert result["data"]["results"][0]["title"] == "Japan Visa Guide"
    mock_client.search.assert_called_once_with("Japan visa requirements UK citizens 2025", 5)


def test_web_search_passes_custom_count():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    web_search(1, "Tokyo ramen Shibuya", count=3)

    mock_client.search.assert_called_once_with("Tokyo ramen Shibuya", 3)


def test_web_search_returns_empty_results_ok():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    result = web_search(1, "very obscure query with no results")

    assert result["ok"] is True
    assert result["data"]["results"] == []


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def test_web_search_empty_query_returns_validation_error():
    result = web_search(1, "   ")

    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_web_search_count_above_max_is_clamped():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    web_search(1, "Barcelona restaurants", count=99)

    mock_client.search.assert_called_once_with("Barcelona restaurants", 10)


def test_web_search_count_below_min_is_clamped():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    web_search(1, "Amsterdam canals", count=0)

    mock_client.search.assert_called_once_with("Amsterdam canals", 1)


# ---------------------------------------------------------------------------
# Missing credentials
# ---------------------------------------------------------------------------


def test_web_search_no_credentials_returns_not_configured():
    set_brave_client(None)

    result = web_search(1, "Tokyo weather May")

    assert result["ok"] is False
    assert result["error_code"] == "not_configured"


# ---------------------------------------------------------------------------
# HTTP / network errors
# ---------------------------------------------------------------------------


def test_web_search_http_error_returns_search_error():
    mock_client = MagicMock()
    mock_client.search.side_effect = Exception("connection timeout")
    set_brave_client(mock_client)

    result = web_search(1, "Amsterdam canal tours")

    assert result["ok"] is False
    assert result["error_code"] == "search_error"
    assert "connection timeout" in result["message"]
