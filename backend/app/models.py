"""SQLModel tables — the authoritative shape of persisted data.

Note: we intentionally do NOT use ``from __future__ import annotations``
here. SQLModel 0.0.x relies on runtime introspection of the type hints
to configure SQLAlchemy relationships, and stringified annotations break
that for generic types like ``list["Bucket"]``.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import List, Optional

from sqlmodel import Field, Relationship, SQLModel


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TripStatus(str, Enum):
    DRAFT = "draft"
    PLANNING = "planning"
    ACTIVE = "active"
    COMPLETED = "completed"


class SpendingStyle(str, Enum):
    BUDGET = "budget"
    BALANCED = "balanced"
    COMFORTABLE = "comfortable"


class BucketCategory(str, Enum):
    FOOD = "food"
    TRANSPORT = "transport"
    ACCOMMODATION = "accommodation"
    ACTIVITIES = "activities"
    SHOPPING = "shopping"
    EMERGENCY = "emergency"
    OTHER = "other"


class TransactionSource(str, Enum):
    BUNQ = "bunq"
    MANUAL = "manual"
    SIMULATED = "simulated"


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


# ---------------------------------------------------------------------------
# Trip
# ---------------------------------------------------------------------------


class Trip(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    destination: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    total_budget: Optional[Decimal] = Field(default=None, decimal_places=2)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    spending_style: SpendingStyle = SpendingStyle.BALANCED
    companions: int = Field(default=1, ge=1)
    companions_note: Optional[str] = None
    emergency_buffer_pct: int = Field(default=10, ge=0, le=50)
    status: TripStatus = TripStatus.DRAFT
    bunq_account_id: Optional[int] = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    buckets: List["Bucket"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    planned_expenses: List["PlannedExpense"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    transactions: List["Transaction"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    messages: List["AgentMessage"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    uploads: List["Upload"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    session: Optional["AgentSession"] = Relationship(
        back_populates="trip",
        sa_relationship_kwargs={"uselist": False, "cascade": "all, delete-orphan"},
    )


class Bucket(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    name: str
    category: BucketCategory
    allocated: Decimal = Field(default=Decimal("0.00"), decimal_places=2)
    sort_order: int = 0
    note: Optional[str] = None

    trip: "Trip" = Relationship(back_populates="buckets")


class PlannedExpense(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    title: str
    amount: Decimal = Field(decimal_places=2)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    category: BucketCategory = BucketCategory.OTHER
    is_paid: bool = False
    note: Optional[str] = None
    created_at: datetime = Field(default_factory=_utcnow)

    trip: "Trip" = Relationship(back_populates="planned_expenses")


class Transaction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    bucket_id: Optional[int] = Field(default=None, foreign_key="bucket.id", index=True)
    amount: Decimal = Field(decimal_places=2)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    description: Optional[str] = None
    merchant_name: Optional[str] = None
    occurred_at: datetime = Field(default_factory=_utcnow)
    category: BucketCategory = BucketCategory.OTHER
    source: TransactionSource = TransactionSource.MANUAL
    bunq_payment_id: Optional[int] = Field(default=None, index=True)
    counterparty_iban_masked: Optional[str] = None
    # Splits are modelled as a comma-separated list of companion tokens for
    # hackathon-simplicity. `split_share` is how much of `amount` is *yours*.
    split_with: Optional[str] = None
    split_share: Optional[Decimal] = Field(default=None, decimal_places=2)
    note: Optional[str] = None
    llm_categorized: bool = Field(default=False)

    trip: "Trip" = Relationship(back_populates="transactions")


class SandboxBusinessAccount(SQLModel, table=True):
    """Local handle for disposable bunq Sandbox merchant identities."""

    id: Optional[int] = Field(default=None, primary_key=True)
    display_name: str = Field(index=True, max_length=120)
    category: BucketCategory = Field(default=BucketCategory.OTHER, index=True)
    bunq_user_id: Optional[int] = Field(default=None, index=True)
    bunq_monetary_account_id: Optional[int] = Field(default=None, index=True)
    iban_masked: Optional[str] = None
    api_key: Optional[str] = None
    login_code: Optional[str] = None
    status: str = Field(default="created", index=True, max_length=40)
    mode: str = Field(default="mock", index=True, max_length=20)
    created_at: datetime = Field(default_factory=_utcnow)
    last_used_at: Optional[datetime] = None

    @property
    def api_key_masked(self) -> str | None:
        return _mask_secret(self.api_key)


class Upload(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: Optional[int] = Field(default=None, foreign_key="trip.id", index=True)
    filename: str
    stored_path: str
    mime_type: Optional[str] = None
    size_bytes: int = 0
    extracted_json: Optional[str] = None
    uploaded_at: datetime = Field(default_factory=_utcnow)

    trip: Optional["Trip"] = Relationship(back_populates="uploads")


# ---------------------------------------------------------------------------
# Agent persistence
# ---------------------------------------------------------------------------


class AgentSession(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True, unique=True)
    # Checklist is a JSON blob to keep the schema flexible across iterations.
    checklist_json: str = Field(
        default='{"items": []}',
        description="Serialised Checklist model.",
    )
    # Agent-maintained notes about the trip — destination-aware, updated each turn.
    trip_notes: Optional[str] = Field(default=None)
    # Compressed summary of conversation history (replaces old messages when > 10k chars).
    context_summary: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    trip: "Trip" = Relationship(back_populates="session")


class AgentMessage(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    trip_id: int = Field(foreign_key="trip.id", index=True)
    role: str  # user | assistant | system
    content: str
    created_at: datetime = Field(default_factory=_utcnow)
    extracted_json: Optional[str] = None
    upload_id: Optional[int] = Field(default=None, foreign_key="upload.id")

    trip: "Trip" = Relationship(back_populates="messages")
