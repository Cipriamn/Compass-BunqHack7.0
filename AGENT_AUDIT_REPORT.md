# Agent system audit — engineering report

Branch: `fix/budget-overview-alignment`
Date: 2026-04-25

A senior-engineer audit + harden pass on the bunq Trip Planner agent
(rules + LLM), tools, multimodal pipeline, memory/state layer, and
frontend chat surface.

## Files reviewed

**Agent + tools**
- `backend/app/agent/planner_agent.py` — rules agent, intent handlers, extraction merging
- `backend/app/agent/llm_agent.py` — Anthropic agent, tool schemas, dispatch
- `backend/app/agent/tool_registry.py` — registered tool list (28)
- `backend/app/agent/memory.py` — TripBrief, trip_notes, context compression
- `backend/app/agent/checklist.py` — checklist state machine
- `backend/app/agent/agent_state.py` — session persistence helpers
- `backend/app/agent/extractors.py` — regex extractors used by rules agent + uploads
- `backend/app/agent/prompts.py`

**Tools layer**
- `backend/app/tools/_common.py` — ok/err envelopes
- `backend/app/tools/{trip,budget,transaction,search,bunq}_tools.py`

**Services**
- `backend/app/services/{trip,budget,transaction,categorization,multimodal,location,sandbox_business}_service.py`

**Routers**
- `backend/app/routers/{agent,trips,transactions,uploads,bunq}.py`

**Models + schemas**
- `backend/app/models.py`, `backend/app/schemas.py`

**Frontend agent surface**
- `frontend/src/api/{agent,trips,uploads,client}.ts`
- `frontend/src/components/{TripAgentChat,UploadDropzone,VoiceAttachment,ChecklistPanel,TripDashboard,BudgetBucketCard,BucketEditor,PlannedExpenses}.tsx`

**Tests reviewed (and built on)**
- `backend/tests/test_agent_checklist.py`
- `backend/tests/test_budget_buckets.py`, `test_budget_accounting.py`, `test_redistribution.py`
- `backend/tests/test_multimodal_service.py`
- `backend/tests/test_llm_agent.py`, `test_llm_agent_allocation.py`
- `backend/tests/test_trip_flow.py`, etc.

## Tools inventory (28 registered)

| Group | Tools |
|------|-------|
| Trip setters | `trip_update`, `trip_set_destination`, `trip_set_dates`, `trip_set_budget`, `trip_set_spending_style`, `trip_set_companions`, `trip_set_emergency_buffer`, `update_trip_notes`, `record_preference` |
| Budget | `build_buckets`, `move_between_buckets`, `set_bucket_allocation`, `delete_bucket`, `suggest_redistribution` |
| Transactions | `add_planned_expense`, `add_manual_transaction`, `split_transaction`, `afford_check`, `simulate_spend`, `unallocated_funds` |
| bunq | `bunq_health`, `bunq_list_accounts`, `bunq_recent_payments`, `bunq_link_account`, `bunq_sync_trip_transactions`, `bunq_sandbox_topup`, `bunq_create_sandbox_businesses`, `bunq_list_sandbox_businesses` |
| Web | `web_search`, `find_better_options` |

LLM-exposed schemas (after this pass): **22** — added 3 (`unallocated_funds`, `split_transaction`, `bunq_sync_trip_transactions`). Schema set ≡ dispatch set, locked in by `test_llm_schemas_match_dispatch_handlers_one_to_one`.

Registry-only (intentional): bunq read-only helpers (`bunq_health`, `bunq_list_accounts`, `bunq_recent_payments`, `bunq_link_account`, `bunq_sandbox_topup`, `bunq_create_sandbox_businesses`, `bunq_list_sandbox_businesses`), `trip_update`. These are reachable from REST or the rules agent; not exposed to the LLM to keep the prompt lean.

## Multimodal pipeline reviewed

`UploadDropzone` (frontend) → `POST /api/uploads` or `POST /api/trips/{id}/agent/chat` (multipart) → `routers/agent.handle_upload()` → `services/multimodal_service.extract()` → text + hints persisted in `Upload.extracted_json` → text passed to `agent.respond(extra_text=...)` → vision blocks sent inline to Claude when the file is an image.

Coverage by file type:
- **PDF** — embedded text + form widgets + annotations + link URIs + OCR fallback when text density is sparse. Falls back to byte-heuristic when fitz fails.
- **Image** — Pillow + Tesseract OCR; metadata fields included.
- **Audio** — Whisper API when `OPENAI_API_KEY` set; gracefully no-ops otherwise.
- **Text/CSV/JSON** — UTF-8 read with replacement.
- **Unknown** — filename-only hints; never throws.

Filename is always added to `text_chunks` (raw + title-cased) so the regex extractors can pick up cities and dates from filenames like `barcelona-hotel-may10-15.png`.

## Issues discovered & fixes shipped

| # | Severity | Issue | Fix |
|---|---|---|---|
| 1 | **High** (UX-breaking) | Rules agent's destination extractor greedily ate stop-words — `"going to Lisbon from May 2"` → destination `"Lisbon From May"` | Added negative-lookahead stop-word guard inside `_PLACE_WORD` in `backend/app/agent/extractors.py`. Locked in by `test_destination_does_not_swallow_trailing_stopwords`. |
| 2 | **High** (UX-breaking) | Companions regex matched bare `with N` → `"with 600 EUR"` was parsed as 601 travellers | Tightened `_COMPANION_RE` to require an explicit companion noun (others/people/friends/etc.) after the number. Locked in by `test_with_currency_amount_does_not_become_companion_count` + `test_with_n_companions_still_works`. |
| 3 | **High** (per user requirement) | Upload-derived facts overwrote user-confirmed data — only `destination` and `total_budget` were protected | `PlannerAgent.respond` now runs extraction in two passes when both user text and upload text are present. Pass 1 (user text) is authoritative; pass 2 (upload) runs with `upload_only=True`, skipping any field whose checklist item is already `answered` or whose trip-state already differs from defaults. Locked in by 5 new tests in `test_multimodal_protection.py`. |
| 4 | **Medium** | LLM agent had no chat tool for `unallocated_funds`, `split_transaction`, or `bunq_sync_trip_transactions` (registered but not exposed) | Added schemas + dispatch + system-prompt entries + skill labels in `llm_agent.py`. |
| 5 | **Medium** | `📎` emoji in optimistic placeholder violated the project's "no emoji" rule (CLAUDE.md) | Replaced with plain text in `TripAgentChat.tsx:221`. |
| 6 | **Low** | UploadDropzone allowed any file type with no `accept` hint | Added `accept="image/*,application/pdf,text/plain,text/csv,application/json,audio/*"` for UX guidance. Backend remains permissive. |

## Tests added (40 new)

- `backend/tests/test_tool_registry.py` (11) — every spec validates, registry round-trip, schema-vs-dispatch parity, schema-subset-of-registry, unknown-tool envelope, dispatch smoke for `unallocated_funds`, `delete_bucket`, `bunq_sync_trip_transactions`.
- `backend/tests/test_tool_coverage.py` (19) — `record_preference`, `update_trip_notes`, `split_transaction`, `unallocated_funds`, invalid-input rejection across `afford_check`, `simulate_spend`, `add_planned_expense`, `add_manual_transaction`, `build_buckets`, `move_between_buckets`, `set_bucket_allocation`, plus a parametric "every tool with unknown trip returns `not_found`" sweep.
- `backend/tests/test_multimodal_protection.py` (10) — confirmed-data protection, fill-the-gaps semantics, user-text-overrides-upload precedence, unsupported MIME graceful, extraction exception resilience, audio-without-key, filename-only mock-booking smoke.
- `backend/tests/test_agent_checklist.py` (3 new) — destination stop-word regression, with-currency companion regression, with-N-friends still-works.

Total backend suite after this pass: **158 passing**, 1 deselected (pre-existing flaky external geo-IP test in `test_trip_flow.py::test_travel_detection_endpoint` that hits `ip-api.com` and returns false from the devcontainer; unrelated to this audit).

## Manual text tests performed (live backend on 127.0.0.1:8765, mock mode)

| # | Flow | Result |
|---|------|--------|
| A1 | `POST /api/trips` create | 201, all fields default |
| A2 | Out-of-order setup ("Lisbon May 2-6 600 EUR with my partner, balanced, hotel paid") | destination=Lisbon, dates=2026-05-02→2026-05-06, budget=600 EUR, companions=2 (partner), style=balanced, paid_expense logged. 6 tool calls in one turn. ✓ |
| A4 | `move_between_buckets` via chat | Food 200→170, Activities 100→130. ✓ |
| A6 | Affordability question | Triggers `afford_check`, returns structured reply. (Note: shows "-60 EUR" remaining when no bucket exists — see remaining risks.) |
| A8 | Persistence reload | 6 messages persist via `GET /agent/messages` |
| Errors | `GET /trips/9999/dashboard` | 404 with clean envelope, no traceback |
| Tools | `GET /agent/tools` | Returns 28 tool descriptors (matches registry) |
| Logs | Backend log scan | 0 unhandled exceptions across all flows |

## Manual multimodal tests performed (live backend)

| # | Flow | Result |
|---|------|--------|
| B1 | PDF itinerary upload (Barcelona, May 10-15, 1400 EUR, partner, balanced) | All 5 facts extracted, transaction logged. ✓ |
| B7 | Unsupported `.bin` upload | Chat returns 200, file stored, no crash. Filename-only hints survive. ✓ |
| B9 | **Confirmed-data protection** — user typed Lisbon May 2-6, then uploaded a PDF saying Barcelona May 10-15 | Lisbon + May 2-6 stuck. The upload's facts were dropped because both checklist items were already `answered`. ✓ |

## Frontend typecheck + build

`cd frontend && npx tsc --noEmit` — **clean** before and after the audit. No errors, no warnings.

## Remaining risks / TODOs

1. **`afford_check` UX when no bucket exists for a category** — the function returns `bucket_remaining_after = -amount` instead of treating "no bucket" specially. Reply says "food after: -60.00 EUR" which is technically a placeholder, not a real bucket. Verdict is correct but the display is misleading. *Recommended fix*: when `bucket is None`, surface `"bucket": null` and let the frontend say "(no bucket — checked against total only)" instead of rendering the negative number.

2. **Filename `<place>_hotel_<dates>.png` order** — current destination patterns expect `hotel <place>` ordering. The mirrored order common in mock filenames isn't covered. Add a `<place>\s+(hotel|flight|booking|airbnb)` pattern when low-risk; for now the flow still extracts dates + budget from such filenames.

3. **No `source` / `confidence` field on extracted facts** — `extracted_json` carries `facts` but no provenance. The Trip Blueprint card on the frontend can't show "from upload" badges. Adding source/confidence would require schema change in `AgentMessage.extracted_json` + a small UI element. Out of scope for this pass; documented in `MANUAL_TESTING.md`.

4. **Upload endpoint has no server-side size or content-type allowlist** — the `accept` attribute on `UploadDropzone` is UX-only. Production hardening should add `MAX_UPLOAD_BYTES`, mime allowlist, and a cap on extracted text length.

5. **`extraction_error` is set on the Upload record's hints but never surfaced in the chat reply** — the chat is silent when extraction fails. Surfacing a one-line "we couldn't read that file" cue in the assistant message would improve UX. Today the user just sees their file chip and a generic agent reply.

6. **Real LLM API path is not exercised by tests** — `_execute_tool` is unit-tested directly. The full `client.messages.create()` round-trip is only covered in production. Acceptable for a hackathon prototype; production should add a recorded-cassette test.

7. **Bucket-name-resolution dispatchers in `llm_agent` open their own session, ignoring the request session** — `_dispatch_move_between_buckets` and `_dispatch_set_bucket_allocation` open `Session(get_engine())` separately. Works because of WAL mode + commit-before-agent in the chat handler, but if the agent flow ever changes it could deadlock. Documented in CLAUDE.md.

## What you can rely on now

- Every registered tool returns the `{ok, data}` / `{ok, error_code, message, details}` envelope — locked in by `test_tool_registry.py`.
- Schema set ≡ dispatch set, schema set ⊆ registry — locked in.
- Upload-derived facts cannot overwrite user-confirmed checklist items — locked in by 5 tests.
- Unsupported file types and extraction exceptions never break the chat — locked in.
- Out-of-order user input populates every applicable checklist item in one turn — pre-existing test, still passing.
- 28 tools, 22 LLM-exposed, 158 passing tests.
