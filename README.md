# bunq Trip Planner

> Hackathon prototype — a conversational budget agent that turns a trip
> into a live set of spending buckets, backed by **bunq Sandbox** data
> (or a deterministic mock when no credentials are configured).

```
┌────────────────────────┐         ┌────────────────────────────┐
│  React + Vite UI       │  HTTP   │   FastAPI backend          │
│  chat modal            │ ──────▶ │   SQLite persistence       │
│  checklist + buckets   │ ◀────── │   rule/LLM planner agent   │
│  uploads, dashboard    │  JSON   │   bunq tool layer          │
└────────────────────────┘         └──────────────┬─────────────┘
                                                  │
                              ┌───────────────────┼─────────────────┐
                              ▼                                     ▼
                      BunqMockClient                         BunqRealClient
                      (deterministic, no keys)               (bunq_sdk 1.28,
                                                              Sandbox, read-only)
```

---

## Demo flow

1. **Home** — click **New trip**, or accept the banner
   *"Looks like you're in Barcelona. Create a trip budget?"*
2. **Create dialog** — give the trip a name; the chat modal pops up
   automatically on creation.
3. **Chat with the agent** — in any order, paste / type / upload:
   *"Going to Barcelona May 10–15 2026, 1200 EUR, balanced style,
   travelling with my partner, 10% emergency buffer."* Drop in a flight
   screenshot or itinerary PDF and the extractor fills the checklist
   from the file's content and filename.
4. **Buckets appear on the dashboard** once the required items are
   answered (destination, dates, total budget, companions, spending
   style). Allocations follow a template per style; the user can
   rebalance.
5. **Transactions** — click **sync bunq** to pull from the Sandbox
   account, or **simulate spend** to generate a demo timeline. Each
   transaction is categorised and subtracted from its bucket.
6. **Chat anytime** — the chat is optional after creation. A floating
   *"💬 Ask the agent"* button reopens it. The agent always accepts
   free text, not just the checklist items:
   - *"Can I afford a €60 dinner tonight?"* → runs `afford_check`
   - *"Move €30 from Shopping to Food"* → runs `move_between_buckets`
   - *"Add a planned museum ticket for €25"* → adds a planned expense
   - upload a receipt/invoice PDF → parsed into facts

---

## Quick start (local)

Requirements: **Python 3.11+**, **Node 20+**. No credentials required —
the app runs end-to-end against the mock bunq client by default.

```bash
# Backend (terminal 1, from repo root)
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload           # → http://localhost:8000

# Frontend (terminal 2)
cd frontend
npm install
npm run dev                              # → http://localhost:5173
```

Open http://localhost:5173.

### With real bunq Sandbox

```bash
cp .env.example backend/.env
# Paste a Sandbox API key (developer.bunq.com or
# curl -X POST https://public-api.sandbox.bunq.com/v1/sandbox-user-person)
uvicorn app.main:app --reload --app-dir backend
```

The first live call caches the SDK's `ApiContext` to
`./.bunq_sandbox_context.conf` — git-ignored.

### With Docker Compose

```bash
docker compose up --build
# UI:  http://localhost:5173
# API: http://localhost:8000
```

---

## Tests

```bash
cd backend && pytest              # 20 tests
cd ../frontend && npm run build   # type-check + bundle
```

Tests use in-memory SQLite and the `BunqMockClient` — no network, no
credentials.

---

## What's in the box

### Backend (`backend/`, FastAPI + SQLModel + SQLite)

```
app/
├── main.py                     FastAPI entrypoint, lifespan, CORS
├── config.py                   pydantic-settings, env loading
├── database.py                 SQLite engine (WAL mode) + Session dep
├── models.py                   SQLModel tables
├── schemas.py                  Pydantic request/response schemas
├── routers/
│   ├── trips.py                CRUD + dashboard + buckets
│   ├── transactions.py         list/add/sync/split/delete
│   ├── agent.py                chat + checklist + tool directory
│   ├── uploads.py              multipart upload handler
│   └── bunq.py                 bunq health + accounts + location detect
├── services/
│   ├── trip_service.py         CRUD + dashboard aggregation + alerts
│   ├── budget_service.py       bucket templates (budget/balanced/comfortable) + transfers
│   ├── transaction_service.py  bunq ingest + simulate + categorise + split
│   ├── categorization_service.py keyword → BucketCategory
│   ├── multimodal_service.py   PDF / image / text extraction
│   └── location_service.py     deterministic "travel detection"
├── agent/
│   ├── planner_agent.py        orchestrator + intent handlers
│   ├── extractors.py           regex extractors (destination, dates, budget, companions, style, buffer)
│   ├── checklist.py            canonical items + (de)serialisation
│   ├── prompts.py              system prompt + next-question copy
│   ├── tool_registry.py        name → callable map
│   └── agent_state.py          checklist + message persistence
├── tools/
│   ├── trip_tools.py           trip_set_destination/dates/budget/…
│   ├── budget_tools.py         build_buckets, move_between_buckets, set_bucket_allocation
│   ├── transaction_tools.py    afford_check, simulate_spend, add_planned_expense, …
│   └── bunq_tools.py           bunq_health / list_accounts / recent_payments / link / sync
└── integrations/
    ├── bunq_client.py          BunqClientProtocol + BunqRealClient (SDK 1.28)
    └── bunq_mock_client.py     deterministic in-memory mock
```

### Frontend (`frontend/`, React + Vite + TS + Tailwind + React Query + Zustand)

```
src/
├── main.tsx                    bootstrap + QueryClient
├── App.tsx                     hash-based router (Home ↔ Trip)
├── api/                        typed fetch wrappers (trips, agent, uploads)
├── store/useTripStore.ts       current trip, chat-open, just-created flag
├── components/
│   ├── Layout.tsx              header with bunq/agent mode chips
│   ├── Modal.tsx               generic modal (ESC + backdrop)
│   ├── TravelDetectionBanner.tsx
│   ├── TripCreation.tsx        inside the create-trip modal
│   ├── ChecklistPanel.tsx      compact horizontal checklist
│   ├── TripAgentChat.tsx       chat UI (embedded or standalone)
│   ├── ChatModal.tsx           wraps chat in the shared Modal
│   ├── ChatFab.tsx             floating action button to re-open chat
│   ├── UploadDropzone.tsx      drag-and-drop file input
│   ├── BudgetBucketCard.tsx    per-bucket card + progress bar
│   ├── BucketEditor.tsx        transfer + edit allocations
│   ├── TransactionList.tsx     recent transactions, sync/simulate controls
│   ├── PlannedExpenses.tsx     add/remove planned expenses
│   └── TripDashboard.tsx       orchestrates the trip page
└── pages/
    ├── HomePage.tsx            trip list + create modal + travel banner
    └── TripPage.tsx            dashboard full-width + chat FAB/modal
```

---

## Agent architecture

The planner is **provider-pluggable** (`AGENT_PROVIDER` env var):

| Provider    | Behaviour                                                    |
|-------------|--------------------------------------------------------------|
| `rules`     | Regex + keyword extraction. Zero API keys. **Default.**      |
| `anthropic` | Placeholder — wire your own `PlannerAgent` subclass.         |
| `openai`    | Same.                                                        |

Every extracted fact is applied through a **typed tool function** in
`backend/app/tools/`, so the chat response's `actions: [{tool, result}]`
audit trail is identical whether an LLM decides what to call or the
rule extractor does. That makes the LLM swap a strict drop-in.

### Tool directory

`GET /api/trips/{id}/agent/tools` returns every callable. Highlights:

* `trip_set_destination`, `trip_set_dates`, `trip_set_budget`,
  `trip_set_spending_style`, `trip_set_companions`, `trip_set_emergency_buffer`
* `build_buckets`, `move_between_buckets`, `set_bucket_allocation`
* `add_planned_expense`, `add_manual_transaction`, `split_transaction`
* `afford_check`, `simulate_spend`, `daily_safe_spend`
* `bunq_health`, `bunq_list_accounts`, `bunq_recent_payments`,
  `bunq_link_account`, `bunq_sync_trip_transactions`

All return `{"ok": true, "data": ...}` or
`{"ok": false, "error_code": "...", "message": "..."}`. **No tool
executes a payment.**

---

## bunq integration

* SDK pinned: `bunq_sdk==1.28.0` (last maintained release).
* Auth: `ApiContext.create(ApiEnvironmentType.SANDBOX, api_key, desc)`
  → saved to `.bunq_sandbox_context.conf` → restored via
  `BunqContext.load_api_context`.
* Read endpoints used:
  * `MonetaryAccount.list()` / `MonetaryAccount.get(id)`
  * `Payment.list(monetary_account_id, params=Pagination().url_params_count_only)`
* Mutating endpoints exposed: **none**.
* Factory: `get_bunq_client()` returns the real client when
  `BUNQ_API_KEY` is set, otherwise `BunqMockClient()` (deterministic
  accounts + payments so demos never crash).

---

## Safety posture

* bunq integration is **read-only**. No route or tool calls
  `Payment.create`, `DraftPayment.create`, or `RequestInquiry.create`.
* Response bodies always mask IBANs (`NL12…7890`) and API keys.
* Uploads land in `$UPLOAD_DIR` (default `backend/uploads/`) — never
  served statically.
* `BUNQ_CONTEXT_FILE` is treated as sensitive: git-ignored, never
  logged.

---

## Known limitations

* Sandbox `Payment.list` has no server-side filtering by counterparty /
  amount / date — we page `older_id` up to a cap and filter client-side.
* Rule-based destination extraction is English-only. Swap to
  `AGENT_PROVIDER=anthropic|openai` if you need multilingual / fuzzy
  extraction.
* Currency mismatch is flagged as an alert rather than auto-converted.
* The chat agent is stateless between turns on purpose (only the
  checklist + trip state persist).

---

## Environment variables (backend)

| Variable                  | Default                        | Notes                                    |
|---------------------------|--------------------------------|------------------------------------------|
| `BUNQ_API_KEY`            | *(empty → mock)*               | Sandbox key. Never production.           |
| `BUNQ_ENVIRONMENT`        | `SANDBOX`                      | `PRODUCTION` accepted, but never mutated.|
| `BUNQ_DEVICE_DESCRIPTION` | `trip-planner-dev`             | Shown in the bunq app.                   |
| `BUNQ_CONTEXT_FILE`       | `./.bunq_sandbox_context.conf` | SDK session cache. Sensitive.            |
| `AGENT_PROVIDER`          | `rules`                        | `rules` / `anthropic` / `openai`.        |
| `DATABASE_URL`            | `sqlite:///./trip_planner.db`  | Any SQLAlchemy URL works.                |
| `UPLOAD_DIR`              | `./uploads`                    | File storage path.                       |
| `CORS_ORIGINS`            | Vite dev origins               | Comma-separated.                         |
| `MOCK_HOME_CITY`          | `Amsterdam`                    | Demo detection origin.                   |
| `MOCK_DETECTED_CITY`      | `Barcelona`                    | Demo detection destination.              |

See `.env.example` for the full annotated template.

---

## License

MIT. Built at a hackathon — use it as a reference, not a production
template.
