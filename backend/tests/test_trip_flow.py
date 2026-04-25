"""End-to-end happy-path: create trip → chat → buckets → dashboard."""

from __future__ import annotations


def test_create_trip_then_dashboard(client):
    resp = client.post("/api/trips", json={"name": "Barcelona 2026"})
    assert resp.status_code == 201, resp.text
    trip = resp.json()
    trip_id = trip["id"]

    resp = client.get(f"/api/trips/{trip_id}/dashboard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["trip"]["id"] == trip_id
    assert data["buckets"] == []
    assert data["alerts"] == []


def test_full_chat_flow_builds_buckets(client):
    resp = client.post("/api/trips", json={"name": "Barcelona"})
    trip_id = resp.json()["id"]

    # One big message covering everything the checklist needs.
    body = (
        "Going to Barcelona, May 10 to May 15, 2026. Total budget 1200 EUR. "
        "Balanced style, travelling with partner. Keep a 10% emergency buffer."
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": body},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    # Checklist items that must be marked answered for the flow to complete
    item_status = {i["id"]: i["status"] for i in payload["checklist"]["items"]}
    for key in ("destination", "dates", "total_budget", "companions", "spending_style"):
        assert item_status[key] == "answered", f"{key} not answered ({item_status})"

    # Trip was updated via tool calls
    assert payload["trip"]["destination"].lower().startswith("barcelona")
    assert float(payload["trip"]["total_budget"]) == 1200
    assert payload["trip"]["companions"] == 2
    assert payload["trip"]["spending_style"] == "balanced"

    # Buckets were built as part of the same turn (empty by default).
    buckets = client.get(f"/api/trips/{trip_id}/buckets").json()
    assert len(buckets) == 7
    assert all(float(b["allocated"]) == 0 for b in buckets)

    # Dashboard shows all buckets; remaining equals full budget (nothing allocated yet).
    dash = client.get(f"/api/trips/{trip_id}/dashboard").json()
    assert len(dash["buckets"]) == 7
    assert dash["total_spent"] == "0.00"
    assert dash["total_remaining"] == "1200.00"


def test_travel_detection_endpoint(client):
    resp = client.post("/api/location/detect")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_travelling"] is True
    assert data["current_city"]
    assert data["suggested_trip_name"].startswith("Trip to ")
