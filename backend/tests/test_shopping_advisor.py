"""Tests for the shopping-advisor feature.

Covers:
- find_better_options tool (search-backed)
- record_preference tool (trip notes)
- _build_vision_content helper
- LLM agent dispatches find_better_options and record_preference
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.brave_search import set_brave_client
from app.tools.search_tools import find_better_options


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_brave_client():
    yield
    set_brave_client(None)


@pytest.fixture()
def trip_id(db_session):
    """Create a minimal trip and return its id."""
    from app.models import Trip
    from app.services.trip_service import create_trip

    trip = create_trip(db_session, name="Shopping test trip")
    db_session.commit()
    db_session.refresh(trip)
    return trip.id


# ---------------------------------------------------------------------------
# find_better_options — happy path
# ---------------------------------------------------------------------------


def test_find_better_options_returns_results():
    mock_client = MagicMock()
    mock_client.search.return_value = [
        {
            "title": "Budget canal tours Amsterdam",
            "url": "https://example.com/canal",
            "description": "Cheaper alternatives to the big boat tours.",
        }
    ]
    set_brave_client(mock_client)

    result = find_better_options(1, "canal boat tour", category="activities", location="Amsterdam")

    assert result["ok"] is True
    assert result["data"]["item"] == "canal boat tour"
    assert len(result["data"]["results"]) == 1
    assert "Amsterdam" in result["data"]["query"]
    mock_client.search.assert_called_once()


def test_find_better_options_includes_budget_in_query():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    find_better_options(1, "leather jacket", max_budget=80.0, location="Barcelona")

    call_args = mock_client.search.call_args[0]
    query = call_args[0]
    assert "80" in query
    assert "Barcelona" in query


def test_find_better_options_transport_appends_cheap():
    mock_client = MagicMock()
    mock_client.search.return_value = []
    set_brave_client(mock_client)

    find_better_options(1, "taxi to airport", category="transport")

    query = mock_client.search.call_args[0][0]
    assert "cheap" in query.lower()


# ---------------------------------------------------------------------------
# find_better_options — validation / error cases
# ---------------------------------------------------------------------------


def test_find_better_options_empty_description():
    result = find_better_options(1, "   ")

    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_find_better_options_no_credentials():
    set_brave_client(None)

    result = find_better_options(1, "guided tour")

    assert result["ok"] is False
    assert result["error_code"] == "not_configured"


def test_find_better_options_search_error():
    mock_client = MagicMock()
    mock_client.search.side_effect = Exception("timeout")
    set_brave_client(mock_client)

    result = find_better_options(1, "city bike rental")

    assert result["ok"] is False
    assert result["error_code"] == "search_error"
    assert "timeout" in result["message"]


# ---------------------------------------------------------------------------
# record_preference
# ---------------------------------------------------------------------------


def test_record_preference_stores_in_notes(trip_id, db_session):
    from app.tools.trip_tools import record_preference
    from app.services import trip_service

    result = record_preference(trip_id, "transport", "prefers public transport over taxis")

    assert result["ok"] is True
    assert result["data"]["preference"] == "prefers public transport over taxis"

    agent_sess = trip_service.get_or_create_session(db_session, db_session.get(__import__("app.models", fromlist=["Trip"]).Trip, trip_id))
    assert "## Preferences" in (agent_sess.trip_notes or "")
    assert "prefers public transport over taxis" in (agent_sess.trip_notes or "")


def test_record_preference_with_context(trip_id, db_session):
    from app.tools.trip_tools import record_preference
    from app.services import trip_service
    from app.models import Trip

    result = record_preference(
        trip_id,
        "food",
        "prefers local restaurants",
        context="chose neighbourhood trattoria over tourist strip",
    )

    assert result["ok"] is True
    agent_sess = trip_service.get_or_create_session(db_session, db_session.get(Trip, trip_id))
    notes = agent_sess.trip_notes or ""
    assert "prefers local restaurants" in notes
    assert "chose neighbourhood trattoria" in notes


def test_record_preference_appends_to_existing(trip_id, db_session):
    from app.tools.trip_tools import record_preference
    from app.services import trip_service
    from app.models import Trip

    record_preference(trip_id, "shopping", "prefers markets")
    record_preference(trip_id, "transport", "avoids taxis")

    agent_sess = trip_service.get_or_create_session(db_session, db_session.get(Trip, trip_id))
    notes = agent_sess.trip_notes or ""
    assert "prefers markets" in notes
    assert "avoids taxis" in notes
    assert notes.count("## Preferences") == 1


def test_record_preference_empty_preference(trip_id):
    from app.tools.trip_tools import record_preference

    result = record_preference(trip_id, "shopping", "   ")

    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_record_preference_trip_not_found():
    from app.tools.trip_tools import record_preference

    result = record_preference(999999, "shopping", "loves bargains")

    assert result["ok"] is False
    assert result["error_code"] == "not_found"


# ---------------------------------------------------------------------------
# _build_vision_content
# ---------------------------------------------------------------------------


def test_build_vision_content_encodes_image(tmp_path):
    from app.agent.llm_agent import _build_vision_content

    img = tmp_path / "photo.jpg"
    img.write_bytes(b"\xff\xd8\xff")  # minimal JPEG header

    blocks = _build_vision_content("Tell me about this item.", [img])

    assert len(blocks) == 2
    image_block = blocks[0]
    assert image_block["type"] == "image"
    assert image_block["source"]["media_type"] == "image/jpeg"
    decoded = base64.standard_b64decode(image_block["source"]["data"])
    assert decoded == b"\xff\xd8\xff"

    text_block = blocks[1]
    assert text_block["type"] == "text"
    assert "Tell me about this item." in text_block["text"]


def test_build_vision_content_skips_unsupported_extensions(tmp_path):
    from app.agent.llm_agent import _build_vision_content

    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF")

    blocks = _build_vision_content("What is this?", [pdf])

    assert len(blocks) == 1
    assert blocks[0]["type"] == "text"


def test_build_vision_content_skips_missing_files(tmp_path):
    from app.agent.llm_agent import _build_vision_content

    missing = tmp_path / "ghost.png"  # does not exist

    blocks = _build_vision_content("No image here.", [missing])

    assert len(blocks) == 1
    assert blocks[0]["type"] == "text"


def test_build_vision_content_multiple_images(tmp_path):
    from app.agent.llm_agent import _build_vision_content

    img1 = tmp_path / "a.png"
    img2 = tmp_path / "b.webp"
    img1.write_bytes(b"\x89PNG")
    img2.write_bytes(b"RIFF")

    blocks = _build_vision_content("Compare these.", [img1, img2])

    assert len(blocks) == 3
    assert blocks[0]["source"]["media_type"] == "image/png"
    assert blocks[1]["source"]["media_type"] == "image/webp"
    assert blocks[2]["type"] == "text"


# ---------------------------------------------------------------------------
# LLM agent dispatches find_better_options and record_preference
# ---------------------------------------------------------------------------


def _make_tool_use(name, input_dict, block_id="tu_1"):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=input_dict)


def _make_text(text):
    return SimpleNamespace(type="text", text=text)


def _make_response(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=SimpleNamespace(cache_read_input_tokens=0))


@pytest.fixture()
def llm_agent(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("AGENT_PROVIDER", "anthropic")
    from app.agent.planner_agent import reset_planner_agent
    from app.config import reload_settings
    reload_settings()
    reset_planner_agent()
    from app.agent.llm_agent import AnthropicPlannerAgent
    from app.config import get_settings
    agent = AnthropicPlannerAgent(get_settings())
    yield agent
    reset_planner_agent()
    reload_settings()


def test_llm_agent_dispatches_find_better_options(llm_agent, db_session):
    from app.services.trip_service import create_trip

    trip = create_trip(db_session, name="Shopping trip")
    db_session.commit()
    db_session.refresh(trip)

    mock_client = MagicMock()
    mock_client.search.return_value = [
        {"title": "Cheaper tour", "url": "https://example.com", "description": "Budget option"}
    ]
    set_brave_client(mock_client)

    mock_llm = MagicMock()
    tool_response = _make_response(
        [_make_tool_use("find_better_options", {"item_description": "canal boat tour", "location": "Amsterdam"})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_make_text("Here are cheaper canal tours in Amsterdam.")], stop_reason="end_turn")
    mock_llm.messages.create.side_effect = [tool_response, final_response]
    llm_agent._client = mock_llm

    turn = llm_agent.respond(db_session, trip, "Is there anything cheaper than the canal boat tour?")

    tool_names = [a["tool"] for a in turn.actions]
    assert "find_better_options" in tool_names
    find_result = next(a["result"] for a in turn.actions if a["tool"] == "find_better_options")
    assert find_result["ok"] is True


def test_llm_agent_dispatches_record_preference(llm_agent, db_session):
    from app.services.trip_service import create_trip

    trip = create_trip(db_session, name="Preference trip")
    db_session.commit()
    db_session.refresh(trip)

    mock_llm = MagicMock()
    tool_response = _make_response(
        [_make_tool_use("record_preference", {"category": "transport", "preference": "prefers trains over taxis"})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_make_text("Noted — I'll remember you prefer trains.")], stop_reason="end_turn")
    mock_llm.messages.create.side_effect = [tool_response, final_response]
    llm_agent._client = mock_llm

    turn = llm_agent.respond(db_session, trip, "I always take the train, never taxis.")

    tool_names = [a["tool"] for a in turn.actions]
    assert "record_preference" in tool_names
    pref_result = next(a["result"] for a in turn.actions if a["tool"] == "record_preference")
    assert pref_result["ok"] is True
