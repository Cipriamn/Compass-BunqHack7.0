"""Tests for the planner agent's checklist + extraction behaviour."""

from __future__ import annotations

from datetime import date
from decimal import Decimal


def _new_trip(client, name="Test Trip"):
    resp = client.post("/api/trips", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_partial_info_leaves_pending_items(client):
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "I'm going to Lisbon."},
    )
    assert resp.status_code == 200
    statuses = {i["id"]: i["status"] for i in resp.json()["checklist"]["items"]}
    assert statuses["destination"] == "answered"
    assert statuses["dates"] == "pending"
    assert statuses["total_budget"] == "pending"


def test_out_of_order_multi_answer_updates_multiple_items(client):
    trip_id = _new_trip(client)
    # Budget + style first, destination last.
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Budget 800 EUR. Balanced style. I'm flying to Lisbon May 2-6 2026 with my partner."
        },
    )
    assert resp.status_code == 200
    statuses = {i["id"]: i["status"] for i in resp.json()["checklist"]["items"]}
    for key in ("destination", "dates", "total_budget", "companions", "spending_style"):
        assert statuses[key] == "answered", (key, statuses)


def test_followup_messages_keep_prior_items_answered(client):
    trip_id = _new_trip(client)
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Going to Porto, March 10 to 14, 2026"},
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat", data={"message": "Total budget 700 EUR"}
    )
    statuses = {i["id"]: i["status"] for i in resp.json()["checklist"]["items"]}
    # Prior answers should be preserved in a second turn.
    assert statuses["destination"] == "answered"
    assert statuses["dates"] == "answered"
    assert statuses["total_budget"] == "answered"


def test_afford_check_intent_runs_tool(client):
    trip_id = _new_trip(client)
    # Seed a full trip so buckets exist.
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Going to Barcelona, May 10 to May 15 2026. Total budget 1200 EUR. Balanced style. Travelling with my partner."
        },
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Can I afford a 60 EUR dinner tonight?"},
    )
    assert resp.status_code == 200
    data = resp.json()
    tools = [a["tool"] for a in data["actions"]]
    assert "afford_check" in tools
    # Budget wasn't overwritten by the 60 EUR figure in the question.
    assert float(data["trip"]["total_budget"]) == 1200


def test_move_between_buckets_intent(client):
    trip_id = _new_trip(client)
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": "Going to Barcelona, May 10 to May 15 2026. Total budget 1000 EUR. Balanced style. Solo."
        },
    )
    # Pre-create named buckets so the rule-based agent can perform the transfer.
    client.post(
        f"/api/trips/{trip_id}/buckets",
        json={
            "buckets": [
                {"name": "Food", "allocated": 200, "category": "food"},
                {"name": "Shopping", "allocated": 100, "category": "shopping"},
            ]
        },
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Move 20 EUR from Shopping to Food"},
    )
    assert resp.status_code == 200
    tools = [a["tool"] for a in resp.json()["actions"]]
    assert "move_between_buckets" in tools


def test_upload_hint_extracts_destination_and_dates(client, tmp_path):
    trip_id = _new_trip(client)
    # Simulate a file whose content + filename both hint at Barcelona / May 10-15.
    fpath = tmp_path / "flight-barcelona-may10-15.txt"
    fpath.write_text("KLM boarding pass. Amsterdam -> Barcelona, May 10 to May 15, 2026.")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("flight-barcelona-may10-15.txt", fh, "text/plain")},
        )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["trip"]["destination"].lower().startswith("barcelona")
    statuses = {i["id"]: i["status"] for i in payload["checklist"]["items"]}
    assert statuses["destination"] == "answered"
    assert statuses["dates"] == "answered"


def test_pdf_upload_extracts_text_facts(client, tmp_path):
    import fitz

    trip_id = _new_trip(client)
    fpath = tmp_path / "barcelona-itinerary.pdf"

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        (
            "Trip to Barcelona\n"
            "Dates: May 10 to May 15, 2026\n"
            "Total budget: 1400 EUR\n"
            "Traveling with my partner.\n"
            "Balanced style.\n"
        ),
    )
    doc.save(fpath)
    doc.close()

    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("barcelona-itinerary.pdf", fh, "application/pdf")},
        )

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["trip"]["destination"] == "Barcelona"
    assert payload["trip"]["start_date"] == "2026-05-10"
    assert payload["trip"]["end_date"] == "2026-05-15"
    assert float(payload["trip"]["total_budget"]) == 1400


def test_per_category_allocation_sums_to_budget_no_auto_buckets(client):
    """'100 EUR to hotels and 50 to food' → total budget 150, no auto-created buckets.

    Dynamic bucket creation is the LLM agent's job; the rule-based agent only
    creates buckets when the extractor finds structured line-item allocations.
    Conversational phrasing doesn't trigger them.
    """
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "I want to allocate 100 EUR to hotels and 50 to food"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert float(payload["trip"]["total_budget"]) == 150
    # No buckets auto-created from conversational text — LLM agent owns that.
    buckets = client.get(f"/api/trips/{trip_id}/buckets").json()
    assert buckets == []


def test_destination_does_not_swallow_trailing_stopwords(client):
    """Regression: 'going to Lisbon from May 2' must extract 'Lisbon', not 'Lisbon From May'."""
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "I'm going to Lisbon from May 2 to May 6, 2026."},
    )
    assert resp.status_code == 200
    assert resp.json()["trip"]["destination"] == "Lisbon"


def test_with_currency_amount_does_not_become_companion_count(client):
    """Regression: 'with 600 EUR' must not be parsed as '601 travellers'."""
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Going to Lisbon May 2-6 2026 with 600 EUR. Solo."},
    )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    assert trip["companions"] == 1
    assert float(trip["total_budget"]) == 600


def test_with_n_companions_still_works(client):
    """The tightened companion regex must still capture 'with 3 friends' style phrases."""
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Going to Lisbon May 2-6 2026, budget 1200 EUR, with 3 friends."},
    )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    assert trip["companions"] == 4  # 3 + me


def test_account_id_not_extracted_as_budget(client):
    """'link my bunq account 3620668' must not overwrite the budget."""
    trip_id = _new_trip(client)
    # Set a real budget first.
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Budget is 200 EUR"},
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "link my bunq account 3620668"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert float(payload["trip"]["total_budget"]) == 200
    assert "3620668" not in payload["assistant_message"]["content"]


def test_budget_set_alone_does_not_auto_create_buckets(client):
    """Setting a budget alone does not create buckets — LLM agent owns dynamic creation."""
    trip_id = _new_trip(client)
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Total budget 300 EUR"},
    )
    assert resp.status_code == 200, resp.text
    buckets = client.get(f"/api/trips/{trip_id}/buckets").json()
    assert buckets == []


def test_pdf_budget_notes_populate_bucket_overrides(client, tmp_path):
    import fitz

    trip_id = _new_trip(client)
    fpath = tmp_path / "barcelona-itinerary-budget-notes.pdf"

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        (
            "Barcelona Getaway\n"
            "May 10-15, 2026\n"
            "Traveling with my partner.\n"
            "Overall budget: 1800 EUR.\n"
            "Balanced style.\n"
            "Budget notes\n"
            "Flights already booked: 420 EUR.\n"
            "Hotel already booked: 650 EUR.\n"
            "Expected food spend: 320 EUR.\n"
            "Local transport: 110 EUR.\n"
            "Activities and tickets: 180 EUR.\n"
            "Shopping and extras: 70 EUR.\n"
            "Emergency reserve: 50 EUR.\n"
        ),
    )
    doc.save(fpath)
    doc.close()

    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("barcelona-itinerary-budget-notes.pdf", fh, "application/pdf")},
        )

    assert resp.status_code == 200, resp.text
    buckets = client.get(f"/api/trips/{trip_id}/buckets").json()
    by_category = {bucket["category"]: float(bucket["allocated"]) for bucket in buckets}
    assert by_category["transport"] == 420.0
    assert by_category["accommodation"] == 650.0
    assert by_category["food"] == 320.0
    assert by_category["activities"] == 180.0
    assert by_category["shopping"] == 70.0
    assert by_category["emergency"] == 50.0
    assert by_category["other"] == 0.0
    expenses = client.get(f"/api/trips/{trip_id}/planned_expenses").json()
    assert expenses == []
    transactions = client.get(f"/api/trips/{trip_id}/transactions").json()
    assert len(transactions) == 2
    assert {tx["merchant_name"] for tx in transactions} == {"Flights", "Hotel"}
    assert {tx["amount"] for tx in transactions} == {"-420.00", "-650.00"}


def test_receipt_text_creates_paid_food_expense_with_title(client):
    trip_id = _new_trip(client)

    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={
            "message": (
                "EL RACO DE SANTS\n"
                "Carrer de Sants, 112, 08028 Barcelona\n"
                "TOTAL A PAGAR 82,17 €\n"
                "VISA\n"
            )
        },
    )

    assert resp.status_code == 200, resp.text
    expenses = client.get(f"/api/trips/{trip_id}/planned_expenses").json()
    assert expenses == []
    transactions = client.get(f"/api/trips/{trip_id}/transactions").json()
    assert len(transactions) == 1
    assert transactions[0]["category"] == "food"
    assert transactions[0]["merchant_name"] == "Receipt from El Raco De Sants"
    assert transactions[0]["amount"] == "-82.17"


def test_itinerary_with_activities_does_not_trigger_receipt_paid_expense(client, tmp_path):
    import fitz

    trip_id = _new_trip(client)
    fpath = tmp_path / "itinerary-with-activities.pdf"

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        (
            "Barcelona Getaway\n"
            "Overall budget: 1800 EUR.\n"
            "Activities and tickets: 180 EUR.\n"
            "Hotel already booked: 650 EUR.\n"
        ),
    )
    doc.save(fpath)
    doc.close()

    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("itinerary-with-activities.pdf", fh, "application/pdf")},
        )

    assert resp.status_code == 200, resp.text
    expenses = client.get(f"/api/trips/{trip_id}/planned_expenses").json()
    assert expenses == []
