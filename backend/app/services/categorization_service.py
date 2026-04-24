"""Keyword-based transaction categoriser.

Dumb on purpose: for a hackathon prototype, a deterministic lookup gives
predictable demos and makes it easy to explain why a transaction landed
in a given bucket. Swap for an ML model later if accuracy matters.
"""

from __future__ import annotations

from ..models import BucketCategory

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


def categorize(description: str | None, merchant: str | None = None) -> BucketCategory:
    """Map a free-form description/merchant string to a ``BucketCategory``.

    Always returns a category — ``OTHER`` is the fall-through.
    """
    haystack = " ".join(filter(None, [description, merchant])).lower()
    if not haystack:
        return BucketCategory.OTHER
    for category, keywords in _KEYWORDS:
        if any(kw in haystack for kw in keywords):
            return category
    return BucketCategory.OTHER
