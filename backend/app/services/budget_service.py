"""Build and rebalance budget buckets.

The bucket templates here are deliberately round-number heuristics a user
can understand at a glance. Real product would learn from past trips.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from sqlmodel import Session, select

from ..models import Bucket, BucketCategory, SpendingStyle, Trip
from ..schemas import BucketSummary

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

    # Resolve final names and build specs list.
    specs: list[tuple[str, Decimal, BucketCategory]] = []
    for cat in order:
        raw_name, alloc, count = merged[cat]
        name = CATEGORY_LABELS.get(cat, cat.value.title()) if count > 1 else raw_name
        specs.append((name, alloc, cat))

    # If allocations exceed the budget, scale them down proportionally.
    # Under-allocation is allowed (unallocated remainder is intentional).
    # Over-allocation creates phantom money, so we correct it.
    total_requested = sum(alloc for _, alloc, _ in specs)
    if total_requested > trip.total_budget:
        scale = trip.total_budget / total_requested
        scaled = [_round(alloc * scale) for _, alloc, _ in specs]
        # Absorb rounding drift into the largest non-emergency bucket.
        drift = trip.total_budget - sum(scaled)
        if drift != 0:
            largest_idx = max(
                range(len(specs)),
                key=lambda i: scaled[i] if specs[i][2] != BucketCategory.EMERGENCY else Decimal("0"),
            )
            scaled[largest_idx] = _round(scaled[largest_idx] + drift)
        specs = [(name, scaled[i], cat) for i, (name, _, cat) in enumerate(specs)]

    created: list[Bucket] = []
    for idx, (name, allocated, category) in enumerate(specs):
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


def delete_bucket(
    session: Session, *, trip: Trip, bucket_id: int
) -> Bucket:
    """Remove a bucket from ``trip``. Detaches transactions before deleting.

    Transactions that referenced this bucket keep their amount + category but
    have ``bucket_id`` cleared, so the spend stays in Recent transactions
    rather than being silently dropped.
    """
    from ..models import Transaction
    bucket = session.exec(
        select(Bucket).where(Bucket.id == bucket_id, Bucket.trip_id == trip.id)
    ).first()
    if bucket is None:
        raise ValueError("bucket not found on this trip")
    txs = session.exec(
        select(Transaction).where(Transaction.bucket_id == bucket.id)
    ).all()
    for tx in txs:
        tx.bucket_id = None
        session.add(tx)
    session.delete(bucket)
    session.flush()
    return bucket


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


# ---------------------------------------------------------------------------
# Smart redistribution
# ---------------------------------------------------------------------------

@dataclass
class RedistributionMove:
    from_bucket_id: int
    from_bucket_name: str
    to_bucket_id: int
    to_bucket_name: str
    amount: Decimal


@dataclass
class RedistributionPlan:
    needy_buckets: list[BucketSummary]
    proposed_moves: list[RedistributionMove]
    has_suggestions: bool


# Donor weight overrides by spending style.
# Lower weight = less likely to be tapped; 0.0 = never a donor.
_DONOR_WEIGHTS: dict[SpendingStyle, dict[BucketCategory, float]] = {
    SpendingStyle.BUDGET: {
        BucketCategory.FOOD: 0.3,
        BucketCategory.ACCOMMODATION: 0.3,
    },
    SpendingStyle.BALANCED: {},
    SpendingStyle.COMFORTABLE: {
        BucketCategory.SHOPPING: 1.5,
        BucketCategory.ACTIVITIES: 1.5,
    },
}

_MIN_MOVE = Decimal("5.00")
_DONOR_CAP_RATIO = Decimal("0.50")  # never take more than 50 % of a donor's remaining


def compute_redistribution_suggestions(
    session: Session,
    trip: Trip,
    low_bucket_id: int | None = None,
) -> RedistributionPlan:
    """Analyse bucket state and propose fund transfers to top up low buckets.

    Emergency bucket is always protected.  Donor selection and weighting
    respect the trip's spending_style.
    """
    from . import trip_service  # local import to avoid circular dependency

    dashboard = trip_service.build_dashboard(session, trip)
    summaries = dashboard.buckets

    # Identify needy buckets (≥ 80 % spent, non-zero allocation).
    needy = [
        s for s in summaries
        if s.bucket.allocated > 0
        and s.percent_spent >= 80
        and (low_bucket_id is None or s.bucket.id == low_bucket_id)
    ]

    if not needy:
        return RedistributionPlan(needy_buckets=[], proposed_moves=[], has_suggestions=False)

    # Identify donor buckets (< 50 % spent, not emergency, remaining > minimum).
    style = trip.spending_style
    weight_overrides = _DONOR_WEIGHTS.get(style, {})

    donors = [
        s for s in summaries
        if s.bucket.category != BucketCategory.EMERGENCY
        and s.percent_spent < 50
        and s.remaining > _MIN_MOVE
        and s.bucket.id not in {n.bucket.id for n in needy}
    ]

    if not donors:
        return RedistributionPlan(needy_buckets=needy, proposed_moves=[], has_suggestions=False)

    # Pre-compute weighted remaining for each donor.
    donor_weights = {
        s.bucket.id: s.remaining * Decimal(str(weight_overrides.get(s.bucket.category, 1.0)))
        for s in donors
    }
    total_weight = sum(donor_weights.values())

    moves: list[RedistributionMove] = []

    # Track how much we've already committed to take from each donor.
    committed: dict[int, Decimal] = {s.bucket.id: Decimal("0.00") for s in donors}

    for needy_summary in needy:
        # Top-up target: bring needy bucket back to 60 % spent.
        target_remaining = (needy_summary.bucket.allocated * Decimal("0.40")).quantize(_TWO_PLACES)
        needed = max(Decimal("0.00"), target_remaining - needy_summary.remaining)

        if needed < _MIN_MOVE:
            continue

        if total_weight == 0:
            break

        # Distribute `needed` proportionally across donors.
        for donor_summary in donors:
            did = donor_summary.bucket.id
            share = _round(needed * donor_weights[did] / total_weight)
            # Cap at 50 % of donor's remaining minus already committed.
            available = _round(donor_summary.remaining * _DONOR_CAP_RATIO) - committed[did]
            contribution = min(share, available)
            if contribution < _MIN_MOVE:
                continue
            committed[did] = committed[did] + contribution
            moves.append(RedistributionMove(
                from_bucket_id=did,
                from_bucket_name=donor_summary.bucket.name,
                to_bucket_id=needy_summary.bucket.id,
                to_bucket_name=needy_summary.bucket.name,
                amount=contribution,
            ))

    return RedistributionPlan(
        needy_buckets=needy,
        proposed_moves=moves,
        has_suggestions=bool(moves),
    )
