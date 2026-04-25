"""Tests for budget accounting invariants.

Three properties must always hold:
  1. sum(bucket.allocated) <= total_budget  (no phantom money)
  2. sum(bucket.remaining) == total_budget - total_spent  (books balance)
  3. move_between_buckets is zero-sum  (redistribution doesn't create money)
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session

from app.models import BucketCategory, SpendingStyle, Transaction, TransactionSource, Trip
from app.services import budget_service, transaction_service, trip_service
from app.tools import budget_tools


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_trip(session: Session, budget: str = "500.00") -> Trip:
    trip = trip_service.create_trip(
        session,
        name="Accounting Test",
        destination="Anywhere",
        total_budget=Decimal(budget),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    session.commit()
    return trip


def _spend(session: Session, trip: Trip, amount: str, category: BucketCategory) -> None:
    session.add(Transaction(
        trip_id=trip.id,  # type: ignore[arg-type]
        amount=-Decimal(amount),
        currency="EUR",
        description="test spend",
        category=category,
        source=TransactionSource.MANUAL,
    ))
    session.commit()


def _sum_allocated(session: Session, trip: Trip) -> Decimal:
    dashboard = trip_service.build_dashboard(session, trip)
    return sum(Decimal(str(b.bucket.allocated)) for b in dashboard.buckets)


def _sum_remaining(session: Session, trip: Trip) -> Decimal:
    dashboard = trip_service.build_dashboard(session, trip)
    return sum(Decimal(str(b.remaining)) for b in dashboard.buckets)


# ---------------------------------------------------------------------------
# 1. build_buckets_for_trip — normalization
# ---------------------------------------------------------------------------

class TestBuildBucketsNormalization:
    def test_over_allocated_scales_down_to_budget(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        # 600 requested for a 500 budget
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("200"), BucketCategory.FOOD),
            ("Hotel", Decimal("300"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("100"), BucketCategory.EMERGENCY),
        ])
        total = sum(b.allocated for b in buckets)
        assert total == Decimal("500.00"), f"Expected 500, got {total}"

    def test_under_allocated_is_left_as_is(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        # Only 300 allocated — leaving 200 unassigned is intentional
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("150"), BucketCategory.FOOD),
            ("Hotel", Decimal("100"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        total = sum(b.allocated for b in buckets)
        assert total == Decimal("300.00"), f"Under-allocation should not be scaled up: {total}"

    def test_exact_allocation_unchanged(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("200"), BucketCategory.FOOD),
            ("Hotel", Decimal("250"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        total = sum(b.allocated for b in buckets)
        assert total == Decimal("500.00")

    def test_relative_proportions_preserved_when_scaling(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        # Food:Hotel = 2:3, over-budget by 100
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("240"), BucketCategory.FOOD),
            ("Hotel", Decimal("360"), BucketCategory.ACCOMMODATION),
        ])
        total = sum(b.allocated for b in buckets)
        assert total == Decimal("500.00")
        food = next(b for b in buckets if b.category == BucketCategory.FOOD)
        hotel = next(b for b in buckets if b.category == BucketCategory.ACCOMMODATION)
        # Ratio should still be approximately 2:3
        ratio = food.allocated / hotel.allocated
        assert abs(float(ratio) - 2 / 3) < 0.01, f"Ratio {ratio} deviates from 2:3"

    def test_normalization_uses_build_buckets_tool(self, db_session: Session, client) -> None:
        """Over-allocation via the HTTP tool endpoint is also normalized."""
        trip_resp = client.post(
            "/api/trips",
            json={"name": "T", "destination": "X", "total_budget": "500.00"},
        )
        trip_id = trip_resp.json()["id"]
        client.post(
            f"/api/trips/{trip_id}/buckets",
            json={"buckets": [
                {"name": "Food", "allocated": 300, "category": "food"},
                {"name": "Hotel", "allocated": 400, "category": "accommodation"},
            ]},
        )
        dash = client.get(f"/api/trips/{trip_id}/dashboard").json()
        total_alloc = sum(float(b["bucket"]["allocated"]) for b in dash["buckets"])
        assert total_alloc <= 500.01, f"Allocations ({total_alloc}) exceed budget (500)"


# ---------------------------------------------------------------------------
# 2. Accounting invariants after spending
# ---------------------------------------------------------------------------

class TestAccountingInvariants:
    def test_sum_remaining_equals_budget_minus_spent(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("150"), BucketCategory.FOOD),
            ("Hotel", Decimal("200"), BucketCategory.ACCOMMODATION),
            ("Shopping", Decimal("100"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        _spend(db_session, trip, "80", BucketCategory.FOOD)
        _spend(db_session, trip, "30", BucketCategory.SHOPPING)

        total_spent = Decimal("110")
        expected_remaining = Decimal("500.00") - total_spent
        actual_remaining = _sum_remaining(db_session, trip)

        assert actual_remaining == expected_remaining, (
            f"sum(remaining)={actual_remaining} != budget-spent={expected_remaining}"
        )

    def test_sum_allocated_does_not_increase_after_spending(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("200"), BucketCategory.FOOD),
            ("Hotel", Decimal("250"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()
        alloc_before = _sum_allocated(db_session, trip)

        _spend(db_session, trip, "150", BucketCategory.FOOD)

        alloc_after = _sum_allocated(db_session, trip)
        assert alloc_after == alloc_before, (
            "Spending should never change sum(allocated)"
        )

    def test_overspending_a_bucket_does_not_create_phantom_money(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("100"), BucketCategory.FOOD),
            ("Hotel", Decimal("350"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        # Overspend food (spend more than allocated)
        _spend(db_session, trip, "150", BucketCategory.FOOD)

        total_spent = Decimal("150")
        # sum(remaining) must still equal budget - spent, even when a bucket goes negative
        actual_remaining = _sum_remaining(db_session, trip)
        expected_remaining = Decimal("500.00") - total_spent
        assert actual_remaining == expected_remaining


# ---------------------------------------------------------------------------
# 3. Redistribution is zero-sum
# ---------------------------------------------------------------------------

class TestRedistributionAccounting:
    def test_move_between_buckets_is_zero_sum(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        buckets = budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("100"), BucketCategory.FOOD),
            ("Hotel", Decimal("350"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        alloc_before = _sum_allocated(db_session, trip)
        food = next(b for b in buckets if b.category == BucketCategory.FOOD)
        hotel = next(b for b in buckets if b.category == BucketCategory.ACCOMMODATION)

        budget_service.transfer_between_buckets(
            db_session, trip=trip, from_id=hotel.id, to_id=food.id, amount=Decimal("50")
        )
        db_session.commit()

        alloc_after = _sum_allocated(db_session, trip)
        assert alloc_after == alloc_before, "transfer_between_buckets must be zero-sum"

    def test_redistribution_preserves_total_remaining(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("100"), BucketCategory.FOOD),
            ("Hotel", Decimal("300"), BucketCategory.ACCOMMODATION),
            ("Shopping", Decimal("50"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()

        # Spend enough to make food low
        _spend(db_session, trip, "85", BucketCategory.FOOD)

        remaining_before = _sum_remaining(db_session, trip)

        # Simulate redistribution approval: move from Hotel to Food
        result = budget_tools.suggest_redistribution(trip.id)
        assert result["ok"] is True
        for move in result["data"]["proposed_moves"]:
            budget_tools.move_between_buckets(
                trip.id, move["from_bucket_id"], move["to_bucket_id"], move["amount"]
            )

        remaining_after = _sum_remaining(db_session, trip)
        assert remaining_after == remaining_before, (
            f"Redistribution changed total remaining: {remaining_before} -> {remaining_after}"
        )

    def test_redistribution_never_exceeds_budget(self, db_session: Session) -> None:
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("80"), BucketCategory.FOOD),
            ("Hotel", Decimal("300"), BucketCategory.ACCOMMODATION),
            ("Shopping", Decimal("70"), BucketCategory.SHOPPING),
            ("Emergency", Decimal("50"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()
        _spend(db_session, trip, "68", BucketCategory.FOOD)  # 85% of 80

        result = budget_tools.suggest_redistribution(trip.id)
        assert result["ok"] is True

        for move in result["data"]["proposed_moves"]:
            budget_tools.move_between_buckets(
                trip.id, move["from_bucket_id"], move["to_bucket_id"], move["amount"]
            )

        total_alloc = _sum_allocated(db_session, trip)
        assert total_alloc <= Decimal("500.00"), (
            f"Post-redistribution allocations ({total_alloc}) exceed budget (500)"
        )

    def test_suggest_redistribution_moves_only_from_remaining(self, db_session: Session) -> None:
        """Proposed move amounts must never exceed the donor bucket's remaining."""
        trip = _make_trip(db_session, "500.00")
        budget_service.build_buckets_for_trip(db_session, trip, [
            ("Food", Decimal("60"), BucketCategory.FOOD),
            ("Hotel", Decimal("340"), BucketCategory.ACCOMMODATION),
            ("Emergency", Decimal("100"), BucketCategory.EMERGENCY),
        ])
        db_session.commit()
        _spend(db_session, trip, "52", BucketCategory.FOOD)  # 87% of 60

        result = budget_tools.suggest_redistribution(trip.id)
        assert result["ok"] is True

        dash = trip_service.build_dashboard(db_session, trip)
        remaining_by_id = {s.bucket.id: s.remaining for s in dash.buckets}

        for move in result["data"]["proposed_moves"]:
            donor_remaining = remaining_by_id.get(move["from_bucket_id"], Decimal("0"))
            assert Decimal(move["amount"]) <= donor_remaining, (
                f"Move amount {move['amount']} exceeds donor remaining {donor_remaining}"
            )
