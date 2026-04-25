"""Coverage tests for registered tools that previously had no tests:

- record_preference
- update_trip_notes
- split_transaction
- unallocated_funds
- afford_check / simulate_spend with no buckets
- invalid-input handling for tool entry points

These don't try to be exhaustive — the goal is to lock in the
``{ok, data}`` / ``{ok, error_code, message, ...}`` envelope shape and
the basic happy-path side-effects, so mismatches in the registry-vs-tool
wiring surface immediately.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session, select

from app.agent import memory as mem
from app.agent.tool_registry import get_tool
from app.models import (
    AgentSession,
    Bucket,
    BucketCategory,
    SpendingStyle,
    Transaction,
    TransactionSource,
    Trip,
)
from app.services import budget_service
from app.tools import (
    budget_tools,
    transaction_tools,
    trip_tools,
)


@pytest.fixture
def trip_with_budget(db_session: Session) -> Trip:
    trip = Trip(
        name="Test",
        destination="Lisbon",
        total_budget=Decimal("1200.00"),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    db_session.add(trip)
    db_session.flush()
    db_session.add(AgentSession(trip_id=trip.id))
    db_session.flush()
    db_session.commit()
    return trip


def test_record_preference_appends_to_notes(trip_with_budget: Trip, db_session: Session):
    result = trip_tools.record_preference(
        trip_with_budget.id,
        category="food",
        preference="prefers local restaurants over chain",
        context="picked taberna over ribeira",
    )
    assert result["ok"] is True
    assert result["data"]["category"] == "food"

    db_session.expire_all()
    sess = db_session.exec(
        select(AgentSession).where(AgentSession.trip_id == trip_with_budget.id)
    ).first()
    assert sess is not None
    assert "## Preferences" in (sess.trip_notes or "")
    assert "local restaurants" in (sess.trip_notes or "")


def test_record_preference_rejects_empty_preference(trip_with_budget: Trip):
    result = trip_tools.record_preference(trip_with_budget.id, "food", "   ")
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_update_trip_notes_replaces_existing(trip_with_budget: Trip, db_session: Session):
    trip_tools.update_trip_notes(trip_with_budget.id, "First version")
    second = trip_tools.update_trip_notes(trip_with_budget.id, "Second version, fully replaced.")
    assert second["ok"] is True

    db_session.expire_all()
    sess = db_session.exec(
        select(AgentSession).where(AgentSession.trip_id == trip_with_budget.id)
    ).first()
    assert (sess.trip_notes or "") == "Second version, fully replaced."


def test_update_trip_notes_unknown_trip_returns_not_found():
    result = trip_tools.update_trip_notes(999_999, "ignored")
    assert result["ok"] is False
    assert result["error_code"] == "not_found"


def test_split_transaction_divides_share_equally(trip_with_budget: Trip, db_session: Session):
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("400.00"), BucketCategory.FOOD)],
    )
    tx = Transaction(
        trip_id=trip_with_budget.id,
        amount=Decimal("-90.00"),
        currency="EUR",
        category=BucketCategory.FOOD,
        source=TransactionSource.MANUAL,
        description="Dinner",
    )
    db_session.add(tx)
    db_session.flush()
    db_session.commit()

    result = transaction_tools.split_transaction(
        trip_with_budget.id, tx.id, ["partner", "alice"]
    )
    assert result["ok"] is True
    # 90 / 3 = 30
    db_session.expire_all()
    db_session.refresh(tx)
    assert tx.split_share == Decimal("30.00")
    assert tx.split_with == "partner, alice"


def test_split_transaction_rejects_positive_amount(trip_with_budget: Trip, db_session: Session):
    incoming = Transaction(
        trip_id=trip_with_budget.id,
        amount=Decimal("50.00"),
        currency="EUR",
        category=BucketCategory.OTHER,
        source=TransactionSource.MANUAL,
        description="refund",
    )
    db_session.add(incoming)
    db_session.flush()
    db_session.commit()

    result = transaction_tools.split_transaction(trip_with_budget.id, incoming.id, ["partner"])
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_split_transaction_unknown_id_returns_not_found(trip_with_budget: Trip):
    result = transaction_tools.split_transaction(trip_with_budget.id, 999_999, ["partner"])
    assert result["ok"] is False
    assert result["error_code"] == "not_found"


def test_unallocated_funds_with_no_buckets_returns_full_budget(trip_with_budget: Trip):
    result = transaction_tools.unallocated_funds(trip_with_budget.id)
    assert result["ok"] is True
    assert Decimal(str(result["data"]["unallocated"])) == Decimal("1200.00")
    assert Decimal(str(result["data"]["total_budget"])) == Decimal("1200.00")
    assert result["data"]["currency"] == "EUR"


def test_unallocated_funds_subtracts_allocated_amounts(
    trip_with_budget: Trip, db_session: Session
):
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [
            ("Food", Decimal("300.00"), BucketCategory.FOOD),
            ("Transport", Decimal("200.00"), BucketCategory.TRANSPORT),
        ],
    )
    db_session.commit()
    result = transaction_tools.unallocated_funds(trip_with_budget.id)
    # 1200 - 500 = 700 unallocated
    assert Decimal(str(result["data"]["unallocated"])) == Decimal("700.00")


def test_afford_check_rejects_zero_amount(trip_with_budget: Trip):
    result = transaction_tools.afford_check(trip_with_budget.id, 0)
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_afford_check_unknown_category_returns_validation_error(trip_with_budget: Trip):
    result = transaction_tools.afford_check(trip_with_budget.id, 50, category="not_a_real_cat")
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_afford_check_no_bucket_returns_null_remainder(
    trip_with_budget: Trip, db_session: Session
):
    """When there's no bucket for the category, the response must surface
    ``bucket: null`` and ``bucket_remaining_after: null`` instead of a
    misleading negative remainder. The verdict is then judged against the
    total remaining budget alone."""
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("400.00"), BucketCategory.FOOD)],
    )
    db_session.commit()
    # category=transport is not in the buckets list, but it is a valid
    # BucketCategory — so we hit the "no bucket for this category" branch.
    result = transaction_tools.afford_check(
        trip_with_budget.id, 50, category="transport"
    )
    assert result["ok"] is True
    data = result["data"]
    assert data["bucket"] is None
    assert data["bucket_remaining_after"] is None
    assert data["category"] == "transport"
    # 1200 total – 50 = 1150 still positive, so verdict is yes.
    assert data["can_afford"] is True
    assert "checked against total only" in data["reason"]


def test_afford_check_no_bucket_overspending_total_says_no(
    trip_with_budget: Trip, db_session: Session
):
    """The no-bucket branch still rejects spends that would exceed the
    total trip budget."""
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("400.00"), BucketCategory.FOOD)],
    )
    db_session.commit()
    # Trip budget is 1200; ask about a 5000 EUR transport spend.
    result = transaction_tools.afford_check(
        trip_with_budget.id, 5000, category="transport"
    )
    assert result["ok"] is True
    data = result["data"]
    assert data["bucket"] is None
    assert data["bucket_remaining_after"] is None
    assert data["can_afford"] is False
    assert "total trip budget" in data["reason"]


def test_afford_check_with_matching_bucket_returns_remainder(
    trip_with_budget: Trip, db_session: Session
):
    """With a matching bucket, ``bucket_remaining_after`` is a real number."""
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("400.00"), BucketCategory.FOOD)],
    )
    db_session.commit()
    result = transaction_tools.afford_check(trip_with_budget.id, 50, category="food")
    assert result["ok"] is True
    data = result["data"]
    assert data["bucket"] is not None
    assert data["bucket"]["name"] == "Food"
    assert data["bucket_remaining_after"] == 350.0  # 400 – 50
    assert data["can_afford"] is True


def test_simulate_spend_is_non_mutating(trip_with_budget: Trip, db_session: Session):
    """simulate_spend is an alias for afford_check and must never write."""
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("400.00"), BucketCategory.FOOD)],
    )
    db_session.commit()

    before = db_session.exec(
        select(Transaction).where(Transaction.trip_id == trip_with_budget.id)
    ).all()
    result = transaction_tools.simulate_spend(trip_with_budget.id, 30, category="food")
    after = db_session.exec(
        select(Transaction).where(Transaction.trip_id == trip_with_budget.id)
    ).all()
    assert result["ok"] is True
    assert len(before) == len(after) == 0


def test_add_planned_expense_rejects_negative_amount(trip_with_budget: Trip):
    result = transaction_tools.add_planned_expense(
        trip_with_budget.id, title="Refund?", amount=-50, category="other"
    )
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_add_planned_expense_rejects_unknown_category(trip_with_budget: Trip):
    result = transaction_tools.add_planned_expense(
        trip_with_budget.id, title="X", amount=20, category="purple"
    )
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_add_manual_transaction_unknown_bucket_name_lists_known_buckets(
    trip_with_budget: Trip, db_session: Session
):
    budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("300.00"), BucketCategory.FOOD)],
    )
    db_session.commit()
    result = transaction_tools.add_manual_transaction(
        trip_with_budget.id,
        amount=-12.50,
        bucket_name="Glamping",
    )
    assert result["ok"] is False
    assert result["error_code"] == "not_found"
    assert "Food" in result["message"]


def test_build_buckets_requires_total_budget_first(db_session: Session):
    trip = Trip(name="Bare", currency="EUR", spending_style=SpendingStyle.BALANCED)
    db_session.add(trip)
    db_session.flush()
    db_session.commit()
    result = budget_tools.build_buckets(trip.id, [{"name": "Food", "allocated": 100}])
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_move_between_buckets_rejects_zero_amount(trip_with_budget: Trip, db_session: Session):
    buckets = budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [
            ("Food", Decimal("300.00"), BucketCategory.FOOD),
            ("Transport", Decimal("200.00"), BucketCategory.TRANSPORT),
        ],
    )
    db_session.commit()
    food = next(b for b in buckets if b.category == BucketCategory.FOOD)
    transport = next(b for b in buckets if b.category == BucketCategory.TRANSPORT)
    result = budget_tools.move_between_buckets(trip_with_budget.id, food.id, transport.id, 0)
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_set_bucket_allocation_rejects_negative(trip_with_budget: Trip, db_session: Session):
    buckets = budget_service.build_buckets_for_trip(
        db_session,
        trip_with_budget,
        [("Food", Decimal("300.00"), BucketCategory.FOOD)],
    )
    db_session.commit()
    result = budget_tools.set_bucket_allocation(trip_with_budget.id, buckets[0].id, -50)
    assert result["ok"] is False
    assert result["error_code"] == "validation_error"


def test_every_registered_tool_with_unknown_trip_returns_not_found_envelope():
    """Smoke check: tools that take a trip_id must surface not_found cleanly
    rather than crashing or leaking the underlying SQLAlchemy error."""
    cases = [
        ("trip_set_destination", {"trip_id": 999_999, "destination": "X"}),
        ("trip_set_dates", {"trip_id": 999_999, "start_date": "2026-05-01", "end_date": "2026-05-02"}),
        ("trip_set_budget", {"trip_id": 999_999, "total_budget": 100}),
        ("trip_set_companions", {"trip_id": 999_999, "companions": 1}),
        ("trip_set_spending_style", {"trip_id": 999_999, "style": "balanced"}),
        ("trip_set_emergency_buffer", {"trip_id": 999_999, "percent": 10}),
        ("update_trip_notes", {"trip_id": 999_999, "notes": "x"}),
        ("record_preference", {"trip_id": 999_999, "category": "food", "preference": "x"}),
        ("add_planned_expense", {"trip_id": 999_999, "title": "X", "amount": 1}),
        ("add_manual_transaction", {"trip_id": 999_999, "amount": -1}),
        ("afford_check", {"trip_id": 999_999, "amount": 1}),
        ("simulate_spend", {"trip_id": 999_999, "amount": 1}),
        ("unallocated_funds", {"trip_id": 999_999}),
        ("build_buckets", {"trip_id": 999_999, "buckets": []}),
        ("delete_bucket", {"trip_id": 999_999, "bucket_id": 1}),
        ("split_transaction", {"trip_id": 999_999, "transaction_id": 1, "with_names": ["a"]}),
        ("suggest_redistribution", {"trip_id": 999_999}),
    ]
    for name, kwargs in cases:
        spec = get_tool(name)
        assert spec is not None, f"missing registered tool: {name}"
        result = spec.fn(**kwargs)
        assert isinstance(result, dict), f"{name}: tool returned non-dict"
        assert result.get("ok") is False, f"{name}: unexpected ok=True for fake trip"
        assert result.get("error_code") == "not_found", (
            f"{name}: expected not_found, got {result}"
        )
