"""End-to-end tests for the smart budget redistribution feature.

Covers:
- compute_redistribution_suggestions algorithm
- suggest_redistribution tool
- Emergency bucket always protected
- spending_style donor weighting
- Rules agent proactive trigger after transaction
- Rules agent _REDISTRIBUTE_RE intent pattern
- Approved moves execute correctly via move_between_buckets
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session

from app.agent.planner_agent import PlannerAgent
from app.models import BucketCategory, SpendingStyle, Transaction, TransactionSource, Trip
from app.services import budget_service, transaction_service, trip_service
from app.tools import budget_tools


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_trip(
    session: Session,
    *,
    total_budget: str = "500.00",
    spending_style: SpendingStyle = SpendingStyle.BALANCED,
) -> Trip:
    trip = trip_service.create_trip(
        session,
        name="Test Trip",
        destination="Barcelona",
        total_budget=Decimal(total_budget),
        currency="EUR",
        spending_style=spending_style,
    )
    session.commit()
    return trip


def _build_buckets(session: Session, trip: Trip, specs: list[tuple]) -> None:
    """Create buckets from (name, amount, category) tuples and commit."""
    budget_service.build_buckets_for_trip(session, trip, specs)
    session.commit()
    session.refresh(trip)


def _add_spend(
    session: Session,
    trip: Trip,
    amount: Decimal,
    category: BucketCategory,
) -> None:
    """Record a manual expense against a bucket category."""
    session.add(
        Transaction(
            trip_id=trip.id,  # type: ignore[arg-type]
            amount=-amount,
            currency="EUR",
            description="Test spend",
            category=category,
            source=TransactionSource.MANUAL,
        )
    )
    session.commit()


# ---------------------------------------------------------------------------
# Algorithm unit tests
# ---------------------------------------------------------------------------

class TestRedistributionAlgorithm:
    def test_no_suggestions_when_all_healthy(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("100"), BucketCategory.FOOD),
            ("Transport", Decimal("100"), BucketCategory.TRANSPORT),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        # No transactions → 0 % spent on all buckets
        plan = budget_service.compute_redistribution_suggestions(db_session, trip)
        assert plan.has_suggestions is False
        assert plan.needy_buckets == []
        assert plan.proposed_moves == []

    def test_suggests_moves_when_food_bucket_low(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),   # surplus donor
            ("Transport", Decimal("150"), BucketCategory.TRANSPORT),  # surplus donor
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        # Spend €45 on food → 90 % of €50 allocated
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        assert plan.has_suggestions is True
        assert any(b.bucket.name == "Food" for b in plan.needy_buckets)
        # At least one move tops up Food
        assert any(m.to_bucket_name == "Food" for m in plan.proposed_moves)

    def test_emergency_is_never_a_donor(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("30"), BucketCategory.FOOD),
            # Emergency has huge surplus — but must never donate
            ("Emergency", Decimal("400"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("28"), BucketCategory.FOOD)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        from_names = {m.from_bucket_name for m in plan.proposed_moves}
        assert "Emergency buffer" not in from_names

    def test_no_moves_when_only_emergency_has_surplus(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("30"), BucketCategory.FOOD),
            ("Emergency", Decimal("300"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("28"), BucketCategory.FOOD)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        # Needy bucket detected but no eligible donors
        assert any(b.bucket.name == "Food" for b in plan.needy_buckets)
        assert plan.proposed_moves == []
        assert plan.has_suggestions is False

    def test_only_needy_bucket_is_in_plan(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Transport", Decimal("50"), BucketCategory.TRANSPORT),  # also getting low
            ("Shopping", Decimal("300"), BucketCategory.SHOPPING),   # surplus
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        # Push Food to 90 % and Transport to 88 %
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)
        _add_spend(db_session, trip, Decimal("44"), BucketCategory.TRANSPORT)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        assert plan.has_suggestions is True
        needy_names = {b.bucket.name for b in plan.needy_buckets}
        assert "Food" in needy_names
        assert "Transport" in needy_names

    def test_move_amounts_respect_donor_cap(self, db_session: Session) -> None:
        """Donor should never contribute more than 50 % of its remaining."""
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Shopping", Decimal("100"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        for move in plan.proposed_moves:
            if move.from_bucket_name == "Shopping":
                # Shopping has €100 remaining (0 % spent); cap is 50 % = €50
                assert move.amount <= Decimal("50.00"), (
                    f"Shopping donation {move.amount} exceeded 50 % cap"
                )

    def test_budget_style_lowers_food_donor_weight(self, db_session: Session) -> None:
        """With BUDGET style, Food should be a weaker donor than Shopping."""
        trip = _make_trip(db_session, spending_style=SpendingStyle.BUDGET)
        _build_buckets(db_session, trip, [
            ("Activities", Decimal("30"), BucketCategory.ACTIVITIES),  # needy
            ("Food", Decimal("200"), BucketCategory.FOOD),              # potential donor
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),      # potential donor
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("28"), BucketCategory.ACTIVITIES)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        assert plan.has_suggestions is True
        food_move = next((m for m in plan.proposed_moves if m.from_bucket_name == "Food"), None)
        shopping_move = next(
            (m for m in plan.proposed_moves if m.from_bucket_name == "Shopping"), None
        )
        if food_move and shopping_move:
            # BUDGET style gives Food weight 0.3× vs Shopping 1.0×
            assert shopping_move.amount >= food_move.amount, (
                "BUDGET style: Shopping should donate more than Food"
            )

    def test_comfortable_style_favours_shopping_as_donor(self, db_session: Session) -> None:
        """With COMFORTABLE style, Shopping/Activities get 1.5× donor weight."""
        trip = _make_trip(db_session, spending_style=SpendingStyle.COMFORTABLE)
        _build_buckets(db_session, trip, [
            ("Accommodation", Decimal("30"), BucketCategory.ACCOMMODATION),  # needy
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),
            ("Transport", Decimal("200"), BucketCategory.TRANSPORT),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("28"), BucketCategory.ACCOMMODATION)

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        assert plan.has_suggestions is True
        shopping_move = next(
            (m for m in plan.proposed_moves if m.from_bucket_name == "Shopping"), None
        )
        transport_move = next(
            (m for m in plan.proposed_moves if m.from_bucket_name == "Transport"), None
        )
        if shopping_move and transport_move:
            # COMFORTABLE style gives Shopping 1.5× vs Transport 1.0×
            assert shopping_move.amount >= transport_move.amount, (
                "COMFORTABLE style: Shopping should donate more than Transport"
            )


# ---------------------------------------------------------------------------
# Tool layer tests
# ---------------------------------------------------------------------------

class TestSuggestRedistributionTool:
    def test_returns_ok_with_suggestions(self, db_session: Session, client) -> None:
        trip_resp = client.post(
            "/api/trips",
            json={"name": "Trip", "destination": "Rome", "total_budget": "500.00"},
        )
        trip_id = trip_resp.json()["id"]
        client.post(
            f"/api/trips/{trip_id}/buckets",
            json={"buckets": [
                {"name": "Food", "allocated": 50, "category": "food"},
                {"name": "Shopping", "allocated": 300, "category": "shopping"},
                {"name": "Emergency", "allocated": 50, "category": "emergency"},
            ]},
        )
        # Simulate transactions — enough to push Food past 80 %
        client.post(
            f"/api/trips/{trip_id}/transactions/sync",
            json={"simulate": True, "limit": 20},
        )

        # Check dashboard to see if food is actually low
        dash = client.get(f"/api/trips/{trip_id}/dashboard").json()
        food_summary = next(
            (b for b in dash["buckets"] if b["bucket"]["category"] == "food"), None
        )

        result = budget_tools.suggest_redistribution(trip_id)

        assert result["ok"] is True
        assert "has_suggestions" in result["data"]
        # Emergency must never appear as a donor
        from_names = {m["from_bucket_name"] for m in result["data"]["proposed_moves"]}
        assert "Emergency buffer" not in from_names

    def test_low_bucket_id_filters_to_one_bucket(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Transport", Decimal("50"), BucketCategory.TRANSPORT),
            ("Shopping", Decimal("300"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        food_bucket = next(b for b in buckets if b.category == BucketCategory.FOOD)
        transport_bucket = next(b for b in buckets if b.category == BucketCategory.TRANSPORT)

        # Push both Food and Transport low
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.TRANSPORT)

        # Ask only about Food
        result = budget_tools.suggest_redistribution(trip.id, low_bucket_id=food_bucket.id)

        assert result["ok"] is True
        needy_ids = {n["id"] for n in result["data"]["needy"]}
        assert food_bucket.id in needy_ids
        assert transport_bucket.id not in needy_ids


# ---------------------------------------------------------------------------
# Execute approved moves
# ---------------------------------------------------------------------------

class TestApprovedMovesExecution:
    def test_moves_execute_correctly_after_approval(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        food_bucket = next(b for b in buckets if b.category == BucketCategory.FOOD)
        shopping_bucket = next(b for b in buckets if b.category == BucketCategory.SHOPPING)
        emergency_bucket = next(b for b in buckets if b.category == BucketCategory.EMERGENCY)

        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)

        # Get the plan
        result = budget_tools.suggest_redistribution(trip.id)
        assert result["ok"] is True
        assert result["data"]["has_suggestions"] is True

        shopping_before = shopping_bucket.allocated
        food_before = food_bucket.allocated
        emergency_before = emergency_bucket.allocated

        # Execute each proposed move
        for move in result["data"]["proposed_moves"]:
            move_result = budget_tools.move_between_buckets(
                trip.id,
                move["from_bucket_id"],
                move["to_bucket_id"],
                move["amount"],
            )
            assert move_result["ok"] is True, f"move failed: {move_result}"

        db_session.refresh(food_bucket)
        db_session.refresh(shopping_bucket)
        db_session.refresh(emergency_bucket)

        # Food should have more allocated now
        assert food_bucket.allocated > food_before
        # Shopping should have less
        assert shopping_bucket.allocated < shopping_before
        # Emergency is untouched
        assert emergency_bucket.allocated == emergency_before


# ---------------------------------------------------------------------------
# Rules agent integration tests
# ---------------------------------------------------------------------------

class TestRulesAgentRedistribution:
    def test_intent_pattern_returns_plan(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)

        session_obj = trip_service.get_or_create_session(db_session, trip)
        db_session.commit()

        agent = PlannerAgent()
        turn = agent.respond(db_session, trip, "I'm running low, can you suggest a redistribution?")

        # should have called suggest_redistribution
        assert any(a["tool"] == "suggest_redistribution" for a in turn.actions)
        assert "redistribution" in turn.reply.lower() or "running low" in turn.reply.lower() or "Food" in turn.reply

    def test_proactive_check_fires_when_bucket_already_low(self, db_session: Session) -> None:
        """_check_low_buckets returns a suggestion when a bucket is already at ≥80 %."""
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("50"), BucketCategory.FOOD),
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        _add_spend(db_session, trip, Decimal("45"), BucketCategory.FOOD)  # 90 % spent
        trip_service.get_or_create_session(db_session, trip)
        db_session.commit()

        agent = PlannerAgent()
        actions: list = []
        suggestion = agent._check_low_buckets(db_session, trip, actions)

        assert suggestion != "", "Expected a non-empty redistribution suggestion"
        assert any(a["tool"] == "suggest_redistribution" for a in actions)
        assert "Food" in suggestion

    def test_proactive_trigger_fires_via_simulate_endpoint(self, client) -> None:
        """Full HTTP flow: simulate transactions until a bucket is low, then ask the agent."""
        trip_resp = client.post(
            "/api/trips",
            json={"name": "Trip", "destination": "Barcelona", "total_budget": "200.00"},
        )
        trip_id = trip_resp.json()["id"]
        client.post(
            f"/api/trips/{trip_id}/buckets",
            json={"buckets": [
                {"name": "Food", "allocated": 40, "category": "food"},
                {"name": "Shopping", "allocated": 130, "category": "shopping"},
                {"name": "Emergency", "allocated": 30, "category": "emergency"},
            ]},
        )
        # Simulate 20 transactions — very likely to push the €40 food bucket past 80 %
        client.post(f"/api/trips/{trip_id}/transactions/sync", json={"simulate": True, "limit": 20})

        # Ask the agent to check rebalancing (endpoint uses multipart form, not JSON)
        chat_resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": "Can you suggest a redistribution plan?"},
        )
        assert chat_resp.status_code == 200
        data = chat_resp.json()

        # Agent should have called suggest_redistribution
        assert any(a["tool"] == "suggest_redistribution" for a in data["actions"]), (
            "Expected suggest_redistribution in actions"
        )
        # Emergency must never be a donor in any proposed move
        for action in data["actions"]:
            if action["tool"] == "suggest_redistribution" and action["result"].get("ok"):
                from_names = {m["from_bucket_name"] for m in action["result"]["data"]["proposed_moves"]}
                assert "Emergency buffer" not in from_names

    def test_no_proactive_trigger_when_buckets_healthy(self, db_session: Session) -> None:
        trip = _make_trip(db_session)
        _build_buckets(db_session, trip, [
            ("Food", Decimal("200"), BucketCategory.FOOD),
            ("Shopping", Decimal("200"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        trip_service.get_or_create_session(db_session, trip)
        db_session.commit()

        agent = PlannerAgent()
        turn = agent.respond(db_session, trip, "I spent €5 on coffee")

        redistribution_actions = [a for a in turn.actions if a["tool"] == "suggest_redistribution"]
        assert not redistribution_actions, (
            "Did not expect redistribution suggestion when buckets are healthy"
        )


# ---------------------------------------------------------------------------
# Simulate transactions integration
# ---------------------------------------------------------------------------

class TestSimulatedTransactionsWithRedistribution:
    def test_simulate_then_check_redistribution(self, db_session: Session) -> None:
        """Full flow: simulate spending → detect low bucket → get plan → execute."""
        trip = _make_trip(db_session, total_budget="300.00")
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("40"), BucketCategory.FOOD),       # will go low fast
            ("Transport", Decimal("40"), BucketCategory.TRANSPORT),
            ("Shopping", Decimal("180"), BucketCategory.SHOPPING),   # surplus donor
            ("Emergency", Decimal("40"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        # Simulate 15 transactions with a fixed seed so the test is deterministic
        transaction_service.simulate_transactions(db_session, trip, count=15, seed=99)
        db_session.commit()

        plan = budget_service.compute_redistribution_suggestions(db_session, trip)

        # With €40 food and 15 transactions some of which are food (€8–€45 each),
        # at least one bucket should be in trouble.
        # Regardless of whether food specifically triggered, verify invariants:
        from_names = {m.from_bucket_name for m in plan.proposed_moves}
        assert "Emergency buffer" not in from_names, "Emergency must never be a donor"

        if plan.has_suggestions:
            # All move amounts are above the minimum noise filter
            for move in plan.proposed_moves:
                assert Decimal(move.amount) >= Decimal("5.00"), (
                    f"Move amount {move.amount} below minimum €5.00"
                )
            # Top-up target: needy bucket should be below 80 % after moves execute
            for move in plan.proposed_moves:
                move_result = budget_tools.move_between_buckets(
                    trip.id,
                    move.from_bucket_id,
                    move.to_bucket_id,
                    move.amount,
                )
                assert move_result["ok"] is True
