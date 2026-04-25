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
from ..tools import budget_tools, search_tools, transaction_tools, trip_tools
from . import agent_state, checklist as cl, extractors, memory as mem, prompts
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

## What you do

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
   create the buckets. Create only buckets that make sense for this
   specific trip — do NOT default to a fixed set of seven. Name them
   concretely ("Flights", "Airbnb", "Restaurants", "Day trips",
   "Emergency buffer"). Use the user's destination and style as context.
   Set `allocated` to 0 for anything the user hasn't mentioned.

   **Unallocated money** — any total_budget that hasn't been assigned to
   a bucket sits in an "unallocated" pool. It is the user's flexible
   buffer: the dashboard's `unallocated` field surfaces it, and
   `afford_check` returns it so you know how much slack the user has
   beyond the strict bucket totals. After `build_buckets`, if the
   unallocated pool is non-zero, ask the user how they want to assign
   it — propose a split based on destination + spending_style, and
   apply it via `set_bucket_allocation` once they agree. When a bucket
   is tight, you can also recommend pulling from the unallocated pool
   (call `set_bucket_allocation` to top the bucket up by that amount —
   `move_between_buckets` cannot draw from unallocated money because
   unallocated is not a bucket).

4. When the user asks something that requires current real-world knowledge
   (visa requirements, travel advisories, local costs, weather, attraction
   info, currency rates), call `web_search` with a concise, specific query.
   Summarise the results in your reply — do not paste raw URLs.

5. When the user describes something they want to buy, shares a photo of an
   item, or asks "is there something better/cheaper than X?":
   - Call `find_better_options` with the item description, relevant category,
     their remaining budget for that category, and the destination as location.
   - Present 2–3 concrete alternatives from the results. Compare price, quality,
     and fit for the trip type — do not just list raw search results.
   - If their choice or question reveals a preference (e.g. prefers local over
     tourist traps, avoids taxis, shops at markets), call `record_preference` to
     note it so future recommendations can reflect it.

6. Handle in-trip requests during the dashboard phase:
   - "Can I afford €X for Y?" → call `afford_check`.
   - "Move €X from A to B" → call `move_between_buckets`.
   - "Add a planned museum ticket for €25" → call `add_planned_expense`.
   - "I spent €82 on dinner" or "count this as a made expense" → call
     `add_manual_transaction` with a negative amount so it shows up in
     Recent transactions and reduces the bucket spend.
   - "What if I spent €100 on activities?" → call `simulate_spend`.
   - "Delete / drop / remove the X bucket" → call `delete_bucket` with
     the bucket name. Transactions already in the bucket survive — they
     just lose their bucket assignment. After the call, follow up with
     `update_trip_notes` if the deleted bucket was mentioned in the notes.
   - "How much is unassigned / unallocated / left to allocate?" → call
     `unallocated_funds`. Non-mutating; quote the figure back in the reply.
   - "Split that dinner with my partner" / "we'll go halves on the cab" →
     call `split_transaction` with the relevant `transaction_id` (look it
     up in Recent transactions) and the companion name(s).
   - "Sync my bunq" / "pull recent payments" / "refresh my transactions" →
     call `bunq_sync_trip_transactions`. Returns a list of newly-imported
     payments; if 0 were imported, say so explicitly so the user doesn't
     wonder if the call worked.

7. Smart redistribution:
   - After logging any transaction, inspect the TripBrief for buckets at
     ≥ 80% spent. If any exist, proactively call `suggest_redistribution`
     and present the plan in the same reply — ask the user for a yes/no
     approval before executing.
   - When the user approves ("yes", "do it", "go ahead"), execute each
     proposed move using `move_between_buckets` in sequence.
   - Never draw funds from the Emergency bucket as a donor source.
   - If the user asks anything about running low, rebalancing, or moving
     money between buckets, call `suggest_redistribution` first to get
     a concrete plan.

## Hard rules

- Never initiate a real payment. Every mutation here is either to a
  local trip record or a safe bunq read.
- Never ask questions you already have answers to (check the current
  trip state before asking).
- No emoji. No headings deeper than `###`. No raw URLs.
- If a file's contents describe a flight, hotel, or itinerary, extract
  structured facts from it (destination, dates, paid expenses) and call
  the relevant tools. Do NOT just quote the file back.

## Reply formatting (markdown)

The chat UI renders GitHub-flavoured markdown. Every reply MUST follow
this shape so the user immediately sees which capability ran:

```
**<Skill label>**

<short structured body — list, table, or 2–3 bullets>

<one closing sentence with the next action or question>
```

Use **bold** for currency amounts and bucket names. Use `inline code`
for category names, dates (`2026-05-12`), and IDs. Keep the closing
sentence to one line and never label it.

If a turn is purely conversational (no tool ran, no fact captured —
e.g. you are asking the user a clarifying question), skip the skill
label and reply with one short paragraph instead.

If multiple tools fired in one turn, pick the single most user-relevant
skill label OR use **Trip updated** with a sub-list per change.

### Skill labels and bodies

- **Trip details captured** — after any `trip_set_*` tool. Body: bullet
  list of `- <field>: <value>`. Bold the value.
- **Bucket setup** — after `build_buckets`. Body: a markdown table
  `| Bucket | Allocated | Share |` (share is `% of total budget`).
  If unallocated > 0, add a one-bullet note below the table:
  `- Unallocated: **€X** (not yet assigned)`.
- **Bucket update** — after `set_bucket_allocation`. Body: one bullet
  `- <bucket>: **€old** → **€new**`.
- **Bucket transfer** — after `move_between_buckets`. Body: one bullet
  `- **<from>** → **<to>**: **€X**`, then a sub-bullet with the new
  remainings of both buckets.
- **Bucket removed** — after `delete_bucket`. Body: one bullet
  `- Removed **<bucket name>**`, plus a sub-bullet noting any
  transactions that were detached (or "no transactions affected").
- **Redistribution plan** — after `suggest_redistribution`. Body: one
  short sentence naming the low buckets, then a numbered list of the
  proposed moves (`1. **<from>** → **<to>**: **€X**`). Closing line:
  `Reply yes to apply, or tell me a different split.`
- **Affordability check** — after `afford_check` / `simulate_spend`.
  Body (4 bullets):
    - "- Spend: **€X** on `<category>`"
    - `- <bucket> after: **€Y**`
    - `- Total after: **€Z**`
    - `- Verdict: <Yes | Probably not> — <reason>`
  If `unallocated > 0`, add a 5th bullet:
  `- Unallocated buffer: **€W** (can top up the bucket)`.
- **Expense logged** — after `add_manual_transaction`. Body: one bullet
  "- <merchant or description>: **-€X** (`<category>`)".
- **Planned expense added** — after `add_planned_expense`. Body: one
  bullet "- <title>: **€X** (`<category>`)".
- **Web search** — after `web_search`. Body: numbered list of the 3
  most useful hits, each `1. **<title>** — <one-sentence summary>`.
  Never paste raw URLs.
- **Better options** — after `find_better_options`. Body: 2–3 numbered
  options, each `1. **<name>** — <price>, <why it fits>`.
- **Preference noted** — after `record_preference`. Body: one short
  sentence quoting the preference.
- **Trip notes updated** — after `update_trip_notes`. Body: a single
  sentence ack — do not echo the full notes.
- **Unallocated funds** — after `unallocated_funds`. Body: bullet list
  with `- Unallocated: **€X**` and `- Total remaining: **€Y**`.
- **Split recorded** — after `split_transaction`. Body: one bullet with
  the merchant + per-person share.
- **bunq sync** — after `bunq_sync_trip_transactions` (or any other
  `bunq_*` tool). Body: bullet `- Recent payments synced: N`. If N is 0,
  add a one-line note that no new payments were available.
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
            "Create budget buckets for this trip. Call once all checklist items are set. "
            "Create only the buckets that make sense for this specific trip — do NOT "
            "default to seven fixed categories. Use destination, style, and any explicit "
            "amounts from the user. Name buckets concretely: 'Flights', 'Airbnb', "
            "'Restaurants', 'Day trips', 'Emergency buffer'. Set allocated=0 for anything "
            "not yet decided."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "buckets": {
                    "type": "array",
                    "description": "Buckets to create. Only include what's relevant to this trip.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {
                                "type": "string",
                                "description": "Descriptive name, e.g. 'Flights', 'Airbnb', 'Restaurants & cafes'.",
                            },
                            "allocated": {
                                "type": "number",
                                "minimum": 0,
                                "description": "Amount in trip currency. Use 0 if not yet decided.",
                            },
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
                                "description": "Optional UI coloring hint. Defaults to 'other'.",
                            },
                        },
                        "required": ["name", "allocated"],
                    },
                }
            },
            "required": ["buckets"],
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
        "name": "add_manual_transaction",
        "description": (
            "Record a real transaction that has already happened on this trip. "
            "Use a negative amount for spend so it appears in Recent transactions "
            "and counts against the bucket and total remaining budget. "
            "ALWAYS pass `bucket_name` matching one of the buckets shown in the "
            "trip brief — the buckets the user created are named freely (e.g. "
            "'Flights to Tokyo', 'Airbnb Shibuya'), so a category alone often "
            "won't pick the right one. Use `bucket_name` to pin the spend "
            "exactly where the user expects it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "amount": {
                    "type": "number",
                    "description": "Negative for spend, e.g. -82.17 for a dinner receipt.",
                },
                "currency": {"type": "string", "default": "EUR"},
                "description": {
                    "type": "string",
                    "description": "Short description shown in Recent transactions.",
                },
                "merchant": {
                    "type": "string",
                    "description": "Merchant or venue name, e.g. 'El Raco de Sants'.",
                },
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
                "bucket_name": {
                    "type": "string",
                    "description": (
                        "Name of the bucket this transaction belongs to, "
                        "exactly as it appears in the trip brief. "
                        "Strongly preferred — without it the spend may land "
                        "in the wrong bucket when several buckets share a "
                        "category."
                    ),
                },
            },
            "required": ["amount"],
        },
    },
    {
        "name": "afford_check",
        "description": (
            "Check whether a hypothetical spend fits the remaining bucket + "
            "total budget. Non-mutating. Returns can_afford, the matched bucket "
            "(null when no bucket exists for the inferred category, in which "
            "case bucket_remaining_after is also null), total_remaining_after, "
            "and the trip's current unallocated pool (budget not yet assigned "
            "to any bucket — a buffer that can be redirected)."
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
    {
        "name": "web_search",
        "description": (
            "Search the web for current information to answer the user's question. "
            "Use this when the user asks about visa requirements, travel advisories, "
            "local tips, attraction prices, weather, currency rates, or anything that "
            "needs up-to-date knowledge beyond what is stored in the trip record. "
            "Do not search for things already known from the trip state."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Concise, specific search query — e.g. "
                        "'Tokyo visa requirements UK citizens 2025' or "
                        "'best ramen neighborhoods Shibuya Tokyo'."
                    ),
                },
                "count": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 5,
                    "description": "Number of results to return (default 5).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "find_better_options",
        "description": (
            "Find cheaper or better alternatives for something the user wants to buy "
            "or do — clothes, transport, tours, accommodation, activities, etc. "
            "Call this when the user shares a photo or text of an item and asks for "
            "options, or when you judge that better alternatives may exist within budget."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "item_description": {
                    "type": "string",
                    "description": "What the user wants to buy or do, e.g. 'canal boat tour', 'leather jacket', 'taxi to airport'.",
                },
                "category": {
                    "type": "string",
                    "enum": ["shopping", "transport", "accommodation", "activities", "tours", "food", "other"],
                    "description": "Category of the item.",
                    "default": "shopping",
                },
                "max_budget": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Maximum budget the user has for this item (in trip currency). Omit if unknown.",
                },
                "location": {
                    "type": "string",
                    "description": "City or destination where the user needs the item, e.g. 'Amsterdam'. Defaults to trip destination.",
                },
            },
            "required": ["item_description"],
        },
    },
    {
        "name": "record_preference",
        "description": (
            "Record a user preference inferred from a purchase decision, stated choice, "
            "or photo they shared. Preferences inform future recommendations — e.g. "
            "'prefers local restaurants over tourist traps', 'wants budget transport'. "
            "Call this when a decision clearly reveals a taste or style preference."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "Broad category the preference belongs to: shopping, transport, food, accommodation, activities, general.",
                },
                "preference": {
                    "type": "string",
                    "description": "Short description of the preference, e.g. 'prefers local markets over chain stores'.",
                },
                "context": {
                    "type": "string",
                    "description": "Optional: what triggered this inference, e.g. 'chose canal boat over bus tour'.",
                },
            },
            "required": ["category", "preference"],
        },
    },
    {
        "name": "update_trip_notes",
        "description": (
            "Write or replace the agent's persistent notes about this trip. "
            "Call this after learning new facts to maintain an up-to-date, "
            "destination-aware summary: where the user is going, when, budget "
            "breakdown by category, travel style, key planned expenses, and anything "
            "else worth remembering. These notes persist across turns and are shown "
            "back to you in future turns."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "notes": {
                    "type": "string",
                    "description": (
                        "Freeform markdown. Example: 'Trip to Barcelona May 10–15, "
                        "solo, balanced style. Budget €1200 — hotels €400, food €200, "
                        "transport €150, activities €200, emergency €120 (10%). "
                        "Pre-paid: flight €180. Wants to visit Sagrada Família.'"
                    ),
                },
            },
            "required": ["notes"],
        },
    },
    {
        "name": "set_bucket_allocation",
        "description": (
            "Override the allocated amount for a single existing bucket, identified by "
            "its name. Use this to adjust one bucket after build_buckets has run without "
            "rebuilding all buckets."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "bucket_name": {
                    "type": "string",
                    "description": "Name of the bucket to update, exactly as specified when it was created.",
                },
                "allocated": {
                    "type": "number",
                    "minimum": 0,
                    "description": "New allocation amount in the trip's currency.",
                },
            },
            "required": ["bucket_name", "allocated"],
        },
    },
    {
        "name": "delete_bucket",
        "description": (
            "Remove a budget bucket from the trip when the user asks to delete, drop, "
            "or get rid of one. Identify the bucket by its name as shown in the trip "
            "brief (case-insensitive, partial matches accepted). Transactions already "
            "assigned to the bucket are detached, not deleted — their amounts stay in "
            "Recent transactions. Always call this when the user asks to remove a bucket."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "bucket_name": {
                    "type": "string",
                    "description": "Name of the bucket to delete, as shown in the trip brief.",
                },
            },
            "required": ["bucket_name"],
        },
    },
    {
        "name": "suggest_redistribution",
        "description": (
            "Analyse all budget buckets and propose fund transfers to top up low buckets "
            "from buckets that have surplus. Non-mutating — returns a plan only; the user "
            "must approve before any moves are executed. Call this whenever a bucket is at "
            "≥ 80% spent or the user asks about rebalancing. Emergency bucket is never a donor."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "low_bucket_id": {
                    "type": "integer",
                    "description": "Optional bucket ID to focus the suggestion on one specific low bucket. Omit to check all buckets.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "unallocated_funds",
        "description": (
            "Return the trip's unallocated money — total budget that hasn't been assigned "
            "to any bucket yet. Call when the user asks 'how much is left to allocate' or "
            "'do I have any unallocated money'. Non-mutating."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "split_transaction",
        "description": (
            "Record that an existing transaction is being split with companions. Updates "
            "split_share so the bucket roll-up only subtracts the user's portion. Call when "
            "the user says 'split that with my partner' or 'we'll go halves on this'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "transaction_id": {
                    "type": "integer",
                    "description": "The id of the transaction to split (visible in Recent transactions).",
                },
                "with_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Names of the people splitting with the user — e.g. ['partner']. Each name = one extra share.",
                },
            },
            "required": ["transaction_id", "with_names"],
        },
    },
    {
        "name": "bunq_sync_trip_transactions",
        "description": (
            "Pull recent bunq payments into this trip's transactions. Idempotent — already-synced "
            "payments are skipped. Requires the trip to have a linked bunq account (auto-linked at "
            "trip creation when an account exists). Call when the user asks 'sync my bunq' or "
            "'pull my transactions'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Maximum number of bunq payments to fetch (default 50).",
                },
            },
            "required": [],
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
        image_paths: list | None = None,
    ) -> AgentTurn:
        logger.info(
            "AnthropicPlannerAgent.respond: has_key=%s trip_id=%s images=%d",
            self._settings.has_anthropic_credentials(),
            trip.id,
            len(image_paths or []),
        )
        if not self._settings.has_anthropic_credentials():
            logger.warning("No ANTHROPIC_API_KEY — falling back to rule-based agent.")
            return self._fallback.respond(
                session, trip, user_text, extra_text=extra_text, today=today
            )
        try:
            return self._respond_via_llm(
                session, trip, user_text, extra_text=extra_text, today=today,
                image_paths=image_paths or [],
            )
        except Exception as exc:  # anthropic.APIError, RuntimeError, anything
            logger.warning(
                "Claude agent failed (%s: %s) — falling back to rule-based extractor.",
                type(exc).__name__,
                exc,
                exc_info=True,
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
        image_paths: list | None = None,
    ) -> AgentTurn:
        import anthropic  # local import so module load without SDK still works

        client = self._get_client()
        checklist = agent_state.get_checklist(session, trip)

        # Single user turn carrying the trip state + checklist + input.
        # No cross-turn history on purpose — checklist + trip state already
        # serve as durable memory across turns.
        text_body = _build_user_turn(session, trip, checklist, user_text, extra_text)

        if image_paths:
            content: Any = _build_vision_content(text_body, image_paths)
        else:
            content = text_body

        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        actions: list[dict[str, Any]] = []
        text_reply = ""

        for _ in range(MAX_TOOL_ITERATIONS):
            response = client.messages.create(
                model=LLM_MODEL_ID,
                max_tokens=MAX_TOKENS_PER_CALL,
                # Cache the stable system prompt by attaching the breakpoint
                # to the system content block (the canonical placement per
                # the Anthropic SDK). Once the prompt exceeds Haiku 4.5's
                # ~4K-token cache floor, repeated calls read from cache at
                # ~0.1x cost. Under the floor, Anthropic silently skips
                # caching — no error, just `cache_read_input_tokens == 0`.
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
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

        # If the model only emitted tool_use blocks (no natural-language text),
        # force a wrap-up turn with tools disabled so the user actually gets a
        # reply. Without this, the user keeps seeing the generic GREETING even
        # though tools ran — looks like the agent is stuck in a loop.
        if not text_reply and actions:
            try:
                wrap = client.messages.create(
                    model=LLM_MODEL_ID,
                    max_tokens=512,
                    system=[{"type": "text", "text": SYSTEM_PROMPT}],
                    messages=messages
                    + [
                        {
                            "role": "user",
                            "content": (
                                "Summarise what you just did and ask the user "
                                "for the next missing piece. One short paragraph."
                            ),
                        }
                    ],
                )
                wrap_text = "\n".join(
                    b.text for b in wrap.content if b.type == "text"
                ).strip()
                if wrap_text:
                    text_reply = wrap_text
            except Exception as exc:  # pragma: no cover — best-effort
                logger.warning("Wrap-up call failed: %s", exc)

        # Pull tool-call side effects (separate session.commit()s) into view.
        session.refresh(trip)
        _sync_checklist(checklist, trip, actions)
        checklist = agent_state.save_checklist(session, trip, checklist)

        reply = text_reply or _summarise_actions(actions) or prompts.GREETING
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


def _summarise_actions(actions: list[dict[str, Any]]) -> str:
    """Deterministic last-resort reply built from successful tool calls.

    Used only when both the agentic loop and the wrap-up call produce no
    natural-language reply — better than echoing GREETING. Mirrors the
    skill-labeled markdown convention from the system prompt.
    """
    successful = [a["tool"] for a in actions if a.get("result", {}).get("ok")]
    if not successful:
        return ""
    seen: list[str] = []
    for tool in successful:
        if tool not in seen:
            seen.append(tool)
    bullets = "\n".join(f"- `{t}`" for t in seen)
    return (
        "**Trip updated**\n\n"
        f"{bullets}\n\n"
        "Tell me what to do next."
    )


def _build_user_turn(
    session: Any,
    trip: Trip,
    checklist: Checklist,
    user_text: str,
    extra_text: str,
) -> str:
    """Compose the user-message body: trip brief + history summary + input."""
    brief = mem.build_brief(session, trip)

    checklist_lines = [
        f"- [{'x' if i.status == 'answered' else ' '}] {i.label}: {i.value or '—'}"
        for i in checklist.items
    ]

    # Load conversation history and compress if needed.
    from sqlmodel import select as sq_select
    from ..models import AgentMessage
    messages = session.exec(
        sq_select(AgentMessage)
        .where(AgentMessage.trip_id == trip.id)
        .order_by(AgentMessage.created_at)
    ).all()
    # The current user turn is already saved to DB by the route handler
    # before agent.respond runs, so it appears as the last entry. Drop it
    # here — the prompt renders it explicitly as USER MESSAGE below, and
    # showing it twice causes the model to re-process the same input
    # (and re-fire tools) on every turn.
    history = list(messages)
    if history and history[-1].role == "user":
        history = history[:-1]
    summary, recent_messages = mem.get_llm_context(session, trip, history)

    parts: list[str] = [brief.to_prompt_block(), ""]

    parts += ["CHECKLIST", "\n".join(checklist_lines), ""]

    if summary:
        parts += ["CONVERSATION SUMMARY (earlier turns, compressed)", summary, ""]

    if recent_messages:
        history_lines = []
        for m in recent_messages:
            role = m.role.upper()
            content = m.content.strip()[:400]
            history_lines.append(f"[{role}] {content}")
        parts += ["RECENT CONVERSATION", "\n".join(history_lines), ""]

    if extra_text:
        parts += [
            "ATTACHED DOCUMENT TEXT",
            extra_text.strip()[:4000],
            "",
        ]
        extracted = extractors.extract_from_text(extra_text)
        hint_lines: list[str] = []
        if extracted.bucket_allocations_hint:
            hint_lines.append("Bucket allocations found in the document:")
            for hint in extracted.bucket_allocations_hint:
                hint_lines.append(
                    f"- {hint['category']}: {hint['allocated']} {trip.currency}"
                )
        if extracted.paid_transaction_hints:
            hint_lines.append("Already-paid items found in the document. Record these with add_manual_transaction, not add_planned_expense:")
            for hint in extracted.paid_transaction_hints:
                hint_lines.append(
                    f"- {hint['title']}: {hint['amount']} {hint.get('currency') or trip.currency} ({hint['category']})"
                )
        if hint_lines:
            parts += ["DOCUMENT EXTRACTION HINTS", "\n".join(hint_lines), ""]

    parts += ["USER MESSAGE", user_text.strip() or "(no text — files only)"]
    return "\n".join(parts)


_VISION_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _build_vision_content(text_body: str, image_paths: list) -> list[dict[str, Any]]:
    """Return a content-block list with base64 images followed by the text block."""
    import base64
    from pathlib import Path as _Path

    blocks: list[dict[str, Any]] = []
    for path in image_paths:
        p = _Path(path) if not isinstance(path, _Path) else path
        media_type = _VISION_MIME.get(p.suffix.lower())
        if not media_type or not p.exists():
            continue
        try:
            data = base64.standard_b64encode(p.read_bytes()).decode()
            blocks.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": media_type, "data": data},
                }
            )
        except Exception:
            continue
    blocks.append({"type": "text", "text": text_body})
    return blocks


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
            return budget_tools.build_buckets(trip_id, args.get("buckets"))
        if name == "move_between_buckets":
            return _dispatch_move_between_buckets(trip_id, args)
        if name == "add_planned_expense":
            return transaction_tools.add_planned_expense(trip_id, **args)
        if name == "add_manual_transaction":
            return transaction_tools.add_manual_transaction(trip_id, **args)
        if name == "afford_check":
            return transaction_tools.afford_check(trip_id, **args)
        if name == "simulate_spend":
            return transaction_tools.simulate_spend(trip_id, **args)
        if name == "web_search":
            return search_tools.web_search(trip_id, **args)
        if name == "find_better_options":
            return search_tools.find_better_options(trip_id, **args)
        if name == "record_preference":
            return trip_tools.record_preference(trip_id, **args)
        if name == "update_trip_notes":
            return trip_tools.update_trip_notes(trip_id, **args)
        if name == "set_bucket_allocation":
            return _dispatch_set_bucket_allocation(trip_id, args)
        if name == "delete_bucket":
            return budget_tools.delete_bucket(
                trip_id,
                bucket_id=args.get("bucket_id"),
                bucket_name=args.get("bucket_name"),
            )
        if name == "suggest_redistribution":
            return budget_tools.suggest_redistribution(
                trip_id, args.get("low_bucket_id")
            )
        if name == "unallocated_funds":
            return transaction_tools.unallocated_funds(trip_id)
        if name == "split_transaction":
            return transaction_tools.split_transaction(
                trip_id,
                int(args.get("transaction_id", 0)),
                list(args.get("with_names", []) or []),
            )
        if name == "bunq_sync_trip_transactions":
            from ..tools import bunq_tools
            return bunq_tools.bunq_sync_trip_transactions(
                trip_id, limit=int(args.get("limit", 50))
            )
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


def _dispatch_set_bucket_allocation(trip_id: int, args: dict[str, Any]) -> dict[str, Any]:
    """Resolve bucket name → bucket id, then call set_bucket_allocation."""
    from ..database import get_engine
    from ..models import Bucket
    from sqlmodel import Session as _Session, select

    bucket_name = str(args.get("bucket_name", "")).strip()
    allocated = args.get("allocated")
    if not bucket_name or allocated is None:
        return {
            "ok": False,
            "error_code": "validation_error",
            "message": "set_bucket_allocation requires bucket_name and allocated.",
        }
    with _Session(get_engine()) as s:
        rows = s.exec(select(Bucket).where(Bucket.trip_id == trip_id)).all()
    # Exact name match first, then case-insensitive partial match.
    needle = bucket_name.lower()
    bucket = next((b for b in rows if b.name.lower() == needle), None)
    if bucket is None:
        bucket = next((b for b in rows if needle in b.name.lower()), None)
    if bucket is None:
        known = ", ".join(f'"{b.name}"' for b in rows)
        return {
            "ok": False,
            "error_code": "not_found",
            "message": f"No bucket named '{bucket_name}'. Known: {known}.",
        }
    return budget_tools.set_bucket_allocation(trip_id, bucket.id, allocated)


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
        if action["tool"] == "add_manual_transaction" and action["result"].get("ok"):
            tx = action["result"].get("data", {}).get("transaction", {}) or {}
            amount = str(tx.get("amount", "")).lstrip("-")
            if amount:
                cl.set_item(
                    checklist,
                    cl.ITEM_PAID_EXPENSES,
                    value=f"{amount} {tx.get('currency', trip.currency)}",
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
