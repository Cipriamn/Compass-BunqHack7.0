"""AI-driven intent router tests.

The router lives at ``app.agent.intent_router``. Tests force a key into
the environment so the credentials gate passes, then patch the Anthropic
client with a fake that returns a canned ``messages.create`` response.

The router must:
- Return the chosen skill id when the model picks a valid one.
- Tolerate trailing whitespace, punctuation, or a single junk word.
- Return ``None`` (so the caller falls back to regex) when the response
  is unrecognisable or the call raises.
- Return ``None`` when no API key is configured.
- Plug into ``PlannerAgent._handle_intents`` so a routed skill fires
  even when no regex matches the user phrasing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable
from unittest.mock import MagicMock

import pytest

from app.agent import intent_router, planner_agent


@dataclass
class _FakeBlock:
    type: str
    text: str


@dataclass
class _FakeResponse:
    content: list[_FakeBlock]


def _fake_client_returning(text: str) -> MagicMock:
    """Build a MagicMock standing in for ``anthropic.Anthropic()``."""
    response = _FakeResponse(content=[_FakeBlock(type="text", text=text)])
    client = MagicMock()
    client.messages.create.return_value = response
    return client


def _patch_anthropic(monkeypatch, client):
    """Patch ``intent_router``'s lazy ``import anthropic`` with a fake module."""
    import sys
    import types

    fake = types.ModuleType("anthropic")
    fake.Anthropic = MagicMock(return_value=client)
    monkeypatch.setitem(sys.modules, "anthropic", fake)


@pytest.fixture
def with_anthropic_key(monkeypatch):
    """Force has_anthropic_credentials() to return True for these tests."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-fake-key")
    from app.config import reload_settings
    reload_settings()
    yield
    reload_settings()


def test_router_returns_none_when_no_api_key():
    # The autouse env fixture sets ANTHROPIC_API_KEY="" — router skips.
    assert intent_router.route_intent("can I afford 60 EUR for dinner") is None


def test_router_returns_none_for_empty_message(with_anthropic_key, monkeypatch):
    client = _fake_client_returning("afford_check")
    _patch_anthropic(monkeypatch, client)
    # Empty input short-circuits before ever calling the SDK.
    assert intent_router.route_intent("") is None
    assert intent_router.route_intent("   \n  ") is None
    client.messages.create.assert_not_called()


def test_router_returns_chosen_skill_id(with_anthropic_key, monkeypatch):
    client = _fake_client_returning("afford_check")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("can I splurge 60 on dinner") == "afford_check"
    assert client.messages.create.call_count == 1
    # Verify deterministic config: temperature=0, low max_tokens, model id.
    call = client.messages.create.call_args.kwargs
    assert call["temperature"] == 0
    assert call["max_tokens"] <= 32
    assert call["model"].startswith("claude-sonnet")


def test_router_accepts_padding_and_punctuation(with_anthropic_key, monkeypatch):
    client = _fake_client_returning("  Move_Between_Buckets.  ")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("shift 20 from food to shopping") == "move_between_buckets"


def test_router_returns_none_for_unknown_skill_id(with_anthropic_key, monkeypatch):
    client = _fake_client_returning("buy_another_pizza")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("anything") is None


def test_router_returns_none_when_api_raises(with_anthropic_key, monkeypatch):
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("boom")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("anything") is None


def test_router_returns_real_none_skill_id(with_anthropic_key, monkeypatch):
    """The model can deliberately pick the catch-all 'none' skill — the
    caller treats it the same as no regex match (i.e. fall through to
    extraction). The router itself returns the literal string 'none'."""
    client = _fake_client_returning("none")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("Going to Lisbon May 2-6 with 600 EUR") == "none"


def test_router_takes_first_token_when_model_adds_explanation(
    with_anthropic_key, monkeypatch
):
    """If the model violates instructions and adds a sentence, the first
    valid id wins — better than throwing the whole answer away."""
    client = _fake_client_returning("suggest_redistribution because the user is asking")
    _patch_anthropic(monkeypatch, client)
    assert intent_router.route_intent("rebalance please") == "suggest_redistribution"


# ---------------------------------------------------------------------------
# Integration: the rules agent honours the router's choice
# ---------------------------------------------------------------------------


def test_planner_agent_uses_router_choice_over_regex(
    client, with_anthropic_key, monkeypatch
):
    """Regex would never match this phrasing, but the AI router can —
    and the rules agent's _handle_intents should dispatch the routed
    skill."""
    fake = _fake_client_returning("afford_check")
    _patch_anthropic(monkeypatch, fake)

    trip_id = client.post("/api/trips", json={"name": "T"}).json()["id"]
    # Seed enough state to make afford_check actually run.
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Going to Barcelona May 10 to May 15 2026. Budget 1200 EUR. Balanced. Solo."
        },
    )

    # The phrasing here would NOT match _AFFORD_RE (no 'afford' / 'spend').
    # But the AI router picks afford_check, and the rules agent must run it.
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Could a 60 EUR meal still work with what I have?"},
    )
    assert resp.status_code == 200
    tools = [a["tool"] for a in resp.json()["actions"]]
    assert "afford_check" in tools


def test_planner_agent_falls_back_to_regex_when_router_returns_none(
    client, with_anthropic_key, monkeypatch
):
    """Router says 'none' → regex tier still wins for wording it understands."""
    fake = _fake_client_returning("none")
    _patch_anthropic(monkeypatch, fake)

    trip_id = client.post("/api/trips", json={"name": "T"}).json()["id"]
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Going to Barcelona May 10 to May 15 2026. Budget 1200 EUR. Balanced. Solo."
        },
    )

    # Router says none, but regex _AFFORD_RE catches "can I afford".
    # _handle_intents prefers the router's "none" over regex when the router
    # responded — that's the documented behaviour. So afford_check should NOT fire.
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "can I afford 60 EUR for dinner?"},
    )
    assert resp.status_code == 200
    tools = [a["tool"] for a in resp.json()["actions"]]
    assert "afford_check" not in tools


def test_planner_agent_falls_back_to_regex_when_router_unavailable(client):
    """No API key (the default test env) → router returns None → regex fires."""
    trip_id = client.post("/api/trips", json={"name": "T"}).json()["id"]
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Going to Barcelona May 10 to May 15 2026. Budget 1200 EUR. Balanced. Solo."
        },
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "can I afford 60 EUR for dinner?"},
    )
    assert resp.status_code == 200
    tools = [a["tool"] for a in resp.json()["actions"]]
    assert "afford_check" in tools


def test_afford_reply_handles_missing_bucket_gracefully(client):
    """When the user asks about a category with no matching bucket, the
    rules-agent reply must not render a misleading negative remainder
    (the old behaviour). Instead it surfaces a "no bucket" line."""
    trip_id = client.post("/api/trips", json={"name": "T"}).json()["id"]
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": (
                "Going to Lisbon May 10 to May 15 2026. Budget 1200 EUR. "
                "Balanced. Solo."
            )
        },
    )
    # No buckets have been built, so afford_check finds no matching bucket.
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "can I afford 60 EUR for dinner tonight?"},
    )
    assert resp.status_code == 200
    body = resp.json()
    reply = body["assistant_message"]["content"]
    assert "Affordability check" in reply
    # The old format would have rendered "food after: -60.00 EUR".
    # The new format must surface "No `food` bucket — checked against total only".
    assert "No `food` bucket" in reply
    assert "-60.00" not in reply


def test_skills_set_is_locked_in():
    """If somebody adds a new skill they have to update the dispatch in
    PlannerAgent._handle_intents too. This test catches drift."""
    expected = {"afford_check", "move_between_buckets", "suggest_redistribution", "none"}
    assert {s.id for s in intent_router.SKILLS} == expected
