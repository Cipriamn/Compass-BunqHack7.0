"""FastAPI entrypoint for bunq Trip Planner.

Run locally:
    uvicorn app.main:app --reload --app-dir backend

Production:
    uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .bootstrap import ensure_bunq_sandbox_key
from .config import get_settings
from .database import init_db
from .routers import agent, bunq, transactions, trips, uploads

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    init_db()
    settings = get_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    # Validate / auto-provision bunq Sandbox credentials. No-op outside
    # sandbox and when BUNQ_AUTO_PROVISION_SANDBOX=false.
    settings = ensure_bunq_sandbox_key(settings)
    mode = "mock" if not settings.has_bunq_credentials() else "real"
    anthropic_key_status = (
        f"set ({settings.anthropic_api_key_value()[:12]}…)"
        if settings.has_anthropic_credentials()
        else "NOT SET"
    )
    logger.info(
        "bunq Trip Planner booted | env=%s | bunq=%s | agent=%s | ANTHROPIC_API_KEY=%s",
        settings.bunq_environment.value,
        mode,
        settings.agent_provider.value,
        anthropic_key_status,
    )
    if settings.agent_provider.value != "anthropic":
        logger.warning(
            "AGENT_PROVIDER=%r — Claude is disabled. Set AGENT_PROVIDER=anthropic to enable.",
            settings.agent_provider.value,
        )
    elif not settings.has_anthropic_credentials():
        logger.warning("AGENT_PROVIDER=anthropic but ANTHROPIC_API_KEY is empty — Claude disabled.")
    yield


app = FastAPI(
    title="bunq Trip Planner",
    version="0.1.0",
    description=(
        "Hackathon prototype. Backend orchestrating the trip planner agent, "
        "budget buckets, transactions, and safe bunq Sandbox integration."
    ),
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(trips.router)
app.include_router(transactions.router)
app.include_router(agent.router)
app.include_router(uploads.router)
app.include_router(bunq.router)
app.include_router(bunq.location_router)


@app.get("/api/health")
def health() -> dict:
    settings = get_settings()
    return {
        "ok": True,
        "app": settings.app_name,
        "bunq_mode": "mock" if not settings.has_bunq_credentials() else "real",
        "agent_provider": settings.agent_provider.value,
        "environment": settings.bunq_environment.value,
    }
