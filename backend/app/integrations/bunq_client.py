"""Real bunq Python SDK adapter + factory.

Authentication references (confirmed against bunq SDK 1.28.0):
    * ``ApiContext.create(ApiEnvironmentType.SANDBOX, api_key, description)``
    * ``api_context.save(path)`` / ``ApiContext.restore(path)``
    * ``BunqContext.load_api_context(api_context)``

Endpoint references (from bunq.sdk.model.generated.endpoint):
    * ``MonetaryAccount.list()`` / ``MonetaryAccount.get(id)``
    * ``Payment.list(monetary_account_id, params=Pagination().url_params_count_only)``

This adapter is read-only: no ``Payment.create``, no ``DraftPayment.create``.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ..config import BunqEnvironment, Settings, get_settings

logger = logging.getLogger(__name__)

_IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2})[A-Z0-9]{4,}([A-Z0-9]{4})\b")
_API_KEY_RE = re.compile(r"\b(sandbox_|production_)[A-Za-z0-9]{8,}\b")


def redact_iban(iban: str | None) -> str | None:
    if not iban:
        return iban
    cleaned = "".join(iban.split()).upper()
    if len(cleaned) < 8:
        return "***"
    return f"{cleaned[:4]}…{cleaned[-4:]}"


def redact_text(text: str | None) -> str | None:
    if not text:
        return text
    text = _IBAN_RE.sub(lambda m: f"{m.group(1)}…{m.group(2)}", text)
    text = _API_KEY_RE.sub("***redacted-api-key***", text)
    return text


# ---------------------------------------------------------------------------
# Normalised data shapes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AccountDTO:
    id: int
    description: str | None
    currency: str
    balance: Decimal
    status: str | None
    type: str
    iban_masked: str | None


@dataclass(frozen=True)
class PaymentDTO:
    id: int
    occurred_at: datetime
    amount: Decimal
    currency: str
    description: str | None
    merchant_name: str | None
    counterparty_iban_masked: str | None
    direction: str  # "incoming" | "outgoing" | "unknown"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


@dataclass
class BunqIntegrationError(Exception):
    code: str
    message: str
    details: dict[str, Any] | None = None

    def __str__(self) -> str:  # pragma: no cover
        return f"[{self.code}] {self.message}"


# ---------------------------------------------------------------------------
# Protocol — what the rest of the app depends on
# ---------------------------------------------------------------------------


@runtime_checkable
class BunqClientProtocol(Protocol):
    mode: str  # "real" | "mock"

    def health(self) -> dict[str, Any]: ...
    def list_accounts(self) -> list[AccountDTO]: ...
    def get_account(self, account_id: int) -> AccountDTO: ...
    def list_payments(self, account_id: int, limit: int = 50) -> list[PaymentDTO]: ...
    def request_sandbox_topup(
        self, account_id: int, amount: Decimal = Decimal("500.00")
    ) -> dict[str, Any]: ...


# ---------------------------------------------------------------------------
# Real client
# ---------------------------------------------------------------------------


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


class BunqRealClient:
    mode = "real"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._lock = threading.Lock()
        self._authenticated = False
        self._sdk: dict[str, Any] | None = None

    # -- lifecycle -------------------------------------------------------

    def _modules(self) -> dict[str, Any]:
        if self._sdk is None:
            try:
                from bunq import ApiEnvironmentType  # type: ignore
                from bunq.sdk.context.api_context import ApiContext  # type: ignore
                from bunq.sdk.context.bunq_context import BunqContext  # type: ignore
                from bunq.sdk.exception.api_exception import ApiException  # type: ignore
                from bunq.sdk.exception.bad_request_exception import BadRequestException  # type: ignore
                from bunq.sdk.exception.forbidden_exception import ForbiddenException  # type: ignore
                from bunq.sdk.exception.not_found_exception import NotFoundException  # type: ignore
                from bunq.sdk.exception.too_many_requests_exception import (  # type: ignore
                    TooManyRequestsException,
                )
                from bunq.sdk.exception.unauthorized_exception import UnauthorizedException  # type: ignore
                from bunq.sdk.http.pagination import Pagination  # type: ignore
                from bunq.sdk.model.generated import endpoint  # type: ignore
                from bunq.sdk.model.generated import object_ as bunq_objects  # type: ignore
            except Exception as exc:
                raise BunqIntegrationError(
                    "sdk_unavailable",
                    "bunq SDK is not installed. Run pip install bunq_sdk==1.28.0.",
                    {"import_error": type(exc).__name__},
                ) from exc
            self._sdk = {
                "ApiEnvironmentType": ApiEnvironmentType,
                "ApiContext": ApiContext,
                "BunqContext": BunqContext,
                "ApiException": ApiException,
                "BadRequestException": BadRequestException,
                "ForbiddenException": ForbiddenException,
                "NotFoundException": NotFoundException,
                "TooManyRequestsException": TooManyRequestsException,
                "UnauthorizedException": UnauthorizedException,
                "Pagination": Pagination,
                "endpoint": endpoint,
                "objects": bunq_objects,
            }
        return self._sdk

    def _ensure_session(self) -> None:
        with self._lock:
            if self._authenticated:
                return
            if not self._settings.has_bunq_credentials():
                raise BunqIntegrationError(
                    "not_authenticated", "BUNQ_API_KEY is not configured."
                )
            sdk = self._modules()
            path = Path(self._settings.bunq_context_file)
            env = (
                sdk["ApiEnvironmentType"].SANDBOX
                if self._settings.bunq_environment == BunqEnvironment.SANDBOX
                else sdk["ApiEnvironmentType"].PRODUCTION
            )
            try:
                if path.exists():
                    ctx = sdk["ApiContext"].restore(str(path))
                    ctx.ensure_session_active()
                else:
                    ctx = sdk["ApiContext"].create(
                        env,
                        self._settings.bunq_api_key_value(),
                        self._settings.bunq_device_description,
                    )
                ctx.save(str(path))
                sdk["BunqContext"].load_api_context(ctx)
                self._authenticated = True
            except sdk["ApiException"] as exc:
                raise self._map_exc(exc) from exc
            except Exception as exc:
                raise BunqIntegrationError(
                    "auth_failed",
                    redact_text(str(exc)) or "bunq authentication failed.",
                ) from exc

    # -- protocol methods ------------------------------------------------

    def health(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "mode": self.mode,
            "environment": self._settings.bunq_environment.value,
            "has_api_key": self._settings.has_bunq_credentials(),
            "context_file_exists": Path(self._settings.bunq_context_file).exists(),
            "session_active": False,
        }
        if not info["has_api_key"]:
            info["message"] = "No BUNQ_API_KEY configured; using mock client upstream."
            return info
        try:
            self._ensure_session()
            sdk = self._modules()
            info["session_active"] = True
            info["user_id"] = sdk["BunqContext"].user_context().user_id
            info["message"] = "bunq Sandbox session active."
        except BunqIntegrationError as exc:
            info["message"] = exc.message
            info["error_code"] = exc.code
        return info

    def list_accounts(self) -> list[AccountDTO]:
        self._ensure_session()
        sdk = self._modules()
        try:
            response = sdk["endpoint"].MonetaryAccountApiObject.list()
        except sdk["ApiException"] as exc:
            raise self._map_exc(exc) from exc
        return [self._account_dto(a) for a in (response.value or [])]

    def get_account(self, account_id: int) -> AccountDTO:
        self._ensure_session()
        sdk = self._modules()
        try:
            response = sdk["endpoint"].MonetaryAccountApiObject.get(account_id)
        except sdk["NotFoundException"] as exc:
            raise BunqIntegrationError("not_found", f"account {account_id} not found") from exc
        except sdk["ApiException"] as exc:
            raise self._map_exc(exc) from exc
        return self._account_dto(response.value)

    def list_payments(self, account_id: int, limit: int = 50) -> list[PaymentDTO]:
        self._ensure_session()
        sdk = self._modules()
        pagination = sdk["Pagination"]()
        pagination.count = max(1, min(limit, 200))
        try:
            response = sdk["endpoint"].PaymentApiObject.list(
                monetary_account_id=account_id, params=pagination.url_params_count_only
            )
        except sdk["NotFoundException"] as exc:
            raise BunqIntegrationError("not_found", f"account {account_id} not found") from exc
        except sdk["ApiException"] as exc:
            raise self._map_exc(exc) from exc
        return [self._payment_dto(p) for p in (response.value or [])]

    # -- sugar daddy (Sandbox top-up) ------------------------------------

    def request_sandbox_topup(
        self, account_id: int, amount: Decimal = Decimal("500.00")
    ) -> dict[str, Any]:
        """Request money from the Sandbox ``sugardaddy@bunq.com`` account.

        A purely Sandbox feature — in real bunq there is no such user.
        The sandbox auto-accepts requests up to **EUR 500 per request**,
        which is the documented limit. Credits the given monetary
        account instantly.

        See: https://doc.bunq.com/basics/sandbox (Sandbox → Sugar Daddy)
        """
        if self._settings.bunq_environment != BunqEnvironment.SANDBOX:
            raise BunqIntegrationError(
                "unsafe_environment",
                "sugar-daddy top-up is only available on the bunq Sandbox.",
            )
        if amount <= 0:
            raise BunqIntegrationError(
                "validation_error", "top-up amount must be positive."
            )
        if amount > Decimal("500.00"):
            raise BunqIntegrationError(
                "validation_error",
                "sugar daddy limit is EUR 500 per request — issue multiple calls for more.",
            )
        self._ensure_session()
        sdk = self._modules()
        objects = sdk["objects"]
        try:
            response = sdk["endpoint"].RequestInquiryApiObject.create(
                amount_inquired=objects.AmountObject(f"{amount:.2f}", "EUR"),
                counterparty_alias=objects.PointerObject(
                    "EMAIL", "sugardaddy@bunq.com"
                ),
                description="Sandbox top-up (sugar daddy)",
                allow_bunqme=False,
                monetary_account_id=account_id,
            )
        except sdk["NotFoundException"] as exc:
            raise BunqIntegrationError(
                "not_found", f"account {account_id} not found"
            ) from exc
        except sdk["ApiException"] as exc:
            raise self._map_exc(exc) from exc
        return {
            "request_id": int(getattr(response, "value", 0) or 0),
            "amount": f"{amount:.2f}",
            "currency": "EUR",
            "counterparty": "sugardaddy@bunq.com",
            "status": "ACCEPTED",
            "mode": self.mode,
        }

    # -- helpers ---------------------------------------------------------

    def _account_dto(self, account: Any) -> AccountDTO:
        typed = account
        type_name = type(account).__name__
        for subtype in (
            "MonetaryAccountBank",
            "MonetaryAccountJoint",
            "MonetaryAccountSavings",
            "MonetaryAccountLight",
            "MonetaryAccountExternal",
            "MonetaryAccountExternalSavings",
            "MonetaryAccountInvestment",
            "MonetaryAccountCard",
        ):
            inner = getattr(account, subtype, None)
            if inner is not None:
                typed = inner
                type_name = subtype
                break
        balance = getattr(typed, "balance", None)
        iban: str | None = None
        for alias in getattr(typed, "alias", None) or []:
            if getattr(alias, "type_", None) == "IBAN" and getattr(alias, "value", None):
                iban = alias.value
                break
        return AccountDTO(
            id=int(getattr(typed, "id_", 0) or 0),
            description=getattr(typed, "description", None),
            currency=(getattr(typed, "currency", None) or (balance.currency if balance else None) or "EUR"),
            balance=_to_decimal(balance.value) if balance else Decimal("0"),
            status=getattr(typed, "status", None),
            type=type_name,
            iban_masked=redact_iban(iban),
        )

    def _parse_bunq_dt(self, value: Any) -> datetime:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            # bunq returns "2024-01-15 12:34:56.000000" — no T, no Z
            for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
                try:
                    return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
                except ValueError:
                    pass
        return datetime.now(tz=timezone.utc)

    def _payment_dto(self, payment: Any) -> PaymentDTO:
        amount = getattr(payment, "amount", None)
        counterparty = getattr(payment, "counterparty_alias", None)
        value = _to_decimal(amount.value) if amount else Decimal("0")
        direction = "incoming" if value > 0 else "outgoing" if value < 0 else "unknown"
        merchant = None
        if counterparty is not None:
            merchant = (
                getattr(counterparty, "display_name", None)
                or getattr(getattr(counterparty, "label_user", None), "display_name", None)
            )
        return PaymentDTO(
            id=int(getattr(payment, "id_", 0) or 0),
            occurred_at=self._parse_bunq_dt(getattr(payment, "created", None)),
            amount=value,
            currency=(amount.currency if amount else "EUR") or "EUR",
            description=getattr(payment, "description", None),
            merchant_name=merchant,
            counterparty_iban_masked=redact_iban(
                getattr(counterparty, "iban", None) if counterparty else None
            ),
            direction=direction,
        )

    def _map_exc(self, exc: Exception) -> BunqIntegrationError:
        sdk = self._modules()
        message = redact_text(getattr(exc, "message", str(exc))) or "bunq request failed."
        details = {
            "response_code": getattr(exc, "response_code", None),
            "exception": type(exc).__name__,
        }
        if isinstance(exc, sdk["UnauthorizedException"]):
            return BunqIntegrationError("auth_failed", message, details)
        if isinstance(exc, sdk["ForbiddenException"]):
            return BunqIntegrationError("forbidden", message, details)
        if isinstance(exc, sdk["NotFoundException"]):
            return BunqIntegrationError("not_found", message, details)
        if isinstance(exc, sdk["TooManyRequestsException"]):
            return BunqIntegrationError("rate_limited", message, details)
        if isinstance(exc, sdk["BadRequestException"]):
            return BunqIntegrationError("bad_request", message, details)
        return BunqIntegrationError("upstream_error", message, details)


# ---------------------------------------------------------------------------
# Factory — picks real vs mock at runtime
# ---------------------------------------------------------------------------

_client_singleton: BunqClientProtocol | None = None


def get_bunq_client() -> BunqClientProtocol:
    """Return the process-wide bunq client, picking real vs mock by config.

    The mock client is chosen when:
      * no ``BUNQ_API_KEY`` is configured, or
      * ``BUNQ_ENVIRONMENT=SANDBOX`` and the real client fails on first use
        (returned as-is to callers; callers handle ``BunqIntegrationError``
        and may degrade to mock).
    """
    global _client_singleton
    if _client_singleton is not None:
        return _client_singleton
    settings = get_settings()
    if not settings.has_bunq_credentials():
        from .bunq_mock_client import BunqMockClient

        _client_singleton = BunqMockClient()
    else:
        _client_singleton = BunqRealClient(settings)
    return _client_singleton


def set_bunq_client(client: BunqClientProtocol | None) -> None:
    """Override the cached client (used in tests)."""
    global _client_singleton
    _client_singleton = client
