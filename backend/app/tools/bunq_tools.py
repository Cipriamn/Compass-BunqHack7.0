"""bunq read-only tools.

These wrap :mod:`integrations.bunq_client`. All results are redacted
(IBANs masked) and no tool here mutates bunq state.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
from typing import Any

from ..integrations import BunqClientProtocol, get_bunq_client
from ..integrations.bunq_client import BunqIntegrationError
from ..schemas import TransactionRead
from ..services import transaction_service, trip_service
from ._common import err, ok, open_session, require_trip


def _client() -> BunqClientProtocol:
    return get_bunq_client()


def _account_dict(account: Any) -> dict[str, Any]:
    data = asdict(account)
    data["balance"] = f"{Decimal(str(data['balance'])):.2f}"
    return data


def _payment_dict(payment: Any) -> dict[str, Any]:
    data = asdict(payment)
    data["occurred_at"] = data["occurred_at"].isoformat()
    data["amount"] = f"{Decimal(str(data['amount'])):.2f}"
    return data


def bunq_health() -> dict[str, Any]:
    """Confirm bunq Sandbox connectivity and report mode (real/mock)."""
    try:
        info = _client().health()
        return ok(info)
    except BunqIntegrationError as exc:
        return err(exc.code, exc.message, exc.details)


def bunq_list_accounts() -> dict[str, Any]:
    """List the user's bunq monetary accounts (with masked IBANs)."""
    try:
        accounts = _client().list_accounts()
    except BunqIntegrationError as exc:
        return err(exc.code, exc.message, exc.details)
    return ok({"accounts": [_account_dict(a) for a in accounts]})


def bunq_recent_payments(account_id: int, limit: int = 20) -> dict[str, Any]:
    """List recent bunq payments for an account (read-only)."""
    try:
        payments = _client().list_payments(int(account_id), limit=int(limit))
    except BunqIntegrationError as exc:
        return err(exc.code, exc.message, exc.details)
    return ok({"payments": [_payment_dict(p) for p in payments]})


def bunq_link_account(trip_id: int, account_id: int) -> dict[str, Any]:
    """Link a bunq account to the trip so transaction sync knows where to pull."""
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        # Best-effort validation — the mock client will raise not_found for
        # unknown account ids, the real client will raise too.
        try:
            account = _client().get_account(int(account_id))
        except BunqIntegrationError as exc:
            return err(exc.code, exc.message, exc.details)
        trip_service.update_trip(session, trip, {"bunq_account_id": account.id})
        return ok(
            {
                "trip_id": trip.id,
                "bunq_account": _account_dict(account),
            }
        )


def bunq_sync_trip_transactions(trip_id: int, limit: int = 50) -> dict[str, Any]:
    """Pull the latest bunq payments into this trip's transactions.

    Idempotent — de-duplicates on bunq_payment_id.
    """
    with open_session() as session:
        trip = require_trip(session, trip_id)
        if not trip:
            return err("not_found", f"trip {trip_id} not found")
        if trip.bunq_account_id is None:
            return err("validation_error", "trip has no linked bunq account; call bunq_link_account first")
        try:
            created = transaction_service.ingest_from_bunq(
                session, trip, _client(), limit=int(limit)
            )
        except BunqIntegrationError as exc:
            return err(exc.code, exc.message, exc.details)
        except ValueError as exc:
            return err("validation_error", str(exc))
        return ok(
            {
                "created": len(created),
                "transactions": [
                    TransactionRead.model_validate(t).model_dump(mode="json") for t in created
                ],
            }
        )
