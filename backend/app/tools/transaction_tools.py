"""Transaction and planned-expense tools."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlmodel import select

from ..models import Bucket, BucketCategory, PlannedExpense, Transaction
from ..schemas import BucketRead, PlannedExpenseRead, TransactionRead
from ..services import (
    categorization_service,
    transaction_service,
    trip_service,
)
from ._common import err, ok, open_session, require_trip, to_decimal


def add_planned_expense(
    trip_id: int,
    title: str,
    amount: float | str,
    category: str = "other",
    currency: str = "EUR",
    is_paid: bool = False,
    note: str | None = None,
) -> dict[str, Any]:
    """Add a planned (future) expense to a trip."""
    value = to_decimal(amount)
    if value is None or value <= 0:
        return err("validation_error", "amount must be positive")
    try:
        cat = BucketCategory(category.lower())
    except ValueError:
        return err("validation_error", f"unknown category: {category}")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        expense = PlannedExpense(
            trip_id=trip.id,  # type: ignore[arg-type]
            title=title,
            amount=value.quantize(Decimal("0.01")),
            currency=currency.upper(),
            category=cat,
            is_paid=is_paid,
            note=note,
        )
        session.add(expense)
        session.flush()
        return ok({"planned_expense": PlannedExpenseRead.model_validate(expense).model_dump(mode="json")})


def add_manual_transaction(
    trip_id: int,
    amount: float | str,
    description: str | None = None,
    merchant: str | None = None,
    category: str | None = None,
    currency: str = "EUR",
    bucket_name: str | None = None,
) -> dict[str, Any]:
    """Record a manual transaction (positive = incoming, negative = outgoing).

    ``bucket_name`` is optional — when supplied, the transaction is pinned
    to the bucket whose name matches (exact, then case-insensitive
    substring). This is the reliable way to credit a paid expense to one
    of several buckets that share the same ``BucketCategory`` (e.g. a
    user with both "Flights to Tokyo" and "Airbnb Shibuya" both
    classified as ``other``). Without ``bucket_name`` the service layer
    falls back to a name-keyword + category match.
    """
    value = to_decimal(amount)
    if value is None:
        return err("validation_error", "amount must be numeric")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        cat: BucketCategory | None = None
        if category:
            try:
                cat = BucketCategory(category.lower())
            except ValueError:
                return err("validation_error", f"unknown category: {category}")

        bucket_id: int | None = None
        if bucket_name:
            needle = bucket_name.strip().lower()
            rows = session.exec(
                select(Bucket).where(Bucket.trip_id == trip.id)
            ).all()
            match = next((b for b in rows if b.name.lower() == needle), None)
            if match is None:
                match = next((b for b in rows if needle in b.name.lower()), None)
            if match is None:
                known = ", ".join(f'"{b.name}"' for b in rows)
                return err(
                    "not_found",
                    f"No bucket named '{bucket_name}'. Known: {known}.",
                )
            bucket_id = match.id

        tx = transaction_service.add_manual_transaction(
            session,
            trip,
            amount=value.quantize(Decimal("0.01")),
            currency=currency,
            description=description,
            merchant=merchant,
            category=cat,
            bucket_id=bucket_id,
        )
        return ok({"transaction": TransactionRead.model_validate(tx).model_dump(mode="json")})


def split_transaction(trip_id: int, transaction_id: int, with_names: list[str]) -> dict[str, Any]:
    """Record that a transaction is being split with others.

    Updates ``split_share`` on the transaction so the bucket roll-up only
    subtracts the caller's share.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        tx = session.exec(
            select(Transaction).where(
                Transaction.id == transaction_id, Transaction.trip_id == trip.id
            )
        ).first()
        if not tx:
            return err("not_found", f"transaction {transaction_id} not found")
        try:
            updated = transaction_service.split_transaction(session, tx, with_names)
        except ValueError as exc:
            return err("validation_error", str(exc))
        return ok({"transaction": TransactionRead.model_validate(updated).model_dump(mode="json")})


def afford_check(
    trip_id: int,
    amount: float | str,
    category: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Tell the user whether a hypothetical spend fits the budget.

    Returns ``can_afford``, ``reason``, the matched ``bucket`` (or ``None``
    when no bucket has been created for the inferred category — in that
    case ``bucket_remaining_after`` is also ``None`` so callers don't render
    a misleading negative remainder), the projected ``total_remaining_after``,
    and the trip's current ``unallocated`` pool (budget not yet assigned to
    any bucket — a buffer the user can pull from to top up a tight bucket).
    """
    value = to_decimal(amount)
    if value is None or value <= 0:
        return err("validation_error", "amount must be a positive number")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        cat: BucketCategory
        if category:
            try:
                cat = BucketCategory(category.lower())
            except ValueError:
                return err("validation_error", f"unknown category: {category}")
        else:
            cat = categorization_service.categorize(description, None)
        dashboard = trip_service.build_dashboard(session, trip)
        bucket_summary = next(
            (b for b in dashboard.buckets if b.bucket.category == cat),
            None,
        )
        projected_total = (dashboard.total_remaining - value).quantize(Decimal("0.01"))

        if bucket_summary is None:
            # No bucket exists for this category — judge against the total only.
            return ok(
                {
                    "can_afford": projected_total >= Decimal("0"),
                    "reason": (
                        "total trip budget would be exceeded"
                        if projected_total < 0
                        else f"no bucket for category {cat.value}; checked against total only"
                    ),
                    "category": cat.value,
                    "bucket": None,
                    "bucket_remaining_after": None,
                    "total_remaining_after": float(projected_total),
                    "unallocated": float(dashboard.unallocated),
                }
            )

        projected_bucket = (bucket_summary.remaining - value).quantize(Decimal("0.01"))
        if projected_bucket < 0:
            reason = (
                f"bucket {bucket_summary.bucket.name} would be over by "
                f"{abs(projected_bucket)}"
            )
        elif projected_total < 0:
            reason = "total trip budget would be exceeded"
        else:
            reason = "fits within bucket and total remaining"
        return ok(
            {
                "can_afford": projected_bucket >= Decimal("0") and projected_total >= Decimal("0"),
                "reason": reason,
                "category": cat.value,
                "bucket": BucketRead.model_validate(bucket_summary.bucket).model_dump(mode="json"),
                "bucket_remaining_after": float(projected_bucket),
                "total_remaining_after": float(projected_total),
                "unallocated": float(dashboard.unallocated),
            }
        )


def simulate_spend(
    trip_id: int, amount: float | str, category: str | None = None
) -> dict[str, Any]:
    """Show what the dashboard would look like after a hypothetical spend.

    Non-mutating — never writes to the DB.
    """
    return afford_check(trip_id, amount, category=category)


def unallocated_funds(trip_id: int) -> dict[str, Any]:
    """Return the trip's unallocated money — total budget not yet assigned to any bucket.

    This is the user's flexible buffer: money that has been earmarked for the
    trip but doesn't belong to a specific category yet. Recommend the user
    distribute it into buckets (or leave it as a safety cushion).
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        dashboard = trip_service.build_dashboard(session, trip)
        return ok(
            {
                "unallocated": float(dashboard.unallocated),
                "total_budget": float(trip.total_budget) if trip.total_budget is not None else None,
                "total_remaining": float(dashboard.total_remaining),
                "days_left": dashboard.days_left,
                "currency": trip.currency,
            }
        )
