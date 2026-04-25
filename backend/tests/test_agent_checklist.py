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
