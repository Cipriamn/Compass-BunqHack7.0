"""Build and rebalance budget buckets.

The bucket templates here are deliberately round-number heuristics a user
can understand at a glance. Real product would learn from past trips.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from sqlmodel import Session, select

from ..models import Bucket, BucketCategory, SpendingStyle, Trip

# Human labels for each category.
CATEGORY_LABELS: dict[BucketCategory, str] = {
    BucketCategory.FOOD: "Food & drinks",
    BucketCategory.TRANSPORT: "Transport",
    BucketCategory.ACCOMMODATION: "Accommodation",
    BucketCategory.ACTIVITIES: "Activities",
    BucketCategory.SHOPPING: "Shopping",
    BucketCategory.EMERGENCY: "Emergency buffer",
    BucketCategory.OTHER: "Other",
}

# Percent allocations by style. Values sum to 100.
STYLE_TEMPLATES: dict[SpendingStyle, dict[BucketCategory, int]] = {
    SpendingStyle.BUDGET: {
        BucketCategory.FOOD: 28,
        BucketCategory.TRANSPORT: 15,
        BucketCategory.ACCOMMODATION: 30,
        BucketCategory.ACTIVITIES: 10,
        BucketCategory.SHOPPING: 2,
        BucketCategory.EMERGENCY: 10,
        BucketCategory.OTHER: 5,
    },
    SpendingStyle.BALANCED: {
        BucketCategory.FOOD: 28,
        BucketCategory.TRANSPORT: 12,
        BucketCategory.ACCOMMODATION: 28,
        BucketCategory.ACTIVITIES: 12,
        BucketCategory.SHOPPING: 6,
        BucketCategory.EMERGENCY: 10,
        BucketCategory.OTHER: 4,
    },
    SpendingStyle.COMFORTABLE: {
        BucketCategory.FOOD: 25,
        BucketCategory.TRANSPORT: 10,
        BucketCategory.ACCOMMODATION: 32,
        BucketCategory.ACTIVITIES: 14,
        BucketCategory.SHOPPING: 8,
        BucketCategory.EMERGENCY: 7,
        BucketCategory.OTHER: 4,
    },
}


_TWO_PLACES = Decimal("0.01")


def _round(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def default_allocations_for(
    total: Decimal,
    style: SpendingStyle,
    emergency_buffer_pct: int | None = None,
) -> list[tuple[BucketCategory, Decimal]]:
    """Return (category, allocated) pairs summing to ``total``.

    When ``emergency_buffer_pct`` is supplied it overrides the template's
    emergency share; the difference is redistributed proportionally across
    the other buckets so the total still matches.
    """
    template = dict(STYLE_TEMPLATES[style])
    if emergency_buffer_pct is not None:
        desired = max(0, min(50, emergency_buffer_pct))
        other_keys = [k for k in template if k != BucketCategory.EMERGENCY]
        other_total = sum(template[k] for k in other_keys)
        remaining = max(0, 100 - desired)
        # rescale non-emergency categories to fit `remaining`
        scaled = {
            k: (template[k] / other_total) * remaining if other_total else 0
            for k in other_keys
        }
        template = {BucketCategory.EMERGENCY: desired, **{k: round(v) for k, v in scaled.items()}}
        # rounding drift — absorb into FOOD which is always the biggest.
        drift = 100 - sum(template.values())
        template[BucketCategory.FOOD] = template.get(BucketCategory.FOOD, 0) + drift

    results: list[tuple[BucketCategory, Decimal]] = []
    remaining_total = total
    keys = list(template.keys())
    for idx, cat in enumerate(keys):
        if idx == len(keys) - 1:
            # last bucket absorbs rounding so the sum is exact
            allocated = _round(remaining_total)
        else:
            allocated = _round(total * Decimal(template[cat]) / Decimal("100"))
            remaining_total -= allocated
        results.append((cat, max(Decimal("0.00"), allocated)))
    return results


def build_buckets_for_trip(
    session: Session,
    trip: Trip,
    buckets: Iterable[tuple[str, Decimal, BucketCategory]] | None = None,
) -> list[Bucket]:
    """Create (or replace) buckets for ``trip``.

    ``buckets`` is a sequence of ``(name, allocated, category)`` — only those
    buckets are created, in the order given. When None or empty no buckets are
    created; the agent or user adds them explicitly later.
    """
    if trip.total_budget is None:
        raise ValueError("trip.total_budget must be set before building buckets")

    existing = session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    for bucket in existing:
        session.delete(bucket)
    session.flush()

    if not buckets:
        return []

    # Merge multiple entries that share the same category into one bucket.
    # Single entry: keep the custom name. Merged entry: use canonical label.
    merged: dict[BucketCategory, tuple[str, Decimal, int]] = {}  # cat → (name, alloc, count)
    order: list[BucketCategory] = []
    for name, allocated, category in buckets:
        if category not in merged:
            merged[category] = (name, _round(allocated), 1)
            order.append(category)
        else:
            prev_name, prev_alloc, count = merged[category]
            merged[category] = (prev_name, _round(prev_alloc + allocated), count + 1)

    # Always guarantee an Other/Misc bucket so unclassified transactions
    # are tracked in the envelopes rather than silently dropped.
    if BucketCategory.OTHER not in merged:
        merged[BucketCategory.OTHER] = (CATEGORY_LABELS[BucketCategory.OTHER], Decimal("0.00"), 1)
        order.append(BucketCategory.OTHER)

    created: list[Bucket] = []
    for idx, category in enumerate(order):
        raw_name, allocated, count = merged[category]
        name = CATEGORY_LABELS.get(category, category.value.title()) if count > 1 else raw_name
        bucket = Bucket(
            trip_id=trip.id,  # type: ignore[arg-type]
            name=name,
            category=category,
            allocated=allocated,
            sort_order=idx,
        )
        session.add(bucket)
        created.append(bucket)
    session.flush()
    return created


def transfer_between_buckets(
    session: Session, *, trip: Trip, from_id: int, to_id: int, amount: Decimal
) -> tuple[Bucket, Bucket]:
    if amount <= 0:
        raise ValueError("transfer amount must be positive")
    buckets = {
        b.id: b
        for b in session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    }
    source = buckets.get(from_id)
    target = buckets.get(to_id)
    if source is None or target is None:
        raise ValueError("bucket not found on this trip")
    amount = _round(amount)
    if source.allocated < amount:
        raise ValueError(
            f"source bucket only has {source.allocated} allocated; cannot transfer {amount}"
        )
    source.allocated = _round(source.allocated - amount)
    target.allocated = _round(target.allocated + amount)
    session.add(source)
    session.add(target)
    session.flush()
    return source, target
