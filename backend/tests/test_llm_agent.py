from __future__ import annotations

from decimal import Decimal

from sqlmodel import Session

from app.agent.llm_agent import _execute_tool
from app.models import BucketCategory, SpendingStyle, Trip
from app.services import budget_service


def test_execute_add_manual_transaction_records_real_spend(db_session: Session):
    trip = Trip(
        name="Barcelona",
        destination="Barcelona",
        total_budget=Decimal("1000.00"),
        currency="EUR",
        spending_style=SpendingStyle.BALANCED,
    )
    db_session.add(trip)
    db_session.flush()
    budget_service.build_buckets_for_trip(
        db_session,
        trip,
        [
            (BucketCategory.FOOD, Decimal("300.00"), "Food & drinks"),
            (BucketCategory.TRANSPORT, Decimal("100.00"), "Transport"),
            (BucketCategory.ACCOMMODATION, Decimal("300.00"), "Accommodation"),
            (BucketCategory.ACTIVITIES, Decimal("100.00"), "Activities"),
            (BucketCategory.SHOPPING, Decimal("50.00"), "Shopping"),
            (BucketCategory.EMERGENCY, Decimal("100.00"), "Emergency buffer"),
            (BucketCategory.OTHER, Decimal("50.00"), "Other"),
        ],
    )
    db_session.commit()

    result = _execute_tool(
        "add_manual_transaction",
        {
            "amount": -82.17,
            "currency": "EUR",
            "description": "Dinner at El Raco de Sants",
            "merchant": "El Raco de Sants",
            "category": "food",
        },
        trip.id,
    )

    assert result["ok"] is True
    tx = result["data"]["transaction"]
    assert tx["amount"] == "-82.17"
    assert tx["merchant_name"] == "El Raco de Sants"
    assert tx["category"] == "food"
    assert tx["source"] == "manual"
