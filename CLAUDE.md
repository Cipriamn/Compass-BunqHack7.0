# CLAUDE.md

Guidance for the next Claude/developer working on this repo. This is
the meta-knowledge file — things that *aren't* obvious from reading the
source or `README.md`.

Companion docs:
- `AGENT_AUDIT_REPORT.md` — most recent end-to-end audit of the agent,
  tool surface, multimodal pipeline, and test gaps.
- `MANUAL_TESTING.md` — text + multimodal QA checklist for hand-running
  before a demo.

## Project shape

**bunq Trip Planner** — hackathon prototype.
- `backend/` — FastAPI + SQLModel + SQLite. Rule-based agent by default,
  optional Claude-Haiku-4.5 via `AGENT_PROVIDER=anthropic`.
- `frontend/` — React 18 + Vite + TS + Tailwind + React Query + Zustand.
- `docker-compose.yml` wires both.
- Deployed as `main` on `git@github.com:Cipriamn/BunqHackathon` (via
  `ssh://git@ssh.github.com:443/...` — see Environment quirks).

## Project setup

**Prerequisites** — already provided by the devcontainer; install manually
if you're not using it:

| Tool | Version | Why |
|---|---|---|
| Python | 3.11 | backend |
| Node | 24 | frontend (Vite + React 18) |
| npm | 11 | frontend |
| `tesseract-ocr` | system pkg | OCR fallback for image uploads (`apt install tesseract-ocr`) |

Tesseract is optional — image OCR silently degrades to "no text" without
it. PDF text extraction (PyMuPDF / `fitz`) is a Python wheel and works
out of the box.

**First-time setup:**

```bash
# 1. Install deps
cd /workspaces/prr/backend && pip install -r requirements.txt
cd /workspaces/prr/frontend && npm install

# 2. Create backend/.env (everything is optional — leave blank for full
#    mock mode. The bootstrap hook auto-provisions a bunq Sandbox key
#    on first run if BUNQ_API_KEY is empty and AUTO_PROVISION is on.)
cat > /workspaces/prr/backend/.env <<'EOF'
# --- agent (optional — leave blank to use rule-based extractor) ---
AGENT_PROVIDER=anthropic
ANTHROPIC_API_KEY=

# --- bunq (optional — mock client kicks in when blank) ---
BUNQ_API_KEY=
BUNQ_ENVIRONMENT=SANDBOX
BUNQ_AUTO_PROVISION_SANDBOX=true

# --- web search / shopping advisor (optional) ---
BRAVE_SEARCH_API_KEY=
EOF

# 3. Verify tests pass before touching anything
cd /workspaces/prr/backend && python -m pytest -q
```

**Environment variables** (all optional, all read from `backend/.env`):

| Var | Purpose | Default |
|---|---|---|
| `AGENT_PROVIDER` | `rules` (deterministic) or `anthropic` (Haiku 4.5 chat agent) | `rules` |
| `ANTHROPIC_API_KEY` | required for `anthropic` provider AND for the AI skill router (Sonnet 4.6); both fall back gracefully when empty | empty → rules agent + regex router |
| `BUNQ_API_KEY` | enables real bunq Sandbox calls | empty → mock client |
| `BUNQ_ENVIRONMENT` | `SANDBOX` or `PRODUCTION` | `SANDBOX` |
| `BUNQ_AUTO_PROVISION_SANDBOX` | auto-create a Sandbox user + sugar-daddy €500 on first boot | `true` |
| `BRAVE_SEARCH_API_KEY` | enables `web_search` and `find_better_options` LLM tools | empty → tools return `not_configured` |
| `DATABASE_URL` | SQLite by default; Postgres URL also works | `sqlite:///./trip_planner.db` |
| `UPLOAD_DIR` | where uploaded files land | `./uploads` |

**Demo flow with zero credentials** — everything works:
- Mock bunq client returns one account + a few sample transactions.
- Rule-based agent extracts destination/dates/budget from typed text +
  uploaded PDFs/images.
- The chat UI accepts messages and uploads.

Add an Anthropic key to upgrade the agent to Claude Haiku 4.5 with full
tool use. Add a Brave key to unlock the shopping advisor.

## Quick commands

```bash
# From repo root
cd backend && pip install -r requirements.txt
cd frontend && npm install

# Tests (174 passing as of this commit; one geo-IP test in test_trip_flow
# is flaky in this devcontainer — deselect it with --deselect tests/test_trip_flow.py::test_travel_detection_endpoint)
cd backend && python -m pytest -q

# Backend — always from /workspaces/prr/backend so relative paths
# (./trip_planner.db, ./.bunq_sandbox_context.conf) resolve correctly
cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000

# Frontend (Vite proxies /api → :8000)
cd frontend && npm run dev -- --host 0.0.0.0 --port 5173

# Type-check + bundle without running
cd frontend && npx tsc --noEmit && npm run build
```

**Stop stale servers before restarting** — uvicorn sometimes leaves
zombie workers that hold the SQLite DB open in exclusive mode, which
causes `sqlite3.OperationalError: attempt to write a readonly database`
on the next boot:

```bash
pkill -9 -f 'uvicorn app.main' ; pkill -9 -f 'vite'
ps aux | grep -E 'uvicorn|vite' | grep -v grep || echo clean
```

## Architecture highlights

### Agent memory — three-layer context (`backend/app/agent/memory.py`)

The agent maintains structured memory across turns:

1. **TripBrief** — always-current DB snapshot (destination, dates, budget, buckets, companions, style). Built via `mem.build_brief(session, trip)` and rendered as a markdown block prepended to every LLM turn.
2. **trip_notes** — prose field on `AgentSession`. Rules agent auto-generates it after each extraction; LLM agent calls `update_trip_notes` tool to write destination-aware notes. Saved via `mem.save_notes(session, trip, notes)`.
3. **context_summary** — compressed history stored on `AgentSession.context_summary`. Triggered when total message chars exceed `CONTEXT_CHAR_LIMIT = 10_000`. Keeps last 6 messages verbatim; older messages are extractively summarised (no LLM call — 200-char truncation per message). Retrieved via `mem.get_llm_context(session, trip)`.

`update_trip_notes` is registered in `tool_registry.py` and dispatched in the LLM agent. Add new memory-layer tools the same way.

**Stale-reference pruning** — when a bucket is deleted (via the agent's
`delete_bucket` tool *or* the HTTP `DELETE /api/trips/{id}/buckets/{bid}`
route), `mem.strip_bucket_from_notes(...)` removes any line in
`trip_notes` that mentions that bucket name (whole-word, case-insensitive).
Without this, the agent's stored prose drifts out of sync with the
authoritative bucket list and confuses future LLM turns. The TripBrief
markdown also reminds the model that the bucket list is authoritative
and that stale notes should trigger an `update_trip_notes` call. If you
add new "deletable" entities (companions, line-items, …) consider the
same pattern.

### bunq integration is **protocol-based** (`BunqClientProtocol`)

Every bunq call routes through `backend/app/integrations/`. Exactly one
module (`bunq_client.py`) imports `bunq.sdk.*`. The factory
`get_bunq_client()` returns `BunqRealClient` when `BUNQ_API_KEY` is set,
otherwise `BunqMockClient` — which mimics the same shape (accounts,
payments, sugar-daddy top-up) so demos work with zero credentials.

**Never add a second place that imports `bunq.sdk.*`.** If a tool needs
a new endpoint, extend the protocol + both implementations.

**bunq SDK 1.28+ renamed all endpoint classes** — every class now has an
`ApiObject` suffix: `MonetaryAccount` → `MonetaryAccountApiObject`,
`Payment` → `PaymentApiObject`, `RequestInquiry` → `RequestInquiryApiObject`.
Model value objects similarly: `Amount` → `AmountObject`,
`Pointer` → `PointerObject` (from `bunq.sdk.model.generated.object_`).

The real SDK also returns `created` / `updated` timestamps as plain strings
(`"YYYY-MM-DD HH:MM:SS.ffffff"`), not `datetime` objects. Parse them with
`_parse_bunq_dt()` in `BunqRealClient`. The mock client uses real
`datetime` objects; both shapes are handled there.

**Trip creation auto-links the first available bunq account.** The POST
`/api/trips` handler calls `client.list_accounts()` after flush and writes
`trip.bunq_account_id` if accounts exist. Sync returns `[]` (not simulated
data) when no account is linked — the mock client always has an account, so
this only matters in no-credential environments.

### Agent layer is **provider-pluggable**, rules-by-default

Both `PlannerAgent` (rules) and `AnthropicPlannerAgent` (Claude) return
the same `AgentTurn(reply, actions, checklist, extracted)`. The route
handler doesn't care which one runs. The LLM agent **falls back to
rules** on any `anthropic.APIError` / missing key / ImportError so a
flaky provider never deadlocks a chat.

**When adding capabilities, add them as typed tool functions in
`backend/app/tools/`.** Both agents dispatch through the same functions,
and `tool_registry.py` exposes them via name → callable.

### AI skill router (`backend/app/agent/intent_router.py`)

`PlannerAgent._handle_intents` no longer makes its skill-vs-no-skill
decision purely on regex. The flow is:

1. **AI router first** — `intent_router.route_intent(user_text)` calls
   Claude **Sonnet 4.6** (`claude-sonnet-4-6`) with one-line summaries
   of every available skill (`afford_check`, `move_between_buckets`,
   `suggest_redistribution`, `none`) and a few example utterances.
   Returns the chosen skill id, or `None` when there's no API key /
   the call fails / the response is unrecognisable. `temperature=0`
   so the routing is deterministic for a given input.
2. **Regex fallback** — only when the router returned `None`. Same
   `_AFFORD_RE` / `_MOVE_RE` / `_REDISTRIBUTE_RE` patterns as before.
3. **Dispatch** — the chosen skill (or `"none"` → fall through to
   default extraction) drives the same intent-handler functions.

Why both layers exist:
- The regex tier keeps the demo running with zero API keys and gives
  us a safety net when the model is rate-limited.
- The AI tier picks up phrasings the regex misses — e.g. *"Could a
  60 EUR meal still work with what I have?"* doesn't contain
  "afford" or "spend" but the router classifies it as `afford_check`.

If you add a new skill: update the `SKILLS` tuple, add a dispatch
branch in `_handle_intents`, and the lock-in test
`test_skills_set_is_locked_in` will fail until both stay in sync.

The router uses a different model from the chat agent on purpose —
Sonnet's stronger classification quality is worth the extra cost on a
single ~250-token routing call, while the chat path stays on Haiku 4.5
where its tool-use loop runs.

### LLM tool surface — schemas, dispatch, registry must agree

Three places define a tool: `tools/<x>_tools.py` (the function),
`agent/tool_registry.py` (registered for the rules agent + REST), and
`agent/llm_agent.py` `_TOOL_SCHEMAS` + `_execute_tool` (exposed to
Claude). The invariants the test suite enforces
(`test_tool_registry.py`):

- **schemas ≡ dispatch** — every name in `_TOOL_SCHEMAS` has a matching
  `if name == "..."` branch in `_execute_tool`, and vice versa. Adding
  one without the other will fail
  `test_llm_schemas_match_dispatch_handlers_one_to_one`.
- **schemas ⊆ registry** — every LLM-exposed tool also lives in the
  registry, so the rules agent / REST / external callers can reach it.
- **registry-only is allowed** — the bunq read-only helpers (e.g.
  `bunq_health`, `bunq_list_accounts`, `bunq_sandbox_topup`) and
  `trip_update` deliberately stay out of `_TOOL_SCHEMAS` to keep the
  prompt lean. They're reachable via REST or the rules agent.

Tools currently exposed to the LLM (22): the trip setters,
`update_trip_notes`, `record_preference`, the budget tools (`build_buckets`,
`move_between_buckets`, `set_bucket_allocation`, `delete_bucket`,
`suggest_redistribution`), the transaction tools (`add_planned_expense`,
`add_manual_transaction`, `afford_check`, `simulate_spend`,
`unallocated_funds`, `split_transaction`), `bunq_sync_trip_transactions`,
and the search tools (`web_search`, `find_better_options`).

### Tool envelope contract

Every tool returns either:

```python
{"ok": True, "data": {...}}
# or
{"ok": False, "error_code": "validation_error" | "not_found" | ..., "message": "...", "details": {}}
```

Never leak raw SDK exceptions. Map them in `BunqClient._map_exc` or the
tool wrapper.

### Redaction

Anything user-facing or log-facing that might contain an IBAN or API
key runs through `redact_iban()` / `redact_text()` in
`integrations/bunq_client.py`. Don't bypass it in new code paths.

### Bootstrap hook (`app/bootstrap.py`)

Sandbox-only. Runs in FastAPI lifespan. Order:
1. Restore `.bunq_sandbox_context.conf` + refresh session.
2. Try `ApiContext.create()` with current key.
3. On failure, `POST /v1/sandbox-user-person` → write new key to
   `backend/.env` (atomic temp+rename, preserves other entries).
4. Immediately fire `RequestInquiry` to `sugardaddy@bunq.com` for €500.

Tests disable via `BUNQ_AUTO_PROVISION_SANDBOX=false` (set in the
autouse fixture). Never ship a test that could hit the live endpoint.

## Gotchas & lessons learned (the expensive ones)

### SQLModel / SQLAlchemy 2.x — don't use `from __future__ import annotations` in `models.py`

SQLModel 0.0.x needs **runtime** introspection of type hints to wire
SQLAlchemy relationships. `from __future__ import annotations`
stringifies everything, which breaks generics like `list["Bucket"]`:

> `expression "relationship("list['Bucket']")" seems to be using a
> generic class as the argument to relationship()`

`backend/app/models.py` intentionally uses `Optional[int]` / `List["X"]`
from `typing` instead. Don't "modernise" it.

### SQLite + multiple sessions per request = `database is locked`

The chat route holds a request-scoped session *and* the tool layer
opens its own short-lived sessions (`tools/_common.open_session()`).
SQLite's default journal mode plus SQLAlchemy's write-lock semantics
deadlock on the second writer.

Two fixes in place, both required:
1. **WAL mode** in `app/database.py` — `PRAGMA journal_mode=WAL` +
   `busy_timeout=5000` attached via `event.listen("connect")`.
2. **Commit before the agent runs** — `app/routers/agent.py` calls
   `session.commit()` before `agent.respond(...)`, releasing the
   write-lock for the agent's tool calls. Then `session.refresh(trip)`
   picks up the tool-committed changes.

If you rearrange the chat handler, preserve both.

### Rule-extractor regex pitfalls (don't regress these)

These bit me — the tests pin the fixes:

- **`_extract_budget`**: alternation matters. Plain-integer branch must
  match the full digit run, or `"1200"` gets truncated to `"120"` and
  `"2026"` becomes `"202"`. Year-like 4-digit numbers (1900–2100)
  without a currency token must be skipped.
- **`_extract_spending_style`**: the word "budget" appears in "Total
  budget 1200 EUR". The `SpendingStyle.BUDGET` match requires an
  explicit phrase — `budget (style|trip|travel|mode)` or
  `cheap(ly)?`/`backpack*`/`shoestring`/`frugal`. `balanced` and
  `comfortable` are checked first.
- **`_extract_companions`**: `re.IGNORECASE` preserves the original
  case in `m.group(1)`. Must lowercase before comparing to literals
  (`"Solo".lower() == "solo"`). The `with N` / `plus N` branch must
  also require a companion noun (`others`, `people`, `friends`, …) —
  a bare `with 600 EUR` or `plus 25%` would otherwise false-fire as
  "600 companions". Tests in `test_tool_coverage.py` and
  `test_agent_checklist.py` pin both regressions.
- **Destination extraction**: the bare patterns miss arrows
  (`Amsterdam → Barcelona`) and lowercase filename tokens. We added
  arrow-prefix patterns and title-case the filename-derived text in
  `services/multimodal_service.py`. The place-word regex also has a
  `_PLACE_STOP` lookahead that excludes connectors (`from`, `to`,
  `with`, `until`, `via`, …) — without it, `going to Lisbon from May 2`
  greedily matches "Lisbon From May" as a 3-word place phrase. If you
  add a new destination pattern, audit it against multi-word inputs
  that contain those connectors.

### Two-pass extraction when the user types AND uploads

`PlannerAgent.respond` runs the rule extractor twice when a turn carries
both a typed message *and* an attached file (PDF/image OCR text):

1. **Pass 1** on `user_text` only — fully authoritative, applies via the
   normal `_apply_extractions` path.
2. **Pass 2** on the upload-derived `extra_text` only — passed with
   `upload_only=True`, which gates each field on whether it's already
   set on the trip or marked `answered` in the checklist. Confirmed
   fields are never overwritten.

`_merge_facts(primary, secondary)` then combines the two for the
ExtractedFacts return value (typed wins; lists concatenate). Without
this split, an itinerary PDF whose OCR'd dates differ from what the
user just typed would silently overwrite the user's input — the kind
of bug that's hard to spot in a demo and impossible to debug from the
chat transcript alone.

If you change the rule agent's flow, preserve the
"typed-text-is-authoritative" invariant. Tests in
`test_multimodal_service.py` and `test_multimodal_protection.py` cover
the conflict cases.

### Checklist mutation — `set_item` **mutates in place**

It was briefly immutable-style (returned a new `Checklist`); the
planner agent called `cl.set_item(checklist, ...)` without reassigning
and the checklist stayed empty. Fixed to mutate + return for chaining.
Don't "purify" it.

### `load_checklist` — empty items means fresh

`AgentSession.checklist_json` defaults to `'{"items": []}'`. If
`load_checklist` trusts that empty list, the agent never sees the
canonical items. The current implementation seeds `initial_checklist()`
whenever items is empty. Don't remove that guard.

### Agent provider resolution caches the client

`get_planner_agent()` memoises the first-picked agent. If you toggle
`AGENT_PROVIDER` at runtime, call `reset_planner_agent()` or restart.
Tests exercise this via `reload_settings()` and the autouse env
fixture.

### PDF extraction layers everything (`services/multimodal_service._read_pdf`)

The PDF reader doesn't just pull embedded text — it concatenates
whatever each best-effort layer produces, so itineraries, scanned
boarding passes, and fillable forms all surface useful content:

1. Embedded text (normal text-based PDFs).
2. **Form widget values** (fillable PDFs — `Name: …`, `Date of birth: …`).
3. **Annotation content** (sticky notes, highlight comments).
4. **Hyperlink / URI targets** in page links (booking URLs).
5. **OCR** of each page rendered as an image — runs whenever embedded
   text density is < 100 chars/page, so scanned PDFs and image-only
   tickets get covered automatically.

Encrypted PDFs are tried with an empty owner-password (covers the
common placeholder-encryption case). Anything that fails completely
falls back to the printable-bytes heuristic so we never return an
empty string for a non-empty PDF.

If you add a new layer, append to `chunks` and let the existing
"join-non-empty + 30k truncate" tail handle ordering. Don't short-
circuit on the first layer that produced output — the test fixtures
in `test_multimodal_service.py` rely on cross-layer concatenation.

### pydantic-settings + `monkeypatch.delenv` = silent test contamination

`pydantic-settings` reads `.env` files at model construction time.
`monkeypatch.delenv("ANTHROPIC_API_KEY")` removes the key from the *process
environment* but does **not** stop pydantic from picking it up from the
`.env` file on the next `Settings()` call. This caused tests to hit the real
Anthropic API when `ANTHROPIC_API_KEY` was set in `backend/.env`.

Fix (in `conftest.py`):
```python
monkeypatch.setenv("ANTHROPIC_API_KEY", "")   # override, not delete
monkeypatch.setenv("AGENT_PROVIDER", "rules")  # force rule-based
reset_planner_agent()                          # clear cached singleton
```

Call `reset_planner_agent()` in **both** setup and teardown (use
`yield`-style fixtures or `request.addfinalizer`). The agent singleton from
one test leaks into the next otherwise.

### Bucket allocation is **empty by default**

`build_buckets_for_trip(session, trip)` with no `overrides` argument now
creates all 7 category buckets at `Decimal("0.00")`. The STYLE_TEMPLATES
percentage tables still exist for reference but are no longer applied
automatically. The user (or LLM agent) owns all allocation decisions — the
only way to set a non-zero amount is via an explicit agent tool call or the
bucket editor UI.

If you re-introduce auto-allocation you must update the tests in
`test_budget_buckets.py` and `test_trip_flow.py` which assert `allocated == 0`.
The `test_build_and_transfer_buckets` test manually seeds non-zero amounts
before testing transfers.

### `VoiceAttachment` needs a full-width parent in flex-wrap rows

`frontend/src/components/VoiceAttachment.tsx` uses `flex-1 min-w-0` on
its waveform container. That fills available space inside a normal flex
row, but inside a `flex-wrap` parent with no width constraint it
collapses to **0px wide** — the bars render but stay invisible. The
chat's queued-files row is `flex-wrap`, so audio chips are wrapped in
`<div className="w-full">` to claim a full row. If you change that
layout, keep the full-width invariant or rebuild the audio chip with
fixed widths.

Two related VoiceAttachment invariants:
- `displayPeaks` falls back to a flat-bars array (length = BARS) on
  decode failure, never to `[]`. Safari can't decode WebM/Opus via
  the Web Audio API, but the `<audio>` element still plays them —
  the chip should always render visible bars even when decode fails.
- `<audio preload="auto">` so playback is buffered before the user
  clicks the play button. Don't drop the `preload`.

### `afford_check` — null fields when no bucket exists for the category

When the user asks about a category that has no bucket yet (e.g. the
trip has a Food bucket but the user asks about Transport), the tool
must **not** compute `bucket_remaining = 0 − amount` and surface a
misleading negative number. Instead it returns:

```python
{
    "bucket": None,
    "bucket_remaining_after": None,
    "can_afford": <bool based on total remaining only>,
    "reason": "no bucket for category X; checked against total only",
    ...
}
```

`planner_agent._intent_afford` has a matching branch that renders
"No `{category}` bucket — checked against total only" when
`bucket_remaining_after is None`. If you add a new reply formatter for
afford results, handle both cases. Tests in `test_tool_coverage.py`
(`test_afford_check_no_bucket_*`) and `test_intent_router.py`
(`test_afford_reply_handles_missing_bucket_gracefully`) pin this
behaviour.

### Prompt caching — `cache_control` goes on the system content block

The Anthropic SDK does **not** accept `cache_control` as a top-level
kwarg to `messages.create()`. Put it inside the system content block
dict instead:

```python
# WRONG — silently ignored
client.messages.create(..., cache_control={"type": "ephemeral"}, ...)

# RIGHT — canonical placement
client.messages.create(
    ...,
    system=[{"type": "text", "text": SYSTEM_PROMPT,
             "cache_control": {"type": "ephemeral"}}],
    ...
)
```

Haiku 4.5's minimum cacheable prefix is **4096 tokens**. Our system
prompt is shorter, so caching silently doesn't activate — that's fine,
the wiring is in place for when the prompt grows. Check
`response.usage.cache_read_input_tokens` to verify hits.

## Environment quirks

- **GitHub SSH on port 22 is blocked** in this devcontainer. Remote
  URL must be `ssh://git@ssh.github.com:443/Cipriamn/BunqHackathon.git`
  — not `git@github.com:...`.
- **Git identity is already set globally** (`Cipriamn /
  nitipir.ciprian@gmail.com`). Do not touch `git config`.
- **Never force-push to `main`**. Pushes target `fresh:main`.
- Python 3.11 via devcontainer; Node 24; npm 11.
- FastAPI lifespan runs on TestClient startup only when used as a
  context manager. Current tests use `TestClient(app)` without
  `with ...`, so lifespan hooks **don't** fire in tests. The
  conftest fixture sets `BUNQ_AUTO_PROVISION_SANDBOX=false` anyway as
  belt-and-suspenders.

## Branch layout

- `origin/main` is the trip planner trunk — every PR targets it.
- A local `fresh` branch tracks `origin/main` for historical reasons;
  pushes go to `fresh:main`. Don't force-push.
- A local `main` branch (devcontainer baseline, pre-project) lingers in
  some clones. Safe to delete when it's in the way; do not push it.
- `feature/finn-shield-prototype` is unrelated earlier work. Keep it
  separate; never merge into `main`.
- Everything else is short-lived feature/fix branches. Use `git log
  --oneline --all -20` for the actual current state — no point listing
  them here, they rot too fast.

## Don't do this

- Don't hard-code older model IDs. Two Claude models are deliberately
  in use: **Haiku 4.5** (`claude-haiku-4-5`) for the chat agent's tool
  loop (`agent/llm_agent.py`), **Sonnet 4.6** (`claude-sonnet-4-6`) for
  the skill router (`agent/intent_router.py`). The router runs once per
  turn with a small prompt, so Sonnet's better classification is worth
  the cost there; the chat loop stays on Haiku because it makes
  multiple tool-use round-trips per turn.
- Don't call `Payment.create` or `DraftPayment.create`. The bunq
  integration is strictly read-only plus the sugar-daddy
  `RequestInquiry` (which is request-money, not send-money, and is
  Sandbox-only).
- Don't skip hooks with `--no-verify` on git commits.
- Don't `rm -rf` uvicorn-held SQLite files to "fix" locks — `pkill -9
  uvicorn` first, then clean.
- Don't import `bunq.sdk.*` outside `backend/app/integrations/`.
- Don't add `from __future__ import annotations` to `app/models.py`.
- Don't use `monkeypatch.delenv` for `ANTHROPIC_API_KEY` in tests — use
  `monkeypatch.setenv("ANTHROPIC_API_KEY", "")` so pydantic-settings
  can't fall back to the `.env` file.
- Don't assume bunq SDK returns `datetime` objects — the real client
  returns timestamps as strings. Use `_parse_bunq_dt()` in `BunqRealClient`.
- Don't auto-allocate buckets from STYLE_TEMPLATES in `build_buckets_for_trip`.
  Buckets start at zero; the agent or user fills them explicitly.

## Known gaps (not yet fixed — see `AGENT_AUDIT_REPORT.md`)

These were identified in the April 2026 audit pass but left out of scope:

1. **Upload endpoint has no server-side size cap or content-type allowlist** —
   `routers/uploads.py` accepts any file of any size. Add a max-bytes check
   and a MIME-type allowlist (`image/*`, `application/pdf`, `audio/*`) at
   the FastAPI layer before passing to `multimodal_service`.

2. **Filename-derived destination misses `<place>_hotel_<dates>` ordering** —
   `multimodal_service._extract_destination_from_filename` expects the
   destination token to come before known noise words. Filenames like
   `hilton_lisbon_may2026.pdf` are not currently handled.

3. **Extracted facts carry no `source` or `confidence` field** —
   `ExtractedFacts` has no provenance. If two extraction passes disagree,
   it's impossible to audit which won and why.

4. **Extraction failures are silent** — when the rule extractor produces no
   fields (e.g. garbled OCR), the agent's reply gives no signal that
   parsing failed. A "couldn't extract anything — please rephrase" path
   would help.

5. **No cassette-recorded test for the real Anthropic API code path** —
   `AnthropicPlannerAgent` is only tested via integration tests that require
   a live key. Add a VCR-style cassette or response fixture so CI can
   exercise the LLM code path without a real API call.

6. **`_dispatch_move_between_buckets` and `_dispatch_set_bucket_allocation`
   open separate sessions** — these two rules-agent dispatch helpers open
   their own `open_session()` context while the planner loop already holds
   one, creating a second writer under WAL. It hasn't deadlocked in tests
   but is structurally fragile; pass the session through instead.
