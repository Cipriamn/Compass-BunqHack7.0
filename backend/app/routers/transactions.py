"""Transaction routes."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..database import get_session
from ..integrations import get_bunq_client
from ..integrations.bunq_client import BunqIntegrationError
from ..models import Transaction
from ..schemas import (
    SplitRequest,
    SyncBunqRequest,
    TransactionCategoryUpdate,
    TransactionCreate,
    TransactionRead,
)
from ..services import transaction_service, trip_service

router = APIRouter(prefix="/api/trips/{trip_id}/transactions", tags=["transactions"])


@router.get("", response_model=List[TransactionRead])
def list_transactions(
    trip_id: int, session: Session = Depends(get_session)
) -> list[TransactionRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    rows = session.exec(
        select(Transaction)
        .where(Transaction.trip_id == trip.id)
        .order_by(Transaction.occurred_at.desc())
    ).all()
    return [TransactionRead.model_validate(r) for r in rows]


@router.post("", response_model=TransactionRead, status_code=201)
def add_transaction(
    trip_id: int,
    payload: TransactionCreate,
    session: Session = Depends(get_session),
) -> TransactionRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    tx = transaction_service.add_manual_transaction(
        session,
        trip,
        amount=payload.amount,
        currency=payload.currency,
        description=payload.description,
        merchant=payload.merchant_name,
        occurred_at=payload.occurred_at,
        category=payload.category,
    )
    session.commit()
    session.refresh(tx)
    return TransactionRead.model_validate(tx)


@router.post("/sync", response_model=List[TransactionRead])
def sync_from_bunq(
    trip_id: int,
    payload: SyncBunqRequest,
    session: Session = Depends(get_session),
) -> list[TransactionRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    if payload.simulate:
        created = transaction_service.simulate_transactions(
            session, trip, count=payload.limit
        )
        session.commit()
        return [TransactionRead.model_validate(t) for t in created]
    if trip.bunq_account_id is None:
        return []
    try:
        created = transaction_service.ingest_from_bunq(
            session, trip, get_bunq_client(), limit=payload.limit
        )
    except BunqIntegrationError as exc:
        raise HTTPException(status_code=502, detail={"error_code": exc.code, "message": exc.message})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.commit()
    return [TransactionRead.model_validate(t) for t in created]


@router.post("/incoming", response_model=TransactionRead, status_code=201)
def incoming_transaction(
    trip_id: int,
    session: Session = Depends(get_session),
) -> TransactionRead:
    """Simulate a single bunq payment arriving right now.

    Picks a realistic merchant, amount, and category for one of the
    trip's existing buckets — identical to what would happen when bunq
    fires a webhook after a card payment. Useful for live demos.
    """
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    try:
        tx = transaction_service.simulate_one_incoming(session, trip)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.commit()
    session.refresh(tx)
    return TransactionRead.model_validate(tx)


@router.post("/split", response_model=TransactionRead)
def split(
    trip_id: int,
    payload: SplitRequest,
    session: Session = Depends(get_session),
) -> TransactionRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    tx = session.exec(
        select(Transaction).where(
            Transaction.id == payload.transaction_id, Transaction.trip_id == trip.id
        )
    ).first()
    if not tx:
        raise HTTPException(status_code=404, detail="transaction not found")
    try:
        updated = transaction_service.split_transaction(session, tx, payload.with_names)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.commit()
    session.refresh(updated)
    return TransactionRead.model_validate(updated)


@router.post("/recategorize", response_model=List[TransactionRead])
def recategorize_other(
    trip_id: int,
    session: Session = Depends(get_session),
) -> list[TransactionRead]:
    """Re-run categorization on all OTHER-category transactions for this trip."""
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    changed = transaction_service.recategorize_other_transactions(session, trip)
    session.commit()
    return [TransactionRead.model_validate(t) for t in changed]


@router.patch("/{transaction_id}/category", response_model=TransactionRead)
def update_category(
    trip_id: int,
    transaction_id: int,
    payload: TransactionCategoryUpdate,
    session: Session = Depends(get_session),
) -> TransactionRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    tx = session.exec(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.trip_id == trip.id
        )
    ).first()
    if not tx:
        raise HTTPException(status_code=404, detail="transaction not found")
    from sqlmodel import select as _select
    from ..models import Bucket
    bucket = session.exec(
        _select(Bucket).where(
            Bucket.trip_id == trip.id, Bucket.category == payload.category
        )
    ).first()
    tx.category = payload.category
    tx.bucket_id = bucket.id if bucket else None
    tx.llm_categorized = False
    session.add(tx)
    session.commit()
    session.refresh(tx)
    return TransactionRead.model_validate(tx)


@router.delete("/{transaction_id}", status_code=204)
def delete_transaction(
    trip_id: int,
    transaction_id: int,
    session: Session = Depends(get_session),
) -> None:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    tx = session.exec(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.trip_id == trip.id
        )
    ).first()
    if not tx:
        raise HTTPException(status_code=404, detail="transaction not found")
    session.delete(tx)
    session.commit()
