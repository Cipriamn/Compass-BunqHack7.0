# Manual QA checklist — bunq Trip Planner

A pragmatic walkthrough for verifying the agent, dashboard, multimodal,
and bunq sync flows in mock mode (no API keys required).

This file is the single source of truth for what should be exercised by
hand before a demo or release. Anything covered here that an automated
test could lock in should be backported to `backend/tests/`.

## Setup

```bash
# Backend (rule-based agent works without keys; LLM agent requires ANTHROPIC_API_KEY)
cd /workspaces/prr/backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Frontend in another terminal
cd /workspaces/prr/frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

Open `http://localhost:5173`.

Pre-checks:
- Backend log shows `Using rule-based PlannerAgent.` (or `AnthropicPlannerAgent` if key set).
- Frontend devtools console: zero errors at boot.
- `GET /api/trips/{id}/agent/tools` lists ~28 tools — confirms registry loaded.

## Reset between runs

```bash
pkill -9 -f 'uvicorn app.main' ; pkill -9 -f 'vite'
rm -f /workspaces/prr/backend/trip_planner.db
```

---

## A. Text flows

### A1. Create trip manually
1. Click **New trip** on home page.
2. Fill in name = "Lisbon weekend", leave other fields blank, save.
3. ✅ Land on `/trips/<id>` with empty checklist + dashboard.

### A2. Out-of-order setup message
Send one message containing every field at once:

> _"I'm going to Lisbon from May 2 to May 6, 2026 with €600 — hotel already paid, balanced style, with my partner."_

Verify:
- Checklist immediately shows: destination, dates, total_budget, companions, spending_style, paid_expenses → **answered**.
- Dashboard total budget = €600.
- Recent transactions shows a "hotel already paid" entry (negative amount).
- The agent reply uses skill labels (e.g. `**Trip details captured**`) — no raw URLs, no emoji.

### A3. Generate budget buckets
After A2, send: _"Build buckets for me — 50/50 between food and activities."_

Verify:
- Two buckets created with allocations.
- Sum of allocated ≤ total_budget; unallocated shown if remainder > 0.

### A4. Edit / rebalance buckets
1. Click a bucket card → inline editor opens.
2. Change one allocation, save.
3. ✅ Total spendable updates immediately (uses tanstack invalidation).

Send: _"Move 30 EUR from Activities to Food"_ — agent calls `move_between_buckets`, dashboard updates.

### A5. Trigger insufficient-budget alert
1. Spend manually until a bucket is at 100%+ (use the **Add transaction** flow or chat: _"Spent 200 EUR on tapas tonight"_).
2. ✅ Alert string appears in dashboard alerts list ("Bucket 'Food' is fully spent…").

### A6. Affordability question
Send: _"Can I afford €60 for dinner tonight?"_

Verify reply shows the **Affordability check** label with bullets:
- Spend amount + category
- Bucket remaining after
- Total remaining after
- Verdict + reason
- Optional: "Unallocated buffer" line if any.

### A7. Recategorize transaction
1. Open Recent transactions → click on one with wrong category.
2. Change its category.
3. ✅ Bucket totals re-roll-up; old bucket recovers spend, new bucket increases.

### A8. Refresh persistence
1. Reload the page mid-session.
2. ✅ Trip, checklist, messages, buckets all reload from API. No flicker. No console errors.

### A9. Empty/error states
- Stop the backend → frontend chat shows "Something went wrong. Is the backend running?"
- Restart backend → next chat send recovers.

### A10. Out-of-order checklist edge cases
- Send only "Budget 800 EUR" — only `total_budget` answered.
- Send "Solo trip" — only `companions` answered, others stay pending.
- Send "Going to Tokyo, May 5-12 2026" — destination + dates answered, budget pending.
- Verify the agent's next question targets the still-pending item.

---

## B. Multimodal flows

### B1. Upload itinerary PDF
Use a PDF containing visible text:

```
Trip to Barcelona
Dates: May 10 to May 15, 2026
Total budget: 1400 EUR
Travelling with my partner.
Balanced style.
```

Send via paperclip → no message. Verify:
- Checklist for destination, dates, budget, companions, style flips to answered.
- Dashboard total = €1400.
- User message shows the file as a chip with `FileText` icon.

### B2. Upload hotel/flight screenshot (image)
Use any photo or screenshot named `barcelona-hotel-may10-15.png`. Either content or filename should give signals. Verify:
- Even if OCR returns nothing, the **filename** seeds destination/date hints.
- Image preview chip shows the `Image` icon.

### B3. Mock booking by filename only
Save an empty file as `lisbon_hotel_may2_may6_420eur.txt`. Upload with no message. Verify the agent extracts at least the budget (420 EUR) and dates from the filename — destination extraction from this exact filename order is a known limitation; it's enough that *some* facts populate.

### B4. Restaurant receipt text
Paste a receipt-shaped block as a chat message:

```
EL RACO DE SANTS
Carrer de Sants, 112, 08028 Barcelona
TOTAL A PAGAR 82,17 €
VISA
```

Verify: a manual transaction is created with merchant "Receipt from El Raco De Sants", amount -82.17, category food.

### B5. Activity booking PDF (no false-positive paid expense)
PDF with both a hotel line *and* an activities line. Verify only the hotel line creates a paid transaction; "Activities and tickets: 180 EUR" stays a budget allocation, not a transaction.

### B6. Voice note → transcription
1. Hit the mic button, speak: _"Going to Tokyo May 5 to May 12 with 1500 euros, balanced style, solo."_
2. Stop recording, send.
3. ✅ Voice attachment chip appears.
4. **Note:** transcription requires `OPENAI_API_KEY`. Without it, the audio file is stored but transcription returns empty — the chat still completes 200 OK. Add the key to `.env` to actually decode audio.

### B7. Unsupported file type
1. Upload a `.zip` or `.exe`.
2. ✅ The chat returns 200, the file is stored, **only filename hints** survive (kind = "unknown").
3. ✅ The user message chip still renders (FileText icon).
4. The frontend's `accept="image/*,application/pdf,text/*,application/json,audio/*"` hides unsupported types in the file picker, but the backend remains permissive.

### B8. Extraction failure resilience
If you can corrupt a PDF (e.g. truncate it mid-stream), upload it. Verify:
- Chat still returns 200.
- The byte-heuristic fallback grabs any printable strings.
- Backend log has a `multimodal_service` warning, no traceback.

### B9. Confirmed-data protection (the regression we just fixed)
1. Send: _"Going to Lisbon, May 2 to May 6, 2026."_
2. Upload an itinerary file that says _"Barcelona, May 10 to May 15"._
3. ✅ Trip stays Lisbon with May 2-6. The upload's facts are dropped because the checklist items are already answered.
4. To overwrite, the user must type the change themselves: _"Actually, change destination to Barcelona."_

### B10. Inferred-source visibility
Open the user message after an upload — the **Trip Blueprint** card on the agent reply shows the extracted facts. There's no explicit "source: upload" badge today — known gap; raised in the engineering report.

---

## C. bunq integration (mock mode)

Without `BUNQ_API_KEY`, `BunqMockClient` returns one account + sample payments. With the key, the real Sandbox API is used and the bootstrap hook auto-provisions a user with €500.

### C1. Auto-link on trip creation
1. Create a fresh trip.
2. ✅ Backend log shows `Auto-linked bunq account…` (mock client always has an account).
3. ✅ `GET /api/trips/{id}` returns `bunq_account_id != null`.

### C2. Sync via chat (LLM agent only)
With `AGENT_PROVIDER=anthropic` + a key:
- Send: _"Sync my recent bunq transactions."_
- ✅ Agent calls `bunq_sync_trip_transactions`. Reply uses the **bunq sync** label with a count.

### C3. Sync via REST (rule-based agent fallback)
- `POST /api/trips/{id}/transactions/sync_bunq` (or click "Sync" in the dashboard if a button exists).
- ✅ New transactions populate Recent transactions, idempotent on re-run.

### C4. Insufficient-credentials path
Set `BUNQ_API_KEY=invalid-key` → backend log shows the bootstrap hook re-provisions. App should still demo cleanly. Restart with empty key to fall back to mock.

---

## D. Tool dispatch consistency

Quick spot-checks, especially after touching `_TOOL_SCHEMAS`:

```bash
python - <<'PY'
from app.agent.llm_agent import _TOOL_SCHEMAS
from app.agent.tool_registry import _SPECS
from app.agent import llm_agent
import inspect, re
schema = {s['name'] for s in _TOOL_SCHEMAS}
registry = {s.name for s in _SPECS}
dispatch = set(re.findall(r'name == "([^"]+)"', inspect.getsource(llm_agent._execute_tool)))
print("schema-vs-dispatch diff:", schema ^ dispatch)
print("schema-not-in-registry:", schema - registry)
PY
```

Expect: empty diff between schema/dispatch, empty schema-minus-registry. If non-empty, you forgot a side of the wiring.

The same invariant is locked in `tests/test_tool_registry.py`.

---

## E. Final sanity sweep

- Backend: `python -m pytest -q --deselect tests/test_trip_flow.py::test_travel_detection_endpoint`
  Expect 155/155 pass. (`test_travel_detection_endpoint` is a flaky external IP-geo test; ignore.)
- Frontend: `cd frontend && npx tsc --noEmit && npm run build`
- Dev server console: 0 errors, 0 warnings.
- Backend logs: 0 unhandled exceptions, IBAN/key redaction visible in any bunq logs.

---

## Known gaps / risks (carried over to the engineering report)

- LLM agent has 3 useful chat tools added (`bunq_sync_trip_transactions`,
  `unallocated_funds`, `split_transaction`) but no `recategorize_transaction`
  or `seed_simulated_transactions` yet — those are REST-only.
- Filename-based destination extraction misses `<place>_hotel_<dates>` order;
  would need a place-precedes-noun pattern in `extractors.py`.
- `extracted_json` carries facts but not a confidence/source field — the
  chat UI cannot distinguish user-typed from upload-derived data when it
  renders the Trip Blueprint card.
- Upload endpoint has no size or content-type allowlist on the server side
  — the dropzone's `accept` is UX-only.
- No tests cover real Anthropic API call paths; LLM dispatch is verified
  via `_execute_tool` direct calls only.
