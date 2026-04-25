"""Pytest fixtures.

Every test gets a fresh in-memory SQLite DB and a mock bunq client. The
real bunq SDK is never imported during tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlalchemy.pool import StaticPool

from app import database
from app.agent.planner_agent import reset_planner_agent
from app.config import reload_settings
from app.integrations import bunq_client as real_bunq
from app.integrations.bunq_mock_client import BunqMockClient
from app.main import app


@pytest.fixture
def engine():
    # Isolated in-memory DB per test.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine):
    with Session(engine) as session:
        yield session


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path, engine):
    for var in (
        "BUNQ_API_KEY",
        "BUNQ_CONTEXT_FILE",
        "BUNQ_ENVIRONMENT",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    # Force rule-based agent — override .env values so pydantic-settings
    # doesn't pick up a real key from the file even after delenv.
    monkeypatch.setenv("AGENT_PROVIDER", "rules")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    # Tests must never hit the real bunq sandbox-user-person endpoint.
    monkeypatch.setenv("BUNQ_AUTO_PROVISION_SANDBOX", "false")
    reload_settings()
    reset_planner_agent()  # ensure the rule-based agent is used (no LLM key in env)
    # Patch the database module to use the in-memory engine.
    database._engine = engine  # type: ignore[attr-defined]
    # Always use the mock bunq client in tests.
    real_bunq.set_bunq_client(BunqMockClient())
    yield
    database.reset_engine()
    real_bunq.set_bunq_client(None)
    reset_planner_agent()
    reload_settings()


@pytest.fixture
def client():
    return TestClient(app)
