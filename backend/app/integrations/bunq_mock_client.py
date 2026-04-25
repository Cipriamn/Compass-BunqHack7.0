"""Deterministic bunq mock — keeps the app fully demo-able without keys."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from .bunq_client import (
    AccountDTO,
    BunqIntegrationError,
    PaymentDTO,
    SandboxBusinessDTO,
    redact_iban,
)


@dataclass
class _Merchant:
    name: str
    category: str
    low: float
    high: float


# A tiny catalogue that generates believable travel-related transactions.
_CATALOGUE: dict[str, list[_Merchant]] = {
    "food": [
        _Merchant("Bar Nou", "food", 8, 28),
        _Merchant("Tapas 24", "food", 15, 45),
        _Merchant("Cafe Blanca", "food", 4, 12),
        _Merchant("La Paradeta", "food", 18, 40),
        _Merchant("Mercado La Boqueria", "food", 6, 25),
        _Merchant("Gelato Giovanni", "food", 3, 9),
    ],
    "transport": [
        _Merchant("TMB Metro", "transport", 2, 11),
        _Merchant("Uber BCN", "transport", 6, 24),
        _Merchant("Cabify", "transport", 7, 22),
        _Merchant("BCN Airport Bus", "transport", 5, 10),
    ],
    "accommodation": [
        _Merchant("Hotel Catalonia", "accommodation", 95, 180),
        _Merchant("Airbnb Gracia Flat", "accommodation", 80, 160),
    ],
    "activities": [
        _Merchant("Sagrada Familia Tickets", "activities", 25, 40),
        _Merchant("Park Guell", "activities", 10, 18),
        _Merchant("Flamenco Tablao Cordobes", "activities", 35, 75),
        _Merchant("FC Barcelona Stadium Tour", "activities", 28, 50),
    ],
    "shopping": [
        _Merchant("Zara Passeig de Gracia", "shopping", 20, 90),
        _Merchant("El Corte Ingles", "shopping", 15, 120),
        _Merchant("Custo Barcelona", "shopping", 30, 160),
    ],
    "other": [
        _Merchant("Farmacia Sants", "other", 4, 22),
    ],
}


_COUNTERPARTY_IBANS = [
    "ES91 2100 0418 4502 0005 1332",
    "ES76 0049 0001 5025 1012 3456",
    "NL11 BUNQ 1111 2222 33",
]


class BunqMockClient:
    """In-memory fake — matches :class:`BunqClientProtocol`.

    Generates a stable account + a seeded list of payments so the UI has
    something to render when no real bunq credentials are configured.
    """

    mode = "mock"

    def __init__(self, seed: int = 42) -> None:
        self._rng = random.Random(seed)
        now = datetime.now(tz=timezone.utc)
        self._accounts = [
            AccountDTO(
                id=1001,
                description="Everyday (Mock)",
                currency="EUR",
                balance=Decimal("2450.00"),
                status="ACTIVE",
                type="MonetaryAccountBank",
                iban_masked=redact_iban("NL00BUNQ1234567890"),
            ),
            AccountDTO(
                id=1002,
                description="Travel (Mock)",
                currency="EUR",
                balance=Decimal("1120.00"),
                status="ACTIVE",
                type="MonetaryAccountBank",
                iban_masked=redact_iban("NL00BUNQ0000990011"),
            ),
        ]
        self._payments: dict[int, list[PaymentDTO]] = {
            a.id: self._seed_payments(a, now) for a in self._accounts
        }
        self._sandbox_business_counter = 300_000

    # --- protocol -------------------------------------------------------

    def health(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "environment": "MOCK",
            "has_api_key": False,
            "context_file_exists": False,
            "session_active": True,
            "message": "Using deterministic mock bunq client (no credentials configured).",
        }

    def list_accounts(self) -> list[AccountDTO]:
        return list(self._accounts)

    def get_account(self, account_id: int) -> AccountDTO:
        for account in self._accounts:
            if account.id == account_id:
                return account
        raise BunqIntegrationError("not_found", f"mock account {account_id} not found")

    def list_payments(self, account_id: int, limit: int = 50) -> list[PaymentDTO]:
        payments = self._payments.get(account_id)
        if payments is None:
            raise BunqIntegrationError("not_found", f"mock account {account_id} not found")
        return list(payments[:limit])

    def create_sandbox_business(
        self, display_name: str, category: str
    ) -> SandboxBusinessDTO:
        self._sandbox_business_counter += 1
        user_id = self._sandbox_business_counter
        account_id = user_id + 10_000
        iban = f"NL00BUNQ{account_id:010d}"
        return SandboxBusinessDTO(
            display_name=display_name,
            category=category,
            bunq_user_id=user_id,
            bunq_monetary_account_id=account_id,
            iban_masked=redact_iban(iban),
            api_key=f"sandbox_mock_business_{user_id}",
            login_code=f"{user_id % 1_000_000:06d}",
            status="active",
            mode=self.mode,
        )

    def request_sandbox_topup(
        self,
        account_id: int,
        amount: Decimal = Decimal("500.00"),
    ) -> dict[str, Any]:
        """Mocked sugar daddy — credits the account in the in-memory ledger.

        Emulates the real Sandbox behaviour (max 500 per request, instant
        acceptance) so the rest of the app can exercise the same code
        path without any bunq credentials.
        """
        if amount <= 0 or amount > Decimal("500.00"):
            raise BunqIntegrationError(
                "validation_error",
                "sugar daddy limit is 0 < amount ≤ 500 EUR per request.",
            )
        target = None
        for account in self._accounts:
            if account.id == account_id:
                target = account
                break
        if target is None:
            raise BunqIntegrationError(
                "not_found", f"mock account {account_id} not found"
            )
        # Mutate the account's balance + record an incoming payment.
        new_balance = (target.balance + amount).quantize(Decimal("0.01"))
        self._accounts = [
            AccountDTO(
                id=a.id,
                description=a.description,
                currency=a.currency,
                balance=new_balance if a.id == account_id else a.balance,
                status=a.status,
                type=a.type,
                iban_masked=a.iban_masked,
            )
            for a in self._accounts
        ]
        now = datetime.now(tz=timezone.utc)
        topup = PaymentDTO(
            id=999_000 + len(self._payments[account_id]) + 1,
            occurred_at=now,
            amount=amount,
            currency="EUR",
            description="Sandbox top-up (sugar daddy, mock)",
            merchant_name="sugardaddy@bunq.com",
            counterparty_iban_masked=None,
            direction="incoming",
        )
        self.add_payment(account_id, topup)
        return {
            "request_id": topup.id,
            "amount": f"{amount:.2f}",
            "currency": "EUR",
            "counterparty": "sugardaddy@bunq.com",
            "status": "ACCEPTED",
            "mode": self.mode,
        }

    # --- extras -------------------------------------------------------

    def add_payment(self, account_id: int, payment: PaymentDTO) -> None:
        """Used by transaction_service to emit simulated spends mid-demo."""
        self._payments.setdefault(account_id, []).insert(0, payment)

    # --- internals ------------------------------------------------------

    def _seed_payments(self, account: AccountDTO, now: datetime) -> list[PaymentDTO]:
        payments: list[PaymentDTO] = []
        pid = 50_000
        # Pre-trip mix — household spending so the UI looks lived-in.
        for days_ago in range(2, 30, 3):
            category = self._rng.choice(["food", "transport", "shopping", "other"])
            merchant = self._rng.choice(_CATALOGUE[category])
            amount = Decimal(f"{self._rng.uniform(merchant.low, merchant.high):.2f}")
            payments.append(
                PaymentDTO(
                    id=pid,
                    occurred_at=now - timedelta(days=days_ago, hours=self._rng.randint(0, 23)),
                    amount=-amount,
                    currency=account.currency,
                    description=f"{merchant.name}",
                    merchant_name=merchant.name,
                    counterparty_iban_masked=redact_iban(
                        self._rng.choice(_COUNTERPARTY_IBANS)
                    ),
                    direction="outgoing",
                )
            )
            pid += 1
        payments.sort(key=lambda p: p.occurred_at, reverse=True)
        return payments
