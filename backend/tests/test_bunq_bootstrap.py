"""Tests for the bunq Sandbox auto-provision hook."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import bootstrap
from app.config import BunqEnvironment, reload_settings


@pytest.fixture
def sandbox_settings(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    monkeypatch.setenv("BUNQ_ENVIRONMENT", "SANDBOX")
    monkeypatch.setenv("BUNQ_AUTO_PROVISION_SANDBOX", "true")
    monkeypatch.setenv("BUNQ_CONTEXT_FILE", str(tmp_path / ".bunq.conf"))
    monkeypatch.chdir(tmp_path)
    settings = reload_settings()
    yield settings, env_file
    reload_settings()


def test_bootstrap_noop_outside_sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("BUNQ_ENVIRONMENT", "PRODUCTION")
    monkeypatch.setenv("BUNQ_AUTO_PROVISION_SANDBOX", "true")
    settings = reload_settings()
    # Fail loudly if the function ever tries to POST in production.
    monkeypatch.setattr(
        bootstrap,
        "_provision_sandbox_user",
        lambda: pytest.fail("must not provision outside sandbox"),
    )
    assert bootstrap.ensure_bunq_sandbox_key(settings) is settings


def test_bootstrap_noop_when_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("BUNQ_ENVIRONMENT", "SANDBOX")
    monkeypatch.setenv("BUNQ_AUTO_PROVISION_SANDBOX", "false")
    settings = reload_settings()
    monkeypatch.setattr(
        bootstrap,
        "_provision_sandbox_user",
        lambda: pytest.fail("must not provision when auto-provision is disabled"),
    )
    assert bootstrap.ensure_bunq_sandbox_key(settings) is settings


def test_bootstrap_provisions_and_writes_env(monkeypatch, sandbox_settings):
    settings, env_file = sandbox_settings
    # Start with a baseline .env that has other values we must preserve.
    env_file.write_text(
        "# my dev file\n"
        "BUNQ_API_KEY=\n"
        "AGENT_PROVIDER=rules\n",
        encoding="utf-8",
    )
    # Stub every SDK-touching + HTTP-touching path.
    monkeypatch.setattr(bootstrap, "_validate_by_restore", lambda *_: False)
    monkeypatch.setattr(bootstrap, "_validate_by_create", lambda *_args, **_kw: False)
    monkeypatch.setattr(
        bootstrap, "_provision_sandbox_user", lambda: "sandbox_newkey_12345"
    )
    monkeypatch.setattr(bootstrap, "_find_env_file", lambda: env_file)

    updated = bootstrap.ensure_bunq_sandbox_key(settings)
    assert updated.bunq_api_key_value() == "sandbox_newkey_12345"

    written = env_file.read_text(encoding="utf-8")
    # Fresh key persisted, existing entries untouched.
    assert "BUNQ_API_KEY=sandbox_newkey_12345" in written
    assert "AGENT_PROVIDER=rules" in written
    assert "# my dev file" in written


def test_bootstrap_leaves_valid_key_alone(monkeypatch, sandbox_settings):
    settings, env_file = sandbox_settings
    env_file.write_text("BUNQ_API_KEY=sandbox_existing\n", encoding="utf-8")
    monkeypatch.setenv("BUNQ_API_KEY", "sandbox_existing")
    settings = reload_settings()

    monkeypatch.setattr(bootstrap, "_validate_by_restore", lambda *_: False)
    monkeypatch.setattr(bootstrap, "_validate_by_create", lambda *_args, **_kw: True)
    called = {"provision": 0}

    def _fail_provision():
        called["provision"] += 1
        return None

    monkeypatch.setattr(bootstrap, "_provision_sandbox_user", _fail_provision)

    result = bootstrap.ensure_bunq_sandbox_key(settings)
    assert result.bunq_api_key_value() == "sandbox_existing"
    assert called["provision"] == 0
    # .env should not have been rewritten.
    assert env_file.read_text(encoding="utf-8").strip() == "BUNQ_API_KEY=sandbox_existing"


def test_upsert_env_value_preserves_surrounding_lines(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# header\n"
        "AGENT_PROVIDER=rules\n"
        "BUNQ_API_KEY=old_value\n"
        "OTHER=thing\n",
        encoding="utf-8",
    )
    bootstrap._upsert_env_value(env, "BUNQ_API_KEY", "sandbox_new")
    contents = env.read_text(encoding="utf-8").splitlines()
    assert contents == [
        "# header",
        "AGENT_PROVIDER=rules",
        "BUNQ_API_KEY=sandbox_new",
        "OTHER=thing",
    ]


def test_upsert_env_value_appends_when_missing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("AGENT_PROVIDER=rules\n", encoding="utf-8")
    bootstrap._upsert_env_value(env, "BUNQ_API_KEY", "sandbox_fresh")
    text = env.read_text(encoding="utf-8")
    assert "AGENT_PROVIDER=rules" in text
    assert text.rstrip().endswith("BUNQ_API_KEY=sandbox_fresh")


def test_provision_extracts_api_key_from_response(monkeypatch):
    class _StubResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "Response": [
                    {"Id": {"id": 1}},
                    {"ApiKey": {"api_key": "sandbox_from_stub"}},
                ]
            }

    monkeypatch.setattr(
        bootstrap.httpx, "post", lambda *_args, **_kw: _StubResponse()
    )
    assert bootstrap._provision_sandbox_user() == "sandbox_from_stub"


def test_provision_returns_none_on_unexpected_payload(monkeypatch):
    class _StubResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"Response": [{"SomethingElse": {}}]}

    monkeypatch.setattr(
        bootstrap.httpx, "post", lambda *_args, **_kw: _StubResponse()
    )
    assert bootstrap._provision_sandbox_user() is None


def test_bootstrap_tops_up_via_sugar_daddy_after_provision(
    monkeypatch, sandbox_settings
):
    """Full happy path: provisioning a new user triggers a sugar-daddy top-up."""
    from decimal import Decimal

    from app import integrations as integrations_pkg
    from app.integrations.bunq_mock_client import BunqMockClient

    settings, env_file = sandbox_settings
    env_file.write_text("BUNQ_API_KEY=\n", encoding="utf-8")

    # Stub SDK / HTTP dependencies away from the real network.
    monkeypatch.setattr(bootstrap, "_validate_by_restore", lambda *_: False)
    monkeypatch.setattr(bootstrap, "_validate_by_create", lambda *_a, **_kw: False)
    monkeypatch.setattr(
        bootstrap, "_provision_sandbox_user", lambda: "sandbox_topup_test"
    )
    monkeypatch.setattr(bootstrap, "_find_env_file", lambda: env_file)

    # bootstrap does ``from .integrations import get_bunq_client`` at call
    # time, so the attribute we need to patch is on the package, not on
    # the ``bunq_client`` submodule.
    mock = BunqMockClient()
    monkeypatch.setattr(integrations_pkg, "get_bunq_client", lambda: mock)

    updated = bootstrap.ensure_bunq_sandbox_key(settings)

    assert updated.bunq_api_key_value() == "sandbox_topup_test"
    # Mock account balance should have grown by exactly EUR 500.
    euro_accounts = [a for a in mock.list_accounts() if a.currency == "EUR"]
    assert euro_accounts, "mock should have an EUR account"
    assert euro_accounts[0].balance - Decimal("2450.00") == Decimal("500.00"), (
        f"expected +500 EUR, got balance {euro_accounts[0].balance}"
    )


def test_mock_client_sugar_daddy_respects_500_cap():
    from decimal import Decimal

    from app.integrations.bunq_client import BunqIntegrationError
    from app.integrations.bunq_mock_client import BunqMockClient

    client = BunqMockClient()
    account_id = client.list_accounts()[0].id

    # At the exact cap — allowed.
    out = client.request_sandbox_topup(account_id, Decimal("500.00"))
    assert out["status"] == "ACCEPTED"
    assert out["amount"] == "500.00"

    # Over the cap — rejected.
    try:
        client.request_sandbox_topup(account_id, Decimal("500.01"))
    except BunqIntegrationError as exc:
        assert exc.code == "validation_error"
    else:
        raise AssertionError("expected BunqIntegrationError")


def test_sandbox_topup_tool_and_route(client, fake_trip_env=None):
    """The agent tool and HTTP route both go through the mock client."""
    from app.tools import bunq_tools

    result = bunq_tools.bunq_sandbox_topup(1001, 250)
    assert result["ok"] is True
    assert result["data"]["amount"] == "250.00"
    assert result["data"]["counterparty"] == "sugardaddy@bunq.com"

    response = client.post("/api/bunq/accounts/1001/sandbox_topup?amount=100")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["data"]["amount"] == "100.00"
