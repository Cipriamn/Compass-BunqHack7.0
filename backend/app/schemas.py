"""Pydantic v2 request/response schemas.

Kept intentionally separate from SQLModel tables so the wire shape can
evolve without migrations, and so response-only fields stay out of the
DB layer.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import BucketCategory, SpendingStyle, TransactionSource, TripStatus


# ---------------------------------------------------------------------------
# Envelopes
# ---------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    ok: Literal[False] = False
    error_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Trip
# ---------------------------------------------------------------------------


class TripCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    destination: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    total_budget: Decimal | None = None
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    spending_style: SpendingStyle = SpendingStyle.BALANCED
    companions: int = Field(default=1, ge=1)

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class TripUpdate(BaseModel):
    name: str | None = None
    destination: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    total_budget: Decimal | None = None
    currency: str | None = None
    spending_style: SpendingStyle | None = None
    companions: int | None = Field(default=None, ge=1)
    companions_note: str | None = None
    emergency_buffer_pct: int | None = Field(default=None, ge=0, le=50)
    status: TripStatus | None = None
    bunq_account_id: int | None = None


class TripRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    destination: str | None
    start_date: date | None
    end_date: date | None
    total_budget: Decimal | None
    currency: str
    spending_style: SpendingStyle
    companions: int
    companions_note: str | None
    emergency_buffer_pct: int
    status: TripStatus
    bunq_account_id: int | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Buckets
# ---------------------------------------------------------------------------


class BucketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    name: str
    category: BucketCategory
    allocated: Decimal
    sort_order: int
    note: str | None


class BucketUpdate(BaseModel):
    name: str | None = None
    allocated: Decimal | None = None
    note: str | None = None


class BucketAllocation(BaseModel):
    name: str  # human-readable label, e.g. "Flights to Tokyo"
    allocated: Decimal
    category: BucketCategory = BucketCategory.OTHER  # coloring hint for the UI


class BuildBucketsRequest(BaseModel):
    buckets: list[BucketAllocation] | None = None


class TransferRequest(BaseModel):
    from_bucket_id: int
    to_bucket_id: int
    amount: Decimal


# ---------------------------------------------------------------------------
# Planned expenses
# ---------------------------------------------------------------------------


class PlannedExpenseCreate(BaseModel):
    title: str = Field(min_length=1)
    amount: Decimal
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    category: BucketCategory = BucketCategory.OTHER
    is_paid: bool = False
    note: str | None = None

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class PlannedExpenseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    title: str
    amount: Decimal
    currency: str
    category: BucketCategory
    is_paid: bool
    note: str | None
    created_at: datetime


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------


class TransactionCreate(BaseModel):
    amount: Decimal
    currency: str = "EUR"
    description: str | None = None
    merchant_name: str | None = None
    occurred_at: datetime | None = None
    category: BucketCategory | None = None
    source: TransactionSource = TransactionSource.MANUAL


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    bucket_id: int | None
    amount: Decimal
    currency: str
    description: str | None
    merchant_name: str | None
    occurred_at: datetime
    category: BucketCategory
    source: TransactionSource
    counterparty_iban_masked: str | None
    split_with: str | None
    split_share: Decimal | None
    note: str | None
    llm_categorized: bool = False


class TransactionCategoryUpdate(BaseModel):
    category: BucketCategory


class SplitRequest(BaseModel):
    transaction_id: int
    with_names: list[str] = Field(min_length=1)


class SyncBunqRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    simulate: bool = Field(
        default=False,
        description="Force the mock generator even when bunq credentials exist.",
    )


# ---------------------------------------------------------------------------
# bunq Sandbox businesses
# ---------------------------------------------------------------------------


class SandboxBusinessCreateRequest(BaseModel):
    count: int = Field(default=12, ge=1, le=100)
    categories: list[BucketCategory] | None = None
    seed: int | None = None
    persist: bool = True


class SandboxBusinessRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int | None
    display_name: str
    category: BucketCategory
    bunq_user_id: int | None
    bunq_monetary_account_id: int | None
    iban_masked: str | None
    api_key_masked: str | None
    login_code: str | None
    status: str
    mode: str
    created_at: datetime
    last_used_at: datetime | None


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class ChecklistItem(BaseModel):
    id: str
    label: str
    status: Literal["pending", "answered", "skipped"] = "pending"
    value: str | None = None


class Checklist(BaseModel):
    items: list[ChecklistItem]


class AgentMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    role: str
    content: str
    created_at: datetime
    extracted_json: str | None = None
    upload_id: int | None = None


class AgentChatResponse(BaseModel):
    assistant_message: AgentMessageRead
    checklist: Checklist
    trip: TripRead
    actions: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


class BucketSummary(BaseModel):
    bucket: BucketRead
    spent: Decimal
    remaining: Decimal
    percent_spent: float


class TripDashboard(BaseModel):
    trip: TripRead
    total_spent: Decimal
    total_remaining: Decimal
    unallocated: Decimal = Decimal("0.00")
    days_left: int | None
    daily_safe_spend: Decimal | None
    buckets: list[BucketSummary]
    recent_transactions: list[TransactionRead]
    planned_expenses: list[PlannedExpenseRead]
    alerts: list[str]


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


class UploadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int | None
    filename: str
    mime_type: str | None
    size_bytes: int
    uploaded_at: datetime
    extracted_json: str | None = None


# ---------------------------------------------------------------------------
# Location detection
# ---------------------------------------------------------------------------


class LocationDetectResponse(BaseModel):
    is_travelling: bool
    home_city: str
    current_city: str
    suggested_trip_name: str | None = None
    suggested_destination: str | None = None
