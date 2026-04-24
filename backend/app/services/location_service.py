"""Simulated location/travel detection.

Hackathon scope: we don't actually read GPS. We return a deterministic
"you're in ``MOCK_DETECTED_CITY``" response the UI can use to prompt the
user to create a trip. Make the detector swappable so the real version
could plug in later.
"""

from __future__ import annotations

from ..config import get_settings
from ..schemas import LocationDetectResponse


def detect_current_location() -> LocationDetectResponse:
    settings = get_settings()
    home = settings.mock_home_city
    current = settings.mock_detected_city
    travelling = home.strip().lower() != current.strip().lower()
    return LocationDetectResponse(
        is_travelling=travelling,
        home_city=home,
        current_city=current,
        suggested_trip_name=f"Trip to {current}" if travelling else None,
        suggested_destination=current if travelling else None,
    )
