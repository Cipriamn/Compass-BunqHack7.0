"""Tests for LLM agent dynamic bucket creation and allocation.

Covers three layers:
1. _execute_tool("build_buckets") — dynamic bucket creation (name-first, no fixed set).
2. _execute_tool("set_bucket_allocation") — single-bucket update by name.
3. AnthropicPlannerAgent.respond() with a mocked anthropic client — end-to-end
   tool dispatch without real LLM calls.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlmodel import Session, select

from app.agent.llm_agent import AnthropicPlannerAgent, _execute_tool
from app.config import Settings
from app.models import Bucket, BucketCategory, SpendingStyle, Trip
from app.services import budget_service


# ---------------------------------------------------------------------------
# Mock helpers — mimic the shape of Anthropic SDK response objects
# ---------------------------------------------------------------------------


def _tool_block(tool_id: str, name: str, input_dict: dict):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=input_dict)


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _response(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


def _make_trip(db_session: Session, **kwargs) -> Trip:
    defaults = dict(
        name="Test Trip",
        destination="Tokyo",
        total_budget=Decimal("2000.00"),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    defaults.update(kwargs)
    trip = Trip(**defaults)
    db_session.add(trip)
    db_session.commit()
    return trip


def _settings_with_key() -> Settings:
    """Settings with a non-empty Anthropic key so has_anthropic_credentials() → True."""
    return Settings(anthropic_api_key="sk-ant-test-placeholder", agent_provider="anthropic")


# ---------------------------------------------------------------------------
# _execute_tool: build_buckets — dynamic, name-first
# ---------------------------------------------------------------------------


def test_build_buckets_tool_empty_when_no_spec(db_session: Session):
    """Calling build_buckets with no buckets arg creates zero buckets."""
    trip = _make_trip(db_session)

    result = _execute_tool("build_buckets", {"buckets": []}, trip.id)

    assert result["ok"] is True
    assert result["data"]["buckets"] == []


def test_build_buckets_tool_creates_named_buckets(db_session: Session):
    """LLM-specified named buckets are created with correct names and amounts."""
    trip = _make_trip(db_session)

    result = _execute_tool(
        "build_buckets",
        {
            "buckets": [
                {"name": "Flights to Tokyo", "allocated": 600, "category": "transport"},
                {"name": "Airbnb stay", "allocated": 400, "category": "accommodation"},
                {"name": "Restaurants & ramen", "allocated": 250, "category": "food"},
                {"name": "Day trips", "allocated": 0, "category": "activities"},
                {"name": "Emergency buffer", "allocated": 200, "category": "emergency"},
            ]
        },
        trip.id,
    )

    assert result["ok"] is True
    buckets = result["data"]["buckets"]
    assert len(buckets) >= 5  # Other/misc bucket always appended
    by_name = {b["name"]: b for b in buckets}
    assert Decimal(by_name["Flights to Tokyo"]["allocated"]) == Decimal("600.00")
    assert by_name["Flights to Tokyo"]["category"] == "transport"
    assert Decimal(by_name["Airbnb stay"]["allocated"]) == Decimal("400.00")
    assert Decimal(by_name["Restaurants & ramen"]["allocated"]) == Decimal("250.00")
    assert Decimal(by_name["Day trips"]["allocated"]) == Decimal("0.00")


def test_build_buckets_tool_category_hint_defaults_to_other(db_session: Session):
    """Omitting category defaults to 'other' without error."""
    trip = _make_trip(db_session)

    result = _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Misc fund", "allocated": 100}]},
        trip.id,
    )

    assert result["ok"] is True
    b = result["data"]["buckets"][0]
    assert b["name"] == "Misc fund"
    assert b["category"] == "other"


def test_build_buckets_tool_unknown_category_falls_back_to_other(db_session: Session):
    """An unrecognised category string silently falls back to 'other'."""
    trip = _make_trip(db_session)

    result = _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Ski passes", "allocated": 300, "category": "skiing"}]},
        trip.id,
    )

    assert result["ok"] is True
    assert result["data"]["buckets"][0]["category"] == "other"


def test_build_buckets_tool_rebuilds_replacing_previous(db_session: Session):
    """Calling build_buckets twice replaces the previous set of buckets entirely."""
    trip = _make_trip(db_session)
    _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Old bucket", "allocated": 500, "category": "other"}]},
        trip.id,
    )

    result = _execute_tool(
        "build_buckets",
        {
            "buckets": [
                {"name": "Flights", "allocated": 300, "category": "transport"},
                {"name": "Hotels", "allocated": 600, "category": "accommodation"},
            ]
        },
        trip.id,
    )

    assert result["ok"] is True
    names = {b["name"] for b in result["data"]["buckets"]}
    assert {"Flights", "Hotels"}.issubset(names)
    assert "Old bucket" not in names


def test_build_buckets_tool_name_from_category_when_no_name(db_session: Session):
    """When name is absent the category's default label is used."""
    trip = _make_trip(db_session)

    result = _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "", "allocated": 200, "category": "food"}]},
        trip.id,
    )

    assert result["ok"] is True
    assert result["data"]["buckets"][0]["name"] == "Food & drinks"


# ---------------------------------------------------------------------------
# _execute_tool: set_bucket_allocation — name-based lookup
# ---------------------------------------------------------------------------


def test_set_bucket_allocation_tool_updates_by_name(db_session: Session):
    """set_bucket_allocation identifies the bucket by its name."""
    trip = _make_trip(db_session)
    _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Airbnb stay", "allocated": 0, "category": "accommodation"}]},
        trip.id,
    )

    result = _execute_tool(
        "set_bucket_allocation",
        {"bucket_name": "Airbnb stay", "allocated": 450},
        trip.id,
    )

    assert result["ok"] is True
    assert Decimal(result["data"]["bucket"]["allocated"]) == Decimal("450.00")


def test_set_bucket_allocation_tool_partial_name_match(db_session: Session):
    """Partial name match works as fallback."""
    trip = _make_trip(db_session)
    _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Restaurants & ramen", "allocated": 0, "category": "food"}]},
        trip.id,
    )

    result = _execute_tool(
        "set_bucket_allocation",
        {"bucket_name": "ramen", "allocated": 300},
        trip.id,
    )

    assert result["ok"] is True
    assert Decimal(result["data"]["bucket"]["allocated"]) == Decimal("300.00")


def test_set_bucket_allocation_tool_does_not_touch_other_buckets(db_session: Session):
    """Updating one bucket leaves all others unchanged."""
    trip = _make_trip(db_session)
    _execute_tool(
        "build_buckets",
        {
            "buckets": [
                {"name": "Flights", "allocated": 600, "category": "transport"},
                {"name": "Hotels", "allocated": 0, "category": "accommodation"},
            ]
        },
        trip.id,
    )

    _execute_tool("set_bucket_allocation", {"bucket_name": "Hotels", "allocated": 400}, trip.id)

    from app.database import get_engine
    from sqlmodel import Session as S2

    with S2(get_engine()) as s:
        flights = s.exec(
            select(Bucket).where(Bucket.trip_id == trip.id, Bucket.name == "Flights")
        ).first()
    assert flights is not None
    assert flights.allocated == Decimal("600.00")


def test_set_bucket_allocation_tool_unknown_name_returns_error(db_session: Session):
    trip = _make_trip(db_session)
    _execute_tool(
        "build_buckets",
        {"buckets": [{"name": "Flights", "allocated": 0, "category": "transport"}]},
        trip.id,
    )

    result = _execute_tool(
        "set_bucket_allocation",
        {"bucket_name": "Nonexistent bucket", "allocated": 100},
        trip.id,
    )

    assert result["ok"] is False
    assert result["error_code"] == "not_found"


def test_set_bucket_allocation_tool_no_buckets_returns_error(db_session: Session):
    """set_bucket_allocation before any buckets reports not_found."""
    trip = _make_trip(db_session)

    result = _execute_tool(
        "set_bucket_allocation",
        {"bucket_name": "Flights", "allocated": 100},
        trip.id,
    )

    assert result["ok"] is False
    assert result["error_code"] == "not_found"


# ---------------------------------------------------------------------------
# AnthropicPlannerAgent with mocked client
# ---------------------------------------------------------------------------


def test_anthropic_agent_creates_custom_named_buckets(db_session: Session):
    """Agent calling build_buckets with custom names creates those exact buckets in DB."""
    trip = _make_trip(db_session, name="Tokyo Trip", destination="Tokyo")

    settings = _settings_with_key()
    agent = AnthropicPlannerAgent(settings)
    agent._client = MagicMock()

    agent._client.messages.create.side_effect = [
        _response(
            content=[
                _tool_block(
                    "t1",
                    "build_buckets",
                    {
                        "buckets": [
                            {"name": "Flights to Tokyo", "allocated": 600, "category": "transport"},
                            {"name": "Airbnb Shibuya", "allocated": 500, "category": "accommodation"},
                            {"name": "Ramen & sushi", "allocated": 250, "category": "food"},
                            {"name": "Emergency buffer", "allocated": 200, "category": "emergency"},
                        ]
                    },
                )
            ],
            stop_reason="tool_use",
        ),
        _response(
            content=[_text_block("I've created 4 buckets: Flights €600, Airbnb €500, Ramen & sushi €250, Emergency €200.")],
            stop_reason="end_turn",
        ),
    ]

    turn = agent.respond(db_session, trip, "I'm flying to Tokyo, staying in Shibuya Airbnb.")

    assert any(a["tool"] == "build_buckets" for a in turn.actions)
    build_result = next(a for a in turn.actions if a["tool"] == "build_buckets")
    assert build_result["result"]["ok"] is True

    from app.database import get_engine
    from sqlmodel import Session as S2

    with S2(get_engine()) as s:
        buckets = s.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    by_name = {b.name: b for b in buckets}
    assert {"Flights to Tokyo", "Airbnb Shibuya", "Ramen & sushi", "Emergency buffer"}.issubset(
        set(by_name.keys())
    )
    assert by_name["Flights to Tokyo"].allocated == Decimal("600.00")
    assert by_name["Flights to Tokyo"].category == BucketCategory.TRANSPORT
    assert by_name["Ramen & sushi"].category == BucketCategory.FOOD


def test_anthropic_agent_set_bucket_allocation_by_name(db_session: Session):
    """Agent calling set_bucket_allocation with bucket_name updates correct bucket."""
    trip = _make_trip(db_session, name="Adjust Trip", destination="Berlin")
    _execute_tool(
        "build_buckets",
        {
            "buckets": [
                {"name": "Flights", "allocated": 0, "category": "transport"},
                {"name": "Hostel", "allocated": 0, "category": "accommodation"},
            ]
        },
        trip.id,
    )

    settings = _settings_with_key()
    agent = AnthropicPlannerAgent(settings)
    agent._client = MagicMock()

    agent._client.messages.create.side_effect = [
        _response(
            content=[
                _tool_block("t1", "set_bucket_allocation", {"bucket_name": "Flights", "allocated": 180})
            ],
            stop_reason="tool_use",
        ),
        _response(
            content=[_text_block("Done — €180 set for Flights.")],
            stop_reason="end_turn",
        ),
    ]

    turn = agent.respond(db_session, trip, "Put €180 in flights.")

    assert any(a["tool"] == "set_bucket_allocation" for a in turn.actions)
    result = next(a for a in turn.actions if a["tool"] == "set_bucket_allocation")
    assert result["result"]["ok"] is True
    assert Decimal(result["result"]["data"]["bucket"]["allocated"]) == Decimal("180.00")


def test_anthropic_agent_build_then_adjust_in_one_turn(db_session: Session):
    """Agent calling build_buckets then set_bucket_allocation in the same turn."""
    trip = _make_trip(db_session, name="Multi Tool", destination="Amsterdam")

    settings = _settings_with_key()
    agent = AnthropicPlannerAgent(settings)
    agent._client = MagicMock()

    agent._client.messages.create.side_effect = [
        _response(
            content=[
                _tool_block(
                    "t1",
                    "build_buckets",
                    {
                        "buckets": [
                            {"name": "Train & tram", "allocated": 0, "category": "transport"},
                            {"name": "Canal-side restaurant", "allocated": 0, "category": "food"},
                        ]
                    },
                ),
                _tool_block("t2", "set_bucket_allocation", {"bucket_name": "Train & tram", "allocated": 120}),
            ],
            stop_reason="tool_use",
        ),
        _response(
            content=[_text_block("Set up two buckets; €120 for transit.")],
            stop_reason="end_turn",
        ),
    ]

    turn = agent.respond(db_session, trip, "Create transport and food buckets, put €120 in transport.")

    tools_called = [a["tool"] for a in turn.actions]
    assert "build_buckets" in tools_called
    assert "set_bucket_allocation" in tools_called

    from app.database import get_engine
    from sqlmodel import Session as S2

    with S2(get_engine()) as s:
        buckets = s.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    by_name = {b.name: b for b in buckets}
    assert by_name["Train & tram"].allocated == Decimal("120.00")
    assert by_name["Canal-side restaurant"].allocated == Decimal("0.00")


def test_anthropic_agent_falls_back_on_api_error(db_session: Session):
    """RuntimeError / API failure triggers the rule-based fallback — never deadlocks."""
    trip = _make_trip(
        db_session,
        name="Fallback Trip",
        destination="London",
        total_budget=Decimal("800.00"),
        currency="GBP",
        spending_style=SpendingStyle.BUDGET,
    )

    settings = _settings_with_key()
    agent = AnthropicPlannerAgent(settings)
    agent._client = MagicMock()
    agent._client.messages.create.side_effect = RuntimeError("simulated API failure")

    turn = agent.respond(db_session, trip, "What's my remaining budget?")

    assert turn is not None
    assert isinstance(turn.reply, str)
