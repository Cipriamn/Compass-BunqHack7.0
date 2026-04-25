"""Transaction categorisation via Claude Haiku.

Claude is the sole categorisation engine — no keyword lists, no language
assumptions. Falls back to OTHER only when Anthropic credentials are absent.
"""

from __future__ import annotations

from ..models import BucketCategory

_VALID_CATEGORIES = {c.value for c in BucketCategory}

_PROMPT = """\
You are classifying a bank transaction for a travel budget app.
Choose the single best category from this list:

  food          — restaurants, cafes, bars, grocery stores, supermarkets, food delivery, bakeries
  transport     — flights, trains, buses, metro, taxis, ride-hailing, bike rental, parking, ferries
  accommodation — hotels, hostels, Airbnb, short-term rentals
  activities    — museums, tours, tickets, concerts, theme parks, sports, excursions, shows
  shopping      — clothing, electronics, sports gear, souvenirs, department stores, markets
  emergency     — pharmacies, hospitals, clinics, doctors, dentists
  other         — only if none of the above fits at all

Merchant: {merchant}
Description: {description}

Reply with one lowercase word. No explanation."""


def _call_claude(description: str | None, merchant: str | None) -> BucketCategory | None:
    """Call Claude Haiku to categorise. Returns None on any failure."""
    try:
        import anthropic
        from ..config import get_settings
        settings = get_settings()
        if not settings.has_anthropic_credentials:
            return None
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key_value)
        message = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=10,
            messages=[{
                "role": "user",
                "content": _PROMPT.format(
                    merchant=merchant or "unknown",
                    description=description or "unknown",
                ),
            }],
        )
        raw = message.content[0].text.strip().lower()
        if raw in _VALID_CATEGORIES:
            return BucketCategory(raw)
        return None
    except Exception:
        return None


def categorize(
    description: str | None,
    merchant: str | None = None,
) -> BucketCategory:
    """Categorise a transaction. Claude decides; OTHER is the last resort."""
    result = _call_claude(description, merchant)
    return result if result is not None else BucketCategory.OTHER


def categorize_tracked(
    description: str | None,
    merchant: str | None = None,
) -> tuple[BucketCategory, bool]:
    """Return (category, claude_was_used).

    claude_was_used is True whenever Claude ran and returned a valid category.
    False means credentials were missing or the call failed — category will be OTHER.
    """
    result = _call_claude(description, merchant)
    if result is not None:
        return result, True
    return BucketCategory.OTHER, False
