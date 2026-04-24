"""Live trip-planning checklist — JSON-serialisable, order-agnostic.

The items reflect the questions the agent would ask, but the UI doesn't
care about order, only status. Any of: ``pending``, ``answered``,
``skipped``.
"""

from __future__ import annotations

import json

from ..schemas import Checklist, ChecklistItem

# Canonical checklist item IDs. Kept as module constants so tools/tests
# can reference them without typos.
ITEM_DESTINATION = "destination"
ITEM_DATES = "dates"
ITEM_TOTAL_BUDGET = "total_budget"
ITEM_PAID_EXPENSES = "paid_expenses"
ITEM_PLANNED_EXPENSES = "planned_expenses"
ITEM_COMPANIONS = "companions"
ITEM_SPENDING_STYLE = "spending_style"
ITEM_EMERGENCY_BUFFER = "emergency_buffer"

CHECKLIST_ORDER = [
    ITEM_DESTINATION,
    ITEM_DATES,
    ITEM_TOTAL_BUDGET,
    ITEM_PAID_EXPENSES,
    ITEM_PLANNED_EXPENSES,
    ITEM_COMPANIONS,
    ITEM_SPENDING_STYLE,
    ITEM_EMERGENCY_BUFFER,
]

LABELS = {
    ITEM_DESTINATION: "Where are you going?",
    ITEM_DATES: "Start and end dates",
    ITEM_TOTAL_BUDGET: "Total trip budget",
    ITEM_PAID_EXPENSES: "Expenses already paid",
    ITEM_PLANNED_EXPENSES: "Planned expenses",
    ITEM_COMPANIONS: "Travelling alone or with others",
    ITEM_SPENDING_STYLE: "Preferred spending style",
    ITEM_EMERGENCY_BUFFER: "Emergency buffer",
}


def initial_checklist() -> Checklist:
    return Checklist(
        items=[
            ChecklistItem(id=id_, label=LABELS[id_], status="pending")
            for id_ in CHECKLIST_ORDER
        ]
    )


def load_checklist(blob: str | None) -> Checklist:
    """Load a checklist, seeding the default items when the blob is fresh.

    An empty blob (or an empty ``items: []``) means the session has never
    been written to, so we hand back the initial checklist instead.
    """
    if not blob:
        return initial_checklist()
    try:
        data = json.loads(blob)
        checklist = Checklist.model_validate(data)
    except Exception:
        return initial_checklist()
    if not checklist.items:
        return initial_checklist()
    # Ensure every canonical item is present — preserves forward-compat
    # when we add a new checklist item mid-trip.
    existing_ids = {i.id for i in checklist.items}
    for item_id in CHECKLIST_ORDER:
        if item_id not in existing_ids:
            checklist.items.append(
                ChecklistItem(id=item_id, label=LABELS[item_id], status="pending")
            )
    return checklist


def dump_checklist(checklist: Checklist) -> str:
    return checklist.model_dump_json()


def set_item(
    checklist: Checklist,
    item_id: str,
    *,
    value: str | None = None,
    status: str = "answered",
) -> Checklist:
    """Mutate ``checklist`` in-place and return it for chaining."""
    for item in checklist.items:
        if item.id == item_id:
            item.status = status  # type: ignore[assignment]
            if value is not None:
                item.value = value
            return checklist
    checklist.items.append(
        ChecklistItem(
            id=item_id,
            label=LABELS.get(item_id, item_id),
            status=status,  # type: ignore[arg-type]
            value=value,
        )
    )
    return checklist


def next_pending(checklist: Checklist) -> str | None:
    for item_id in CHECKLIST_ORDER:
        for item in checklist.items:
            if item.id == item_id and item.status == "pending":
                return item_id
    return None


def all_answered(checklist: Checklist) -> bool:
    required = {
        ITEM_DESTINATION,
        ITEM_DATES,
        ITEM_TOTAL_BUDGET,
        ITEM_COMPANIONS,
        ITEM_SPENDING_STYLE,
    }
    answered = {i.id for i in checklist.items if i.status == "answered"}
    return required.issubset(answered)
