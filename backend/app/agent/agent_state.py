"""Persistence + convenience helpers for agent sessions."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session

from ..models import AgentMessage, AgentSession, Trip
from ..schemas import Checklist
from ..services import trip_service
from . import checklist as checklist_mod


def get_checklist(session: Session, trip: Trip) -> Checklist:
    agent = trip_service.get_or_create_session(session, trip)
    return checklist_mod.load_checklist(agent.checklist_json)


def save_checklist(session: Session, trip: Trip, checklist: Checklist) -> Checklist:
    agent = trip_service.get_or_create_session(session, trip)
    agent.checklist_json = checklist_mod.dump_checklist(checklist)
    agent.updated_at = datetime.now(tz=timezone.utc)
    session.add(agent)
    session.flush()
    return checklist


def append_message(
    session: Session,
    trip: Trip,
    *,
    role: str,
    content: str,
    extracted_json: str | None = None,
    upload_id: int | None = None,
) -> AgentMessage:
    message = AgentMessage(
        trip_id=trip.id,  # type: ignore[arg-type]
        role=role,
        content=content,
        extracted_json=extracted_json,
        upload_id=upload_id,
    )
    session.add(message)
    session.flush()
    return message
