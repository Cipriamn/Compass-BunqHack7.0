"""Provision and reuse disposable bunq Sandbox business identities."""

from __future__ import annotations

import random
from datetime import datetime, timezone
from typing import Iterable

from sqlmodel import Session, select

from ..integrations import BunqClientProtocol
from ..models import BucketCategory, SandboxBusinessAccount

_DEFAULT_CATEGORY_MIX: list[BucketCategory] = [
    BucketCategory.FOOD,
    BucketCategory.FOOD,
    BucketCategory.TRANSPORT,
    BucketCategory.ACTIVITIES,
    BucketCategory.SHOPPING,
    BucketCategory.OTHER,
    BucketCategory.ACCOMMODATION,
]

_BUSINESS_NAMES: dict[BucketCategory, list[str]] = {
    BucketCategory.FOOD: [
        "Bodega Verde",
        "Cafe Aurora",
        "Pasta Lumen",
        "Market Table",
        "Noodle Corner",
        "Gelato North",
    ],
    BucketCategory.TRANSPORT: [
        "Metro Day Pass",
        "City Taxi Co",
        "Airport Shuttle",
        "Bike Dock Central",
        "Rail Express",
    ],
    BucketCategory.ACCOMMODATION: [
        "Hotel Meridian",
        "Canal Stay",
        "Harbor Rooms",
        "Studio Aparthotel",
    ],
    BucketCategory.ACTIVITIES: [
        "Museum Entry",
        "Walking Tour Desk",
        "Concert Hall Box Office",
        "Gallery Pass",
        "Stadium Visit",
    ],
    BucketCategory.SHOPPING: [
        "Travel Essentials",
        "Local Design Shop",
        "City Market Goods",
        "Bookstore Arcade",
    ],
    BucketCategory.EMERGENCY: [
        "Urgent Clinic",
        "Pharmacy Late",
        "Repair Counter",
    ],
    BucketCategory.OTHER: [
        "Corner Kiosk",
        "Luggage Locker",
        "Laundry Hub",
        "Post Counter",
    ],
}


def create_sandbox_businesses(
    session: Session,
    bunq: BunqClientProtocol,
    *,
    count: int = 12,
    categories: Iterable[BucketCategory] | None = None,
    seed: int | None = None,
    persist: bool = True,
) -> list[SandboxBusinessAccount]:
    """Create local merchant records backed by bunq Sandbox company users."""
    rng = random.Random(seed)
    requested = max(1, min(int(count), 100))
    explicit_categories = list(categories or [])
    category_pool = explicit_categories or _DEFAULT_CATEGORY_MIX
    seen_names = set(session.exec(select(SandboxBusinessAccount.display_name)).all())

    created: list[SandboxBusinessAccount] = []
    for index in range(requested):
        if explicit_categories:
            category = category_pool[index % len(category_pool)]
        else:
            category = rng.choice(category_pool)
        display_name = _next_business_name(category, rng, seen_names)
        dto = bunq.create_sandbox_business(display_name, category.value)
        record = SandboxBusinessAccount(
            display_name=dto.display_name,
            category=BucketCategory(dto.category),
            bunq_user_id=dto.bunq_user_id,
            bunq_monetary_account_id=dto.bunq_monetary_account_id,
            iban_masked=dto.iban_masked,
            api_key=dto.api_key,
            login_code=dto.login_code,
            status=dto.status,
            mode=dto.mode,
        )
        if persist:
            session.add(record)
        created.append(record)

    if persist:
        session.flush()
    return created


def list_sandbox_businesses(
    session: Session, category: BucketCategory | None = None
) -> list[SandboxBusinessAccount]:
    query = select(SandboxBusinessAccount).order_by(SandboxBusinessAccount.created_at.desc())
    if category is not None:
        query = query.where(SandboxBusinessAccount.category == category)
    return list(session.exec(query).all())


def businesses_by_category(
    session: Session,
) -> dict[BucketCategory, list[SandboxBusinessAccount]]:
    rows = session.exec(select(SandboxBusinessAccount)).all()
    grouped: dict[BucketCategory, list[SandboxBusinessAccount]] = {}
    for row in rows:
        grouped.setdefault(row.category, []).append(row)
    return grouped


def mark_used(
    session: Session,
    business: SandboxBusinessAccount,
    when: datetime | None = None,
) -> None:
    business.last_used_at = when or datetime.now(tz=timezone.utc)
    session.add(business)


def _next_business_name(
    category: BucketCategory, rng: random.Random, seen_names: set[str]
) -> str:
    names = _BUSINESS_NAMES.get(category) or _BUSINESS_NAMES[BucketCategory.OTHER]
    base = rng.choice(names)
    candidate = base
    suffix = 2
    while candidate in seen_names:
        candidate = f"{base} {suffix}"
        suffix += 1
    seen_names.add(candidate)
    return candidate
