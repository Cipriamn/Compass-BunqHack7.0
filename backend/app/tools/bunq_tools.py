"""bunq tools.

These wrap :mod:`integrations.bunq_client`. All results are redacted
(IBANs and API keys masked). Mutating helpers are Sandbox-only.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from decimal import Decimal
from typing import Any

from ..integrations import BunqClientProtocol, get_bunq_client
from ..integrations.bunq_client import BunqIntegrationError
from ..models import BucketCategory
from ..schemas import SandboxBusinessRead, TransactionRead
from ..services import sandbox_business_service, transaction_service, trip_service
from ._common import err, ok, open_session, require_trip, to_decimal

logger = logging.getLogger(__name__)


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


def _business_dict(business: Any) -> dict[str, Any]:
    return SandboxBusinessRead.model_validate(business).model_dump(mode="json")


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


def bunq_sandbox_topup(account_id: int, amount: float | str = 500.0) -> dict[str, Any]:
    """Request money from the Sandbox sugar daddy (``sugardaddy@bunq.com``).

    Sandbox-only demo helper. The fake counterparty auto-accepts up to
    **EUR 500 per request**; split larger requests into multiple calls.
    Does not execute any real payment — just credits the sandbox
    account with play money.
    """
    value = to_decimal(amount)
    if value is None or value <= 0:
        return err("validation_error", "amount must be > 0.")
    if value > Decimal("500.00"):
        return err(
            "validation_error",
            "sugar daddy accepts max EUR 500 per request; call again for more.",
        )
    logger.info(
        "[sugar-daddy] requesting %s EUR → account %s via %s client…",
        value,
        account_id,
        getattr(_client(), "mode", "?"),
    )
    try:
        result = _client().request_sandbox_topup(int(account_id), value)
    except BunqIntegrationError as exc:
        logger.warning(
            "[sugar-daddy] failed (%s): %s", exc.code, exc.message
        )
        return err(exc.code, exc.message, exc.details)
    logger.info(
        "[sugar-daddy] ✓ accepted request_id=%s amount=%s",
        result.get("request_id"),
        result.get("amount"),
    )
    return ok(result)


def bunq_create_sandbox_businesses(
    count: int = 12,
    categories: list[str] | None = None,
    seed: int | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Create disposable bunq Sandbox company users for demo merchants."""
    try:
        parsed_categories = (
            [BucketCategory(category) for category in categories]
            if categories is not None
            else None
        )
    except ValueError as exc:
        return err("validation_error", f"unknown bucket category: {exc}")

    with open_session() as session:
        try:
            businesses = sandbox_business_service.create_sandbox_businesses(
                session,
                _client(),
                count=int(count),
                categories=parsed_categories,
                seed=seed,
                persist=bool(persist),
            )
        except BunqIntegrationError as exc:
            return err(exc.code, exc.message, exc.details)
        return ok(
            {
                "created": len(businesses),
                "businesses": [_business_dict(b) for b in businesses],
            }
        )


def bunq_list_sandbox_businesses(category: str | None = None) -> dict[str, Any]:
    """List locally known sandbox business identities without raw API keys."""
    try:
        parsed_category = BucketCategory(category) if category else None
    except ValueError as exc:
        return err("validation_error", f"unknown bucket category: {exc}")
    with open_session() as session:
        businesses = sandbox_business_service.list_sandbox_businesses(
            session, parsed_category
        )
        return ok(
            {
                "businesses": [_business_dict(b) for b in businesses],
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
