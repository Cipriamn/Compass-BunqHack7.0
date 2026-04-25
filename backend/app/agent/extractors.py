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

from ..models import SpendingStyle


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
    facts.paid_expense_hint = _extract_paid_expense(text)
    facts.planned_expense_hint = _extract_planned_expense(text)
    return facts


# ---------------------------------------------------------------------------
# Individual extractors
# ---------------------------------------------------------------------------


_DEST_PATTERNS = [
    re.compile(
        r"\b(?:to|in|visit(?:ing)?|going to|headed to|heading to|flying to|trip to|travel(?:ling)? to)"
        r"\s+([A-Z][A-Za-zÀ-ſ]+(?:[ \t]+[A-Z][A-Za-zÀ-ſ]+){0,3})"
    ),
    re.compile(
        r"\bdestination[:\s-]+([A-Z][A-Za-zÀ-ſ]+(?:[ \t]+[A-Z][A-Za-zÀ-ſ]+){0,3})",
        re.IGNORECASE,
    ),
    # Itinerary arrow: "Amsterdam -> Barcelona", "AMS → BCN", etc.
    re.compile(r"(?:->|→|—>)\s*([A-Z][A-Za-zÀ-ſ]+(?:[ \t]+[A-Z][A-Za-zÀ-ſ]+){0,3})"),
    # Travel nouns immediately followed by a place: "flight Barcelona",
    # "hotel Barcelona", "boarding pass Barcelona".
    re.compile(
        r"\b(?:flight|hotel|booking|boarding|itinerary|airbnb|airport|stay(?:ing)?)"
        r"\s+(?:to\s+|in\s+|at\s+)?([A-Z][A-Za-zÀ-ſ]+(?:[ \t]+[A-Z][A-Za-zÀ-ſ]+){0,3})",
        re.IGNORECASE,
    ),
]


def _extract_destination(text: str) -> str | None:
    for pattern in _DEST_PATTERNS:
        match = pattern.search(text)
        if match:
            cand = match.group(1).strip().rstrip(".,;")
            # Skip obvious false positives like months/days.
            if cand.lower() in _MONTHS:
                continue
            return cand
    return None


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
        cleaned = (
            raw.replace(",", ".")
            if raw.count(",") == 1 and raw.count(".") == 0 and len(raw.split(",")[1]) <= 2
            else raw.replace(",", "")
        )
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
        cleaned = (
            raw.replace(",", ".")
            if raw.count(",") == 1 and raw.count(".") == 0 and len(raw.split(",")[1]) <= 2
            else raw.replace(",", "")
        )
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
    r"\b(with|plus)\s+(\d+)\b|"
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


def _extract_paid_expense(text: str) -> dict[str, Any] | None:
    lowered = text.lower()
    if "already paid" not in lowered and "prepaid" not in lowered and "already booked" not in lowered:
        return None
    value, currency = _extract_budget(text)
    return {
        "note": text.strip()[:140],
        "amount": str(value) if value else None,
        "currency": currency,
    }


def _extract_planned_expense(text: str) -> dict[str, Any] | None:
    lowered = text.lower()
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
