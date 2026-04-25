"""Transaction ingest, categorisation, and bucket spend roll-up."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Iterable

from sqlmodel import Session, select

from ..integrations import BunqClientProtocol
from ..integrations.bunq_client import BunqIntegrationError, PaymentDTO
from ..models import (
    Bucket,
    BucketCategory,
    Trip,
    Transaction,
    TransactionSource,
)
from . import categorization_service, sandbox_business_service


def _bucket_index(session: Session, trip_id: int) -> dict[BucketCategory, Bucket]:
    rows = session.exec(select(Bucket).where(Bucket.trip_id == trip_id)).all()
    return {b.category: b for b in rows}


# Words that should never count as a bucket-name "hit" — they're either
# semantically empty or appear in too many descriptions to be useful for
# disambiguation.
_NAME_MATCH_STOPWORDS = {
    "the", "and", "for", "with", "from", "to", "of", "in", "on", "at",
    "trip", "buffer", "fund", "budget", "expenses", "expense", "general",
}


def _resolve_bucket_for_transaction(
    session: Session,
    trip_id: int,
    *,
    category: BucketCategory,
    description: str | None,
    merchant: str | None,
) -> Bucket | None:
    """Pick the best bucket to credit for a manual transaction.

    Under dynamic bucket creation the user can have multiple buckets with
    the same ``BucketCategory`` (e.g. two buckets both at ``OTHER`` named
    "Flights to Tokyo" and "Airbnb Shibuya"), or a bucket whose category
    doesn't match the transaction's category at all (e.g. a "Tour
    bookings" bucket at ``OTHER`` for a transaction tagged
    ``activities``). Pure category lookup leaves these transactions
    homeless. We try, in order:

    1. **Name-keyword match** — any meaningful word from a bucket's name
       appears in the description/merchant text. Prefer matches whose
       category also agrees with the transaction.
    2. **Same category** — first bucket whose category matches.
    3. **Fallback** — a bucket explicitly at ``OTHER`` (the catch-all).

    Returns ``None`` only if the trip has zero buckets.
    """
    rows = session.exec(select(Bucket).where(Bucket.trip_id == trip_id)).all()
    if not rows:
        return None

    text = " ".join(filter(None, [description, merchant])).lower()

    # 1. Name-keyword match
    if text:
        scored: list[tuple[int, Bucket]] = []
        for b in rows:
            words = [
                w.lower().rstrip("s,.")
                for w in b.name.split()
                if len(w) > 2 and w.lower() not in _NAME_MATCH_STOPWORDS
            ]
            score = sum(1 for w in words if w and w in text)
            if score > 0:
                scored.append((score, b))
        if scored:
            # Prefer matches whose category agrees, then by score, then by
            # bucket sort order for stability.
            scored.sort(
                key=lambda sb: (
                    -sb[0],
                    0 if sb[1].category == category else 1,
                    sb[1].sort_order,
                )
            )
            return scored[0][1]

    # 2. Plain category match
    same_cat = [b for b in rows if b.category == category]
    if same_cat:
        return same_cat[0]

    # 3. Fall back to the catch-all "other" bucket if one exists
    other = next((b for b in rows if b.category == BucketCategory.OTHER), None)
    return other


def spent_per_bucket(
    session: Session, trip: Trip
) -> dict[int, Decimal]:
    """Return total spent (positive) keyed by bucket ID.

    Transactions with a bucket_id are credited to that specific bucket.
    Transactions without a bucket_id fall back to the first bucket whose
    category matches, so same-category buckets (e.g. 'Flights' and
    'Local Transport', both transport) don't double-count each other.
    """
    buckets = session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    totals: dict[int, Decimal] = {b.id: Decimal("0.00") for b in buckets if b.id is not None}
    # Build category → first-matching bucket id for fallback.
    category_fallback: dict[BucketCategory, int] = {}
    for b in buckets:
        if b.id is not None and b.category not in category_fallback:
            category_fallback[b.category] = b.id

    txs = session.exec(select(Transaction).where(Transaction.trip_id == trip.id)).all()
    for tx in txs:
        if tx.amount >= 0:
            continue
        share = tx.split_share if tx.split_share is not None else -tx.amount
        bucket_id = tx.bucket_id or category_fallback.get(tx.category)
        if bucket_id is not None and bucket_id in totals:
            totals[bucket_id] = totals[bucket_id] + share
    return totals


def ingest_from_bunq(
    session: Session,
    trip: Trip,
    bunq: BunqClientProtocol,
    limit: int = 100,
) -> list[Transaction]:
    """Pull recent payments from bunq into this trip as transactions.

    Idempotent — payments are de-duplicated on ``bunq_payment_id``. Only
    outgoing payments are linked to a bucket; incoming ones land as-is.
    """
    if trip.bunq_account_id is None:
        raise ValueError("trip has no linked bunq_account_id")
    try:
        payments = bunq.list_payments(trip.bunq_account_id, limit=limit)
    except BunqIntegrationError:
        raise

    existing_ids = {
        tx.bunq_payment_id
        for tx in session.exec(
            select(Transaction).where(
                Transaction.trip_id == trip.id,
                Transaction.source == TransactionSource.BUNQ,
            )
        ).all()
    }
    buckets = _bucket_index(session, trip.id)  # type: ignore[arg-type]
    created: list[Transaction] = []
    for payment in payments:
        if payment.id in existing_ids:
            continue
        tx = _dto_to_transaction(
            payment,
            trip=trip,
            buckets=buckets,
            source=TransactionSource.BUNQ,
        )
        session.add(tx)
        created.append(tx)
    session.flush()
    return created


def simulate_one_incoming(session: Session, trip: Trip) -> Transaction:
    """Simulate a single bunq payment arriving right now."""
    import uuid as _uuid

    # (merchant_name, low, high, category)
    _POOL: list[tuple[str, float, float, BucketCategory]] = [
        ("Tapas 24", 12, 48, BucketCategory.FOOD),
        ("Café de l'Acadèmia", 18, 55, BucketCategory.FOOD),
        ("La Paradeta", 22, 60, BucketCategory.FOOD),
        ("Gelato Giovanni", 3, 9, BucketCategory.FOOD),
        ("Consum", 8, 35, BucketCategory.FOOD),
        ("Lidl Sant Antoni", 10, 40, BucketCategory.FOOD),
        ("Uber BCN", 8, 22, BucketCategory.TRANSPORT),
        ("TMB Metro", 2.40, 2.40, BucketCategory.TRANSPORT),
        ("Barcelona Taxi", 10, 30, BucketCategory.TRANSPORT),
        ("Bicing", 2, 6, BucketCategory.TRANSPORT),
        ("Sagrada Família Tickets", 26, 36, BucketCategory.ACTIVITIES),
        ("Museu Picasso", 12, 14, BucketCategory.ACTIVITIES),
        ("Park Güell", 10, 10, BucketCategory.ACTIVITIES),
        ("Flamenco Cordobes", 45, 75, BucketCategory.ACTIVITIES),
        ("Zara Passeig de Gràcia", 25, 90, BucketCategory.SHOPPING),
        ("Decathlon Glòries", 20, 90, BucketCategory.SHOPPING),
        ("Fnac Triangle", 15, 80, BucketCategory.SHOPPING),
        ("Farmàcia Clot", 12, 45, BucketCategory.EMERGENCY),
        # intentionally other — misc spend that doesn't fit a category
        ("CaixaBank ATM", 20, 100, BucketCategory.OTHER),
        ("Vodafone ES Roaming", 5, 15, BucketCategory.OTHER),
        ("Correos", 3, 8, BucketCategory.OTHER),
    ]

    rng = random.Random()
    merchant_name, low, high, category = rng.choice(_POOL)
    amount = Decimal(f"{rng.uniform(low, high):.2f}")

    buckets = session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    if not buckets:
        from . import budget_service
        buckets = budget_service.build_buckets_for_trip(
            session,
            trip,
            buckets=[
                (budget_service.CATEGORY_LABELS[cat], Decimal("0.00"), cat)
                for cat in budget_service.CATEGORY_LABELS
            ],
        )

    bucket_map: dict[BucketCategory, Bucket] = {}
    for b in buckets:
        if b.category not in bucket_map:
            bucket_map[b.category] = b

    bucket = bucket_map.get(category) or bucket_map.get(BucketCategory.OTHER)

    tx = Transaction(
        trip_id=trip.id,  # type: ignore[arg-type]
        bucket_id=bucket.id if bucket else None,
        amount=-amount,
        currency=trip.currency,
        description=merchant_name,
        merchant_name=merchant_name,
        occurred_at=datetime.now(tz=timezone.utc),
        category=category,
        source=TransactionSource.BUNQ,
        bunq_payment_id=-(abs(hash(_uuid.uuid4())) % (10 ** 9)),
        counterparty_iban_masked=f"NL{rng.randint(10,99)}BUNQ{rng.randint(1000,9999)}",
    )
    session.add(tx)
    session.flush()
    return tx


def simulate_transactions(
    session: Session,
    trip: Trip,
    count: int = 8,
    seed: int | None = None,
) -> list[Transaction]:
    """Generate plausible trip-time transactions without touching bunq.

    Handy for demos when the Sandbox account has no recent history for
    the date range of the trip.
    """
    rng = random.Random(seed)
    categories: list[BucketCategory] = [
        BucketCategory.FOOD,
        BucketCategory.FOOD,
        BucketCategory.TRANSPORT,
        BucketCategory.ACTIVITIES,
        BucketCategory.SHOPPING,
        BucketCategory.OTHER,
    ]
    merchants = {
        BucketCategory.FOOD: ["Tapas 24", "Cafe Blanca", "La Paradeta", "Gelato Giovanni"],
        BucketCategory.TRANSPORT: ["TMB Metro", "Uber BCN", "BCN Airport Bus"],
        BucketCategory.ACTIVITIES: [
            "Sagrada Familia Tickets", "Park Guell", "Flamenco Cordobes",
        ],
        BucketCategory.SHOPPING: ["Zara Passeig", "El Corte Ingles"],
        BucketCategory.OTHER: ["Farmacia Sants"],
        BucketCategory.ACCOMMODATION: ["Hotel Catalonia"],
        BucketCategory.EMERGENCY: ["Clinica Rapid"],
    }
    ranges = {
        BucketCategory.FOOD: (8, 45),
        BucketCategory.TRANSPORT: (2, 24),
        BucketCategory.ACTIVITIES: (10, 60),
        BucketCategory.SHOPPING: (20, 90),
        BucketCategory.OTHER: (4, 20),
        BucketCategory.ACCOMMODATION: (80, 180),
        BucketCategory.EMERGENCY: (15, 75),
    }

    buckets = _bucket_index(session, trip.id)  # type: ignore[arg-type]
    sandbox_businesses = sandbox_business_service.businesses_by_category(session)
    now = datetime.now(tz=timezone.utc)
    created: list[Transaction] = []
    for _ in range(max(1, min(count, 50))):
        category = rng.choice(categories)
        low, high = ranges[category]
        amount = Decimal(f"{rng.uniform(low, high):.2f}")
        business = None
        if sandbox_businesses.get(category):
            business = rng.choice(sandbox_businesses[category])
            merchant = business.display_name
        else:
            merchant = rng.choice(merchants[category])
        tx = Transaction(
            trip_id=trip.id,  # type: ignore[arg-type]
            bucket_id=buckets.get(category).id if buckets.get(category) else None,
            amount=-amount,
            currency=trip.currency,
            description=merchant,
            merchant_name=merchant,
            occurred_at=now - timedelta(hours=rng.randint(0, 72)),
            category=category,
            source=TransactionSource.SIMULATED,
            counterparty_iban_masked=business.iban_masked if business else None,
            note=(
                f"Sandbox business account #{business.id}"
                if business and business.id is not None
                else None
            ),
        )
        session.add(tx)
        if business:
            sandbox_business_service.mark_used(session, business, tx.occurred_at)
        created.append(tx)
    session.flush()
    return created


def _dto_to_transaction(
    dto: PaymentDTO,
    *,
    trip: Trip,
    buckets: dict[BucketCategory, Bucket],
    source: TransactionSource,
) -> Transaction:
    category = categorization_service.categorize(dto.description, dto.merchant_name)
    bucket = buckets.get(category)
    return Transaction(
        trip_id=trip.id,  # type: ignore[arg-type]
        bucket_id=bucket.id if bucket else None,
        amount=dto.amount,
        currency=dto.currency,
        description=dto.description,
        merchant_name=dto.merchant_name,
        occurred_at=dto.occurred_at,
        category=category,
        source=source,
        bunq_payment_id=dto.id if source == TransactionSource.BUNQ else None,
        counterparty_iban_masked=dto.counterparty_iban_masked,
    )


def add_manual_transaction(
    session: Session,
    trip: Trip,
    *,
    amount: Decimal,
    currency: str,
    description: str | None,
    merchant: str | None,
    occurred_at: datetime | None = None,
    category: BucketCategory | None = None,
    bucket_id: int | None = None,
) -> Transaction:
    if category is None:
        category = categorization_service.categorize(description, merchant)
    # Caller can pin the bucket explicitly (e.g. when the LLM passed a
    # bucket_name that resolved to an id); otherwise pick the best match.
    if bucket_id is not None:
        bucket = session.exec(
            select(Bucket).where(
                Bucket.id == bucket_id, Bucket.trip_id == trip.id
            )
        ).first()
    else:
        bucket = _resolve_bucket_for_transaction(
            session,
            trip.id,  # type: ignore[arg-type]
            category=category,
            description=description,
            merchant=merchant,
        )
    tx = Transaction(
        trip_id=trip.id,  # type: ignore[arg-type]
        bucket_id=bucket.id if bucket else None,
        amount=amount,
        currency=currency.upper(),
        description=description,
        merchant_name=merchant,
        occurred_at=occurred_at or datetime.now(tz=timezone.utc),
        category=category,
        source=TransactionSource.MANUAL,
    )
    session.add(tx)
    session.flush()
    return tx


def split_transaction(
    session: Session, tx: Transaction, with_names: Iterable[str]
) -> Transaction:
    names = [n.strip() for n in with_names if n and n.strip()]
    if not names:
        raise ValueError("split_with must contain at least one name")
    if tx.amount >= 0:
        raise ValueError("only outgoing (negative) transactions can be split")
    total = -tx.amount
    share = (total / Decimal(len(names) + 1)).quantize(Decimal("0.01"))
    tx.split_with = ", ".join(names)
    tx.split_share = share  # your share
    session.add(tx)
    session.flush()
    return tx
