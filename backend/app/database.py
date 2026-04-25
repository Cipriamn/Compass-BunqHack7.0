"""SQLite engine + session dependency for FastAPI."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from .config import get_settings

_engine: Engine | None = None


def _enable_sqlite_concurrency(dbapi_connection, _):
    """Enable WAL mode + busy_timeout so concurrent sessions cooperate.

    The request session and the tool-layer's ``open_session()`` both
    write to SQLite inside a single HTTP request. Without WAL the second
    writer hits ``database is locked``. WAL + a small busy_timeout is
    the idiomatic fix and matches what FastAPI + SQLAlchemy recipes
    recommend for single-file SQLite in a multi-session app.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = get_settings()
        url = settings.database_url
        # SQLite needs check_same_thread=False for FastAPI's worker model.
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _engine = create_engine(url, echo=False, connect_args=connect_args)
        if url.startswith("sqlite"):
            event.listen(_engine, "connect", _enable_sqlite_concurrency)
    return _engine


def init_db() -> None:
    """Create tables if missing. Safe to call on every startup."""
    from . import models  # noqa: F401 — register tables on the metadata

    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    if engine.dialect.name == "sqlite":
        _migrate_sqlite_schema(engine)


def _migrate_sqlite_schema(engine: Engine) -> None:
    """Apply small additive SQLite migrations for local dev databases.

    ``create_all`` creates missing tables, but it intentionally does not
    alter existing tables. The hackathon app stores local state in SQLite,
    so nullable columns added during development need a lightweight upgrade
    path that keeps existing demo data intact.
    """
    with engine.begin() as conn:
        _ensure_sqlite_column(conn, "agentsession", "trip_notes", "VARCHAR")
        _ensure_sqlite_column(conn, "agentsession", "context_summary", "VARCHAR")


def _ensure_sqlite_column(conn, table: str, column: str, column_type: str) -> None:
    columns = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
    if columns and column not in columns:
        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency — yields a request-scoped session."""
    with Session(get_engine()) as session:
        yield session


def reset_engine() -> None:
    """For tests that swap the DATABASE_URL at runtime."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None
