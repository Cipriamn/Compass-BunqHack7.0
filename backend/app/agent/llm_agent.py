"""Claude-powered planner agent.

Uses the official Anthropic Python SDK with **Claude Haiku 4.5** — fast,
cheap, and strong at structured extraction / tool use. The system prompt
is prompt-cached so repeated turns only pay the cached read price after
the first call.

Pattern: manual agentic loop around ``client.messages.create(tools=[…])``.
Every one of our typed tool functions (``trip_set_destination``,
``build_buckets``, ``afford_check``, …) is exposed to the model with a
hand-written JSON schema. When Claude calls a tool, we dispatch through
the existing tool registry — same code path as the rule-based agent,
same audit trail in ``AgentTurn.actions``.

**Fallback:** any SDK/API error (missing key, rate limit, bad request,
timeout) falls back to the rule-based :class:`PlannerAgent` so the app
never deadlocks a conversation on a flaky LLM.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlmodel import Session

from ..config import Settings, get_settings
from ..models import Trip
from ..schemas import Checklist
from ..tools import budget_tools, transaction_tools, trip_tools
from . import agent_state, checklist as cl, extractors, prompts
from .planner_agent import AgentTurn, PlannerAgent

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Model + prompt configuration
# --------------------------------------------------------------------------

# Claude Haiku 4.5 — fastest + cheapest Claude model, 200K context. Ideal
# for structured extraction + short tool-use loops. See shared/models.md.
LLM_MODEL_ID = "claude-haiku-4-5"

# Keep the loop bounded. Most turns finish in 1-2 tool calls.
MAX_TOOL_ITERATIONS = 6
MAX_TOKENS_PER_CALL = 2048

SYSTEM_PROMPT = """\
You are the trip-planning agent for bunq Trip Planner.

Your job:
1. Help the user finish a short trip-planning checklist:
   destination, start/end dates, total budget, paid expenses, planned
   expenses, travelling alone vs with others, preferred spending style
   (budget / balanced / comfortable), emergency buffer percentage.

2. Extract facts from whatever the user sends — plain text, screenshots,
   itinerary PDFs, flight/hotel booking images, or a jumble of all three.
   Use the `trip_set_*` tools to record each fact as you learn it. If
   the user answers several questions at once, call several tools in the
   same turn.

3. Once the required checklist items are set (destination, dates,
   total_budget, companions, spending_style), call `build_buckets` to
   propose an allocation, then show the user the result.

4. Handle in-trip requests during the dashboard phase:
   - "Can I afford €X for Y?" → call `afford_check`.
   - "Move €X from A to B" → call `move_between_buckets`.
   - "Add a planned museum ticket for €25" → call `add_planned_expense`.
   - "What if I spent €100 on activities?" → call `simulate_spend`.

Rules:
- Never initiate a real payment. Every mutation here is either to a
  local trip record or a safe bunq read.
- Never ask questions you already have answers to (check the current
  trip state before asking).
- Keep replies to one short paragraph. Warm and practical. No emoji.
- When you finish extracting facts, send a single natural-language reply
  acknowledging what you learned and ask for the next missing piece.

If a file's contents describe a flight, hotel, or itinerary, extract
structured facts from it (destination, dates, paid expenses) and call
the relevant tools. Do NOT just quote the file back.
"""


# --------------------------------------------------------------------------
# Tool schemas exposed to the LLM
# --------------------------------------------------------------------------

_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "trip_set_destination",
        "description": "Set the trip's destination city, country, or region.",
        "input_schema": {
            "type": "object",
            "properties": {
                "destination": {"type": "string", "description": "City, country, or region."},
            },
            "required": ["destination"],
        },
    },
    {
        "name": "trip_set_dates",
        "description": "Set the trip's start and end dates. Dates are ISO-8601 (YYYY-MM-DD).",
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "ISO-8601 YYYY-MM-DD."},
                "end_date": {"type": "string", "description": "ISO-8601 YYYY-MM-DD."},
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "trip_set_budget",
        "description": "Set the total budget for the trip and its currency.",
        "input_schema": {
            "type": "object",
            "properties": {
                "total_budget": {
                    "type": "number",
                    "description": "Total budget as a positive number, e.g. 1200.",
                },
                "currency": {
                    "type": "string",
                    "description": "ISO-4217 currency code, e.g. EUR, USD.",
                    "default": "EUR",
                },
            },
            "required": ["total_budget"],
        },
    },
    {
        "name": "trip_set_companions",
        "description": "Record how many people are travelling (including the user).",
        "input_schema": {
            "type": "object",
            "properties": {
                "companions": {"type": "integer", "minimum": 1},
                "note": {
                    "type": "string",
                    "description": "Optional label, e.g. 'solo', 'with partner', 'family of 4'.",
                },
            },
            "required": ["companions"],
        },
    },
    {
        "name": "trip_set_spending_style",
        "description": "Set spending style. One of: budget, balanced, comfortable.",
        "input_schema": {
            "type": "object",
            "properties": {
                "style": {
                    "type": "string",
                    "enum": ["budget", "balanced", "comfortable"],
                },
            },
            "required": ["style"],
        },
    },
    {
        "name": "trip_set_emergency_buffer",
        "description": "Set the emergency-buffer percentage of the total budget (0–50).",
        "input_schema": {
            "type": "object",
            "properties": {
                "percent": {"type": "integer", "minimum": 0, "maximum": 50},
            },
            "required": ["percent"],
        },
    },
    {
        "name": "build_buckets",
        "description": (
            "Propose and persist the bucket allocation for the trip, using the "
            "current spending_style + emergency_buffer_pct as defaults. "
            "Call this only once the required checklist items are all set."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "move_between_buckets",
        "description": "Transfer allocated funds between two existing buckets.",
        "input_schema": {
            "type": "object",
            "properties": {
                "from_bucket_name": {
                    "type": "string",
                    "description": (
                        "Source bucket category name, e.g. 'shopping' or 'food'. "
                        "Matches BucketCategory values."
                    ),
                },
                "to_bucket_name": {"type": "string"},
                "amount": {"type": "number", "minimum": 0.01},
            },
            "required": ["from_bucket_name", "to_bucket_name", "amount"],
        },
    },
    {
        "name": "add_planned_expense",
        "description": (
            "Record a planned (future) expense. Use is_paid=true if the user has "
            "already paid for it. category is one of: food, transport, "
            "accommodation, activities, shopping, emergency, other."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "amount": {"type": "number", "minimum": 0},
                "category": {
                    "type": "string",
                    "enum": [
                        "food",
                        "transport",
                        "accommodation",
                        "activities",
                        "shopping",
                        "emergency",
                        "other",
                    ],
                },
                "currency": {"type": "string", "default": "EUR"},
                "is_paid": {"type": "boolean", "default": False},
                "note": {"type": "string"},
            },
            "required": ["title", "amount"],
        },
    },
    {
        "name": "afford_check",
        "description": (
            "Check whether a hypothetical spend fits the remaining bucket + "
            "total budget. Non-mutating. Returns can_afford, bucket_remaining_after, "
            "total_remaining_after, projected daily safe-spend."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "minimum": 0.01},
                "category": {
                    "type": "string",
                    "enum": [
                        "food",
                        "transport",
                        "accommodation",
                        "activities",
                        "shopping",
                        "emergency",
                        "other",
                    ],
                },
                "description": {
                    "type": "string",
                    "description": (
                        "Free-text description of the spend (e.g. 'dinner at tapas 24'). "
                        "Used to infer the category when not provided."
                    ),
                },
            },
            "required": ["amount"],
        },
    },
    {
        "name": "simulate_spend",
        "description": "Alias of afford_check — preview impact of a hypothetical spend.",
        "input_schema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "minimum": 0.01},
                "category": {
                    "type": "string",
                    "enum": [
                        "food",
                        "transport",
                        "accommodation",
                        "activities",
                        "shopping",
                        "emergency",
                        "other",
                    ],
                },
            },
            "required": ["amount"],
        },
    },
]


# --------------------------------------------------------------------------
# Anthropic-powered agent
# --------------------------------------------------------------------------


class AnthropicPlannerAgent:
    """LLM-driven planner agent. Duck-types :class:`PlannerAgent`."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._fallback = PlannerAgent()
        self._client = None  # lazy-init — avoids cost if we never get called

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import anthropic
        except ImportError as exc:
            raise RuntimeError(
                "anthropic SDK not installed. Run `pip install 'anthropic>=0.45,<1.0'`."
            ) from exc
        self._client = anthropic.Anthropic(
            api_key=self._settings.anthropic_api_key_value()
        )
        return self._client

    # -- public entry point --------------------------------------------------

    def respond(
        self,
        session: Session,
        trip: Trip,
        user_text: str,
        *,
        extra_text: str = "",
        today: date | None = None,
    ) -> AgentTurn:
        if not self._settings.has_anthropic_credentials():
            return self._fallback.respond(
                session, trip, user_text, extra_text=extra_text, today=today
            )
        try:
            return self._respond_via_llm(
                session, trip, user_text, extra_text=extra_text, today=today
            )
        except Exception as exc:  # anthropic.APIError, RuntimeError, anything
            logger.warning(
                "Claude agent failed (%s: %s) — falling back to rule-based extractor.",
                type(exc).__name__,
                exc,
            )
            return self._fallback.respond(
                session, trip, user_text, extra_text=extra_text, today=today
            )

    # -- internals ----------------------------------------------------------

    def _respond_via_llm(
        self,
        session: Session,
        trip: Trip,
        user_text: str,
        *,
        extra_text: str,
        today: date | None,
    ) -> AgentTurn:
        import anthropic  # local import so module load without SDK still works

        client = self._get_client()
        checklist = agent_state.get_checklist(session, trip)

        # Single user turn carrying the trip state + checklist + input.
        # No cross-turn history on purpose — checklist + trip state already
        # serve as durable memory across turns.
        body = _build_user_turn(trip, checklist, user_text, extra_text)

        messages: list[dict[str, Any]] = [{"role": "user", "content": body}]
        actions: list[dict[str, Any]] = []
        text_reply = ""

        for _ in range(MAX_TOOL_ITERATIONS):
            response = client.messages.create(
                model=LLM_MODEL_ID,
                max_tokens=MAX_TOKENS_PER_CALL,
                # Top-level auto-caching: caches the stable system prompt (+
                # tools, which render before system). Once the prompt exceeds
                # the ~2K-token cache floor, repeated calls read from cache
                # at ~0.1x cost. Under the floor, Anthropic silently skips
                # caching — no error, just `cache_read_input_tokens == 0`.
                cache_control={"type": "ephemeral"},
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                    }
                ],
                tools=_TOOL_SCHEMAS,
                messages=messages,
            )

            # Accumulate any text the model emitted along with tool calls.
            text_chunks = [
                block.text for block in response.content if block.type == "text"
            ]
            if text_chunks:
                text_reply = "\n".join(text_chunks).strip()

            if response.stop_reason != "tool_use":
                break

            # Echo assistant content back into history + run every tool_use.
            messages.append({"role": "assistant", "content": response.content})

            tool_results: list[dict[str, Any]] = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                result = _execute_tool(block.name, dict(block.input), trip.id)  # type: ignore[arg-type]
                actions.append({"tool": block.name, "result": result})
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result, default=_json_default),
                        "is_error": not result.get("ok", False),
                    }
                )
            messages.append({"role": "user", "content": tool_results})

        # Pull tool-call side effects (separate session.commit()s) into view.
        session.refresh(trip)
        _sync_checklist(checklist, trip, actions)
        checklist = agent_state.save_checklist(session, trip, checklist)

        reply = text_reply or prompts.GREETING
        return AgentTurn(
            reply=reply,
            actions=actions,
            checklist=checklist,
            # We ran via tool calls, not the regex extractor. Return an empty
            # ExtractedFacts so callers that persist it don't misattribute.
            extracted=extractors.ExtractedFacts(),
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _build_user_turn(
    trip: Trip, checklist: Checklist, user_text: str, extra_text: str
) -> str:
    """Compose a single user-message body: trip state + checklist + input."""
    state_lines = [
        f"- id: {trip.id}",
        f"- name: {trip.name}",
        f"- destination: {trip.destination or '(not set)'}",
        f"- dates: {trip.start_date or '(?)'} → {trip.end_date or '(?)'}",
        f"- total_budget: {trip.total_budget if trip.total_budget is not None else '(not set)'} {trip.currency}",
        f"- spending_style: {trip.spending_style.value}",
        f"- companions: {trip.companions}" + (f" ({trip.companions_note})" if trip.companions_note else ""),
        f"- emergency_buffer_pct: {trip.emergency_buffer_pct}",
        f"- bunq_account_linked: {'yes' if trip.bunq_account_id else 'no'}",
        f"- buckets_built: {'yes' if trip.buckets else 'no'}",
    ]
    checklist_lines = [
        f"- [{'x' if i.status == 'answered' else ' '}] {i.label}: {i.value or '—'}"
        for i in checklist.items
    ]

    parts = [
        "CURRENT TRIP STATE",
        "\n".join(state_lines),
        "",
        "CHECKLIST",
        "\n".join(checklist_lines),
        "",
    ]
    if extra_text:
        parts.extend(
            [
                "ATTACHED DOCUMENT TEXT (extracted from uploaded files)",
                extra_text.strip()[:4000],
                "",
            ]
        )
    parts.append("USER MESSAGE")
    parts.append(user_text.strip() or "(no text — files only)")
    return "\n".join(parts)


def _execute_tool(name: str, args: dict[str, Any], trip_id: int) -> dict[str, Any]:
    """Dispatch a Claude-initiated tool call into the typed tool layer."""
    args = dict(args)  # don't mutate Anthropic's object
    try:
        if name == "trip_set_destination":
            return trip_tools.trip_set_destination(trip_id, **args)
        if name == "trip_set_dates":
            return trip_tools.trip_set_dates(trip_id, **args)
        if name == "trip_set_budget":
            return trip_tools.trip_set_budget(trip_id, **args)
        if name == "trip_set_companions":
            return trip_tools.trip_set_companions(trip_id, **args)
        if name == "trip_set_spending_style":
            return trip_tools.trip_set_spending_style(trip_id, **args)
        if name == "trip_set_emergency_buffer":
            return trip_tools.trip_set_emergency_buffer(trip_id, **args)
        if name == "build_buckets":
            return budget_tools.build_buckets(trip_id)
        if name == "move_between_buckets":
            return _dispatch_move_between_buckets(trip_id, args)
        if name == "add_planned_expense":
            return transaction_tools.add_planned_expense(trip_id, **args)
        if name == "afford_check":
            return transaction_tools.afford_check(trip_id, **args)
        if name == "simulate_spend":
            return transaction_tools.simulate_spend(trip_id, **args)
        return {
            "ok": False,
            "error_code": "unknown_tool",
            "message": f"Unknown tool: {name}",
        }
    except TypeError as exc:
        return {
            "ok": False,
            "error_code": "validation_error",
            "message": f"Invalid arguments for {name}: {exc}",
        }


def _dispatch_move_between_buckets(trip_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """Resolve bucket names (from the LLM) into bucket ids before calling the tool."""
    from ..database import get_engine
    from ..models import Bucket
    from sqlmodel import Session as _Session, select

    from_name = str(args.get("from_bucket_name", "")).strip().lower()
    to_name = str(args.get("to_bucket_name", "")).strip().lower()
    amount = args.get("amount")
    if not from_name or not to_name or amount is None:
        return {
            "ok": False,
            "error_code": "validation_error",
            "message": "move_between_buckets requires from_bucket_name, to_bucket_name, amount.",
        }
    with _Session(get_engine()) as s:
        rows = s.exec(select(Bucket).where(Bucket.trip_id == trip_id)).all()
    from_id = _match_bucket(rows, from_name)
    to_id = _match_bucket(rows, to_name)
    if from_id is None or to_id is None:
        known = ", ".join(b.category.value for b in rows)
        return {
            "ok": False,
            "error_code": "not_found",
            "message": f"Could not match bucket names. Known: {known}.",
        }
    return budget_tools.move_between_buckets(trip_id, from_id, to_id, amount)


def _match_bucket(rows, token: str) -> int | None:
    token = token.lower().strip()
    for b in rows:
        if b.category.value == token:
            return b.id
    for b in rows:
        if token in b.name.lower():
            return b.id
    return None


def _sync_checklist(
    checklist: Checklist, trip: Trip, actions: list[dict[str, Any]]
) -> None:
    """Mirror trip state + tool-call outcomes into the checklist."""
    if trip.destination:
        cl.set_item(checklist, cl.ITEM_DESTINATION, value=trip.destination)
    if trip.start_date and trip.end_date:
        cl.set_item(
            checklist,
            cl.ITEM_DATES,
            value=f"{trip.start_date.isoformat()} → {trip.end_date.isoformat()}",
        )
    if trip.total_budget is not None:
        cl.set_item(
            checklist,
            cl.ITEM_TOTAL_BUDGET,
            value=f"{trip.total_budget} {trip.currency}",
        )
    # Companions are always set (default 1), so mark answered once we've
    # explicitly touched them via a tool call.
    if any(a["tool"] == "trip_set_companions" and a["result"].get("ok") for a in actions):
        label = (
            "solo"
            if trip.companions == 1
            else f"{trip.companions} travellers"
            + (f" ({trip.companions_note})" if trip.companions_note else "")
        )
        cl.set_item(checklist, cl.ITEM_COMPANIONS, value=label)
    if any(a["tool"] == "trip_set_spending_style" and a["result"].get("ok") for a in actions):
        cl.set_item(
            checklist, cl.ITEM_SPENDING_STYLE, value=trip.spending_style.value
        )
    if any(
        a["tool"] == "trip_set_emergency_buffer" and a["result"].get("ok") for a in actions
    ):
        cl.set_item(
            checklist, cl.ITEM_EMERGENCY_BUFFER, value=f"{trip.emergency_buffer_pct}%"
        )
    for action in actions:
        if action["tool"] == "add_planned_expense" and action["result"].get("ok"):
            expense = (
                action["result"].get("data", {}).get("planned_expense", {}) or {}
            )
            item_id = (
                cl.ITEM_PAID_EXPENSES if expense.get("is_paid") else cl.ITEM_PLANNED_EXPENSES
            )
            cl.set_item(
                checklist,
                item_id,
                value=f"{expense.get('amount')} {expense.get('currency', trip.currency)}",
            )


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    try:
        return asdict(value)
    except TypeError:
        return str(value)
