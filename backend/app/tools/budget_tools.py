"""Budget-bucket tools."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlmodel import select

from ..models import Bucket, BucketCategory
from ..services import budget_service
from ..schemas import BucketRead
from ._common import err, ok, open_session, require_trip, to_decimal


def build_buckets(trip_id: int, overrides: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build (or rebuild) default bucket allocations for a trip.

    ``overrides`` is a list of ``{category, allocated, name?}`` — unspecified
    categories get the template's default percentage.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        if trip.total_budget is None:
            return err("validation_error", "set total_budget before building buckets")
        parsed_overrides = None
        if overrides:
            parsed_overrides = []
            for entry in overrides:
                try:
                    category = BucketCategory(entry["category"])
                except (KeyError, ValueError):
                    return err("validation_error", f"unknown category: {entry.get('category')}")
                amount = to_decimal(entry.get("allocated"))
                if amount is None:
                    return err("validation_error", "allocated must be numeric")
                parsed_overrides.append((category, amount, entry.get("name")))
        buckets = budget_service.build_buckets_for_trip(session, trip, parsed_overrides)
        return ok(
            {
                "trip_id": trip.id,
                "buckets": [BucketRead.model_validate(b).model_dump(mode="json") for b in buckets],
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
