"""Agent memory management.

Three layers:
1. **Trip brief** — structured snapshot of everything the agent knows right
   now: destination, dates, budget, bucket breakdown, companions, notes.
   Rebuilt cheaply from DB on every turn; always current.

2. **Trip notes** — a freeform markdown paragraph the agent writes and
   updates in ``AgentSession.trip_notes``. Destination-aware prose that
   accumulates knowledge across turns (e.g. "Going to Barcelona May 10-15.
   Budget €1 200 total — €400 hotels, €200 food. Solo, balanced style.").
   The LLM agent can update these via the ``update_trip_notes`` tool.
   The rules agent auto-regenerates them from structured state.

3. **Context summary** — when the accumulated conversation exceeds
   ``CONTEXT_CHAR_LIMIT`` characters, old messages are compressed into
   ``AgentSession.context_summary``. The LLM agent's user turn then
   contains [summary] + [last N recent messages] instead of the full log,
   keeping the effective prompt well under the model's token ceiling.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlmodel import Session

from ..models import AgentMessage, AgentSession, Trip
from ..services import trip_service

logger = logging.getLogger(__name__)

# Compress history when total content exceeds this many characters (~2.5k tokens).
CONTEXT_CHAR_LIMIT = 10_000
# How many recent messages to keep verbatim after compression.
RECENT_KEEP = 6


# ---------------------------------------------------------------------------
# Trip brief
# ---------------------------------------------------------------------------


@dataclass
class BucketBrief:
    name: str
    category: str
    allocated: Decimal
    spent: Decimal
    currency: str

    @property
    def remaining(self) -> Decimal:
        return self.allocated - self.spent


@dataclass
class TripBrief:
    trip_id: int
    name: str
    destination: str | None
    start_date: str | None  # ISO
    end_date: str | None    # ISO
    total_budget: Decimal | None
    currency: str
    companions: int
    companions_note: str | None
    spending_style: str
    emergency_buffer_pct: int
    buckets: list[BucketBrief]
    trip_notes: str | None
    context_summary: str | None
    bunq_linked: bool

    @property
    def total_allocated(self) -> Decimal:
        return sum(b.allocated for b in self.buckets)

    @property
    def total_spent(self) -> Decimal:
        return sum(b.spent for b in self.buckets)

    def to_prompt_block(self) -> str:
        """Render as a compact markdown block for the LLM system/user turn."""
        lines: list[str] = ["### Trip brief"]
        lines.append(f"- Destination: {self.destination or '(unknown)'}")
        lines.append(f"- Dates: {self.start_date or '(?)'} → {self.end_date or '(?)' }")
        lines.append(
            f"- Budget: {self.total_budget if self.total_budget else '(not set)'} {self.currency}"
        )
        lines.append(
            f"- Travellers: {self.companions}"
            + (f" ({self.companions_note})" if self.companions_note else "")
        )
        lines.append(f"- Spending style: {self.spending_style}")
        lines.append(f"- Emergency buffer: {self.emergency_buffer_pct}%")
        lines.append(f"- bunq account linked: {'yes' if self.bunq_linked else 'no'}")
        if self.buckets:
            lines.append("\n**Budget buckets:**")
            for b in self.buckets:
                pct = int(b.allocated / self.total_budget * 100) if self.total_budget else 0
                lines.append(
                    f"  - {b.name} ({b.category}): {b.allocated:.2f} {b.currency}"
                    f" ({pct}%) — spent {b.spent:.2f}, remaining {b.remaining:.2f}"
                )
            if self.total_budget is not None:
                unallocated = self.total_budget - self.total_allocated
                if unallocated > 0:
                    lines.append(
                        f"  - **Unallocated:** {unallocated:.2f} {self.currency} "
                        "(budget not yet assigned to any bucket — flexible buffer)"
                    )
        if self.trip_notes:
            lines.append(
                "\n**Agent notes** (the Budget buckets list above is the "
                "authoritative current state — if these notes mention a "
                "bucket not in that list, it has been deleted; call "
                "`update_trip_notes` to fix the stale reference):"
            )
            lines.append(self.trip_notes)
        return "\n".join(lines)


def build_brief(session: Session, trip: Trip) -> TripBrief:
    """Build a TripBrief from current DB state. Always up to date."""
    agent_sess = trip_service.get_or_create_session(session, trip)
    session.refresh(trip)

    buckets: list[BucketBrief] = []
    for b in getattr(trip, "buckets", []) or []:
        # Sum transactions assigned to this bucket.
        from sqlmodel import select as sq_select
        from ..models import Transaction
        rows = session.exec(
            sq_select(Transaction).where(
                Transaction.trip_id == trip.id,
                Transaction.bucket_id == b.id,
            )
        ).all()
        spent = sum(abs(Decimal(str(r.amount))) for r in rows if Decimal(str(r.amount)) < 0)
        buckets.append(
            BucketBrief(
                name=b.name,
                category=b.category.value,
                allocated=Decimal(str(b.allocated or 0)),
                spent=spent,
                currency=trip.currency,
            )
        )

    return TripBrief(
        trip_id=trip.id,
        name=trip.name,
        destination=trip.destination,
        start_date=trip.start_date.isoformat() if trip.start_date else None,
        end_date=trip.end_date.isoformat() if trip.end_date else None,
        total_budget=Decimal(str(trip.total_budget)) if trip.total_budget else None,
        currency=trip.currency,
        companions=trip.companions,
        companions_note=trip.companions_note,
        spending_style=trip.spending_style.value,
        emergency_buffer_pct=trip.emergency_buffer_pct,
        buckets=buckets,
        trip_notes=agent_sess.trip_notes,
        context_summary=agent_sess.context_summary,
        bunq_linked=trip.bunq_account_id is not None,
    )


# ---------------------------------------------------------------------------
# Trip notes — auto-generated from structured state (rules agent path)
# ---------------------------------------------------------------------------


def auto_generate_notes(brief: TripBrief) -> str:
    """Generate destination-aware prose notes from structured state.

    Used by the rules agent (no LLM call). The LLM agent writes its own
    richer notes via the ``update_trip_notes`` tool.
    """
    parts: list[str] = []

    dest = brief.destination or "an unknown destination"
    date_str = ""
    if brief.start_date and brief.end_date:
        date_str = f" from {brief.start_date} to {brief.end_date}"
    elif brief.start_date:
        date_str = f" from {brief.start_date}"

    companion_str = (
        "solo" if brief.companions == 1
        else f"with {brief.companions - 1} other{'s' if brief.companions > 2 else ''}"
    )
    if brief.companions_note:
        companion_str = brief.companions_note

    parts.append(f"Trip to {dest}{date_str}, travelling {companion_str}.")

    if brief.total_budget:
        budget_line = f"Total budget: {brief.total_budget:.2f} {brief.currency}"
        if brief.buckets:
            bucket_parts = [
                f"{b.name} {b.allocated:.0f} {b.currency}"
                for b in brief.buckets
                if b.allocated > 0
            ]
            budget_line += " — " + ", ".join(bucket_parts) + "."
        else:
            budget_line += "."
        parts.append(budget_line)

    parts.append(f"Spending style: {brief.spending_style}. Emergency buffer: {brief.emergency_buffer_pct}%.")

    return " ".join(parts)


def save_notes(session: Session, trip: Trip, notes: str) -> None:
    agent_sess = trip_service.get_or_create_session(session, trip)
    agent_sess.trip_notes = notes
    agent_sess.updated_at = datetime.now(tz=timezone.utc)
    session.add(agent_sess)
    session.flush()


def strip_bucket_from_notes(session: Session, trip: Trip, bucket_name: str) -> None:
    """Remove any line in ``trip_notes`` that mentions ``bucket_name``.

    Called after a bucket is deleted so the agent's stored prose stays
    consistent with the structured brief. The match is case-insensitive
    and bounded to whole-word occurrences to avoid clipping unrelated
    sentences (e.g. deleting a "Food" bucket should not strip a line
    that happens to say "fast-food cravings").
    """
    if not bucket_name:
        return
    agent_sess = trip_service.get_or_create_session(session, trip)
    notes = agent_sess.trip_notes or ""
    if not notes:
        return
    needle = bucket_name.strip().lower()
    if not needle:
        return
    import re
    pattern = re.compile(r"\b" + re.escape(needle) + r"\b", re.IGNORECASE)
    kept: list[str] = []
    changed = False
    for line in notes.splitlines():
        if pattern.search(line):
            changed = True
            continue
        kept.append(line)
    if not changed:
        return
    cleaned = "\n".join(kept).strip()
    agent_sess.trip_notes = cleaned or None
    agent_sess.updated_at = datetime.now(tz=timezone.utc)
    session.add(agent_sess)
    session.flush()


# ---------------------------------------------------------------------------
# Context compression
# ---------------------------------------------------------------------------


def get_llm_context(
    session: Session,
    trip: Trip,
    messages: list[AgentMessage],
) -> tuple[str | None, list[AgentMessage]]:
    """Return (summary_str | None, messages_to_use).

    If total message content fits under CONTEXT_CHAR_LIMIT, returns
    (None, all_messages). Otherwise compresses old messages into a summary
    stored in AgentSession, and returns (summary, recent_messages).
    """
    total_chars = sum(len(m.content) for m in messages)
    if total_chars <= CONTEXT_CHAR_LIMIT:
        return None, messages

    agent_sess = trip_service.get_or_create_session(session, trip)
    recent = messages[-RECENT_KEEP:]
    old = messages[:-RECENT_KEEP]

    # Build a new summary from the old ones.
    summary = _compress_to_summary(old, agent_sess.context_summary)
    agent_sess.context_summary = summary
    agent_sess.updated_at = datetime.now(tz=timezone.utc)
    session.add(agent_sess)
    session.flush()

    logger.info(
        "[memory] compressed %d old messages into summary (%d chars → %d chars summary)",
        len(old),
        sum(len(m.content) for m in old),
        len(summary),
    )
    return summary, recent


def _compress_to_summary(
    messages: list[AgentMessage],
    prior_summary: str | None,
) -> str:
    """Extractive compression — no LLM call, deterministic.

    Condenses each old message to a single line keyed by role. Prepends
    the existing summary if there is one, so the chain accumulates.
    """
    lines: list[str] = []
    if prior_summary:
        lines.append("=== Earlier summary ===")
        lines.append(prior_summary)
        lines.append("=== Continued ===")

    for m in messages:
        role = m.role.upper()
        # Truncate long content to first 200 chars so the summary stays lean.
        content = m.content.strip().replace("\n", " ")
        if len(content) > 200:
            content = content[:197] + "…"
        lines.append(f"[{role}] {content}")

    return "\n".join(lines)
