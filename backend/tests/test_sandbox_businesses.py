"""Sandbox business accounts used as fake transaction counterparties."""

from __future__ import annotations


def _merchant_categories() -> list[str]:
    return ["food", "transport", "activities", "shopping", "other"]


def test_create_sandbox_businesses_endpoint_sanitizes_keys(client):
    response = client.post(
        "/api/bunq/sandbox_businesses",
        json={"count": 5, "categories": _merchant_categories(), "seed": 7},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    businesses = payload["data"]["businesses"]
    assert payload["data"]["created"] == 5
    assert len(businesses) == 5
    assert {b["category"] for b in businesses} == set(_merchant_categories())
    assert all("api_key" not in b for b in businesses)
    assert all(b["api_key_masked"] for b in businesses)
    assert all("sandbox_mock_business" not in b["api_key_masked"] for b in businesses)

    listed = client.get("/api/bunq/sandbox_businesses").json()
    assert listed["ok"] is True
    assert len(listed["data"]["businesses"]) == 5

    second = client.post(
        "/api/bunq/sandbox_businesses",
        json={"count": 1, "categories": ["food"], "seed": 7},
    )
    assert second.status_code == 200
    listed_again = client.get("/api/bunq/sandbox_businesses").json()
    names = [business["display_name"] for business in listed_again["data"]["businesses"]]
    assert len(names) == 6
    assert len(names) == len(set(names))


def test_simulated_sync_uses_sandbox_business_merchants(client):
    create_response = client.post(
        "/api/bunq/sandbox_businesses",
        json={"count": 5, "categories": _merchant_categories(), "seed": 11},
    )
    businesses = create_response.json()["data"]["businesses"]
    business_names = {business["display_name"] for business in businesses}

    trip_response = client.post(
        "/api/trips",
        json={
            "name": "Barcelona",
            "destination": "Barcelona",
            "total_budget": "1000.00",
            "currency": "EUR",
        },
    )
    trip_id = trip_response.json()["id"]
    client.post(f"/api/trips/{trip_id}/buckets", json={"allocations": None})

    sync_response = client.post(
        f"/api/trips/{trip_id}/transactions/sync",
        json={"simulate": True, "limit": 10},
    )

    assert sync_response.status_code == 200
    transactions = sync_response.json()
    assert len(transactions) == 10
    assert {tx["merchant_name"] for tx in transactions}.issubset(business_names)
    assert all(tx["counterparty_iban_masked"] for tx in transactions)
    assert all(tx["note"].startswith("Sandbox business account #") for tx in transactions)
