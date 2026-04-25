"""bunq routes — thin pass-throughs to the tool layer."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..schemas import LocationDetectResponse, SandboxBusinessCreateRequest
from ..services import location_service
from ..tools import bunq_tools

router = APIRouter(prefix="/api/bunq", tags=["bunq"])


@router.get("/health")
def health() -> dict:
    return bunq_tools.bunq_health()


@router.get("/accounts")
def list_accounts() -> dict:
    return bunq_tools.bunq_list_accounts()


@router.get("/accounts/{account_id}/payments")
def list_payments(account_id: int, limit: int = 20) -> dict:
    return bunq_tools.bunq_recent_payments(account_id, limit=limit)


@router.post("/trips/{trip_id}/link/{account_id}")
def link_account(trip_id: int, account_id: int) -> dict:
    result = bunq_tools.bunq_link_account(trip_id, account_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return result


@router.post("/accounts/{account_id}/sandbox_topup")
def sandbox_topup(account_id: int, amount: float = 500.0) -> dict:
    """Demo top-up endpoint — routes through the sugar daddy sandbox user.

    Handy when you want to trigger a top-up from curl/Postman without
    going through the chat agent.
    """
    result = bunq_tools.bunq_sandbox_topup(account_id, amount)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return result


@router.post("/sandbox_businesses")
def create_sandbox_businesses(payload: SandboxBusinessCreateRequest) -> dict:
    result = bunq_tools.bunq_create_sandbox_businesses(
        count=payload.count,
        categories=[category.value for category in payload.categories]
        if payload.categories
        else None,
        seed=payload.seed,
        persist=payload.persist,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return result


@router.get("/sandbox_businesses")
def list_sandbox_businesses(category: str | None = None) -> dict:
    result = bunq_tools.bunq_list_sandbox_businesses(category)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return result


# --- Travel detection --------------------------------------------------

location_router = APIRouter(prefix="/api/location", tags=["location"])


@location_router.post("/detect", response_model=LocationDetectResponse)
def detect(ip: str | None = None) -> LocationDetectResponse:
    return location_service.detect_current_location(ip=ip)
