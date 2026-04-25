"""Tool registry — binds agent tool names to typed Python functions.

Tools are framework-agnostic callables that return JSON-serialisable
dicts. The registry exists so the planner agent (and any external caller)
can discover, list, and execute tools uniformly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..tools import budget_tools, bunq_tools, search_tools, transaction_tools, trip_tools


@dataclass
class ToolSpec:
    name: str
    description: str
    fn: Callable[..., dict[str, Any]]


_SPECS: list[ToolSpec] = [
    # Trip tools
    ToolSpec("trip_update", trip_tools.trip_update.__doc__ or "Update trip fields.", trip_tools.trip_update),
    ToolSpec("trip_set_destination", "Set trip destination.", trip_tools.trip_set_destination),
    ToolSpec("trip_set_dates", "Set trip start/end dates.", trip_tools.trip_set_dates),
    ToolSpec("trip_set_budget", "Set trip total budget.", trip_tools.trip_set_budget),
    ToolSpec("trip_set_spending_style", "Set spending style.", trip_tools.trip_set_spending_style),
    ToolSpec("trip_set_companions", "Set number of companions.", trip_tools.trip_set_companions),
    ToolSpec("trip_set_emergency_buffer", "Set emergency buffer percent.", trip_tools.trip_set_emergency_buffer),
    ToolSpec("update_trip_notes", "Write destination-aware notes about the trip.", trip_tools.update_trip_notes),
    # Budget tools
    ToolSpec("build_buckets", "Build default buckets from trip parameters.", budget_tools.build_buckets),
    ToolSpec("move_between_buckets", "Transfer allocation between buckets.", budget_tools.move_between_buckets),
    ToolSpec("set_bucket_allocation", "Override one bucket's allocation.", budget_tools.set_bucket_allocation),
    ToolSpec(
        "delete_bucket",
        "Remove a bucket from the trip. Detaches any transactions assigned to it.",
        budget_tools.delete_bucket,
    ),
    ToolSpec(
        "suggest_redistribution",
        "Analyse budget buckets and propose fund transfers to top up low buckets from surplus ones. Non-mutating — presents a plan for user approval.",
        budget_tools.suggest_redistribution,
    ),
    # Transaction tools
    ToolSpec("add_planned_expense", "Add a planned expense.", transaction_tools.add_planned_expense),
    ToolSpec("add_manual_transaction", "Record a manual transaction.", transaction_tools.add_manual_transaction),
    ToolSpec("split_transaction", "Split a transaction with companions.", transaction_tools.split_transaction),
    ToolSpec("afford_check", "Check if a hypothetical spend is safe.", transaction_tools.afford_check),
    ToolSpec("simulate_spend", "Preview the impact of a hypothetical spend.", transaction_tools.simulate_spend),
    ToolSpec(
        "unallocated_funds",
        "Return the trip's unallocated money (budget not yet assigned to any bucket).",
        transaction_tools.unallocated_funds,
    ),
    # bunq read-only tools
    ToolSpec("bunq_health", "Check bunq Sandbox connectivity.", bunq_tools.bunq_health),
    ToolSpec("bunq_list_accounts", "List bunq accounts.", bunq_tools.bunq_list_accounts),
    ToolSpec("bunq_recent_payments", "List recent bunq payments.", bunq_tools.bunq_recent_payments),
    ToolSpec("bunq_link_account", "Link a bunq account to the trip.", bunq_tools.bunq_link_account),
    ToolSpec("bunq_sync_trip_transactions", "Pull bunq payments into the trip.", bunq_tools.bunq_sync_trip_transactions),
    # Web search + shopping advisor
    ToolSpec("web_search", "Search the web for current travel information.", search_tools.web_search),
    ToolSpec(
        "find_better_options",
        "Find cheaper or better alternatives for an item (clothes, transport, tours, etc.).",
        search_tools.find_better_options,
    ),
    ToolSpec(
        "record_preference",
        "Record a user preference inferred from a purchase decision.",
        trip_tools.record_preference,
    ),
    # Sandbox-only demo helper
    ToolSpec(
        "bunq_sandbox_topup",
        "Request up to EUR 500 from the Sandbox sugar daddy.",
        bunq_tools.bunq_sandbox_topup,
    ),
]


def get_tool(name: str) -> ToolSpec | None:
    for spec in _SPECS:
        if spec.name == name:
            return spec
    return None


def list_tools() -> list[ToolSpec]:
    return list(_SPECS)


def describe_tools() -> list[dict[str, str]]:
    return [{"name": s.name, "description": s.description.strip().splitlines()[0]} for s in _SPECS]
