"""Transaction categorisation — keyword-first, LLM fallback.

Keyword matching handles obvious cases fast and deterministically.
When the keyword pass returns OTHER (unknown merchant), we optionally
call Claude Haiku to infer the category from merchant name + description.
The LLM path is skipped when ANTHROPIC_API_KEY is not configured, so
the service degrades cleanly to keyword-only.
"""

from __future__ import annotations

import unicodedata

from ..models import BucketCategory


def _strip_accents(s: str) -> str:
    """Normalize accented characters so 'farmàcia' matches keyword 'farmacia'."""
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if unicodedata.category(c) != "Mn"
    )

# Ordered so more specific matches win (e.g., "hospital" → emergency
# before "other").
_KEYWORDS: list[tuple[BucketCategory, tuple[str, ...]]] = [
    (
        BucketCategory.FOOD,
        (
            "restaurant", "cafe", "café", "bar", "food", "lunch", "dinner",
            "breakfast", "mcdonald", "pizza", "starbucks", "eats", "grocery",
            "supermarket", "albert heijn", "carrefour", "mercado", "tapas",
            "gelato", "boqueria", "deli", "kitchen", "bistro",
        ),
    ),
    (
        BucketCategory.TRANSPORT,
        (
            "uber", "lyft", "taxi", "metro", "bus", "train", "ns ", "gvb",
            "ov-", "airline", "klm", "ryanair", "vueling", "iberia", "flight",
            "gas", "tmb", "cabify", "airport", "bolt ", "renfe",
        ),
    ),
    (
        BucketCategory.ACCOMMODATION,
        (
            "hotel", "airbnb", "hostel", "booking.com", "booking ", "marriott",
            "hilton", "ibis", "ac hotel", "nh ", "catalonia",
        ),
    ),
    (
        BucketCategory.ACTIVITIES,
        (
            "museum", "ticket", "tour", "experience", "excursion", "sagrada",
            "park guell", "flamenco", "stadium", "camp nou", "bike rental",
            "walking tour", "cinema", "concert",
        ),
    ),
    (
        BucketCategory.SHOPPING,
        (
            "zara", "h&m", "nike", "clothing", "mall", "el corte ingles",
            "custo", "boutique", "souvenir", "apple store",
        ),
    ),
    (
        BucketCategory.EMERGENCY,
        (
            "pharmacy", "farmacia", "hospital", "clinic", "doctor", "dentist",
            "emergency",
        ),
    ),
]

_CATEGORY_NAMES = {
    BucketCategory.FOOD: "food",
    BucketCategory.TRANSPORT: "transport",
    BucketCategory.ACCOMMODATION: "accommodation",
    BucketCategory.ACTIVITIES: "activities",
    BucketCategory.SHOPPING: "shopping",
    BucketCategory.EMERGENCY: "emergency",
    BucketCategory.OTHER: "other",
}

_VALID_CATEGORIES = set(_CATEGORY_NAMES.values())


def _keyword_match(haystack: str) -> BucketCategory | None:
    normalized = _strip_accents(haystack)
    for category, keywords in _KEYWORDS:
        if any(kw in normalized for kw in keywords):
            return category
    return None


def _llm_categorize(description: str | None, merchant: str | None) -> BucketCategory | None:
    """Ask Claude Haiku to categorise a transaction. Returns None on any failure."""
    try:
        import anthropic
        from ..config import get_settings
        settings = get_settings()
        if not settings.has_anthropic_credentials:
            return None
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key_value)
        prompt = (
            "You are classifying a bank transaction for a travel budget app.\n"
            "Pick the BEST matching category from this list:\n"
            "  food        — restaurants, cafes, bars, grocery stores, supermarkets, food delivery\n"
            "  transport   — flights, trains, buses, metro, taxis, Uber, bike rental, parking\n"
            "  accommodation — hotels, hostels, Airbnb, apartments\n"
            "  activities  — museums, tours, tickets, concerts, sports, excursions\n"
            "  shopping    — clothing, electronics, sports gear, souvenirs, department stores, markets\n"
            "  emergency   — pharmacies, hospitals, clinics, doctors\n"
            "  other       — ONLY use this if none of the above fits at all\n\n"
            f"Merchant: {merchant or 'unknown'}\n"
            f"Description: {description or 'unknown'}\n\n"
            "Reply with a single lowercase word. No explanation."
        )
        message = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=10,
            messages=[{"role": "user", "content": prompt}],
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
    """Keyword match only. Always returns a category."""
    haystack = " ".join(filter(None, [description, merchant])).lower()
    if not haystack:
        return BucketCategory.OTHER
    return _keyword_match(haystack) or BucketCategory.OTHER


def categorize_with_llm_fallback(
    description: str | None,
    merchant: str | None = None,
) -> tuple[BucketCategory, bool]:
    """Return (category, llm_used).

    Tries keyword match first. If that returns OTHER and Anthropic
    credentials are available, calls Haiku to infer the category.
    llm_used is True only when the LLM result is actually used.
    """
    haystack = " ".join(filter(None, [description, merchant])).lower()
    if not haystack:
        return BucketCategory.OTHER, False

    kw_result = _keyword_match(haystack)
    if kw_result is not None:
        return kw_result, False

    llm_result = _llm_categorize(description, merchant)
    if llm_result is not None:
        # LLM ran — always mark llm_categorized so the UI can show the toast,
        # even when the best answer is "other".
        return llm_result, True

    return BucketCategory.OTHER, False
