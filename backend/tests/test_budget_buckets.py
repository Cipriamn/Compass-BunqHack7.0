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


def test_delete_bucket_detaches_transactions(db_session):
    """Deleting a bucket should detach its transactions, not nuke them."""
    from app.models import Transaction, TransactionSource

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
    food = next(b for b in buckets if b.category == BucketCategory.FOOD)

    tx = Transaction(
        trip_id=trip.id,
        bucket_id=food.id,
        amount=Decimal("-12.50"),
        currency="EUR",
        category=BucketCategory.FOOD,
        source=TransactionSource.MANUAL,
        description="Coffee",
    )
    db_session.add(tx)
    db_session.flush()

    deleted = budget_service.delete_bucket(db_session, trip=trip, bucket_id=food.id)
    assert deleted.name == "Food & drinks"

    db_session.refresh(tx)
    assert tx.bucket_id is None
    assert tx.amount == Decimal("-12.50")  # spend record survives


def test_delete_bucket_tool_strips_notes_mentions(db_session):
    from app.agent import memory as mem
    from app.tools import budget_tools

    trip = _trip()
    db_session.add(trip)
    db_session.flush()
    budget_service.build_buckets_for_trip(
        db_session,
        trip,
        [("Hotels", Decimal("400.00"), BucketCategory.ACCOMMODATION)],
    )
    db_session.commit()

    mem.save_notes(
        db_session,
        trip,
        "Trip to Lisbon. Budget €1000 — Hotels €400, Food €200.\nUser likes seafood.",
    )
    db_session.commit()

    result = budget_tools.delete_bucket(trip.id, bucket_name="Hotels")
    assert result["ok"] is True
    assert result["data"]["deleted_bucket_name"] == "Hotels"

    db_session.expire_all()
    brief = mem.build_brief(db_session, trip)
    assert all("hotels" not in (brief.trip_notes or "").lower() for _ in [0])
    assert "seafood" in (brief.trip_notes or "")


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
