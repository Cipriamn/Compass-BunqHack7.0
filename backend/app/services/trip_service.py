"""CRUD helpers for trips + dashboard aggregation."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable

from sqlmodel import Session, select

from ..models import (
    AgentMessage,
    AgentSession,
    Bucket,
    PlannedExpense,
    Transaction,
    Trip,
    TripStatus,
)
from ..schemas import (
    BucketRead,
    BucketSummary,
    PlannedExpenseRead,
    TransactionRead,
    TripDashboard,
    TripRead,
)
from . import transaction_service


def _touch(trip: Trip) -> None:
    trip.updated_at = datetime.now(tz=timezone.utc)


def create_trip(session: Session, **fields) -> Trip:
    trip = Trip(**fields)
    session.add(trip)
    session.flush()
    # Auto-create an agent session for each trip.
    session.add(AgentSession(trip_id=trip.id))  # type: ignore[arg-type]
    session.flush()
    return trip


def get_trip(session: Session, trip_id: int) -> Trip | None:
    return session.get(Trip, trip_id)


def list_trips(session: Session) -> list[Trip]:
    return list(session.exec(select(Trip).order_by(Trip.created_at.desc())).all())


def update_trip(session: Session, trip: Trip, updates: dict) -> Trip:
    for key, value in updates.items():
        if value is None:
            continue
        if hasattr(trip, key):
            setattr(trip, key, value)
    _touch(trip)
    session.add(trip)
    session.flush()
    return trip


def delete_trip(session: Session, trip: Trip) -> None:
    session.delete(trip)
    session.flush()


def days_left(trip: Trip, today: date | None = None) -> int | None:
    if trip.end_date is None:
        return None
    today = today or datetime.now(tz=timezone.utc).date()
    return max(0, (trip.end_date - today).days)


def daily_safe_spend(trip: Trip, total_remaining: Decimal, today: date | None = None) -> Decimal | None:
    days = days_left(trip, today)
    if days is None:
        return None
    if days == 0:
        return total_remaining
    return (total_remaining / Decimal(days)).quantize(Decimal("0.01"))


def build_dashboard(session: Session, trip: Trip, *, today: date | None = None) -> TripDashboard:
    buckets = session.exec(
        select(Bucket).where(Bucket.trip_id == trip.id).order_by(Bucket.sort_order)
    ).all()
    transactions = session.exec(
        select(Transaction)
        .where(Transaction.trip_id == trip.id)
        .order_by(Transaction.occurred_at.desc())
    ).all()
    planned = session.exec(
        select(PlannedExpense).where(PlannedExpense.trip_id == trip.id)
    ).all()

    spent_map = transaction_service.spent_per_bucket(session, trip)
    bucket_summaries: list[BucketSummary] = []
    for bucket in buckets:
        spent = spent_map.get(bucket.id, Decimal("0.00"))
        remaining = (bucket.allocated - spent).quantize(Decimal("0.01"))
        pct = float((spent / bucket.allocated * 100) if bucket.allocated > 0 else 0)
        bucket_summaries.append(
            BucketSummary(
                bucket=BucketRead.model_validate(bucket),
                spent=spent.quantize(Decimal("0.01")),
                remaining=remaining,
                percent_spent=round(pct, 1),
            )
        )

    total_spent = sum((s.spent for s in bucket_summaries), Decimal("0.00"))
    sum_allocated = sum((s.bucket.allocated for s in bucket_summaries), Decimal("0.00"))
    if trip.total_budget is not None:
        unallocated = (trip.total_budget - sum_allocated).quantize(Decimal("0.01"))
        # Spendable amount = what's left in allocated buckets + budget not yet assigned to any bucket.
        bucket_remaining = sum((s.remaining for s in bucket_summaries), Decimal("0.00"))
        total_remaining = (bucket_remaining + unallocated).quantize(Decimal("0.01"))
    else:
        total_remaining = sum((s.remaining for s in bucket_summaries), Decimal("0.00")).quantize(Decimal("0.01"))
        unallocated = Decimal("0.00")

    alerts = build_alerts(trip, bucket_summaries, total_remaining)

    return TripDashboard(
        trip=TripRead.model_validate(trip),
        total_spent=total_spent.quantize(Decimal("0.01")),
        total_remaining=total_remaining,
        unallocated=unallocated,
        days_left=days_left(trip, today),
        daily_safe_spend=daily_safe_spend(trip, total_remaining, today),
        buckets=bucket_summaries,
        recent_transactions=[TransactionRead.model_validate(t) for t in transactions[:20]],
        planned_expenses=[PlannedExpenseRead.model_validate(p) for p in planned],
        alerts=alerts,
    )


def build_alerts(
    trip: Trip, buckets: Iterable[BucketSummary], total_remaining: Decimal
) -> list[str]:
    alerts: list[str] = []
    if trip.total_budget is not None and total_remaining < 0:
        alerts.append(
            f"You are {abs(total_remaining)} {trip.currency} over your total trip budget."
        )
    for summary in buckets:
        if summary.bucket.allocated <= 0:
            continue
        if summary.percent_spent >= 100:
            alerts.append(
                f"Bucket '{summary.bucket.name}' is fully spent "
                f"({summary.spent}/{summary.bucket.allocated} {trip.currency})."
            )
        elif summary.percent_spent >= 80:
            alerts.append(
                f"Bucket '{summary.bucket.name}' is at {summary.percent_spent:.0f}% used."
            )
    return alerts


def get_or_create_session(session: Session, trip: Trip) -> AgentSession:
    existing = session.exec(
        select(AgentSession).where(AgentSession.trip_id == trip.id)
    ).first()
    if existing is not None:
        return existing
    s = AgentSession(trip_id=trip.id)  # type: ignore[arg-type]
    session.add(s)
    session.flush()
    return s


def list_messages(session: Session, trip: Trip) -> list[AgentMessage]:
    return list(
        session.exec(
            select(AgentMessage)
            .where(AgentMessage.trip_id == trip.id)
            .order_by(AgentMessage.created_at)
        ).all()
    )


def mark_status(session: Session, trip: Trip, status: TripStatus) -> Trip:
    trip.status = status
    _touch(trip)
    session.add(trip)
    session.flush()
    return trip
