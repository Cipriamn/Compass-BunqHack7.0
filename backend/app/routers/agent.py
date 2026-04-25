"""Agent routes — chat, checklist, and tool metadata."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlmodel import Session

from ..agent import agent_state, checklist as cl_module
from ..agent.planner_agent import get_planner_agent
from ..agent.tool_registry import describe_tools
from ..database import get_session
from ..models import Trip
from ..schemas import (
    AgentChatResponse,
    AgentMessageRead,
    Checklist,
    TripDashboard,
    TripRead,
)
from ..services import trip_service
from . import uploads as uploads_router

logger = logging.getLogger(__name__)


def _generate_suggestions(trip: Trip, dashboard: TripDashboard) -> list[str]:
    """Rule-based contextual prompt suggestions derived from live trip + financial state."""
    currency = trip.currency or "EUR"
    suggestions: list[str] = []

    has_destination = bool(trip.destination)
    has_budget = trip.total_budget is not None and trip.total_budget > 0
    has_allocated_buckets = any(b.bucket.allocated > 0 for b in dashboard.buckets)

    # Phase 1 — no trip basics yet
    if not has_destination and not has_budget:
        return [
            "Where are you travelling to, and when?",
            "What's your total budget for this trip?",
            "Tell me who's coming along.",
        ]

    # Phase 2 — basics set but no budget structure yet
    if not has_allocated_buckets:
        if has_destination and has_budget:
            return [
                f"Set up spending buckets for my trip to {trip.destination}.",
                f"How should I split {currency} {int(trip.total_budget)} across food, transport and accommodation?",  # type: ignore[arg-type]
                "What's a smart budget breakdown for a balanced trip?",
            ]
        if has_destination:
            return [
                f"What budget would you recommend for {trip.destination}?",
                f"Help me plan spending categories for {trip.destination}.",
                "What's a smart budget breakdown for a balanced trip?",
            ]
        return [
            f"Help me split {currency} {int(trip.total_budget)} into spending categories.",  # type: ignore[arg-type]
            "What's a smart budget breakdown for a balanced trip?",
            "Which spending categories matter most for this type of trip?",
        ]

    # Phase 3 — has allocated buckets; use live financial data
    allocated = [b for b in dashboard.buckets if b.bucket.allocated > 0]
    tight = sorted([b for b in allocated if b.percent_spent >= 75], key=lambda b: b.percent_spent, reverse=True)
    surplus = sorted([b for b in allocated if b.percent_spent < 40 and b.remaining > Decimal("10")], key=lambda b: b.remaining, reverse=True)

    # Transfer suggestion: move from surplus → tight
    if tight and surplus:
        t, s = tight[0], surplus[0]
        if t.remaining < 0:
            amount = min(abs(t.remaining), s.remaining).quantize(Decimal("1"))
        else:
            amount = min(t.bucket.allocated * Decimal("0.25"), s.remaining).quantize(Decimal("1"))
        if amount > 0:
            suggestions.append(
                f"Move {currency} {amount} from {s.bucket.name} to {t.bucket.name} — it's at {t.percent_spent:.0f}% used."
            )

    # Overspent bucket suggestion
    overspent = [b for b in allocated if b.percent_spent >= 100]
    if overspent:
        ob = overspent[0]
        suggestions.append(
            f"I've overspent on {ob.bucket.name} by {currency} {abs(ob.remaining):.0f} — how should I compensate?"
        )

    # Daily safe spend → afford-check suggestion
    if dashboard.daily_safe_spend and dashboard.daily_safe_spend > 0:
        dinner = (dashboard.daily_safe_spend * Decimal("0.55")).quantize(Decimal("1"))
        if dinner > 5:
            suggestions.append(f"Can I afford a {currency} {dinner} dinner tonight?")

    # Days + remaining budget pacing
    if dashboard.days_left and dashboard.days_left > 0 and dashboard.total_remaining > 0:
        suggestions.append(
            f"I have {dashboard.days_left} day{'s' if dashboard.days_left != 1 else ''} left "
            f"and {currency} {int(dashboard.total_remaining)} remaining — am I on track?"
        )

    # Companion split on last transaction
    if trip.companions and trip.companions > 1 and dashboard.recent_transactions:
        tx = dashboard.recent_transactions[0]
        label = tx.merchant_name or tx.description or "last expense"
        suggestions.append(
            f"Split {currency} {abs(tx.amount):.0f} from {label} between {trip.companions} of us."
        )

    # Destination tip as filler
    if has_destination and len(suggestions) < 3:
        suggestions.append(f"What's a good daily food budget for {trip.destination}?")

    # Generic fallbacks
    if len(suggestions) < 3:
        suggestions.append(f"Simulate spending {currency} 50 — how does it affect my remaining budget?")
    if len(suggestions) < 3:
        suggestions.append("Add a planned expense for tomorrow.")

    return suggestions[:4]

router = APIRouter(prefix="/api/trips/{trip_id}/agent", tags=["agent"])


@router.get("/messages", response_model=List[AgentMessageRead])
def list_messages(trip_id: int, session: Session = Depends(get_session)) -> list[AgentMessageRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    return [AgentMessageRead.model_validate(m) for m in trip_service.list_messages(session, trip)]


@router.get("/checklist", response_model=Checklist)
def get_checklist(trip_id: int, session: Session = Depends(get_session)) -> Checklist:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    return agent_state.get_checklist(session, trip)


@router.post("/chat", response_model=AgentChatResponse)
async def chat(
    trip_id: int,
    message: str = Form(""),
    files: list[UploadFile] = File(default_factory=list),
    session: Session = Depends(get_session),
) -> AgentChatResponse:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")

    extracted_parts: list[str] = []
    upload_summaries: list[dict] = []
    image_paths: list[Path] = []
    last_upload_id: int | None = None
    for upload in files or []:
        stored = await uploads_router.handle_upload(
            session, upload=upload, trip_id=trip.id  # type: ignore[arg-type]
        )
        last_upload_id = stored.id
        extracted_parts.append(stored.extracted_text or "")
        upload_summaries.append(
            {
                "upload_id": stored.id,
                "filename": stored.filename,
                "kind": stored.kind,
            }
        )
        if stored.mime_type and stored.mime_type.startswith("image/") and stored.stored_path:
            image_paths.append(Path(stored.stored_path))

    user_payload = message.strip()
    if upload_summaries:
        user_payload_display = (user_payload or "Uploaded document(s)") + " " + ", ".join(
            f"[{u['kind']}: {u['filename']}]" for u in upload_summaries
        )
    else:
        user_payload_display = user_payload or ""

    agent_state.append_message(
        session,
        trip,
        role="user",
        content=user_payload_display,
        upload_id=last_upload_id,
    )

    # Commit the user-message + any uploads BEFORE invoking the agent.
    # The agent's tool layer opens its own SQLite sessions (to keep tools
    # invokable outside an HTTP request), and SQLite's single-writer
    # model can't handle two open transactions on the same connection
    # pool. Committing here releases the write lock so tools can run
    # freely; we re-load the trip afterwards.
    session.commit()
    session.refresh(trip)

    agent = get_planner_agent()
    logger.info(
        "[chat] trip=%s agent=%s user_message=%r uploads=%d",
        trip.id,
        type(agent).__name__,
        (user_payload[:120] + "…") if len(user_payload) > 120 else user_payload,
        len(upload_summaries),
    )
    turn = agent.respond(session, trip, user_payload, extra_text="\n".join(extracted_parts), image_paths=image_paths)
    tool_names = [a.get("tool") for a in turn.actions]
    logger.info(
        "[chat] trip=%s tools_called=%s reply_chars=%d",
        trip.id,
        tool_names or "[]",
        len(turn.reply),
    )

    # Each tool call committed in its own session; refresh our view.
    session.refresh(trip)
    assistant = agent_state.append_message(
        session,
        trip,
        role="assistant",
        content=turn.reply,
        extracted_json=json.dumps(
            {
                "facts": {
                    "destination": turn.extracted.destination,
                    "start_date": turn.extracted.start_date.isoformat() if turn.extracted.start_date else None,
                    "end_date": turn.extracted.end_date.isoformat() if turn.extracted.end_date else None,
                    "total_budget": str(turn.extracted.total_budget) if turn.extracted.total_budget is not None else None,
                    "currency": turn.extracted.currency,
                    "companions": turn.extracted.companions,
                    "spending_style": turn.extracted.spending_style.value if turn.extracted.spending_style else None,
                    "emergency_buffer_pct": turn.extracted.emergency_buffer_pct,
                },
                "uploads": upload_summaries,
            }
        ),
    )

    session.commit()
    session.refresh(trip)
    session.refresh(assistant)
    return AgentChatResponse(
        assistant_message=AgentMessageRead.model_validate(assistant),
        checklist=turn.checklist,
        trip=TripRead.model_validate(trip),
        actions=turn.actions,
    )


@router.get("/suggestions")
def get_suggestions(trip_id: int, session: Session = Depends(get_session)) -> dict:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    dashboard = trip_service.build_dashboard(session, trip)
    return {"suggestions": _generate_suggestions(trip, dashboard)}


@router.get("/tools")
def list_agent_tools() -> dict:
    """List every tool the agent can call, for transparency / debugging."""
    return {"tools": describe_tools()}
