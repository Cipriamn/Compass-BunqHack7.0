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
    """Simulate a single bunq payment arriving right now.

    Mimics a real bunq webhook: picks a merchant from a mixed pool (some
    keyword-matchable, some deliberately ambiguous), runs the full
    categorization pipeline (keyword → LLM fallback), then links to the
    matching bucket. llm_categorized reflects whether Haiku was needed.
    """
    import uuid as _uuid

    # Flat pool of (merchant_name, low, high).
    # ~half are recognisable by keywords; the rest are realistic but
    # ambiguous so the LLM fallback actually gets exercised in demos.
    _POOL: list[tuple[str, float, float]] = [
        # keyword-matchable
        ("Tapas 24", 12, 48),
        ("Uber BCN", 8, 22),
        ("Sagrada Família Tickets", 26, 36),
        ("Zara Passeig de Gràcia", 25, 90),
        ("Farmàcia Clot", 12, 45),
        ("Hotel Arts Barcelona", 180, 300),
        ("Gelato Giovanni", 3, 9),
        ("Café de l'Acadèmia", 18, 55),
        ("TMB Metro", 2.40, 2.40),
        ("Museu Picasso", 12, 14),
        # ambiguous — need LLM
        ("Consum", 8, 35),           # Spanish supermarket
        ("Lidl Sant Antoni", 10, 40),
        ("Decathlon Glòries", 20, 90),
        ("Fnac Triangle", 15, 80),
        ("Bicing", 2, 6),            # Barcelona bike-share
        ("Tram T4", 2.40, 2.40),     # Barcelona tram
        ("Primark Portal de l'Àngel", 15, 70),
        ("Cortefiel", 20, 75),
        ("Veritas Bio", 10, 35),     # organic grocery
        ("Mercantic", 5, 40),        # antique market
        ("Punt de Trobada", 8, 25),  # local eatery
        ("CaixaBank ATM", 20, 100),
    ]

    rng = random.Random()
    merchant_name, low, high = rng.choice(_POOL)
    amount = Decimal(f"{rng.uniform(low, high):.2f}")

    # Let the categorization pipeline decide (keyword first, LLM fallback).
    category, llm_used = categorization_service.categorize_with_llm_fallback(
        merchant_name, merchant_name
    )

    buckets = session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all()
    if not buckets:
        raise ValueError("trip has no buckets — build buckets first")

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
        llm_categorized=llm_used,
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
    category, llm_used = categorization_service.categorize_with_llm_fallback(
        dto.description, dto.merchant_name
    )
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
        llm_categorized=llm_used,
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
) -> Transaction:
    llm_used = False
    if category is None:
        category, llm_used = categorization_service.categorize_with_llm_fallback(
            description, merchant
        )
    buckets = _bucket_index(session, trip.id)  # type: ignore[arg-type]
    bucket = buckets.get(category)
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
        llm_categorized=llm_used,
    )
    session.add(tx)
    session.flush()
    return tx


def recategorize_other_transactions(session: Session, trip: Trip) -> list[Transaction]:
    """Re-run categorization on every OTHER-category transaction for this trip.

    Runs keyword match first, then LLM fallback.  Updates category, bucket_id,
    and llm_categorized in place.  Returns only the transactions that changed.
    """
    txs = session.exec(
        select(Transaction).where(
            Transaction.trip_id == trip.id,
            Transaction.category == BucketCategory.OTHER,
        )
    ).all()
    if not txs:
        return []

    bucket_map: dict[BucketCategory, "Bucket"] = {}
    for b in session.exec(select(Bucket).where(Bucket.trip_id == trip.id)).all():
        if b.category not in bucket_map:
            bucket_map[b.category] = b

    changed: list[Transaction] = []
    for tx in txs:
        new_cat, llm_used = categorization_service.categorize_with_llm_fallback(
            tx.description, tx.merchant_name
        )
        if new_cat == BucketCategory.OTHER and not llm_used:
            continue
        tx.category = new_cat
        matched_bucket = bucket_map.get(new_cat) or bucket_map.get(BucketCategory.OTHER)
        tx.bucket_id = matched_bucket.id if matched_bucket else None
        tx.llm_categorized = llm_used
        session.add(tx)
        changed.append(tx)
    session.flush()
    return changed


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
