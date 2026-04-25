"""Trip CRUD + dashboard + bucket management."""

from __future__ import annotations

from decimal import Decimal
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..database import get_session
from ..models import Bucket, BucketCategory, PlannedExpense
from ..schemas import (
    BucketRead,
    BucketUpdate,
    BuildBucketsRequest,
    PlannedExpenseCreate,
    PlannedExpenseRead,
    TransferRequest,
    TripCreate,
    TripDashboard,
    TripRead,
    TripUpdate,
)
from ..integrations import get_bunq_client
from ..integrations.bunq_client import BunqIntegrationError
from ..services import budget_service, trip_service

router = APIRouter(prefix="/api/trips", tags=["trips"])


@router.get("", response_model=List[TripRead])
def list_trips(session: Session = Depends(get_session)) -> list[TripRead]:
    return [TripRead.model_validate(t) for t in trip_service.list_trips(session)]


@router.post("", response_model=TripRead, status_code=201)
def create_trip(payload: TripCreate, session: Session = Depends(get_session)) -> TripRead:
    trip = trip_service.create_trip(session, **payload.model_dump())
    session.commit()
    session.refresh(trip)
    # Auto-link the first available bunq account so the dashboard shows real data.
    try:
        client = get_bunq_client()
        accounts = client.list_accounts()
        if accounts:
            trip_service.update_trip(session, trip, {"bunq_account_id": accounts[0].id})
            session.commit()
            session.refresh(trip)
    except (BunqIntegrationError, Exception):
        pass  # mock client or no credentials — fine, trip still works
    return TripRead.model_validate(trip)


@router.get("/{trip_id}", response_model=TripRead)
def get_trip(trip_id: int, session: Session = Depends(get_session)) -> TripRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    return TripRead.model_validate(trip)


@router.patch("/{trip_id}", response_model=TripRead)
def update_trip(
    trip_id: int, payload: TripUpdate, session: Session = Depends(get_session)
) -> TripRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    updated = trip_service.update_trip(
        session, trip, payload.model_dump(exclude_unset=True, exclude_none=True)
    )
    session.commit()
    session.refresh(updated)
    return TripRead.model_validate(updated)


@router.delete("/{trip_id}", status_code=204)
def delete_trip(trip_id: int, session: Session = Depends(get_session)) -> None:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    trip_service.delete_trip(session, trip)
    session.commit()


# --- dashboard ---------------------------------------------------------


@router.get("/{trip_id}/dashboard", response_model=TripDashboard)
def get_dashboard(trip_id: int, session: Session = Depends(get_session)) -> TripDashboard:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    return trip_service.build_dashboard(session, trip)


# --- buckets -----------------------------------------------------------


@router.get("/{trip_id}/buckets", response_model=List[BucketRead])
def list_buckets(trip_id: int, session: Session = Depends(get_session)) -> list[BucketRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    rows = session.exec(
        select(Bucket).where(Bucket.trip_id == trip.id).order_by(Bucket.sort_order)
    ).all()
    return [BucketRead.model_validate(b) for b in rows]


@router.post("/{trip_id}/buckets", response_model=List[BucketRead])
def build_buckets(
    trip_id: int,
    payload: BuildBucketsRequest,
    session: Session = Depends(get_session),
) -> list[BucketRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    if trip.total_budget is None:
        raise HTTPException(status_code=400, detail="set total_budget before building buckets")
    overrides = None
    if payload.buckets:
        overrides = [(a.name, a.allocated, a.category) for a in payload.buckets]
    buckets = budget_service.build_buckets_for_trip(session, trip, overrides)
    session.commit()
    return [BucketRead.model_validate(b) for b in buckets]


@router.patch("/{trip_id}/buckets/{bucket_id}", response_model=BucketRead)
def update_bucket(
    trip_id: int,
    bucket_id: int,
    payload: BucketUpdate,
    session: Session = Depends(get_session),
) -> BucketRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    bucket = session.exec(
        select(Bucket).where(Bucket.id == bucket_id, Bucket.trip_id == trip.id)
    ).first()
    if not bucket:
        raise HTTPException(status_code=404, detail="bucket not found")
    for field, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(bucket, field, value)
    if bucket.allocated is not None:
        bucket.allocated = Decimal(str(bucket.allocated)).quantize(Decimal("0.01"))
    session.add(bucket)
    session.commit()
    session.refresh(bucket)
    return BucketRead.model_validate(bucket)


@router.delete("/{trip_id}/buckets/{bucket_id}", status_code=204)
def delete_bucket(
    trip_id: int, bucket_id: int, session: Session = Depends(get_session)
) -> None:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    try:
        deleted = budget_service.delete_bucket(session, trip=trip, bucket_id=bucket_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="bucket not found")
    from ..agent import memory as mem
    mem.strip_bucket_from_notes(session, trip, deleted.name)
    session.commit()


@router.post("/{trip_id}/buckets/transfer", response_model=List[BucketRead])
def transfer_buckets(
    trip_id: int, payload: TransferRequest, session: Session = Depends(get_session)
) -> list[BucketRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    try:
        source, target = budget_service.transfer_between_buckets(
            session,
            trip=trip,
            from_id=payload.from_bucket_id,
            to_id=payload.to_bucket_id,
            amount=payload.amount,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.commit()
    session.refresh(source)
    session.refresh(target)
    return [BucketRead.model_validate(source), BucketRead.model_validate(target)]


# --- planned expenses --------------------------------------------------


@router.get("/{trip_id}/planned_expenses", response_model=List[PlannedExpenseRead])
def list_planned_expenses(trip_id: int, session: Session = Depends(get_session)) -> list[PlannedExpenseRead]:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    rows = session.exec(
        select(PlannedExpense).where(PlannedExpense.trip_id == trip.id)
    ).all()
    return [PlannedExpenseRead.model_validate(r) for r in rows]


@router.post("/{trip_id}/planned_expenses", response_model=PlannedExpenseRead, status_code=201)
def add_planned_expense(
    trip_id: int,
    payload: PlannedExpenseCreate,
    session: Session = Depends(get_session),
) -> PlannedExpenseRead:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    expense = PlannedExpense(
        trip_id=trip.id,  # type: ignore[arg-type]
        **payload.model_dump(),
    )
    session.add(expense)
    session.commit()
    session.refresh(expense)
    return PlannedExpenseRead.model_validate(expense)


@router.delete("/{trip_id}/planned_expenses/{expense_id}", status_code=204)
def delete_planned_expense(
    trip_id: int, expense_id: int, session: Session = Depends(get_session)
) -> None:
    trip = trip_service.get_trip(session, trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="trip not found")
    expense = session.exec(
        select(PlannedExpense).where(
            PlannedExpense.id == expense_id,
            PlannedExpense.trip_id == trip.id,
        )
    ).first()
    if not expense:
        raise HTTPException(status_code=404, detail="planned expense not found")
    session.delete(expense)
    session.commit()
