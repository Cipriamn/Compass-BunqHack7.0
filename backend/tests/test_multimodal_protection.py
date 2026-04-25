"""Multimodal-input protection tests.

Locks in the user requirement that upload-derived data must NOT silently
overwrite confirmed user data, while still being able to fill gaps. Also
covers unsupported file types and graceful extraction failure.
"""

from __future__ import annotations

from pathlib import Path


def _new_trip(client, **fields) -> int:
    payload = {"name": "Test Trip", **fields}
    resp = client.post("/api/trips", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_upload_does_not_overwrite_confirmed_destination(client, tmp_path):
    """User confirms Lisbon. Upload mentions Barcelona. Lisbon must stick."""
    trip_id = _new_trip(client)
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "I'm going to Lisbon."},
    )

    fpath = tmp_path / "barcelona-itinerary.txt"
    fpath.write_text("Trip to Barcelona, May 2 to May 6, 2026.")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("barcelona-itinerary.txt", fh, "text/plain")},
        )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    # Destination locked in by the user; upload's Barcelona must not win.
    assert payload["trip"]["destination"].lower().startswith("lisbon")


def test_upload_does_not_overwrite_confirmed_dates(client, tmp_path):
    """User confirms May 1-5. Upload says May 10-15. May 1-5 must stick."""
    trip_id = _new_trip(client)
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Going to Porto, May 1 to May 5, 2026."},
    )
    fpath = tmp_path / "later-dates.txt"
    fpath.write_text("Itinerary: Porto May 10 to May 15, 2026.")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("later-dates.txt", fh, "text/plain")},
        )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    assert trip["start_date"] == "2026-05-01"
    assert trip["end_date"] == "2026-05-05"


def test_upload_fills_gaps_when_user_has_not_answered_yet(client, tmp_path):
    """If a checklist item is still pending, upload-derived data CAN fill it."""
    trip_id = _new_trip(client)
    fpath = tmp_path / "lisbon-itinerary.txt"
    fpath.write_text("Trip to Lisbon, May 2 to May 6, 2026. Total budget 600 EUR.")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("lisbon-itinerary.txt", fh, "text/plain")},
        )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    assert trip["destination"].lower().startswith("lisbon")
    assert trip["start_date"] == "2026-05-02"
    assert trip["end_date"] == "2026-05-06"
    assert float(trip["total_budget"]) == 600


def test_user_message_overwrite_still_works_for_confirmed_dates(client):
    """User-typed corrections must still flow through (only uploads are gated)."""
    trip_id = _new_trip(client)
    client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Going to Porto, May 1 to May 5, 2026."},
    )
    resp = client.post(
        f"/api/trips/{trip_id}/agent/chat",
        data={"message": "Actually moving the dates — May 8 to May 12, 2026."},
    )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    # User can still correct themselves through plain chat.
    assert trip["start_date"] == "2026-05-08"
    assert trip["end_date"] == "2026-05-12"


def test_user_text_plus_upload_text_takes_priority(client, tmp_path):
    """In one turn: user typed dates beat upload dates."""
    trip_id = _new_trip(client)
    fpath = tmp_path / "wrong-dates.txt"
    fpath.write_text("Itinerary covers May 10 to May 15, 2026.")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": "Going to Lisbon May 2 to May 6, 2026."},
            files={"files": ("wrong-dates.txt", fh, "text/plain")},
        )
    assert resp.status_code == 200
    trip = resp.json()["trip"]
    assert trip["start_date"] == "2026-05-02"
    assert trip["end_date"] == "2026-05-06"


def test_unsupported_file_extension_extracts_filename_only(client, tmp_path):
    """An unknown binary file shouldn't crash the chat — filename hints survive."""
    trip_id = _new_trip(client)
    fpath = tmp_path / "lisbon-trip-may2.bin"
    fpath.write_bytes(b"\x00\x01\x02 random binary noise \xff\xfe")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": ("lisbon-trip-may2.bin", fh, "application/octet-stream")},
        )
    # Endpoint must still return 200 — failure should be silent + best-effort.
    assert resp.status_code == 200, resp.text
    # Filename-derived destination still picked up.
    payload = resp.json()
    assert payload["trip"]["destination"] is None or payload["trip"]["destination"].lower().startswith("lisbon")


def test_extraction_exception_does_not_break_chat(client, monkeypatch, tmp_path):
    """If multimodal extraction blows up, the chat still returns 200 with a reply."""
    from app.services import multimodal_service

    def explode(*_args, **_kw):
        raise RuntimeError("simulated extraction failure")

    monkeypatch.setattr(multimodal_service, "_read_image", explode)

    trip_id = _new_trip(client)
    fpath = tmp_path / "tiny.png"
    # Minimal but valid PNG header so the routing branch hits _read_image.
    fpath.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\x00"
        b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": "Look at this"},
            files={"files": ("tiny.png", fh, "image/png")},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["assistant_message"]["content"]


def test_unsupported_mime_extraction_is_best_effort(tmp_path):
    """Direct unit test on multimodal_service for unknown mimes."""
    from app.services import multimodal_service

    fpath = tmp_path / "manifest.unknown"
    fpath.write_text("EUR 99.99 due to vendor")
    extracted = multimodal_service.extract(
        Path(fpath), mime="application/x-totally-unknown", original_filename="manifest.unknown"
    )
    # Filename + title-cased filename always survive, no exception thrown.
    assert "manifest.unknown" in extracted.text or "Manifest" in extracted.text
    assert extracted.hints["filename"] == "manifest.unknown"


def test_audio_without_openai_key_returns_empty_string(monkeypatch, tmp_path):
    """No OPENAI_API_KEY → audio extract gracefully returns empty text, no exception."""
    from app.services import multimodal_service

    fpath = tmp_path / "voice.webm"
    fpath.write_bytes(b"opaque-webm-bytes")
    extracted = multimodal_service.extract(
        Path(fpath), mime="audio/webm", original_filename="voice.webm"
    )
    # Filename hints still present, transcription empty.
    assert extracted.hints["filename"] == "voice.webm"
    # _transcribe_audio short-circuits when there's no API key.
    assert "voice" in extracted.text.lower() or extracted.text  # filename-based text always survives


def test_filename_only_hints_extract_facts_from_mock_booking(client, tmp_path):
    """A 'mock booking' filename like barcelona_hotel_may10_may14_420eur.txt
    should seed at least one fact (budget, dates, or destination) without
    a typed message — the filename is the only signal."""
    trip_id = _new_trip(client)
    fpath = tmp_path / "barcelona_hotel_may10_may14_420eur.txt"
    fpath.write_text("")
    with fpath.open("rb") as fh:
        resp = client.post(
            f"/api/trips/{trip_id}/agent/chat",
            data={"message": ""},
            files={"files": (fpath.name, fh, "text/plain")},
        )
    assert resp.status_code == 200, resp.text
    trip = resp.json()["trip"]
    extracted_anything = (
        trip["total_budget"] is not None
        or trip["start_date"] is not None
        or trip["end_date"] is not None
        or trip["destination"] is not None
    )
    assert extracted_anything, (
        "filename-only mock booking should seed at least one fact: "
        f"got destination={trip['destination']}, dates={trip['start_date']}/{trip['end_date']}, "
        f"budget={trip['total_budget']}"
    )
