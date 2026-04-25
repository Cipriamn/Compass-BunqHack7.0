# Trip Planner — Backend

FastAPI + SQLModel + SQLite. Houses the planner agent and the bunq
integration. See the top-level `README.md` for the full product
overview.

## Local dev

```bash
# Must run from backend/ — relative paths for the DB and bunq config file resolve here
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### Python dependencies

All packages are pinned in `requirements.txt`. Here's what each one does:

| Package | Version | Purpose |
|---|---|---|
| `fastapi` | ≥0.110 | Web framework — routing, dependency injection, OpenAPI docs |
| `uvicorn[standard]` | ≥0.27 | ASGI server that runs the FastAPI app |
| `sqlmodel` | ≥0.0.16 | ORM layer combining SQLAlchemy + Pydantic for DB models |
| `pydantic` | ≥2.6,<3 | Data validation and serialisation |
| `pydantic-settings` | ≥2.2,<3 | Loads config from `.env` files and environment variables |
| `python-multipart` | ≥0.0.9 | Required by FastAPI to accept file/form uploads |
| `bunq_sdk` | ==1.28.0 | Official bunq Python SDK — accounts, payments, sandbox |
| `httpx` | ≥0.27 | Async HTTP client used for external API calls |
| `pytest` | ≥8.0 | Test runner |
| `pymupdf` | ≥1.24,<2 | PDF text extraction (`fitz`) for uploaded travel docs |
| `pillow` | ≥10.3,<12 | Image processing — pre-processes receipts before OCR |
| `pytesseract` | ≥0.3.10,<1 | Python wrapper for the Tesseract OCR engine |
| `anthropic` | ≥0.45,<1.0 | Claude API client — used when `AGENT_PROVIDER=anthropic` |
| `openai` | ≥1.0 | Whisper audio transcription + `AGENT_PROVIDER=openai` support |

For image/receipt OCR, install the system `tesseract` binary locally.

On macOS:

```bash
brew install tesseract
```

Without local Tesseract, text-based PDFs still parse, but screenshots
and receipt images will not be OCR'd.

Swagger UI: http://localhost:8000/docs

## Configuration

All settings load from environment variables or `backend/.env`
(copied from `/.env.example`). None are required — the app boots with
sensible defaults and the mock bunq adapter.

| Variable                       | Default                         | Notes                                                                 |
|--------------------------------|---------------------------------|-----------------------------------------------------------------------|
| `BUNQ_API_KEY`                 | *(empty → mock)*                | Sandbox key from the bunq developer portal. Never production.         |
| `BUNQ_ENVIRONMENT`             | `SANDBOX`                       | `PRODUCTION` is accepted but never mutated.                           |
| `BUNQ_DEVICE_DESCRIPTION`      | `trip-planner-dev`              | Shown in the bunq app.                                                |
| `BUNQ_CONTEXT_FILE`            | `./.bunq_sandbox_context.conf`  | SDK session cache. Sensitive.                                         |
| `BUNQ_AUTO_PROVISION_SANDBOX`  | `true`                          | Auto-creates a Sandbox user + €500 top-up on first boot (Sandbox only). Set to `false` in tests. |
| `ANTHROPIC_API_KEY`            | *(empty → rules agent)*         | API key from [console.anthropic.com](https://console.anthropic.com). Required when `AGENT_PROVIDER=anthropic`. |
| `OPENAI_API_KEY`               | *(empty → no Whisper/OpenAI)*   | API key from [platform.openai.com](https://platform.openai.com). Required when `AGENT_PROVIDER=openai` or for voice transcription. |
| `BRAVE_SEARCH_API_KEY`         | *(empty → search disabled)*     | API key from [brave.com/search/api](https://brave.com/search/api). Enables `web_search` and `find_better_options` tools. |
| `AGENT_PROVIDER`               | `rules`                         | `rules` / `anthropic` / `openai`                                      |
| `DATABASE_URL`                 | `sqlite:///./trip_planner.db`   | Any SQLAlchemy URL works.                                             |
| `UPLOAD_DIR`                   | `./uploads`                     | File storage path.                                                    |
| `CORS_ORIGINS`                 | Vite dev origins                | Comma-separated list.                                                 |
| `MOCK_HOME_CITY`               | `Amsterdam`                     | Demo detection origin.                                                |
| `MOCK_DETECTED_CITY`           | `Barcelona`                     | Demo detection destination.                                           |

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
