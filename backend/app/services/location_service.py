"""Real location detection via IP geolocation + bunq IBAN home-country lookup.

Current location: resolved by calling ipapi.co using the server's outbound IP,
which matches the user's IP when the backend runs locally or in a local container.

Home country: derived from the ISO 3166-1 alpha-2 country code embedded in the
first two characters of the user's bunq account IBAN (e.g. "NL" from NL00…7890).

is_travelling = current_country_code != home_country_code
"""

from __future__ import annotations

import logging

import httpx

from ..config import get_settings
from ..integrations.bunq_client import get_bunq_client
from ..schemas import LocationDetectResponse

logger = logging.getLogger(__name__)

# ip-api.com: free, no key, 45 req/min, HTTP only on free tier (fine for server-side use)
_IPAPI_BASE = "http://ip-api.com/json"
_IPAPI_FIELDS = "status,city,countryCode,country"
_REQUEST_TIMEOUT = 5.0

_COUNTRY_NAMES: dict[str, str] = {
    "AD": "Andorra", "AT": "Austria", "AU": "Australia", "BE": "Belgium",
    "CA": "Canada", "CH": "Switzerland", "CY": "Cyprus", "CZ": "Czechia",
    "DE": "Germany", "DK": "Denmark", "EE": "Estonia", "ES": "Spain",
    "FI": "Finland", "FR": "France", "GB": "United Kingdom", "GR": "Greece",
    "HR": "Croatia", "HU": "Hungary", "IE": "Ireland", "IT": "Italy",
    "LI": "Liechtenstein", "LT": "Lithuania", "LU": "Luxembourg",
    "LV": "Latvia", "MT": "Malta", "NL": "Netherlands", "NO": "Norway",
    "PL": "Poland", "PT": "Portugal", "RO": "Romania", "SE": "Sweden",
    "SI": "Slovenia", "SK": "Slovakia", "TR": "Turkey", "US": "United States",
    "BY": "Belarus", "RU": "Russia", "UA": "Ukraine",
}


def _fetch_ip_location(ip: str | None = None) -> dict:
    """Resolve an IP (or the current machine's public IP) to a city + country via ip-api.com."""
    url = f"{_IPAPI_BASE}/{ip}?fields={_IPAPI_FIELDS}" if ip else f"{_IPAPI_BASE}?fields={_IPAPI_FIELDS}"
    try:
        resp = httpx.get(url, timeout=_REQUEST_TIMEOUT, headers={"User-Agent": "bunq-trip-planner/1.0"})
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            logger.warning("ip-api.com non-success response: %s", data)
            return {}
        return data
    except Exception as exc:
        logger.warning("IP geolocation request failed: %s", exc)
        return {}


def _home_country_from_bunq() -> tuple[str, str] | None:
    """Return (country_code, display_name) from the first available bunq IBAN, or None.

    The IBAN is stored redacted (e.g. "NL00…7890") but the first two characters
    are always the ISO country code, which is enough for the comparison.
    """
    try:
        client = get_bunq_client()
        for account in client.list_accounts():
            iban_masked = account.iban_masked
            if iban_masked and len(iban_masked) >= 2:
                code = iban_masked[:2].upper()
                if code.isalpha():
                    name = _COUNTRY_NAMES.get(code, code)
                    return code, name
    except Exception as exc:
        logger.warning("Could not read bunq accounts for home-country detection: %s", exc)
    return None


def detect_current_location(ip: str | None = None) -> LocationDetectResponse:
    settings = get_settings()

    # 1. Current location via IP geolocation
    ip_data = _fetch_ip_location(ip)
    current_city: str = ip_data.get("city") or settings.mock_detected_city
    current_country_code: str = (ip_data.get("countryCode") or "").upper()

    # 2. Home country from bunq account IBAN
    home_info = _home_country_from_bunq()
    if home_info:
        home_country_code, home_display = home_info
    else:
        # No bunq credentials or no accounts — fall back to config
        home_country_code = ""
        home_display = settings.mock_home_city

    # 3. Travelling when current country differs from the bunq billing country
    is_travelling = bool(
        current_country_code
        and home_country_code
        and current_country_code != home_country_code
    )

    return LocationDetectResponse(
        is_travelling=is_travelling,
        home_city=home_display,
        current_city=current_city,
        suggested_trip_name=f"Trip to {current_city}" if is_travelling else None,
        suggested_destination=current_city if is_travelling else None,
    )
