# Trip Planner — Backend

FastAPI + SQLModel + SQLite. Houses the planner agent and the bunq
integration. See the top-level `README.md` for the full product
overview.

## Local dev

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Swagger UI: http://localhost:8000/docs

Image OCR also needs the system `tesseract` binary when you run the
backend directly on your host machine. If you want OCR without a
host-level install, use the Docker Compose path from the repo root —
the backend container already installs Tesseract.

## Configuration

All settings load from environment variables or `backend/.env`
(copied from `/.env.example`). None are required — the app boots with
sensible defaults and the mock bunq adapter.

| Variable                  | Default                         | Notes                                     |
|---------------------------|---------------------------------|-------------------------------------------|
| `BUNQ_API_KEY`            | *(empty → mock)*                | Sandbox key. Never production.            |
| `BUNQ_ENVIRONMENT`        | `SANDBOX`                       | `PRODUCTION` is accepted but never mutated|
| `BUNQ_DEVICE_DESCRIPTION` | `trip-planner-dev`              | Shown in the bunq app.                    |
| `BUNQ_CONTEXT_FILE`       | `./.bunq_sandbox_context.conf`  | SDK session cache. Sensitive.             |
| `AGENT_PROVIDER`          | `rules`                         | `rules` / `anthropic` / `openai`          |
| `DATABASE_URL`            | `sqlite:///./trip_planner.db`   | Any SQLAlchemy URL works.                 |
| `UPLOAD_DIR`              | `./uploads`                     | File storage path.                        |
| `CORS_ORIGINS`            | Vite dev origins                | Comma-separated list.                     |
| `MOCK_HOME_CITY`          | `Amsterdam`                     | Demo detection origin.                    |
| `MOCK_DETECTED_CITY`      | `Barcelona`                     | Demo detection destination.               |

## Tests

```bash
pytest
```

Uses an in-memory SQLite + the `BunqMockClient` — no network, no API keys.

## Layout

* `app/main.py` – FastAPI entrypoint, lifespan, CORS, router wiring.
* `app/config.py` – settings (pydantic-settings).
* `app/database.py` – engine + `Session` dependency.
* `app/models.py` – SQLModel tables.
* `app/schemas.py` – request/response Pydantic models.
* `app/routers/trips.py` – CRUD + dashboard + buckets.
* `app/routers/transactions.py` – list/add/sync/split.
* `app/routers/agent.py` – chat + checklist + tools list.
* `app/routers/uploads.py` – multipart upload handler.
* `app/routers/bunq.py` – bunq health/accounts + location detection.
* `app/agent/` – planner + checklist + rule-based extractors.
* `app/tools/` – typed agent-callable tools (trip/budget/tx/bunq).
* `app/integrations/` – `BunqClientProtocol` + real/mock implementations.
* `app/services/` – trip/budget/transaction/categorisation/multimodal.

## Safety

The bunq integration is read-only. No route or tool exposes
`Payment.create` or `DraftPayment.create`. `PlannerAgent` only applies
writes via the typed tool layer — grep for `bunq_tools` to see the entire
bunq surface (all read endpoints).
