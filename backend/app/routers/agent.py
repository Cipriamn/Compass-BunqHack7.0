"""Agent routes — chat, checklist, and tool metadata."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlmodel import Session

from ..agent import agent_state, checklist as cl_module
from ..agent.planner_agent import get_planner_agent
from ..agent.tool_registry import describe_tools
from ..database import get_session
from ..schemas import (
    AgentChatResponse,
    AgentMessageRead,
    Checklist,
    TripRead,
)
from ..services import trip_service
from . import uploads as uploads_router

logger = logging.getLogger(__name__)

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


@router.get("/tools")
def list_agent_tools() -> dict:
    """List every tool the agent can call, for transparency / debugging."""
    return {"tools": describe_tools()}
