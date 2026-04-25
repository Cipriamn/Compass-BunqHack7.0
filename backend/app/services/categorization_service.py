"""Transaction categorisation via Claude Haiku.

Claude is the sole categorisation engine.  It returns both a category and a
confidence flag.  When confident it assigns the specific category (toast shown
in UI).  When uncertain it returns OTHER so the transaction lands in the
Other/Misc envelope without a spurious notification.
"""

from __future__ import annotations

import json

from ..models import BucketCategory

_VALID_CATEGORIES = {c.value for c in BucketCategory}

_PROMPT = """\
You are classifying a bank transaction for a travel budget app.

Categories:
  food          — restaurants, cafes, bars, grocery stores, supermarkets, food delivery, bakeries
  transport     — flights, trains, buses, metro, taxis, ride-hailing, bike rental, parking, ferries
  accommodation — hotels, hostels, Airbnb, short-term rentals
  activities    — museums, tours, tickets, concerts, theme parks, sports, excursions, shows
  shopping      — clothing, electronics, sports gear, souvenirs, department stores, markets
  emergency     — pharmacies, hospitals, clinics, doctors, dentists
  other         — anything you cannot classify with reasonable confidence

Merchant: {merchant}
Description: {description}

Reply with JSON only, no explanation:
{{"category": "<one of the categories above>", "confident": <true or false>}}

Set confident=true only when you are reasonably sure. When in doubt use \
category "other" and confident=false."""


def _call_claude(
    description: str | None,
    merchant: str | None,
) -> tuple[BucketCategory, bool] | None:
    """Ask Claude Haiku to classify the transaction.

    Returns (category, confident) or None on failure / missing credentials.
    """
    try:
        import anthropic
        from ..config import get_settings
        settings = get_settings()
        if not settings.has_anthropic_credentials:
            return None
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key_value)
        message = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=40,
            messages=[{
                "role": "user",
                "content": _PROMPT.format(
                    merchant=merchant or "unknown",
                    description=description or "unknown",
                ),
            }],
        )
        raw = message.content[0].text.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw)
        category_str = str(parsed.get("category", "other")).strip().lower()
        confident = bool(parsed.get("confident", False))
        if category_str not in _VALID_CATEGORIES:
            return BucketCategory.OTHER, False
        return BucketCategory(category_str), confident
    except Exception:
        return None


def categorize(
    description: str | None,
    merchant: str | None = None,
) -> BucketCategory:
    """Return a category. Claude decides; OTHER is the last resort."""
    result = _call_claude(description, merchant)
    return result[0] if result is not None else BucketCategory.OTHER


def categorize_tracked(
    description: str | None,
    merchant: str | None = None,
) -> tuple[BucketCategory, bool]:
    """Return (category, show_toast).

    show_toast is True only when Claude was confident about a specific
    (non-other) category — this is what drives the llm_categorized flag
    and the UI notification.  When Claude is uncertain the transaction
    lands in OTHER with show_toast=False.
    """
    result = _call_claude(description, merchant)
    if result is None:
        return BucketCategory.OTHER, False
    category, confident = result
    # Only surface the toast when Claude is confident AND picked something useful.
    show_toast = confident and category != BucketCategory.OTHER
    return category, show_toast
