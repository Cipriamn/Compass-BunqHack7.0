"""Tests for merchant categorisation + bucket spend roll-up + bunq sync."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.models import BucketCategory, SpendingStyle, Trip
from app.services import budget_service, categorization_service, transaction_service


def test_categorize_returns_bucket_category():
    # Without credentials Claude is unavailable; the service must still return
    # a valid BucketCategory (OTHER) rather than raising.
    result = categorization_service.categorize("Some merchant", None)
    assert isinstance(result, BucketCategory)


def test_categorize_tracked_returns_tuple():
    category, used = categorization_service.categorize_tracked("Some merchant", None)
    assert isinstance(category, BucketCategory)
    assert isinstance(used, bool)


def _setup_trip_with_buckets(session, budget: str = "1000.00") -> Trip:
    trip = Trip(
        name="Barcelona",
        destination="Barcelona",
        total_budget=Decimal(budget),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    session.add(trip)
    session.flush()
    budget_service.build_buckets_for_trip(
        session,
        trip,
        buckets=[
            ("Food", Decimal("0.00"), BucketCategory.FOOD),
            ("Transport", Decimal("0.00"), BucketCategory.TRANSPORT),
            ("Other", Decimal("0.00"), BucketCategory.OTHER),
        ],
    )
    return trip


def _bucket_id(session, trip, category: BucketCategory) -> int:
    from sqlmodel import select as sq_select
    from app.models import Bucket
    b = session.exec(
        sq_select(Bucket).where(Bucket.trip_id == trip.id, Bucket.category == category)
    ).first()
    assert b is not None, f"no {category} bucket for trip {trip.id}"
    return b.id  # type: ignore[return-value]


def test_add_manual_transaction_deducts_from_bucket(db_session):
    trip = _setup_trip_with_buckets(db_session)
    # Pass category explicitly so the test doesn't depend on Claude being available.
    transaction_service.add_manual_transaction(
        db_session,
        trip,
        amount=Decimal("-25.00"),
        currency="EUR",
        description="Dinner at Tapas 24",
        merchant="Tapas 24",
        occurred_at=datetime.now(tz=timezone.utc),
        category=BucketCategory.FOOD,
    )
    totals = transaction_service.spent_per_bucket(db_session, trip)
    food_id = _bucket_id(db_session, trip, BucketCategory.FOOD)
    other_id = _bucket_id(db_session, trip, BucketCategory.OTHER)
    assert totals[food_id] == Decimal("25.00")
    assert totals[other_id] == Decimal("0.00")


def test_split_transaction_reduces_share(db_session):
    trip = _setup_trip_with_buckets(db_session)
    tx = transaction_service.add_manual_transaction(
        db_session,
        trip,
        amount=Decimal("-60.00"),
        currency="EUR",
        description="Dinner split",
        merchant="Tapas 24",
        category=BucketCategory.FOOD,
    )
    transaction_service.split_transaction(db_session, tx, ["Alex", "Sam"])
    totals = transaction_service.spent_per_bucket(db_session, trip)
    food_id = _bucket_id(db_session, trip, BucketCategory.FOOD)
    # 60 / 3 = 20 each → user's share = 20
    assert totals[food_id] == Decimal("20.00")


def test_simulate_transactions_respect_seed(db_session):
    trip = _setup_trip_with_buckets(db_session)
    a = transaction_service.simulate_transactions(db_session, trip, count=5, seed=1)
    b = transaction_service.simulate_transactions(db_session, trip, count=5, seed=1)
    # Same seed → same amounts + merchants (different ids since two sets persisted)
    assert [x.amount for x in a] == [x.amount for x in b]
    assert [x.merchant_name for x in a] == [x.merchant_name for x in b]


def test_sync_from_mock_bunq_populates_transactions(db_session):
    from app.integrations.bunq_mock_client import BunqMockClient

    trip = _setup_trip_with_buckets(db_session)
    trip.bunq_account_id = 1001
    db_session.add(trip)
    db_session.flush()

    created = transaction_service.ingest_from_bunq(
        db_session, trip, BunqMockClient(), limit=50
    )
    assert len(created) >= 5
    # Idempotent second call inserts nothing.
    created_again = transaction_service.ingest_from_bunq(
        db_session, trip, BunqMockClient(), limit=50
    )
    assert created_again == []
