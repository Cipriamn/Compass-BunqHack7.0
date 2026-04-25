"""Budget-bucket tools."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlmodel import select

from ..models import Bucket, BucketCategory
from ..services import budget_service
from ..schemas import BucketRead
from ._common import err, ok, open_session, require_trip, to_decimal

_CATEGORY_LABELS = {
    BucketCategory.FOOD: "Food & drinks",
    BucketCategory.TRANSPORT: "Transport",
    BucketCategory.ACCOMMODATION: "Accommodation",
    BucketCategory.ACTIVITIES: "Activities",
    BucketCategory.SHOPPING: "Shopping",
    BucketCategory.EMERGENCY: "Emergency buffer",
    BucketCategory.OTHER: "Other",
}


def build_buckets(trip_id: int, buckets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build (or replace) budget buckets for a trip.

    ``buckets`` is a list of ``{name, allocated, category?}``.
    ``name`` is the primary identifier (e.g. "Flights to Tokyo", "Airbnb").
    ``category`` is an optional coloring hint for the UI (defaults to "other").
    Only the specified buckets are created — no fixed set of seven.
    If ``name`` is absent the category's default label is used as the name.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        if trip.total_budget is None:
            return err("validation_error", "set total_budget before building buckets")
        parsed: list[tuple[str, Decimal, BucketCategory]] | None = None
        if buckets:
            parsed = []
            for entry in buckets:
                raw_cat = entry.get("category")
                try:
                    category = BucketCategory(raw_cat) if raw_cat else BucketCategory.OTHER
                except ValueError:
                    category = BucketCategory.OTHER
                amount = to_decimal(entry.get("allocated"))
                if amount is None:
                    return err("validation_error", "allocated must be numeric")
                name = (entry.get("name") or "").strip() or _CATEGORY_LABELS.get(category, category.value.title())
                parsed.append((name, amount, category))
        result = budget_service.build_buckets_for_trip(session, trip, parsed)
        return ok(
            {
                "trip_id": trip.id,
                "buckets": [BucketRead.model_validate(b).model_dump(mode="json") for b in result],
            }
        )


def move_between_buckets(
    trip_id: int, from_bucket_id: int, to_bucket_id: int, amount: float | str
) -> dict[str, Any]:
    """Transfer allocated funds between two buckets on the same trip."""
    value = to_decimal(amount)
    if value is None or value <= 0:
        return err("validation_error", "amount must be a positive number")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        try:
            source, target = budget_service.transfer_between_buckets(
                session, trip=trip, from_id=from_bucket_id, to_id=to_bucket_id, amount=value
            )
        except ValueError as exc:
            return err("validation_error", str(exc))
        return ok(
            {
                "from": BucketRead.model_validate(source).model_dump(mode="json"),
                "to": BucketRead.model_validate(target).model_dump(mode="json"),
            }
        )


def delete_bucket(
    trip_id: int,
    bucket_id: int | None = None,
    bucket_name: str | None = None,
) -> dict[str, Any]:
    """Remove a bucket from the trip.

    Identify the bucket by ``bucket_id`` or by ``bucket_name`` (exact match
    first, then case-insensitive substring). Transactions that referenced
    the bucket are detached (``bucket_id`` set to None) so the spend stays
    visible in Recent transactions.
    """
    if bucket_id is None and not bucket_name:
        return err("validation_error", "bucket_id or bucket_name is required")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        rows = session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
        bucket: Bucket | None = None
        if bucket_id is not None:
            bucket = next((b for b in rows if b.id == bucket_id), None)
        else:
            needle = (bucket_name or "").strip().lower()
            bucket = next((b for b in rows if b.name.lower() == needle), None)
            if bucket is None:
                bucket = next((b for b in rows if needle and needle in b.name.lower()), None)
            if bucket is None:
                bucket = next((b for b in rows if b.category.value == needle), None)
        if bucket is None:
            known = ", ".join(f'"{b.name}"' for b in rows) or "(no buckets)"
            return err(
                "not_found",
                f"bucket not found on trip {trip_id}. Known: {known}.",
            )
        deleted_name = bucket.name
        deleted_id = bucket.id
        try:
            budget_service.delete_bucket(session, trip=trip, bucket_id=bucket.id)
        except ValueError as exc:
            return err("not_found", str(exc))
        from ..agent import memory as mem
        mem.strip_bucket_from_notes(session, trip, deleted_name)
        return ok({
            "trip_id": trip.id,
            "deleted_bucket_id": deleted_id,
            "deleted_bucket_name": deleted_name,
        })


def set_bucket_allocation(trip_id: int, bucket_id: int, allocated: float | str) -> dict[str, Any]:
    """Override a single bucket's allocation."""
    value = to_decimal(allocated)
    if value is None or value < 0:
        return err("validation_error", "allocated must be a non-negative number")
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        bucket = session.exec(
            select(Bucket).where(Bucket.id == bucket_id, Bucket.trip_id == trip.id)
        ).first()
        if not bucket:
            return err("not_found", f"bucket {bucket_id} not found on trip {trip_id}")
        bucket.allocated = value.quantize(Decimal("0.01"))
        session.add(bucket)
        session.flush()
        return ok({"bucket": BucketRead.model_validate(bucket).model_dump(mode="json")})


def suggest_redistribution(
    trip_id: int, low_bucket_id: int | None = None
) -> dict[str, Any]:
    """Analyse budget buckets and propose fund transfers to top up low buckets.

    Non-mutating — returns a plan for user approval only.
    ``low_bucket_id`` optionally focuses the suggestion on one specific bucket.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        plan = budget_service.compute_redistribution_suggestions(
            session, trip, low_bucket_id=low_bucket_id
        )
        return ok({
            "has_suggestions": plan.has_suggestions,
            "needy": [
                {
                    "id": s.bucket.id,
                    "name": s.bucket.name,
                    "percent_spent": s.percent_spent,
                    "remaining": str(s.remaining),
                    "allocated": str(s.bucket.allocated),
                }
                for s in plan.needy_buckets
            ],
            "proposed_moves": [
                {
                    "from_bucket_id": m.from_bucket_id,
                    "from_bucket_name": m.from_bucket_name,
                    "to_bucket_id": m.to_bucket_id,
                    "to_bucket_name": m.to_bucket_name,
                    "amount": str(m.amount),
                }
                for m in plan.proposed_moves
            ],
        })
