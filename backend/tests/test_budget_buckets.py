"""Unit tests for the bucket-building and transfer service."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.models import BucketCategory, SpendingStyle, Trip
from app.services import budget_service


def _trip(**overrides) -> Trip:
    return Trip(
        id=None,
        name="T",
        total_budget=Decimal("1000.00"),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
        **overrides,
    )


def test_default_allocations_sum_to_total():
    for style in SpendingStyle:
        allocs = budget_service.default_allocations_for(Decimal("1000.00"), style)
        total = sum((a for _, a in allocs), Decimal("0"))
        assert total == Decimal("1000.00"), f"{style} allocations don't sum to total: {total}"


def test_default_allocations_respect_emergency_override():
    allocs = budget_service.default_allocations_for(
        Decimal("1000.00"), SpendingStyle.BALANCED, emergency_buffer_pct=20
    )
    mapping = dict(allocs)
    assert mapping[BucketCategory.EMERGENCY] == Decimal("200.00")
    total = sum(mapping.values(), Decimal("0"))
    assert total == Decimal("1000.00")


def test_build_and_transfer_buckets(db_session):
    trip = _trip()
    db_session.add(trip)
    db_session.flush()

    buckets = budget_service.build_buckets_for_trip(
        db_session,
        trip,
        [
            ("Food & drinks", Decimal("100.00"), BucketCategory.FOOD),
            ("Shopping", Decimal("50.00"), BucketCategory.SHOPPING),
        ],
    )
    assert any(b.category == BucketCategory.FOOD for b in buckets)
    food = next(b for b in buckets if b.category == BucketCategory.FOOD)
    shopping = next(b for b in buckets if b.category == BucketCategory.SHOPPING)

    budget_service.transfer_between_buckets(
        db_session, trip=trip, from_id=shopping.id, to_id=food.id, amount=Decimal("20.00")
    )
    db_session.refresh(food)
    db_session.refresh(shopping)
    assert food.allocated == Decimal("120.00")
    assert shopping.allocated == Decimal("30.00")


def test_build_buckets_empty_when_no_spec(db_session):
    """No spec → no buckets created."""
    trip = _trip()
    db_session.add(trip)
    db_session.flush()

    buckets = budget_service.build_buckets_for_trip(db_session, trip)
    assert buckets == []


def test_transfer_rejects_overdraw(db_session):
    trip = _trip()
    db_session.add(trip)
    db_session.flush()
    buckets = budget_service.build_buckets_for_trip(
        db_session,
        trip,
        [
            ("Shopping", Decimal("50.00"), BucketCategory.SHOPPING),
            ("Food & drinks", Decimal("0.00"), BucketCategory.FOOD),
        ],
    )
    shopping = next(b for b in buckets if b.category == BucketCategory.SHOPPING)
    food = next(b for b in buckets if b.category == BucketCategory.FOOD)

    with pytest.raises(ValueError):
        budget_service.transfer_between_buckets(
            db_session,
            trip=trip,
            from_id=shopping.id,
            to_id=food.id,
            amount=shopping.allocated + Decimal("1000.00"),
        )
