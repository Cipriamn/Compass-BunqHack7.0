"""Shared helpers for tool modules. Keep this module import-cheap."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlmodel import Session

from ..database import get_engine
from ..models import Trip

logger = logging.getLogger(__name__)


def ok(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def err(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": code,
        "message": message,
        "details": details or {},
    }


@contextmanager
def open_session():
    """Ad-hoc session for tool invocations that aren't in a request context."""
    session = Session(get_engine())
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def require_trip(session: Session, trip_id: int) -> Trip | None:
    return session.get(Trip, int(trip_id))


def to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
