"""Trip-mutation tools exposed to the agent."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..models import SpendingStyle
from ..services import trip_service
from ._common import err, ok, open_session, require_trip


def record_preference(
    trip_id: int,
    category: str,
    preference: str,
    context: str = "",
) -> dict[str, Any]:
    """Record a user preference inferred from a purchase decision or item choice.

    Appends a structured entry to the trip notes under ## Preferences so
    future recommendations can reflect stated tastes (e.g. prefers local
    restaurants, avoids tourist traps, happy to walk instead of taxi).
    """
    preference = preference.strip()
    if not preference:
        return err("validation_error", "preference must not be empty")
    category = category.strip() or "general"

    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")

        from ..agent.memory import save_notes

        agent_sess = trip_service.get_or_create_session(session, trip)
        existing = (agent_sess.trip_notes or "").strip()

        entry = f"- [{category}] {preference}"
        if context:
            entry += f" ({context})"

        if "## Preferences" in existing:
            updated = existing + f"\n{entry}"
        else:
            sep = "\n\n" if existing else ""
            updated = existing + sep + f"## Preferences\n{entry}"

        save_notes(session, trip, updated)
        return ok({"trip_id": trip_id, "preference": preference, "category": category})


def update_trip_notes(trip_id: int, notes: str) -> dict[str, Any]:
    """Write or replace the agent's freeform notes about this trip.

    Notes should be destination-aware prose: where the user is going,
    when, budget breakdown by category, travel style, and anything else
    worth remembering across turns.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        from ..agent.memory import save_notes
        save_notes(session, trip, notes.strip())
        return ok({"trip_id": trip_id, "notes_length": len(notes)})


def trip_update(trip_id: int, **fields: Any) -> dict[str, Any]:
    """Apply a partial update to a trip. Only known fields are used."""
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        trip_service.update_trip(session, trip, fields)
        return ok({"trip_id": trip.id, "updated_fields": list(fields)})


def trip_set_destination(trip_id: int, destination: str) -> dict[str, Any]:
    """Set the destination string."""
    return trip_update(trip_id, destination=destination)


def trip_set_dates(trip_id: int, start_date: str, end_date: str) -> dict[str, Any]:
    """Set start_date and end_date (ISO-8601)."""
    try:
        s = date.fromisoformat(start_date)
        e = date.fromisoformat(end_date)
    except ValueError:
        return err("validation_error", "dates must be ISO-8601 (YYYY-MM-DD)")
    if e < s:
        s, e = e, s
    return trip_update(trip_id, start_date=s, end_date=e)


def trip_set_budget(trip_id: int, total_budget: float | str, currency: str = "EUR") -> dict[str, Any]:
    """Set the total trip budget and currency."""
    try:
        value = float(total_budget)
    except (TypeError, ValueError):
        return err("validation_error", "total_budget must be a number")
    if value <= 0:
        return err("validation_error", "total_budget must be positive")
    return trip_update(trip_id, total_budget=value, currency=currency.upper())


def trip_set_spending_style(trip_id: int, style: str) -> dict[str, Any]:
    """Set spending style: budget | balanced | comfortable."""
    try:
        parsed = SpendingStyle(style.lower())
    except ValueError:
        return err("validation_error", f"unknown spending style: {style}")
    return trip_update(trip_id, spending_style=parsed)


def trip_set_companions(trip_id: int, companions: int, note: str | None = None) -> dict[str, Any]:
    """Set companion count and optional label."""
    if companions < 1:
        return err("validation_error", "companions must be >= 1 (include yourself)")
    return trip_update(trip_id, companions=companions, companions_note=note)


def trip_set_emergency_buffer(trip_id: int, percent: int) -> dict[str, Any]:
    """Set emergency buffer as a percentage of total budget (0–50)."""
    if not 0 <= percent <= 50:
        return err("validation_error", "percent must be in [0, 50]")
    return trip_update(trip_id, emergency_buffer_pct=percent)
