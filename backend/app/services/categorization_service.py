"""Keyword-based transaction categoriser."""

from __future__ import annotations

import unicodedata

from ..models import BucketCategory


def _normalize(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if unicodedata.category(c) != "Mn"
    ).lower()


_KEYWORDS: list[tuple[BucketCategory, tuple[str, ...]]] = [
    (BucketCategory.FOOD, (
        "restaurant", "cafe", "bar", "food", "lunch", "dinner", "breakfast",
        "mcdonald", "pizza", "starbucks", "eats", "grocery", "supermarket",
        "tapas", "gelato", "boqueria", "deli", "kitchen", "bistro",
        "ristorante", "trattoria", "bodega", "consum", "lidl", "spar", "aldi",
        "mercadona", "bakery", "bakeri",
    )),
    (BucketCategory.TRANSPORT, (
        "uber", "lyft", "taxi", "metro", "bus", "train", "ns ", "gvb", "ov-",
        "airline", "klm", "ryanair", "vueling", "iberia", "flight", "tmb",
        "cabify", "airport", "bolt ", "renfe", "tram", "bicing", "rodalies",
        "aeroport", "aeropuerto",
    )),
    (BucketCategory.ACCOMMODATION, (
        "hotel", "airbnb", "hostel", "booking", "marriott", "hilton", "ibis",
        "pension", "alberg",
    )),
    (BucketCategory.ACTIVITIES, (
        "museum", "museu", "museo", "ticket", "tour", "experience", "excursion",
        "sagrada", "park guell", "flamenco", "stadium", "camp nou",
        "bike rental", "cinema", "concert", "teatre", "teatro", "galeria",
        "aquarium", "zoo",
    )),
    (BucketCategory.SHOPPING, (
        "zara", "h&m", "nike", "clothing", "mall", "el corte ingles",
        "boutique", "souvenir", "apple store", "decathlon", "fnac",
        "primark", "mango", "cortefiel", "mediamarkt", "ikea",
    )),
    (BucketCategory.EMERGENCY, (
        "pharmacy", "farmacia", "hospital", "clinic", "doctor", "dentist",
        "emergency", "urgencias", "urgencies",
    )),
]


def categorize(
    description: str | None,
    merchant: str | None = None,
) -> BucketCategory:
    haystack = _normalize(" ".join(filter(None, [description, merchant])))
    if not haystack:
        return BucketCategory.OTHER
    for category, keywords in _KEYWORDS:
        if any(kw in haystack for kw in keywords):
            return category
    return BucketCategory.OTHER
