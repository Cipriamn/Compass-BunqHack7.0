# Compass Trip Planner

A conversational budget agent that turns a trip into a live set of
spending buckets, backed by **bunq Sandbox** data (or a deterministic
mock when no credentials are configured). The product is branded
**Compass** in the UI; the codebase still uses the original
`bunq-trip-planner` project name.

> Originally built at a hackathon, opened up as a reference
> implementation for: a typed-tool agent over a real banking sandbox,
> a rules-and-LLM dual planner, and multimodal (PDF + image + text)
> fact extraction — all running with **zero credentials** out of the
> box.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776ab.svg)](https://www.python.org/)
[![Node 20+](https://img.shields.io/badge/node-20+-339933.svg)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688.svg)](https://fastapi.tiangolo.com/)
[![React 18](https://img.shields.io/badge/React-18-61dafb.svg)](https://react.dev/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](#license)

```
┌────────────────────────┐         ┌────────────────────────────┐
│  React + Vite UI       │  HTTP   │   FastAPI backend          │
│  chat modal            │ ──────▶ │   SQLite persistence (WAL) │
│  checklist + buckets   │ ◀────── │   rule / LLM planner agent │
│  uploads, dashboard    │  JSON   │   typed bunq tool layer    │
└────────────────────────┘         └──────────────┬─────────────┘
                                                  │
                              ┌───────────────────┼─────────────────┐
                              ▼                                     ▼
                      BunqMockClient                         BunqRealClient
                      (deterministic, no keys)               (bunq_sdk 1.28,
                                                              Sandbox, read-only)
```

## Contents

- [Why this exists](#why-this-exists)
- [Demo flow](#demo-flow)
- [Quick start (local)](#quick-start-local)
- [With real bunq Sandbox](#with-real-bunq-sandbox)
- [With Docker Compose](#with-docker-compose)
- [Tests](#tests)
- [What's in the box](#whats-in-the-box)
- [Agent architecture](#agent-architecture)
- [bunq integration](#bunq-integration)
- [Safety posture](#safety-posture)
- [Configuration reference](#configuration-reference)
- [Known limitations](#known-limitations)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

---

## Why this exists

Most "AI travel planner" demos hand-wave over two things: where the
money actually lives, and how the agent gets reliable structured
data. This repo is a small, opinionated answer to both:

- **The agent never hallucinates state.** Every fact (destination,
  dates, budget, allocations) is applied through a typed tool function
  with a structured result envelope. The chat reply, the audit trail,
  and the database always agree.
- **It runs end-to-end with no credentials.** A deterministic
  `BunqMockClient` mirrors the protocol of the real client — flip
  `BUNQ_API_KEY` to switch from mock to live Sandbox without touching
  any other code path.
- **The LLM is a drop-in, not a dependency.** A regex/keyword
  rule-based planner handles the whole demo flow on its own. Setting
  `AGENT_PROVIDER=anthropic` swaps in Claude Haiku 4.5 with the same
  tools and the same response shape, and the LLM agent falls back to
  rules on any provider error.

If you're shipping an agent that touches a real-money API, the bones
here are worth a read.

## Demo flow

1. **Home** — click **New trip**, or accept the banner
   *"Looks like you're in Barcelona. Create a trip budget?"*
2. **Create dialog** — give the trip a name; the chat modal pops up
   automatically on creation.
3. **Chat with the agent** — in any order, paste / type / upload:
   *"Going to Barcelona May 10–15 2026, 1200 EUR, balanced style,
   travelling with my partner, 10% emergency buffer."* Drop in a
   flight screenshot or itinerary PDF and the extractor fills the
   checklist from the file's content and filename.
4. **Buckets appear on the dashboard** once the required items are
   answered (destination, dates, total budget, companions, spending
   style). Buckets start empty; the agent (or the user) fills them
   explicitly via tool calls or the bucket editor.
5. **Transactions** — click **sync bunq** to pull from the Sandbox
   account, or **simulate spend** to generate a demo timeline. Each
   transaction is categorised and subtracted from its bucket.
6. **Chat anytime** — the chat is optional after creation. A floating
   *Ask the agent* button reopens it. The agent always accepts free
   text, not just the checklist items:
   - *"Can I afford a €60 dinner tonight?"* → runs `afford_check`
   - *"Move €30 from Shopping to Food"* → runs `move_between_buckets`
   - *"Add a planned museum ticket for €25"* → adds a planned expense
   - *"Top up my account with €500"* → runs `bunq_sandbox_topup`
   - *"Find a cheaper flight to Barcelona"* → runs `find_better_options`
     (requires `BRAVE_SEARCH_API_KEY`)
   - upload a receipt/invoice PDF → parsed into facts

---

## Quick start (local)

**Prerequisites**

| Tool                 | Version | Why                                                         |
|----------------------|---------|-------------------------------------------------------------|
| Python               | 3.11+   | backend (FastAPI + SQLModel)                                |
| Node                 | 20+     | frontend (Vite + React 18)                                  |
| `tesseract-ocr`      | system  | OCR fallback for image uploads (optional — degrades silently) |

PDF text extraction (PyMuPDF) is a Python wheel and works without
extra system packages. Tesseract is only needed for OCR on image
uploads:

```bash
# macOS (Homebrew)
brew install tesseract

# Debian / Ubuntu
sudo apt-get install -y tesseract-ocr

# Fedora / RHEL
sudo dnf install -y tesseract

# Arch
sudo pacman -S tesseract tesseract-data-eng
```

```powershell
# Windows — Chocolatey
choco install tesseract

# Windows — winget
winget install --id UB-Mannheim.TesseractOCR
```

If you can't use a package manager on Windows, grab the installer from
[github.com/UB-Mannheim/tesseract](https://github.com/UB-Mannheim/tesseract/wiki)
and add the install directory to `PATH`.

**Run it**

The commands below work as-is on macOS, Linux, and Windows + Git Bash
or WSL. For native Windows shells, swap each `cd` chain with the
PowerShell equivalent (the rest of the commands match).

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

<details>
<summary>Native Windows PowerShell variants</summary>

```powershell
# Backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload

# Frontend (separate PowerShell window)
cd frontend
npm install
npm run dev
```

If `Activate.ps1` is blocked, run
`Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`
in an elevated PowerShell once.

</details>

Open <http://localhost:5173>. No credentials required — the app runs
end-to-end against the mock bunq client and the rule-based agent by
default.

### With real bunq Sandbox

```bash
# macOS / Linux / Git Bash / WSL
cp .env.example backend/.env

# Native Windows PowerShell
Copy-Item .env.example backend\.env
```

Either paste a Sandbox API key, or leave `BUNQ_API_KEY` empty — the
startup hook will provision a fresh sandbox user on first boot and
write the new key back into `backend/.env` for you.

```bash
cd backend && uvicorn app.main:app --reload
```

On startup the backend:

1. Restores the cached `ApiContext` from
   `./.bunq_sandbox_context.conf` if present (git-ignored).
2. Otherwise, tries `ApiContext.create(...)` with the current key.
3. If both fail (or no key is set), POSTs
   `https://public-api.sandbox.bunq.com/v1/sandbox-user-person` to
   get a fresh sandbox user and writes the new API key back into
   `backend/.env` (atomic write, preserves other entries).
4. Immediately after provisioning, asks the **sandbox sugar daddy**
   (`sugardaddy@bunq.com`) for **EUR 500** via a `RequestInquiry` so
   the brand-new account isn't empty. Sandbox auto-accepts up to 500
   EUR per request.

Sandbox only — the hook never runs against production, and disables
itself with `BUNQ_AUTO_PROVISION_SANDBOX=false`.

#### Top up any time

| Surface     | How                                                                  |
|-------------|----------------------------------------------------------------------|
| Chat agent  | "Top up my account with €500" → `bunq_sandbox_topup` tool            |
| REST        | `POST /api/bunq/accounts/{account_id}/sandbox_topup?amount=500`      |
| Python      | `bunq_tools.bunq_sandbox_topup(account_id, 500)`                     |

All three cap at **EUR 500 per request** (the documented sandbox
limit); call again for larger sums.

### With Docker Compose

```bash
docker compose up --build
# UI:  http://localhost:5173
# API: http://localhost:8000
```

The compose file mounts a named volume for the SQLite DB and uploads
so they survive container restarts.

---

## Tests

```bash
cd backend && pytest              # 111 tests, all offline
cd ../frontend && npm run build   # type-check + bundle
```

Tests use in-memory SQLite and the `BunqMockClient` — no network, no
credentials. The autouse fixture forces `BUNQ_AUTO_PROVISION_SANDBOX=false`
and pins `AGENT_PROVIDER=rules`, so a stray API key in `backend/.env`
can never reach a live endpoint during a test run.

---

## What's in the box

### Backend (`backend/`, FastAPI + SQLModel + SQLite)

```
app/
├── main.py                        FastAPI entrypoint, lifespan, CORS
├── bootstrap.py                   bunq Sandbox auto-provisioning hook
├── config.py                      pydantic-settings, env loading
├── database.py                    SQLite engine (WAL mode) + Session dep
├── models.py                      SQLModel tables
├── schemas.py                     Pydantic request/response schemas
├── routers/
│   ├── trips.py                   CRUD + dashboard + buckets
│   ├── transactions.py            list / add / sync / split / delete
│   ├── agent.py                   chat + checklist + tool directory
│   ├── uploads.py                 multipart upload handler
│   └── bunq.py                    bunq health + accounts + location detect
├── services/
│   ├── trip_service.py            CRUD + dashboard aggregation + alerts
│   ├── budget_service.py          bucket templates + transfers
│   ├── transaction_service.py     bunq ingest + simulate + categorise + split
│   ├── categorization_service.py  keyword → BucketCategory
│   ├── multimodal_service.py      PDF / image / text extraction
│   └── location_service.py        deterministic "travel detection"
├── agent/
│   ├── planner_agent.py           rules orchestrator + intent handlers
│   ├── llm_agent.py               Claude Haiku 4.5 agent (provider: anthropic)
│   ├── memory.py                  TripBrief + trip_notes + context_summary
│   ├── extractors.py              regex extractors
│   ├── checklist.py               canonical items + (de)serialisation
│   ├── prompts.py                 system prompt + next-question copy
│   ├── tool_registry.py           name → callable map
│   └── agent_state.py             checklist + message persistence
├── tools/
│   ├── trip_tools.py              trip_set_destination/dates/budget/…
│   ├── budget_tools.py            build_buckets, move_between_buckets, …
│   ├── transaction_tools.py       afford_check, simulate_spend, …
│   ├── search_tools.py            web_search, find_better_options (Brave)
│   └── bunq_tools.py              bunq_health / list_accounts / sync / topup
└── integrations/
    ├── bunq_client.py             BunqClientProtocol + BunqRealClient (SDK 1.28)
    └── bunq_mock_client.py        deterministic in-memory mock
```

### Frontend (`frontend/`, React + Vite + TS + Tailwind + React Query + Zustand)

```
src/
├── main.tsx                       bootstrap + QueryClient
├── App.tsx                        hash-based router (Home ↔ Trip)
├── api/                           typed fetch wrappers (trips, agent, uploads)
├── store/useTripStore.ts          current trip, chat-open, just-created flag
├── components/
│   ├── Layout.tsx                 header with bunq/agent mode chips
│   ├── Modal.tsx                  generic modal (ESC + backdrop)
│   ├── TravelDetectionBanner.tsx
│   ├── TripCreation.tsx           inside the create-trip modal
│   ├── ChecklistPanel.tsx         compact horizontal checklist
│   ├── TripAgentChat.tsx          chat UI (embedded or standalone)
│   ├── ChatModal.tsx              wraps chat in the shared Modal
│   ├── ChatFab.tsx                floating action button to re-open chat
│   ├── UploadDropzone.tsx         drag-and-drop file input
│   ├── BudgetBucketCard.tsx       per-bucket card + progress bar
│   ├── BucketEditor.tsx           transfer + edit allocations
│   ├── TransactionList.tsx        recent transactions + sync/simulate
│   ├── PlannedExpenses.tsx        add/remove planned expenses
│   └── TripDashboard.tsx          orchestrates the trip page
└── pages/
    ├── HomePage.tsx               trip list + create modal + travel banner
    └── TripPage.tsx               dashboard full-width + chat FAB/modal
```

---

## Agent architecture

The planner is **provider-pluggable** (`AGENT_PROVIDER` env var):

| Provider    | Behaviour                                                                                      |
|-------------|------------------------------------------------------------------------------------------------|
| `rules`     | Regex + keyword extraction. Zero API keys. **Default.**                                        |
| `anthropic` | Claude **Haiku 4.5** via the Anthropic SDK — structured tool use, prompt-cached system prompt. |

Both agents return the same `AgentTurn(reply, actions, checklist, extracted)`
shape, so the route handler doesn't care which one runs. The
`anthropic` agent **falls back to rules** on any `anthropic.APIError`,
missing key, or `ImportError`, so a flaky provider never deadlocks a
chat.

**To enable Claude**, drop your key into `backend/.env`:

```bash
ANTHROPIC_API_KEY=sk-ant-...
AGENT_PROVIDER=anthropic
```

### Three-layer memory

The agent maintains structured memory across turns
(`backend/app/agent/memory.py`):

1. **TripBrief** — always-current DB snapshot (destination, dates,
   budget, buckets, companions, style). Rendered as a markdown block
   prepended to every LLM turn.
2. **trip_notes** — prose field on `AgentSession`. Rules agent
   auto-generates it after each extraction; LLM agent calls
   `update_trip_notes` to write destination-aware notes.
3. **context_summary** — compressed message history, triggered when
   total chars exceed `CONTEXT_CHAR_LIMIT = 10_000`. Keeps the last 6
   messages verbatim; older messages are extractively summarised
   (no LLM call).

### Tool directory

`GET /api/trips/{id}/agent/tools` returns every callable. Highlights:

- **Trip facts:** `trip_set_destination`, `trip_set_dates`, `trip_set_budget`,
  `trip_set_spending_style`, `trip_set_companions`, `trip_set_emergency_buffer`
- **Budget:** `build_buckets`, `move_between_buckets`, `set_bucket_allocation`,
  `suggest_redistribution`
- **Spend:** `add_planned_expense`, `add_manual_transaction`, `split_transaction`,
  `afford_check`, `simulate_spend`, `unallocated_funds`
- **bunq:** `bunq_health`, `bunq_list_accounts`, `bunq_recent_payments`,
  `bunq_link_account`, `bunq_sync_trip_transactions`, `bunq_sandbox_topup`,
  `bunq_create_sandbox_businesses`
- **Web (Brave):** `web_search`, `find_better_options` — return
  `not_configured` when `BRAVE_SEARCH_API_KEY` is empty
- **Memory:** `update_trip_notes`

All return `{"ok": true, "data": ...}` or
`{"ok": false, "error_code": "...", "message": "..."}`. **No tool
executes a payment.**

---

## bunq integration

- SDK pinned: `bunq_sdk==1.28.0`. All endpoint and value-object
  classes carry the post-1.28 `ApiObject` / `Object` suffix
  (`MonetaryAccountApiObject`, `PaymentApiObject`, `AmountObject`,
  `PointerObject`, …).
- Auth: `ApiContext.create(ApiEnvironmentType.SANDBOX, api_key, desc)`
  → saved to `.bunq_sandbox_context.conf` → restored via
  `BunqContext.load_api_context`.
- Read endpoints used:
  - `MonetaryAccountApiObject.list()` / `MonetaryAccountApiObject.get(id)`
  - `PaymentApiObject.list(monetary_account_id, params=Pagination().url_params_count_only)`
- Mutating endpoints exposed: **only** `RequestInquiryApiObject.create`
  to the sandbox sugar-daddy address (request-money to a known fixed
  counterparty, Sandbox-only, capped at €500). No outbound payments.
- Factory: `get_bunq_client()` returns the real client when
  `BUNQ_API_KEY` is set, otherwise `BunqMockClient()`. **Exactly one
  module imports `bunq.sdk.*`** — extend the protocol if you need new
  endpoints.

---

## Safety posture

- bunq integration is **read-only** apart from the documented
  sandbox-sugar-daddy `RequestInquiry`. No route or tool calls
  `Payment.create` or `DraftPayment.create`.
- Response bodies and logs always mask IBANs (`NL12…7890`) and API
  keys via `redact_iban()` / `redact_text()`.
- Uploads land in `$UPLOAD_DIR` (default `backend/uploads/`) — never
  served statically.
- `BUNQ_CONTEXT_FILE` is treated as sensitive: git-ignored, never
  logged.
- The auto-provisioning hook is hard-gated to
  `BUNQ_ENVIRONMENT=SANDBOX` and refuses to run otherwise.

---

## Configuration reference

All values live in `backend/.env`. Every variable is optional —
defaults are listed below.

| Variable                       | Default                          | Notes                                              |
|--------------------------------|----------------------------------|----------------------------------------------------|
| `BUNQ_API_KEY`                 | *(empty → mock)*                 | Sandbox key. Never production.                     |
| `BUNQ_ENVIRONMENT`             | `SANDBOX`                        | `PRODUCTION` accepted, but never mutated.          |
| `BUNQ_DEVICE_DESCRIPTION`      | `trip-planner-dev`               | Shown in the bunq app.                             |
| `BUNQ_CONTEXT_FILE`            | `./.bunq_sandbox_context.conf`   | SDK session cache. Sensitive.                      |
| `BUNQ_AUTO_PROVISION_SANDBOX`  | `true`                           | Auto-create a Sandbox user on first boot.          |
| `AGENT_PROVIDER`               | `rules`                          | `rules` or `anthropic`.                            |
| `ANTHROPIC_API_KEY`            | *(empty)*                        | Required when `AGENT_PROVIDER=anthropic`.          |
| `BRAVE_SEARCH_API_KEY`         | *(empty)*                        | Enables `web_search` / `find_better_options`.      |
| `DATABASE_URL`                 | `sqlite:///./trip_planner.db`    | Any SQLAlchemy URL works.                          |
| `UPLOAD_DIR`                   | `./uploads`                      | File storage path.                                 |
| `CORS_ORIGINS`                 | Vite dev origins                 | Comma-separated.                                   |
| `DEFAULT_CURRENCY`             | `EUR`                            | Used for new buckets and totals.                   |
| `MOCK_HOME_CITY`               | `Amsterdam`                      | Demo detection origin.                             |
| `MOCK_DETECTED_CITY`           | `Barcelona`                      | Demo detection destination.                        |

See [`.env.example`](.env.example) for the annotated template.

---

## Known limitations

- Sandbox `Payment.list` has no server-side filtering by counterparty,
  amount, or date — we page `older_id` up to a cap and filter
  client-side.
- Rule-based destination extraction is English-only. Switch to
  `AGENT_PROVIDER=anthropic` if you need multilingual or fuzzy
  extraction.
- Currency mismatch is flagged as an alert rather than auto-converted.
- Buckets start empty by design. The agent or the user must fill them
  explicitly — there is no auto-allocation from a "spending style"
  template at trip creation.
- The chat agent's per-turn reasoning is stateless beyond the three
  memory layers; long arithmetic chains may need to be broken up.

---

## Contributing

Issues and pull requests are welcome. A few ground rules baked into
the codebase that are easy to trip over:

- **Don't add `from __future__ import annotations` to
  `backend/app/models.py`.** SQLModel needs runtime type introspection
  to wire relationships, and stringified annotations break it.
- **Don't import `bunq.sdk.*` outside `backend/app/integrations/`.**
  If you need a new endpoint, extend `BunqClientProtocol` and update
  both the real and mock clients.
- **Every new agent capability is a typed tool function.** Add it to
  `backend/app/tools/`, register it in `tool_registry.py`, and the
  rules + LLM agents will both pick it up.
- **Tool envelope is non-negotiable:** `{"ok": True, "data": ...}` or
  `{"ok": False, "error_code": ..., "message": ..., "details": ...}`.
  Never leak raw SDK exceptions.
- **Run the full test suite before opening a PR:** `cd backend && pytest`.
  Add a regression test for any bug fix.
- **No `--no-verify` on commits.** If a hook fails, fix the cause
  rather than skipping it.

See [`CLAUDE.md`](CLAUDE.md) for the long-form architectural notes,
including the SQLite-WAL + commit-before-agent pattern, regex pitfalls
the test suite pins, and the bunq SDK 1.28 migration details.

---

## Security

The bunq integration is **Sandbox-first by design** and the auto-
provisioning hook refuses to run outside Sandbox. Even so:

- Never paste a production bunq API key into this codebase or its
  `.env`. There are no production safeguards beyond the environment
  check.
- The mutating sugar-daddy `RequestInquiry` is request-money, not
  send-money, and only fires against the documented Sandbox address.
- If you find a vulnerability — for example, a path that could leak a
  raw API key, an unredacted IBAN in a log, or a way to coerce the
  agent into calling a payment endpoint — please open a private
  security advisory on the GitHub repo rather than a public issue.

---

## License

MIT. See [`LICENSE`](LICENSE) if present, otherwise treat the
[OSI MIT text](https://opensource.org/license/mit/) as authoritative.
Built originally at a hackathon — use it as a reference and a
starting point, not a production template.
