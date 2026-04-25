"""Cross-cutting tool-registry sanity tests.

Locks in the invariants that make the agent's tool surface area
maintainable: every registered tool returns the standard envelope, the
LLM dispatch path is consistent with its declared schemas, and unknown
tool calls fail safely instead of raising.
"""

from __future__ import annotations

import inspect
import re
from decimal import Decimal

import pytest
from sqlmodel import Session

from app.agent import llm_agent
from app.agent.tool_registry import _SPECS, describe_tools, list_tools, get_tool
from app.models import BucketCategory, SpendingStyle, Trip
from app.services import budget_service


def test_every_registered_tool_has_required_fields():
    seen_names: set[str] = set()
    for spec in _SPECS:
        assert spec.name, "tool spec missing name"
        assert spec.name not in seen_names, f"duplicate tool name: {spec.name}"
        seen_names.add(spec.name)
        assert callable(spec.fn), f"{spec.name}: fn must be callable"
        assert spec.description and spec.description.strip(), f"{spec.name}: blank description"


def test_describe_tools_returns_one_entry_per_spec():
    described = describe_tools()
    assert len(described) == len(_SPECS)
    names = {d["name"] for d in described}
    assert names == {s.name for s in _SPECS}


def test_get_tool_lookup_round_trip():
    for spec in _SPECS:
        match = get_tool(spec.name)
        assert match is spec, f"{spec.name} did not round-trip through get_tool()"
    assert get_tool("definitely_not_a_real_tool") is None


def test_list_tools_returns_a_copy():
    """list_tools must return a copy so callers can't mutate the registry."""
    out = list_tools()
    out.clear()
    # Internal registry must still have everything.
    assert len(_SPECS) > 0
    assert len(list_tools()) == len(_SPECS)


def test_llm_schemas_match_dispatch_handlers_one_to_one():
    """Every tool exposed to the LLM has a matching dispatch branch — and vice versa."""
    schema_names = {s["name"] for s in llm_agent._TOOL_SCHEMAS}
    dispatch_src = inspect.getsource(llm_agent._execute_tool)
    dispatch_names = set(re.findall(r'name == "([^"]+)"', dispatch_src))
    assert schema_names == dispatch_names, {
        "schemas_only": sorted(schema_names - dispatch_names),
        "dispatch_only": sorted(dispatch_names - schema_names),
    }


def test_llm_schemas_are_subset_of_registry():
    """Every LLM-exposed tool must also live in the registry, so the rules
    agent + REST callers can reach the same code path."""
    schema_names = {s["name"] for s in llm_agent._TOOL_SCHEMAS}
    registry_names = {s.name for s in _SPECS}
    missing = schema_names - registry_names
    assert not missing, f"LLM schemas missing from registry: {missing}"


def test_unknown_tool_dispatch_returns_safe_error():
    result = llm_agent._execute_tool("definitely_not_a_real_tool", {}, trip_id=0)
    assert result == {
        "ok": False,
        "error_code": "unknown_tool",
        "message": "Unknown tool: definitely_not_a_real_tool",
    }


@pytest.fixture
def seeded_trip(db_session: Session) -> Trip:
    trip = Trip(
        name="Test",
        destination="Lisbon",
        total_budget=Decimal("1000.00"),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    db_session.add(trip)
    db_session.flush()
    budget_service.build_buckets_for_trip(
        db_session,
        trip,
        [
            ("Food", Decimal("300.00"), BucketCategory.FOOD),
            ("Transport", Decimal("200.00"), BucketCategory.TRANSPORT),
        ],
    )
    db_session.commit()
    return trip


def test_unallocated_funds_dispatch_via_llm(seeded_trip: Trip):
    result = llm_agent._execute_tool("unallocated_funds", {}, trip_id=seeded_trip.id)
    assert result["ok"] is True
    data = result["data"]
    # 1000 total budget, 500 allocated → 500 unallocated.
    assert Decimal(str(data["unallocated"])) == Decimal("500.00")
    assert data["currency"] == "EUR"


def test_delete_bucket_dispatch_via_llm(seeded_trip: Trip):
    result = llm_agent._execute_tool(
        "delete_bucket", {"bucket_name": "Food"}, trip_id=seeded_trip.id
    )
    assert result["ok"] is True
    assert result["data"]["deleted_bucket_name"] == "Food"


def test_delete_bucket_dispatch_returns_known_buckets_when_missing(seeded_trip: Trip):
    result = llm_agent._execute_tool(
        "delete_bucket", {"bucket_name": "Glamping"}, trip_id=seeded_trip.id
    )
    assert result["ok"] is False
    assert result["error_code"] == "not_found"
    # Suggestion includes the actually-existing buckets so the LLM can correct itself.
    assert "Food" in result["message"] or "Transport" in result["message"]


def test_bunq_sync_dispatch_without_linked_account_fails_clearly(seeded_trip: Trip):
    result = llm_agent._execute_tool(
        "bunq_sync_trip_transactions", {"limit": 10}, trip_id=seeded_trip.id
    )
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"
    assert "bunq_link_account" in result["message"]
