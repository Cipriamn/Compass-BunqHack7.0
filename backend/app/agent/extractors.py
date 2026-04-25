"""Regex-based extractors used by the rule-based agent and upload parser.

Each function returns ``None`` when nothing confident could be extracted,
so callers can decide whether to update state or not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..models import BucketCategory, SpendingStyle


# Month names (English only for the hackathon — plenty for demos).
_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


_AMOUNT_RE = re.compile(
    r"""
    (?P<currency1>€|\$|£|usd|eur|gbp)?\s?               # optional prefix symbol
    (?P<value>
        \d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?           # thousand-separated form (1,200 / 1.200,00)
        |
        \d+(?:[.,]\d{1,2})?                             # plain integer or decimal
    )
    \s?(?P<currency2>€|\$|£|usd|eur|gbp|euros?|dollars?)?   # optional suffix token
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Matches "N [currency?] to/for/on [word]" — signals a per-category allocation.
# Used to sum multiple category amounts into a total budget.
_ALLOC_RE = re.compile(
    r"""
    (?:€|\$|£)?                                          # optional prefix symbol
    (?P<value>\d+(?:[.,]\d+)?)                           # numeric amount
    \s*(?:€|\$|£|usd|eur|gbp|euros?|dollars?)?          # optional suffix currency
    \s+(?:to|for|on)\s+\w+                              # "to hotels", "for food", etc.
    """,
    re.IGNORECASE | re.VERBOSE,
)

_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")
_RANGE_SLASH_RE = re.compile(
    r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\s*(?:to|-|–)\s*"
    r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b",
    re.IGNORECASE,
)
_MONTH_RANGE_RE = re.compile(
    r"\b(" + "|".join(_MONTHS.keys()) + r")\s+(\d{1,2})"
    r"\s*(?:[-–]|to|through)\s*(\d{1,2})\b",
    re.IGNORECASE,
)
_FULL_MONTH_RANGE_RE = re.compile(
    r"\b(" + "|".join(_MONTHS.keys()) + r")\s+(\d{1,2})"
    r"\s*(?:[-–]|to|through|until)\s*(" + "|".join(_MONTHS.keys()) + r")\s+(\d{1,2})"
    r"(?:,\s*(\d{4}))?\b",
    re.IGNORECASE,
)
# "starts/start/beginning dec 21 ... ends/end/ending dec 31"
_STARTS_ENDS_RE = re.compile(
    r"\bstart(?:s|ing)?\s+(" + "|".join(_MONTHS.keys()) + r")\s+(\d{1,2})"
    r"(?:,?\s*\d{4})?"
    r".*?"
    r"\bend(?:s|ing)?\s+(" + "|".join(_MONTHS.keys()) + r")\s+(\d{1,2})"
    r"(?:,?\s*(\d{4}))?",
    re.IGNORECASE | re.DOTALL,
)

_SPENDING_STYLE: list[tuple[SpendingStyle, tuple[str, ...]]] = [
    # Check the less-ambiguous styles first. "budget" matches the word
    # "budget" only when it's actually a style cue (e.g. "budget style",
    # "budget trip") so we don't false-fire on "total budget 1200 EUR".
    (SpendingStyle.BALANCED, (r"\bbalanced\b", r"\bmoderate\b")),
    (SpendingStyle.COMFORTABLE, (
        r"\bcomfortable\b", r"\bcomfort\b", r"\bluxury\b", r"\bpremium\b",
        r"\bsplurge\b", r"\bfancy\b",
    )),
    (SpendingStyle.BUDGET, (
        r"\bbudget(?=\s+(?:style|trip|travel|mode))",
        r"\bcheap(?:ly)?\b", r"\bbackpack\w*\b", r"\bshoestring\b",
        r"\bfrugal\b",
    )),
]


_CURRENCY_NORMALISE = {
    "€": "EUR", "$": "USD", "£": "GBP",
    "eur": "EUR", "usd": "USD", "gbp": "GBP",
    "euro": "EUR", "euros": "EUR",
}

_LINE_ITEM_RE = re.compile(
    r"^\s*(?P<label>[^:\n]{2,80}):\s*(?P<tail>.+?)\s*$",
    re.IGNORECASE,
)

_RECEIPT_MARKERS = (
    "total a pagar",
    "subtotal",
    "iva",
    "receipt",
    "tax",
    "visa",
    "mastercard",
    "thank you",
)

_RECEIPT_MARKER_PATTERNS = [
    re.compile(r"\btotal a pagar\b", re.IGNORECASE),
    re.compile(r"\bsubtotal\b", re.IGNORECASE),
    re.compile(r"\biva\b", re.IGNORECASE),
    re.compile(r"\breceipt\b", re.IGNORECASE),
    re.compile(r"\btax\b", re.IGNORECASE),
    re.compile(r"\bvisa\b", re.IGNORECASE),
    re.compile(r"\bmastercard\b", re.IGNORECASE),
    re.compile(r"\bthank you\b", re.IGNORECASE),
]

_CATEGORY_KEYWORDS: list[tuple[BucketCategory, tuple[str, ...]]] = [
    (
        BucketCategory.FOOD,
        ("food", "drink", "drinks", "restaurant", "dinner", "lunch", "breakfast", "tapas"),
    ),
    (
        BucketCategory.TRANSPORT,
        ("transport", "flight", "flights", "train", "taxi", "uber", "metro", "bus"),
    ),
    (
        BucketCategory.ACCOMMODATION,
        ("hotel", "accommodation", "stay", "airbnb", "hostel", "lodging"),
    ),
    (
        BucketCategory.ACTIVITIES,
        ("activities", "activity", "tickets", "ticket", "museum", "tour", "experience"),
    ),
    (
        BucketCategory.SHOPPING,
        ("shopping", "extras", "souvenir", "retail"),
    ),
    (
        BucketCategory.EMERGENCY,
        ("emergency", "reserve", "buffer"),
    ),
    (
        BucketCategory.OTHER,
        ("other", "misc", "miscellaneous"),
    ),
]


@dataclass
class ExtractedFacts:
    destination: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    total_budget: Decimal | None = None
    currency: str | None = None
    companions: int | None = None
    companions_note: str | None = None
    spending_style: SpendingStyle | None = None
    emergency_buffer_pct: int | None = None
    bucket_allocations_hint: list[dict[str, Any]] | None = None
    paid_transaction_hints: list[dict[str, Any]] | None = None
    planned_expense_hint: dict[str, Any] | None = None
    paid_expense_hint: dict[str, Any] | None = None


def extract_from_text(text: str, *, today: date | None = None) -> ExtractedFacts:
    facts = ExtractedFacts()
    if not text:
        return facts
    today = today or date.today()
    lowered = text.lower()

    facts.destination = _extract_destination(text)
    start, end = _extract_date_range(text, today=today)
    if start:
        facts.start_date = start
    if end:
        facts.end_date = end
    budget, currency = _extract_budget(text)
    if budget is not None:
        facts.total_budget = budget
    if currency:
        facts.currency = currency
    companions, note = _extract_companions(text)
    if companions is not None:
        facts.companions = companions
        facts.companions_note = note
    facts.spending_style = _extract_spending_style(lowered)
    facts.emergency_buffer_pct = _extract_emergency_buffer(lowered)
    facts.bucket_allocations_hint = _extract_bucket_allocations(text)
    facts.paid_transaction_hints = _extract_paid_line_items(text)
    facts.paid_expense_hint = _extract_paid_expense(
        text, bucket_allocations_hint=facts.bucket_allocations_hint
    )
    facts.planned_expense_hint = _extract_planned_expense(
        text, bucket_allocations_hint=facts.bucket_allocations_hint
    )
    return facts


# ---------------------------------------------------------------------------
# Individual extractors
# ---------------------------------------------------------------------------


# Words that must not be absorbed into a multi-word destination phrase.
# Without this guard "going to Lisbon from May 2" matches the place phrase
# as "Lisbon From May" (each word looks like a capitalised place to the
# regex). Stop-words are kept lowercase here because the destination
# patterns are compiled with re.IGNORECASE.
_PLACE_STOP = (
    r"(?:from|to|with|and|on|at|for|by|till|until|of|in|or|the|via|near|"
    r"between|after|before)"
)
_PLACE_WORD = r"(?!" + _PLACE_STOP + r"\b)[A-Za-zÀ-ſ][A-Za-zÀ-ſ]+"
_PLACE_PHRASE = r"(?:" + _PLACE_WORD + r")(?:[ \t]+" + _PLACE_WORD + r"){0,3}"

_DEST_PATTERNS = [
    # "going to", "trip to", "fly to", "wanna go to", etc. — case-insensitive
    re.compile(
        r"\b(?:to|in|visit(?:ing)?|going\s+to|headed\s+to|heading\s+to|flying\s+to"
        r"|trip\s+to|travel(?:ling)?\s+to|wanna\s+go\s+to|want\s+to\s+go\s+to"
        r"|go\s+on\s+a\s+trip\s+to|a\s+trip\s+to)"
        r"\s+(" + _PLACE_PHRASE + r")",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bdestination[:\s-]+(" + _PLACE_PHRASE + r")",
        re.IGNORECASE,
    ),
    # Itinerary arrow: "Amsterdam -> Barcelona", "AMS → BCN", etc.
    re.compile(r"(?:->|→|—>)\s*(" + _PLACE_PHRASE + r")"),
    # Travel nouns immediately followed by a place: "flight Barcelona",
    # "hotel Barcelona", "boarding pass Barcelona".
    re.compile(
        r"\b(?:flight|hotel|booking|boarding|itinerary|airbnb|airport|stay(?:ing)?)"
        r"\s+(?:to\s+|in\s+|at\s+)?(" + _PLACE_PHRASE + r")",
        re.IGNORECASE,
    ),
]

# Single-word or short bare place-name response (used as a fallback when
# the agent has already asked "Where are you going?").
_BARE_PLACE_RE = re.compile(
    r"^\s*([A-Z][A-Za-zÀ-ſ]+(?:[ \t]+[A-Z][A-Za-zÀ-ſ]+){0,2})\s*[.!]?\s*$"
)


def _extract_destination(text: str) -> str | None:
    for pattern in _DEST_PATTERNS:
        match = pattern.search(text)
        if match:
            cand = match.group(1).strip().rstrip(".,;").title()
            # Skip obvious false positives like months/days.
            if cand.lower() in _MONTHS:
                continue
            return cand
    return None


def _extract_bare_destination(text: str) -> str | None:
    """Return a destination only when the whole message is a place name.

    Used in the rules agent when the destination checklist item is still
    pending and the user replies with just a city/country name.
    """
    m = _BARE_PLACE_RE.match(text.strip())
    if not m:
        return None
    cand = m.group(1).strip()
    # Reject common single words that aren't destinations.
    _REJECTS = {"yes", "no", "ok", "okay", "sure", "thanks", "hi", "hello",
                "none", "skip", "um", "uh", "hmm", "maybe", "right", "great"}
    if cand.lower() in _REJECTS or cand.lower() in _MONTHS:
        return None
    return cand


def _extract_date_range(text: str, *, today: date) -> tuple[date | None, date | None]:
    # ISO date pair "2026-05-10 to 2026-05-15"
    matches = _ISO_DATE_RE.findall(text)
    if len(matches) >= 2:
        d1 = _safe_date(*matches[0])
        d2 = _safe_date(*matches[1])
        if d1 and d2:
            return sorted([d1, d2])  # type: ignore[return-value]
    if len(matches) == 1:
        d1 = _safe_date(*matches[0])
        return d1, None

    # "May 10 to May 15" or "May 10-15" with optional year
    m = _FULL_MONTH_RANGE_RE.search(text)
    if m:
        y = int(m.group(5)) if m.group(5) else today.year
        d1 = _safe_date(y, _MONTHS[m.group(1).lower()], int(m.group(2)))
        d2 = _safe_date(y, _MONTHS[m.group(3).lower()], int(m.group(4)))
        if d1 and d2:
            return d1, d2

    m = _MONTH_RANGE_RE.search(text)
    if m:
        month = _MONTHS[m.group(1).lower()]
        year = today.year if month >= today.month else today.year + 1
        d1 = _safe_date(year, month, int(m.group(2)))
        d2 = _safe_date(year, month, int(m.group(3)))
        if d1 and d2:
            return d1, d2

    m = _STARTS_ENDS_RE.search(text)
    if m:
        y = int(m.group(5)) if m.group(5) else today.year
        m1 = _MONTHS[m.group(1).lower()]
        m2 = _MONTHS[m.group(3).lower()]
        y1 = y if m1 >= today.month else today.year + 1
        y2 = y if m2 >= today.month else today.year + 1
        d1 = _safe_date(y1, m1, int(m.group(2)))
        d2 = _safe_date(y2, m2, int(m.group(4)))
        if d1 and d2:
            return d1, d2

    m = _RANGE_SLASH_RE.search(text)
    if m:
        y1 = int(m.group(3)) if m.group(3) else today.year
        y2 = int(m.group(6)) if m.group(6) else y1
        if y1 < 100:
            y1 += 2000
        if y2 < 100:
            y2 += 2000
        d1 = _safe_date(y1, int(m.group(2)), int(m.group(1)))  # dd/mm/yyyy default
        d2 = _safe_date(y2, int(m.group(5)), int(m.group(4)))
        if d1 and d2:
            return d1, d2

    return None, None


def _safe_date(*parts: int) -> date | None:
    try:
        year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        return date(year, month, day)
    except (TypeError, ValueError):
        return None


def _extract_budget(text: str) -> tuple[Decimal | None, str | None]:
    """Pick the most budget-looking amount in the text.

    Strategy:
    1. If the user provides multiple "N to/for category" amounts (e.g.
       "100 EUR to hotels and 50 to food"), sum them — that's the total.
    2. Otherwise prefer amounts with an explicit currency symbol/code.
    3. Fall back to the largest plain number >= 50 that isn't a year.

    Also skips numbers that look like account IDs (preceded by "account").
    """
    # --- Phase 1: per-category allocation summing -----------------------
    alloc_values: list[Decimal] = []
    for am in _ALLOC_RE.finditer(text):
        raw = am.group("value")
        if not raw:
            continue
        cleaned = _normalise_amount_text(raw)
        try:
            alloc_values.append(Decimal(cleaned))
        except Exception:
            continue
    if len(alloc_values) >= 2:
        total = sum(alloc_values)
        if total >= 50:
            # Pick up any currency token from the text.
            alloc_currency: str | None = None
            for am in _AMOUNT_RE.finditer(text):
                ct = (am.group("currency1") or am.group("currency2") or "").lower().strip()
                c = _CURRENCY_NORMALISE.get(ct)
                if c:
                    alloc_currency = c
                    break
            return total, alloc_currency

    # --- Phase 2: normal single-amount extraction -----------------------
    best_with_currency: tuple[Decimal, str] | None = None
    best_plain: Decimal | None = None
    for m in _AMOUNT_RE.finditer(text):
        raw = m.group("value")
        if not raw:
            continue
        # Skip numbers immediately preceded by "account" — likely an ID.
        ctx_before = text[max(0, m.start() - 25) : m.start()].lower()
        if re.search(r"\baccount\s*$", ctx_before.rstrip()):
            continue
        cleaned = _normalise_amount_text(raw)
        try:
            value = Decimal(cleaned)
        except Exception:
            continue
        if value < 50:
            continue
        # Skip bare 4-digit year-like numbers (no currency token nearby).
        currency_token = (m.group("currency1") or m.group("currency2") or "").lower().strip()
        currency = _CURRENCY_NORMALISE.get(currency_token)
        if currency is None and 1900 <= int(value) <= 2100 and value == int(value):
            continue
        if currency is not None:
            if best_with_currency is None or value > best_with_currency[0]:
                best_with_currency = (value, currency)
        else:
            if best_plain is None or value > best_plain:
                best_plain = value
    if best_with_currency is not None:
        return best_with_currency[0], best_with_currency[1]
    if best_plain is not None:
        return best_plain, None
    return None, None


_COMPANION_RE = re.compile(
    r"\b(alone|solo|couple|partner|wife|husband|spouse|family|friends?)\b|"
    # "with N <companion-noun>" — never match a bare "with N" because that
    # false-fires on "with 600 EUR" / "with 25% buffer" etc.
    r"\b(with|plus)\s+(\d+)\s+"
    r"(?:others?|people|pax|travellers?|travelers?|companions?|kids?|"
    r"children|adults?|friends?|of\s+us)\b|"
    r"\b(\d+)\s+(people|pax|travellers|travelers|of us)\b",
    re.IGNORECASE,
)


def _extract_companions(text: str) -> tuple[int | None, str | None]:
    for m in _COMPANION_RE.finditer(text):
        group = m.group(0).lower()
        if m.group(1):
            tag = m.group(1).lower()
            if tag in ("alone", "solo"):
                return 1, "solo"
            if tag in ("couple", "partner", "wife", "husband", "spouse"):
                return 2, tag
            if tag == "family":
                return 4, "family"
            if "friend" in tag:
                return 3, "with friends"
        if m.group(3):  # "with 3"
            try:
                n = int(m.group(3))
                return max(1, n + 1), f"with {n} others"
            except ValueError:
                pass
        if m.group(4):  # "4 people"
            try:
                n = int(m.group(4))
                return max(1, n), group
            except ValueError:
                pass
    return None, None


def _extract_spending_style(lowered: str) -> SpendingStyle | None:
    for style, patterns in _SPENDING_STYLE:
        if any(re.search(pat, lowered) for pat in patterns):
            return style
    return None


_EMERGENCY_RE = re.compile(
    r"\b(?:emergency|buffer|reserve)[^.]*?(\d{1,2})\s*%\b|"
    r"\b(\d{1,2})\s*%\s*(?:emergency|buffer|reserve)\b",
    re.IGNORECASE,
)


def _extract_emergency_buffer(lowered: str) -> int | None:
    m = _EMERGENCY_RE.search(lowered)
    if not m:
        if "no emergency" in lowered or "no buffer" in lowered:
            return 0
        return None
    try:
        return int(m.group(1) or m.group(2))
    except (TypeError, ValueError):
        return None


def _extract_paid_expense(
    text: str, *, bucket_allocations_hint: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    lowered = text.lower()
    is_explicit_paid = (
        "already paid" in lowered or "prepaid" in lowered or "already booked" in lowered
    )
    is_receipt = _has_receipt_markers(text)
    if bucket_allocations_hint and not is_receipt:
        return None
    if not is_explicit_paid and not is_receipt:
        return None
    value, currency = _extract_budget(text)
    title = None
    if is_receipt:
        merchant = _extract_receipt_merchant(text)
        title = f"Receipt from {merchant}" if merchant else "Receipt"
    category = _categorize_text(text)
    if is_receipt and category == BucketCategory.OTHER.value:
        category = BucketCategory.FOOD.value
    return {
        "title": title,
        "note": text.strip()[:280],
        "amount": str(value) if value else None,
        "currency": currency,
        "category": category,
    }


def _extract_planned_expense(
    text: str, *, bucket_allocations_hint: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    lowered = text.lower()
    if bucket_allocations_hint:
        return None
    # "allocate X to Y" is budget-setting, not a planned expense.
    if "allocat" in lowered:
        return None
    markers = ("planned", "plan to", "want to", "would like to", "tickets for", "museum")
    if not any(m in lowered for m in markers):
        return None
    value, currency = _extract_budget(text)
    if value is None:
        return None
    return {
        "note": text.strip()[:140],
        "amount": str(value),
        "currency": currency,
    }


def _extract_bucket_allocations(text: str) -> list[dict[str, Any]] | None:
    allocations: list[dict[str, Any]] = []
    seen: set[BucketCategory] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _LINE_ITEM_RE.match(line)
        if not match:
            continue
        label = match.group("label").strip()
        tail = match.group("tail").strip()
        category = _bucket_category_for_label(label)
        if category is None or category in seen:
            continue
        amount, _currency = _extract_budget(tail)
        if amount is None:
            continue
        allocations.append(
            {
                "category": category.value,
                "allocated": str(amount),
                "name": _bucket_name_for(category, label),
            }
        )
        seen.add(category)
    return allocations or None


def _extract_paid_line_items(text: str) -> list[dict[str, Any]] | None:
    hints: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _LINE_ITEM_RE.match(line)
        if not match:
            continue
        label = match.group("label").strip()
        lowered = label.lower()
        if not any(marker in lowered for marker in ("already booked", "already paid", "prepaid")):
            continue
        amount, currency = _extract_budget(match.group("tail").strip())
        if amount is None:
            continue
        category = _bucket_category_for_label(label) or BucketCategory.OTHER
        hints.append(
            {
                "title": _clean_paid_title(label),
                "amount": str(amount),
                "currency": currency,
                "category": category.value,
                "note": line,
            }
        )
    return hints or None


def _bucket_category_for_label(label: str) -> BucketCategory | None:
    lowered = label.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return category
    return None


def _bucket_name_for(category: BucketCategory, label: str) -> str | None:
    lowered = label.lower()
    if category == BucketCategory.FOOD and "food" in lowered:
        return "Food & drinks"
    if category == BucketCategory.EMERGENCY:
        return "Emergency buffer"
    return None


def _clean_paid_title(label: str) -> str:
    cleaned = re.sub(r"\b(already booked|already paid|prepaid)\b", "", label, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :-")
    return cleaned or "Paid expense"


def _categorize_text(text: str) -> str:
    from ..services.categorization_service import categorize

    return categorize(text, None).value


def _extract_receipt_merchant(text: str) -> str | None:
    for raw_line in text.splitlines():
        line = raw_line.strip().strip("*").strip("-")
        if len(line) < 3:
            continue
        lowered = line.lower()
        if _has_receipt_markers(line):
            continue
        if not re.search(r"[A-Za-zÀ-ſ]", line):
            continue
        if line.count(" ") > 6:
            continue
        if any(ch.isdigit() for ch in line):
            continue
        if any(ext in lowered for ext in (".png", ".jpg", ".jpeg", ".pdf", ".webp")):
            continue
        if lowered.startswith("image format") or lowered.startswith("image size"):
            continue
        return line.title() if line.isupper() else line
    return None


def _normalise_amount_text(raw: str) -> str:
    return (
        raw.replace(",", ".")
        if raw.count(",") == 1 and raw.count(".") == 0 and len(raw.split(",")[1]) <= 2
        else raw.replace(",", "")
    )


def _has_receipt_markers(text: str) -> bool:
    return any(pattern.search(text) for pattern in _RECEIPT_MARKER_PATTERNS)
