"""Startup-time bootstrap hooks.

Kept out of ``main.py`` so the lifespan function stays narrow. Every
hook here is safe-by-default:

    * sandbox only — never touches production
    * only rotates credentials when the current ones don't work
    * writes atomically and preserves other env entries
    * logs presence, never the secret
"""

from __future__ import annotations

import logging
import os
import uuid
from decimal import Decimal
from pathlib import Path

import httpx

from .config import BunqEnvironment, Settings, reload_settings
from .integrations import bunq_client as bunq_module

logger = logging.getLogger(__name__)

# Sandbox-only: the bunq sugar-daddy account auto-accepts any
# RequestInquiry up to this amount.
_SUGAR_DADDY_MAX = Decimal("500.00")

# --------------------------------------------------------------------------
# Public endpoint — provisions a disposable Sandbox user, no auth needed.
#   POST https://public-api.sandbox.bunq.com/v1/sandbox-user-person
# Documented at doc.bunq.com → "Creating a sandbox user and getting an API key".
# --------------------------------------------------------------------------
_SANDBOX_USER_PERSON_URL = "https://public-api.sandbox.bunq.com/v1/sandbox-user-person"
_PROVISION_TIMEOUT_SECONDS = 15.0


def ensure_bunq_sandbox_key(settings: Settings) -> Settings:
    """Ensure a working bunq Sandbox API key is available, rotating if needed.

    Order of operations:

    1. Skip entirely outside Sandbox (production is hands-off).
    2. If a cached ``.bunq_sandbox_context.conf`` restores cleanly and
       its session refreshes, keep the current key — the fastest path
       and the most common case on a warm machine.
    3. Otherwise, if a key is present, try to ``ApiContext.create(...)``
       a new session with it. On success, cache the context and keep
       the key.
    4. Otherwise (or on step-3 failure), POST the public sandbox
       endpoint to provision a brand-new user, write the new key back
       to the first ``.env`` we can find, reset the cached bunq client,
       and return refreshed Settings so the rest of the lifespan sees
       the new credentials.

    Every decision is logged with a ``[bunq-bootstrap]`` prefix so the
    hook is easy to follow in the uvicorn log.

    Never raises — on any upstream failure the app continues with the
    mock client, which is already the zero-credential default.
    """
    if settings.bunq_environment != BunqEnvironment.SANDBOX:
        logger.info(
            "[bunq-bootstrap] env=%s — skipping (sandbox-only hook).",
            settings.bunq_environment.value,
        )
        return settings
    if not settings.bunq_auto_provision_sandbox:
        logger.info(
            "[bunq-bootstrap] BUNQ_AUTO_PROVISION_SANDBOX=false — skipping."
        )
        return settings

    context_path = Path(settings.bunq_context_file)
    current_key = settings.bunq_api_key_value()

    logger.info(
        "[bunq-bootstrap] starting: key_present=%s context_file=%s exists=%s",
        bool(current_key),
        context_path,
        context_path.exists(),
    )

    # 2. Cached session — cheapest happy path.
    if current_key and context_path.exists():
        logger.info(
            "[bunq-bootstrap] step 1/3: attempting to restore cached context…"
        )
        if _validate_by_restore(context_path):
            logger.info(
                "[bunq-bootstrap] step 1/3: ✓ cached session restored — nothing to do."
            )
            return settings
        logger.info(
            "[bunq-bootstrap] step 1/3: cached session unusable; falling through."
        )

    # 3. Key is set but no session cache — try to authenticate fresh.
    if current_key:
        logger.info(
            "[bunq-bootstrap] step 2/3: authenticating with existing BUNQ_API_KEY…"
        )
        if _validate_by_create(current_key, settings, context_path):
            logger.info(
                "[bunq-bootstrap] step 2/3: ✓ existing key is valid — cached new context to %s.",
                context_path,
            )
            return settings
        logger.info(
            "[bunq-bootstrap] step 2/3: existing key rejected by bunq; will provision a new one."
        )
    else:
        logger.info(
            "[bunq-bootstrap] step 2/3: no BUNQ_API_KEY set — skipping to provisioning."
        )

    # 4. Either no key or the key is dead — provision a replacement.
    logger.info(
        "[bunq-bootstrap] step 3/3: POST https://public-api.sandbox.bunq.com/v1/sandbox-user-person …"
    )
    new_key = _provision_sandbox_user()
    if not new_key:
        logger.warning(
            "[bunq-bootstrap] step 3/3: ✗ provision failed — continuing with the mock client."
        )
        return settings
    logger.info(
        "[bunq-bootstrap] step 3/3: ✓ provisioned new sandbox user (key length=%d chars).",
        len(new_key),
    )

    env_path = _find_env_file()
    try:
        _upsert_env_value(env_path, "BUNQ_API_KEY", new_key)
        logger.info("[bunq-bootstrap] wrote new BUNQ_API_KEY to %s.", env_path)
    except OSError as exc:
        logger.warning(
            "[bunq-bootstrap] could not write %s (%s); using the new key for this process only.",
            env_path,
            exc,
        )

    # Rotate in-process state: update env, drop any stale context file,
    # reload Settings, and reset the cached bunq client so downstream
    # callers (health check, routers) see the new identity.
    os.environ["BUNQ_API_KEY"] = new_key
    if context_path.exists():
        try:
            context_path.unlink()
            logger.info(
                "[bunq-bootstrap] removed stale context file at %s.", context_path
            )
        except OSError:
            pass
    bunq_module.set_bunq_client(None)
    updated = reload_settings()
    logger.info(
        "[bunq-bootstrap] in-process state rotated — client cache cleared, settings reloaded."
    )

    # Top up the new account with EUR 500 via the sandbox sugar daddy
    # so demos have money to play with out of the box. Best-effort —
    # if the sugar daddy hop fails the app still works (the account
    # just starts at EUR 0 instead of 500).
    topup = _sugar_daddy_topup(updated)
    if topup is not None:
        logger.info(
            "[bunq-bootstrap] ✓ sugar-daddy credited %s %s to account %s (request_id=%s).",
            topup["amount"],
            topup["currency"],
            topup["account_id"],
            topup.get("request_id"),
        )
    return updated


def _sugar_daddy_topup(
    settings: Settings, amount: Decimal = _SUGAR_DADDY_MAX
) -> dict | None:
    """Send a RequestInquiry to ``sugardaddy@bunq.com`` and return the outcome.

    Returns ``None`` on any failure. Called once, right after a fresh
    sandbox user is provisioned — later top-ups go through the
    ``/api/bunq/accounts/{id}/sandbox_topup`` route or the
    ``bunq_sandbox_topup`` agent tool.
    """
    if settings.bunq_environment != BunqEnvironment.SANDBOX:
        return None
    try:
        from .integrations import get_bunq_client  # local import — avoids cycles
    except Exception as exc:
        logger.info(
            "[sugar-daddy] could not import bunq client module (%s).",
            type(exc).__name__,
        )
        return None
    try:
        client = get_bunq_client()
        logger.info(
            "[sugar-daddy] listing accounts on %s client…", getattr(client, "mode", "?")
        )
        accounts = client.list_accounts()
        if not accounts:
            logger.info("[sugar-daddy] no accounts returned — skipping.")
            return None
        # Pick the first EUR account; fall back to the first account if
        # no EUR one exists (sandbox users get EUR accounts by default).
        target = next((a for a in accounts if a.currency == "EUR"), accounts[0])
        logger.info(
            "[sugar-daddy] requesting %s %s from sugardaddy@bunq.com → account %s (%s)…",
            f"{amount:.2f}",
            target.currency,
            target.id,
            target.description,
        )
        result = client.request_sandbox_topup(target.id, amount)
    except Exception as exc:  # BunqIntegrationError, KeyError, etc.
        logger.info(
            "[sugar-daddy] skipped (%s: %s).",
            type(exc).__name__,
            exc,
        )
        return None
    result["account_id"] = target.id
    return result


# --------------------------------------------------------------------------
# Validation paths — try to authenticate without mutating anything durable.
# --------------------------------------------------------------------------


def _validate_by_restore(context_path: Path) -> bool:
    """Return True if the cached context restores + refreshes cleanly."""
    try:
        from bunq.sdk.context.api_context import ApiContext  # type: ignore
    except Exception:
        return False
    try:
        context = ApiContext.restore(str(context_path))
        context.ensure_session_active()
        context.save(str(context_path))
        return True
    except Exception as exc:  # SDK raises ApiException, BunqException, IOError, …
        logger.info(
            "bunq Sandbox: cached context unusable (%s) — will re-authenticate.",
            type(exc).__name__,
        )
        return False


def _validate_by_create(api_key: str, settings: Settings, context_path: Path) -> bool:
    """Return True if ``ApiContext.create`` succeeds with the given key."""
    try:
        from bunq import ApiEnvironmentType  # type: ignore
        from bunq.sdk.context.api_context import ApiContext  # type: ignore
    except Exception:
        return False
    try:
        context = ApiContext.create(
            ApiEnvironmentType.SANDBOX,
            api_key,
            settings.bunq_device_description,
        )
        context.save(str(context_path))
        return True
    except Exception as exc:
        logger.info(
            "bunq Sandbox: current key rejected by the API (%s). Will provision a new one.",
            type(exc).__name__,
        )
        return False


# --------------------------------------------------------------------------
# Provisioning — the one place we actually hit the network.
# --------------------------------------------------------------------------


def _provision_sandbox_user() -> str | None:
    """POST ``/v1/sandbox-user-person`` and return the fresh ``api_key``.

    Returns ``None`` if the network call fails or the response shape is
    unexpected — callers should degrade to the mock client rather than
    propagate.
    """
    headers = {
        "Cache-Control": "none",
        "User-Agent": "trip-planner/0.1 (+sandbox-auto-provision)",
        "X-Bunq-Client-Request-Id": str(uuid.uuid4()),
        "X-Bunq-Language": "en_US",
        "X-Bunq-Region": "en_US",
        "X-Bunq-Geolocation": "0 0 0 0 000",
    }
    try:
        response = httpx.post(
            _SANDBOX_USER_PERSON_URL,
            headers=headers,
            timeout=_PROVISION_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        logger.warning(
            "bunq Sandbox: network error while provisioning a new user (%s).",
            type(exc).__name__,
        )
        return None
    except ValueError as exc:  # malformed JSON
        logger.warning("bunq Sandbox: provision response was not JSON (%s).", exc)
        return None

    for entry in payload.get("Response") or []:
        candidate = (entry or {}).get("ApiKey") or {}
        api_key = candidate.get("api_key")
        if isinstance(api_key, str) and api_key:
            return api_key
    logger.warning(
        "bunq Sandbox: provision response did not include an ApiKey. Keys seen: %s",
        sorted({k for entry in payload.get("Response") or [] for k in (entry or {}).keys()}),
    )
    return None


# --------------------------------------------------------------------------
# .env file I/O — preserve other keys, write atomically.
# --------------------------------------------------------------------------


def _find_env_file() -> Path:
    """Best-effort locator for the right ``.env`` to write to.

    Prefers (in order): cwd, ``backend/.env`` from repo root, and a path
    relative to this module. Any candidate that already exists wins;
    otherwise we fall back to the first one, creating parent dirs as
    needed.
    """
    module_dir = Path(__file__).resolve().parent
    candidates = [
        Path.cwd() / ".env",
        Path("backend") / ".env",
        module_dir.parent / ".env",  # backend/.env relative to app/
    ]
    seen: set[Path] = set()
    deduped: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        deduped.append(candidate)
    for candidate in deduped:
        if candidate.exists():
            return candidate
    return deduped[0]


def _upsert_env_value(path: Path, key: str, value: str) -> None:
    """Upsert ``key=value`` in ``path`` without disturbing other entries.

    Atomic write via temp-file + rename so a mid-write crash can't leave
    the user with a corrupt ``.env``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[str] = []
    if path.exists():
        existing_lines = path.read_text(encoding="utf-8").splitlines()

    prefix = f"{key}="
    new_lines: list[str] = []
    replaced = False
    for raw_line in existing_lines:
        stripped = raw_line.lstrip()
        if stripped.startswith(prefix) or stripped.startswith(f"# {prefix}"):
            new_lines.append(f"{key}={value}")
            replaced = True
        else:
            new_lines.append(raw_line)
    if not replaced:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")  # blank line separator for readability
        new_lines.append(f"{key}={value}")

    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text("\n".join(new_lines).rstrip("\n") + "\n", encoding="utf-8")
    tmp_path.replace(path)
