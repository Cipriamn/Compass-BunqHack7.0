"""Conversational trip-planning agent.

Default provider is ``rules`` — a deterministic regex/keyword extractor
that does not require any API keys. It applies updates via the tool
layer so the behaviour (and the audit trail) is identical to an LLM that
decides to call the same tools.

To plug an LLM, set ``AGENT_PROVIDER=anthropic`` or ``openai`` and provide
the corresponding API key. The LLM path is intentionally minimal here —
it falls back to the rule-based extractor if no provider key is set.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlmodel import Session

from ..config import AgentProvider, get_settings
from ..models import BucketCategory, Trip
from ..schemas import Checklist
from ..services import trip_service
from ..tools import budget_tools, transaction_tools, trip_tools
from . import agent_state, checklist as cl, extractors, memory as mem, prompts


_AFFORD_RE = re.compile(
    r"\b(?:can\s+(?:i|we)\s+afford|is\s+it\s+(?:ok|safe)\s+to\s+spend|afford(?:able)?)\b",
    re.IGNORECASE,
)
_MOVE_RE = re.compile(
    r"\bmove\s+(?:€|eur\s*)?([\d.,]+)\s*(?:eur\s*)?(?:from)\s+(\w+)\s+(?:to)\s+(\w+)",
    re.IGNORECASE,
)
_REDISTRIBUTE_RE = re.compile(
    r"\b(?:running\s+low|rebalanc|redistribut|suggest.*(?:redistrib|rebalanc|transfer)|move\s+money)",
    re.IGNORECASE,
)
# Detects loose paid-expense acknowledgements without a specific amount.
_PAID_ACK_RE = re.compile(
    r"\b(?:(?:already\s+)?paid(?:\s+for)?|yes[,.]?\s+paid|yeah[,.]?\s+paid|we\s+paid|i\s+paid|have\s+paid|prepaid)\b",
    re.IGNORECASE,
)
# Detects "nothing planned / no extras" acknowledgements.
_NO_PLANNED_RE = re.compile(
    r"\b(?:no(?:ne|thing)?(?:\s+else)?|not\s+yet|skip|nothing\s+planned|no\s+plans?)\b",
    re.IGNORECASE,
)
_AMOUNT_QUERY_RE = re.compile(
    r"(?:€|eur\s*)?([\d.,]+)\s*(?:€|eur|euros?)?",
    re.IGNORECASE,
)

logger = logging.getLogger(__name__)


@dataclass
class AgentTurn:
    reply: str
    actions: list[dict[str, Any]]
    checklist: Checklist
    extracted: extractors.ExtractedFacts


class PlannerAgent:
    """Generates one assistant reply per user turn.

    The heavy lifting is in :func:`_apply_extractions` — it translates
    extracted facts into tool calls, records them as ``actions`` so the
    UI can show what happened, and updates the checklist accordingly.
    """

    def __init__(self, provider: AgentProvider | None = None) -> None:
        self._provider = provider or get_settings().agent_provider

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def respond(
        self,
        session: Session,
        trip: Trip,
        user_text: str,
        *,
        extra_text: str = "",
        today: date | None = None,
        image_paths: list | None = None,
    ) -> AgentTurn:
        combined = "\n\n".join(part for part in (user_text, extra_text) if part)
        checklist = agent_state.get_checklist(session, trip)
        actions: list[dict[str, Any]] = []

        # 1) Intent detection for user questions / commands. These are
        # handled before fact extraction so that "can I afford €60" is
        # *not* interpreted as "budget: 60".
        handled, reply = self._handle_intents(session, trip, user_text, actions)
        if handled:
            checklist = agent_state.save_checklist(session, trip, checklist)
            return AgentTurn(
                reply=reply,
                actions=actions,
                checklist=checklist,
                extracted=extractors.ExtractedFacts(),
            )

        # 2) Regular fact extraction + checklist update path.
        facts = extractors.extract_from_text(combined, today=today)
        actions.extend(self._apply_extractions(session, trip, facts, checklist, combined))
        session.refresh(trip)

        # Advance checklist items that the extractor can detect but not
        # quantify — prevents the agent looping on the same question.
        _advance_expense_checklist(combined, checklist, actions)

        # Auto-update trip notes from structured state after every extraction.
        brief = mem.build_brief(session, trip)
        notes = mem.auto_generate_notes(brief)
        mem.save_notes(session, trip, notes)
        reply = self._compose_reply(session, trip, facts, checklist, actions)

        # Proactively suggest redistribution if a transaction was just logged
        # and pushed any bucket to ≥ 80 % spent.
        _transaction_tools = {"add_manual_transaction", "add_planned_expense"}
        if any(a["tool"] in _transaction_tools and a["result"].get("ok") for a in actions):
            redistribution_suffix = self._check_low_buckets(session, trip, actions)
            if redistribution_suffix:
                reply = reply + redistribution_suffix

        checklist = agent_state.save_checklist(session, trip, checklist)
        return AgentTurn(reply=reply, actions=actions, checklist=checklist, extracted=facts)

    # ------------------------------------------------------------------
    # Intent handlers — rule-based command detection
    # ------------------------------------------------------------------

    def _handle_intents(
        self,
        session: Session,
        trip: Trip,
        user_text: str,
        actions: list[dict[str, Any]],
    ) -> tuple[bool, str]:
        if not user_text:
            return False, ""
        if _AFFORD_RE.search(user_text):
            return True, self._intent_afford(trip, user_text, actions)
        if _MOVE_RE.search(user_text):
            return True, self._intent_move(session, trip, user_text, actions)
        if _REDISTRIBUTE_RE.search(user_text):
            return True, self._intent_redistribute(trip, actions)
        return False, ""

    def _intent_afford(self, trip: Trip, user_text: str, actions: list[dict[str, Any]]) -> str:
        m = _AMOUNT_QUERY_RE.search(user_text)
        if not m:
            return "I can check affordability if you give me an amount, e.g. 'Can I afford €60 for dinner?'"
        amount = m.group(1).replace(",", ".")
        # Try to guess a category from nearby words (dinner, taxi, hotel…).
        from ..services.categorization_service import categorize

        category = categorize(user_text, None)
        result = transaction_tools.afford_check(
            trip.id, amount, category=category.value, description=user_text
        )
        self._run(actions, "afford_check", result)
        if not result.get("ok"):
            return (
                "I couldn't run the affordability check yet. "
                "Make sure your trip has a budget and buckets first."
            )
        data = result["data"]
        verdict = "Yes" if data["can_afford"] else "Probably not"
        unallocated = data.get("unallocated") or 0
        unallocated_note = (
            f" You still have {unallocated:.2f} {trip.currency} unallocated to pull from if needed."
            if unallocated and unallocated > 0
            else ""
        )
        return (
            f"{verdict} — spending {amount} {trip.currency} on {data['category']} would leave "
            f"{data['bucket_remaining_after']:.2f} in that bucket and "
            f"{data['total_remaining_after']:.2f} overall."
            f"{unallocated_note} "
            f"Reason: {data['reason']}."
        )

    def _intent_move(
        self, session: Session, trip: Trip, user_text: str, actions: list[dict[str, Any]]
    ) -> str:
        m = _MOVE_RE.search(user_text)
        if not m:
            return "Tell me how much to move and between which buckets."
        amount = m.group(1).replace(",", ".")
        from_name = m.group(2).lower()
        to_name = m.group(3).lower()

        session.refresh(trip)
        if not trip.buckets:
            return "No buckets yet — finish the checklist and I'll propose a split first."

        from_bucket = _find_bucket(trip, from_name)
        to_bucket = _find_bucket(trip, to_name)
        if not from_bucket or not to_bucket:
            names = ", ".join(b.category.value for b in trip.buckets)
            return (
                f"I couldn't match '{from_name}' or '{to_name}' to a bucket. "
                f"Known buckets: {names}."
            )
        result = budget_tools.move_between_buckets(
            trip.id, from_bucket.id, to_bucket.id, amount
        )
        self._run(actions, "move_between_buckets", result)
        if not result.get("ok"):
            return f"Couldn't move the money: {result.get('message')}"
        return (
            f"Moved {amount} {trip.currency} from {from_bucket.name} → {to_bucket.name}. "
            f"Check the dashboard for the new totals."
        )

    def _intent_redistribute(self, trip: Trip, actions: list[dict[str, Any]]) -> str:
        result = budget_tools.suggest_redistribution(trip.id)
        self._run(actions, "suggest_redistribution", result)
        if not result.get("ok"):
            return "I couldn't check your buckets right now. Make sure the trip has a budget and buckets set up."
        return _format_redistribution_reply(trip, result["data"])

    def _check_low_buckets(
        self,
        session: Session,
        trip: Trip,
        actions: list[dict[str, Any]],
    ) -> str:
        """Return a redistribution suggestion if any bucket just crossed 80 %."""
        session.refresh(trip)
        dashboard = trip_service.build_dashboard(session, trip)
        low = [s for s in dashboard.buckets if s.bucket.allocated > 0 and s.percent_spent >= 80]
        if not low:
            return ""
        result = budget_tools.suggest_redistribution(trip.id)
        self._run(actions, "suggest_redistribution", result)
        if not result.get("ok") or not result["data"].get("has_suggestions"):
            return ""
        return "\n\n" + _format_redistribution_reply(trip, result["data"])

    # ------------------------------------------------------------------
    # Extraction → tool calls
    # ------------------------------------------------------------------

    def _apply_extractions(
        self,
        session: Session,
        trip: Trip,
        facts: extractors.ExtractedFacts,
        checklist: Checklist,
        combined: str = "",
    ) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []

        destination = facts.destination
        # Fallback: if destination is still unset and the whole message looks
        # like a bare place name (e.g. the user replied "Zurich" to "Where are
        # you going?"), treat it as the destination.
        if not destination and not trip.destination:
            destination = extractors._extract_bare_destination(combined)
        if destination and not trip.destination:
            self._run(
                actions,
                "trip_set_destination",
                trip_tools.trip_set_destination(trip.id, destination),
            )
            cl.set_item(checklist, cl.ITEM_DESTINATION, value=destination)
        elif trip.destination:
            cl.set_item(checklist, cl.ITEM_DESTINATION, value=trip.destination)

        if facts.start_date and facts.end_date:
            self._run(
                actions,
                "trip_set_dates",
                trip_tools.trip_set_dates(
                    trip.id,
                    facts.start_date.isoformat(),
                    facts.end_date.isoformat(),
                ),
            )
            cl.set_item(
                checklist,
                cl.ITEM_DATES,
                value=f"{facts.start_date.isoformat()} → {facts.end_date.isoformat()}",
            )
        elif trip.start_date and trip.end_date:
            cl.set_item(
                checklist,
                cl.ITEM_DATES,
                value=f"{trip.start_date.isoformat()} → {trip.end_date.isoformat()}",
            )

        if facts.total_budget is not None and trip.total_budget is None:
            self._run(
                actions,
                "trip_set_budget",
                trip_tools.trip_set_budget(
                    trip.id,
                    float(facts.total_budget),
                    facts.currency or trip.currency,
                ),
            )
            cl.set_item(
                checklist,
                cl.ITEM_TOTAL_BUDGET,
                value=f"{facts.total_budget} {facts.currency or trip.currency}",
            )
        elif trip.total_budget is not None:
            cl.set_item(
                checklist,
                cl.ITEM_TOTAL_BUDGET,
                value=f"{trip.total_budget} {trip.currency}",
            )

        if facts.companions is not None:
            self._run(
                actions,
                "trip_set_companions",
                trip_tools.trip_set_companions(trip.id, facts.companions, note=facts.companions_note),
            )
            label = (
                "solo"
                if facts.companions == 1
                else f"{facts.companions} travellers ({facts.companions_note or 'group'})"
            )
            cl.set_item(checklist, cl.ITEM_COMPANIONS, value=label)

        if facts.spending_style is not None:
            self._run(
                actions,
                "trip_set_spending_style",
                trip_tools.trip_set_spending_style(trip.id, facts.spending_style.value),
            )
            cl.set_item(
                checklist, cl.ITEM_SPENDING_STYLE, value=facts.spending_style.value
            )

        if facts.emergency_buffer_pct is not None:
            self._run(
                actions,
                "trip_set_emergency_buffer",
                trip_tools.trip_set_emergency_buffer(trip.id, facts.emergency_buffer_pct),
            )
            cl.set_item(
                checklist,
                cl.ITEM_EMERGENCY_BUFFER,
                value=f"{facts.emergency_buffer_pct}%",
            )

        if facts.planned_expense_hint and facts.planned_expense_hint.get("amount"):
            hint = facts.planned_expense_hint
            self._run(
                actions,
                "add_planned_expense",
                transaction_tools.add_planned_expense(
                    trip.id,
                    title=(hint.get("title") or hint.get("note") or "Planned expense")[:120],
                    amount=hint["amount"],
                    category=hint.get("category") or _guess_category_from_hint(hint.get("note")),
                    currency=hint.get("currency") or trip.currency,
                    note=hint.get("note"),
                ),
            )
            cl.set_item(checklist, cl.ITEM_PLANNED_EXPENSES, value=f"+{hint['amount']} {hint.get('currency') or trip.currency}")

        for hint in facts.paid_transaction_hints or []:
            if not hint.get("amount"):
                continue
            amount = str(hint["amount"]).strip()
            if not amount.startswith("-"):
                amount = f"-{amount}"
            self._run(
                actions,
                "add_manual_transaction",
                transaction_tools.add_manual_transaction(
                    trip.id,
                    amount=amount,
                    description=hint.get("title") or "Paid expense",
                    merchant=hint.get("title"),
                    category=hint.get("category") or _guess_category_from_hint(hint.get("note")),
                    currency=hint.get("currency") or trip.currency,
                ),
            )
            cl.set_item(
                checklist,
                cl.ITEM_PAID_EXPENSES,
                value=f"{hint['amount']} {hint.get('currency') or trip.currency} (paid)",
            )

        if facts.paid_expense_hint and facts.paid_expense_hint.get("amount"):
            hint = facts.paid_expense_hint
            amount = str(hint["amount"]).strip()
            if not amount.startswith("-"):
                amount = f"-{amount}"
            self._run(
                actions,
                "add_manual_transaction",
                transaction_tools.add_manual_transaction(
                    trip.id,
                    amount=amount,
                    description=(hint.get("title") or hint.get("note") or "Already paid")[:120],
                    merchant=hint.get("title"),
                    category=hint.get("category") or _guess_category_from_hint(hint.get("note")),
                    currency=hint.get("currency") or trip.currency,
                ),
            )
            cl.set_item(
                checklist, cl.ITEM_PAID_EXPENSES, value=f"{hint['amount']} {hint.get('currency') or trip.currency} (paid)"
            )

        # Tool calls above committed on a separate session; pull their
        # effects into this session before checking whether to build
        # buckets (``trip.total_budget`` is otherwise stale).
        session.refresh(trip)
        if trip.total_budget is not None and not trip.buckets and facts.bucket_allocations_hint:
            result = budget_tools.build_buckets(trip.id, buckets=facts.bucket_allocations_hint)
            self._run(actions, "build_buckets", result)
            session.refresh(trip)

        return actions

    # ------------------------------------------------------------------
    # Reply composition
    # ------------------------------------------------------------------

    def _compose_reply(
        self,
        session: Session,
        trip: Trip,
        facts: extractors.ExtractedFacts,
        checklist: Checklist,
        actions: list[dict[str, Any]],
    ) -> str:
        ack = _acknowledge(facts, trip, actions)
        next_item = cl.next_pending(checklist)
        if next_item is None or cl.all_answered(checklist):
            if any(a.get("tool") == "build_buckets" and a.get("result", {}).get("ok") for a in actions):
                return self._budget_proposal_text(session, trip, ack)
            return (
                ack
                + " Great, I have everything I need. Take a look at the bucket split on "
                "the dashboard — tell me if you want me to move money around."
            )

        question = prompts.NEXT_QUESTION_COPY.get(next_item, "Anything else I should know?")
        return f"{ack} {question}".strip()

    def _budget_proposal_text(self, session: Session, trip: Trip, ack: str) -> str:
        session.refresh(trip)
        parts: list[str] = []
        for bucket in sorted(trip.buckets, key=lambda b: b.sort_order):
            parts.append(f"• {bucket.name}: {bucket.allocated:.2f} {trip.currency}")
        body = "\n".join(parts)
        return f"{ack}\n\n{prompts.BUDGET_PROPOSAL_COPY}\n\n{body}"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _run(actions: list[dict[str, Any]], name: str, result: dict[str, Any]) -> None:
        actions.append({"tool": name, "result": result})


def _advance_expense_checklist(
    text: str,
    checklist,
    actions: list[dict],
) -> None:
    """Advance paid/planned expense checklist items when the user acknowledges
    them in natural language but no specific amount was extracted.

    Without this, the agent loops on the same question every turn because the
    extractor only marks items answered when it finds a concrete amount.
    """
    # paid_expenses: advance if user mentioned paying for something and we
    # didn't already log a transaction this turn.
    paid_item = next((i for i in checklist.items if i.id == cl.ITEM_PAID_EXPENSES), None)
    if (
        paid_item and paid_item.status == "pending"
        and _PAID_ACK_RE.search(text)
        and not any(a.get("tool") == "add_manual_transaction" for a in actions)
    ):
        cl.set_item(
            checklist,
            cl.ITEM_PAID_EXPENSES,
            value="noted — drop a receipt or screenshot for exact amounts",
        )

    # planned_expenses: advance if user says nothing planned / no extras.
    planned_item = next((i for i in checklist.items if i.id == cl.ITEM_PLANNED_EXPENSES), None)
    if (
        planned_item and planned_item.status == "pending"
        and _NO_PLANNED_RE.search(text)
        and not any(a.get("tool") == "add_planned_expense" for a in actions)
    ):
        cl.set_item(checklist, cl.ITEM_PLANNED_EXPENSES, value="none", status="skipped")


def _format_redistribution_reply(trip: Trip, data: dict) -> str:
    """Format a redistribution suggestion as a human-readable reply."""
    if not data.get("has_suggestions"):
        needy = data.get("needy", [])
        if needy:
            names = ", ".join(n["name"] for n in needy)
            return (
                f"Your {names} bucket is running low but I couldn't find enough surplus "
                "in other buckets to cover it. Consider adding more funds to your trip budget."
            )
        return "Your buckets all look healthy — no redistribution needed right now."

    moves = data["proposed_moves"]
    move_lines = [
        f"• Move {trip.currency} {m['amount']} from {m['from_bucket_name']} → {m['to_bucket_name']}"
        for m in moves
    ]
    needy_names = ", ".join(n["name"] for n in data["needy"])
    return (
        f"Your {needy_names} bucket is running low. Here's a suggested redistribution:\n\n"
        + "\n".join(move_lines)
        + "\n\nReply 'yes' to apply these transfers, or tell me a different amount to move."
    )


def _guess_category_from_hint(note: str | None) -> str:
    if not note:
        return BucketCategory.OTHER.value
    from ..services.categorization_service import categorize

    return categorize(note, None).value


def _find_bucket(trip: Trip, token: str):
    """Match a user-supplied name or category to a trip bucket."""
    needle = token.strip().lower()
    for bucket in trip.buckets:
        if bucket.category.value == needle:
            return bucket
        if bucket.name.lower().startswith(needle):
            return bucket
        if needle in bucket.name.lower():
            return bucket
    return None


def _acknowledge(
    facts: extractors.ExtractedFacts,
    trip: Trip,
    actions: list[dict[str, Any]],
) -> str:
    pieces: list[str] = []
    if facts.destination:
        pieces.append(f"destination: {facts.destination}")
    if facts.start_date and facts.end_date:
        pieces.append(f"dates: {facts.start_date.isoformat()} → {facts.end_date.isoformat()}")
    if facts.total_budget is not None and any(
        a.get("tool") == "trip_set_budget" for a in actions
    ):
        pieces.append(
            f"budget: {facts.total_budget} {facts.currency or trip.currency}"
        )
    if facts.companions is not None:
        pieces.append(
            "solo trip"
            if facts.companions == 1
            else f"{facts.companions} travellers"
        )
    if facts.spending_style is not None:
        pieces.append(f"{facts.spending_style.value} style")
    if facts.emergency_buffer_pct is not None:
        pieces.append(f"{facts.emergency_buffer_pct}% emergency buffer")
    if not pieces:
        return prompts.GREETING
    return "Got it — " + ", ".join(pieces) + "."


_agent_singleton: Any | None = None


def get_planner_agent():
    """Return the configured planner agent singleton.

    * ``AGENT_PROVIDER=anthropic`` + ``ANTHROPIC_API_KEY`` set → Claude
      Haiku 4.5 via the Anthropic SDK, with structured tool use. Falls
      back to rules on API errors.
    * Otherwise → deterministic rule-based extractor.

    The rule-based agent always works with no external dependencies, so
    demos never hang waiting on a provider.
    """
    global _agent_singleton
    if _agent_singleton is not None:
        return _agent_singleton
    settings = get_settings()
    logger.info(
        "get_planner_agent: AGENT_PROVIDER=%r has_anthropic_key=%s",
        settings.agent_provider.value,
        settings.has_anthropic_credentials(),
    )
    if (
        settings.agent_provider == AgentProvider.ANTHROPIC
        and settings.has_anthropic_credentials()
    ):
        try:
            from .llm_agent import AnthropicPlannerAgent

            _agent_singleton = AnthropicPlannerAgent(settings)
            logger.info("Using AnthropicPlannerAgent (%s).", "claude-haiku-4-5")
            return _agent_singleton
        except Exception as exc:
            logger.warning(
                "Falling back to rule-based agent — could not init Anthropic: %s",
                exc,
            )
    if settings.agent_provider == AgentProvider.ANTHROPIC and not settings.has_anthropic_credentials():
        logger.warning(
            "AGENT_PROVIDER=anthropic but ANTHROPIC_API_KEY is empty — using rule-based agent."
        )
    logger.info("Using rule-based PlannerAgent.")
    _agent_singleton = PlannerAgent()
    return _agent_singleton


def reset_planner_agent() -> None:
    """Reset the cached agent. Useful in tests or after config reload."""
    global _agent_singleton
    _agent_singleton = None
