# Dellivery NDR Rescue

Around 18% of COD orders fail on the first delivery attempt. At Dellivery, the Gurugram ops desk handles these by calling from a spreadsheet, reaching roughly 35% of customers—often after the courier has already marked the shipment for return (₹150–200 lost per RTO).

This pilot replaces that first call with a multilingual chat workflow that picks up NDR events from the TMS, reaches the customer in **English, Hinglish, Hindi, or Tamil**, confirms a fix (new slot, corrected address, prepaid switch, or RTO), and writes the result back to the TMS safely. Ops agents keep full visibility, a per-shipment timeline, and one-click takeover.

- **Live app:** https://dellivery-ndr-rescue-m7e8.onrender.com
- **Ops console:** https://dellivery-ndr-rescue-m7e8.onrender.com/ops (demo login: `ops@dellivery.local` / `PilotOps-fecdd86e`)
- **Automated grading hooks:** enabled via `ENABLE_EVAL_HOOKS=true`

## Try it in two minutes

1. Open `/` and click **Create Demo NDR & Open Chat** (calls `POST /v1/sandbox/ndr` on the TMS sandbox). Pick any reason code and language (`en`, `hinglish`, `hi`, `ta`, or `null` for a bilingual opening).
2. Try a few messages in the chat:
   - `kal subah bhej do` → reads back the IST date and slot → reply `Haan sahi hai` to book the re-attempt in the TMS.
   - `Cash nahi tha, online pay kar sakta hoon?` → routes to prepaid, not refusal.
   - `Address galat hai. Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 40002` → rejects the 5-digit pincode, keeps line1 and landmark, then accepts `Sorry, 400021 hai`.
   - `Discount do toh le lunga` → promises nothing; offers re-attempt or RTO.
   - `STOP` → calls `opt-out` on the TMS immediately and stays silent on every message after that.
3. Open `/ops` to see the live queue, filters, transcript, per-shipment timeline, TMS outbox keys, metrics (with written definitions), brand settings, pincode check tool, and **Take Over / Hand Back**.

## How it is built

```
TMS (webhook + 15m poll, deduped on ndr_id)
  -> FastAPI orchestrator (per-conversation lock + state machine)
     -> deterministic parsers first (en / hinglish / hi / ta)
     -> Gemini 3.5 Flash-Lite fallback (only when unsure, PII masked, JSON schema only)
     -> reviewed templates (never generates free-form promises)
  -> tms_outbox (deterministic Idempotency-Key saved before POST)
     -> TMS write-back (token bucket < 26 rpm, 429 Retry-After, read-after-timeout)
  -> /chat/:token (React) & /ops console (auth + tenant-isolated)
```

One Docker image serves the FastAPI backend and the built React/Vite/TypeScript frontend. Tests run on SQLite; deployment uses Neon Free Postgres.

### Key engineering decisions

- **Understanding vs deciding:** Parsers handle STOP, abuse, discount demands, dates (`kal`, `parso`, `day after tomorrow`, `நாளை மறுநாள்` matched longest-first), slots, clock times (`10 am`, `3 pm`), and local address/landmark/pincode extraction. Gemini only runs when the parser is unsure and the text has no address cues. Every reply sent to a customer comes from a reviewed template, so the bot cannot hallucinate a discount and keeps working if Gemini is down or returns 429.
- **Lost-response recovery:** Before any TMS write, the app inserts a `tms_outbox` row with a key derived from `(tenant_id, ndr_id, action, canonical_payload)`. If a write hits a timeout or 5xx, it reads `GET /v1/shipments/{awb}` first to check whether the write actually landed before retrying with the **same** key. If state is still unknown, it marks `needs_attention` and tells the customer the request is being processed—never "done".
- **Backlog protection:** Tenants record `startup_cutoff_at`. Polling only auto-starts outreach for NDRs attempted after startup. Older NDRs are not automatically messaged; an authenticated manual-start API route exists at `POST /api/ops/ndr/{ndr_event_id}/start`, but the ops UI currently has no Start Outreach button.
- **Privacy:** Addresses are parsed strictly locally and never sent to Gemini. `backend/privacy.py` masks names, phones, emails, pincodes, bearer tokens, and URL keys before LLM calls and in all log lines. Request bodies are not logged.
- **Free-tier budget:** `/health` never touches Postgres so Neon Free (100 CU-hours/month, sleeps after 5 idle minutes) can scale to zero. Background polling defaults to every 15 minutes and reminders run from an in-memory schedule reloaded once at startup. Render Free stays warm via an external ping to `/health` every 10 minutes.

## Eval hooks (exact contract)

- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → reads the NDR with that key (stored Fernet-encrypted, never logged) and returns `{"conversation_id", "messages": [{"text"}]}`.
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` → finishes all parsing, state transitions, and TMS write-backs before returning `{"messages": [{"text"}]}`. Returns `{"messages": []}` for opted-out customers.

## Running locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # add GEMINI_API_KEY, DATABASE_URL, TMS_API_KEY, secrets

cd frontend && npm install && npm run build && cd ..
uvicorn backend.main:app --reload --port 8000
```

## Tests and evaluation

```bash
pytest -v
python scripts/eval.py
python scripts/smoke_live.py --url https://dellivery-ndr-rescue-m7e8.onrender.com --tms-key <test_key>
```

Results on the current commit:
- **`pytest`:** 82 passed (IST weekday/Sunday checks, multilingual negation including confirmation workflows, fault-injected FakeTMS with 429/500/lost-response recovery, concurrent double-yes single write, post-confirmation ops handoff, polling and webhook startup, PII masking, opt-out silence, eval hook contracts, and 40+ paraphrased/adversarial messages).
- **`scripts/eval.py`:** 300/300 (100.0%) on the pack sample set — 200/200 tune, 100/100 holdout, across all 4 languages and 9 gold actions, ₹0.00 LLM cost.
- **`scripts/smoke_live.py` on Render:** 4/4 languages passed against the live TMS sandbox (`en` re-attempt `DLVS5049D235`, `hinglish` prepaid `DLVS285DDB22`, `hi` RTO `DLVS92F0FFDF`, `ta` opt-out + silence `DLVS910817F0`).

Note on the eval score: the 300 sample conversations in the pack follow repeatable templates. Hitting 100% there verifies the core rules and field extraction, not arbitrary human phrasing—unseen paraphrases fall back to Gemini 3.5 Flash-Lite or the ops attention queue.

## Docs

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — diagram, schema, idempotency sequence, trade-offs, and limits
- [`docs/discovery.md`](docs/discovery.md) — users, current process, baseline/target metrics, scope, risks, contradictions, week-1 measurements
- [`docs/tms_notes.md`](docs/tms_notes.md) — real responses probed from the TMS sandbox with a separate test key
- [`docs/runbook.md`](docs/runbook.md) — how to investigate and fix a wrong reschedule

## Rubric status

| Requirement | Status | Where |
|---|---|---|
| M1 Discovery note | Done | `docs/discovery.md` |
| M2 TMS integration (backoff, rate limit, pagination, idempotency) | Done | `backend/tms_client.py`, `tests/test_tms_client.py` |
| M3 Multilingual agent, confirmation, 1 reminder, refusal/abuse | Done | `backend/parsers.py`, `backend/templates.py`, `backend/orchestrator.py` |
| M4 Write-back + full per-shipment timeline | Done | `tms_outbox`, `timeline_events`, `/ops` detail view |
| M5 Ops console (filters, takeover, metrics with definitions) | Done | `/ops` (`frontend/src/pages/OpsConsole.tsx`) |
| M6 Safety (PII masking, no false promises, STOP opt-out) | Done | `backend/privacy.py`, `tests/test_privacy_safety.py` |
| G1 Eval harness + ₹ cost per rescued shipment | Done | `scripts/eval.py`, `/api/ops/metrics` |
| G2 Per-brand config (tone, allowed actions, languages) | Done | `/ops` Brand Config tab (live checkboxes + tone wired into openings) |
| Bonus: pincode serviceability check | Done | Auto-checked before every address write + manual tool in `/ops` |
| Bonus: Hindi (Devanagari) & Tamil script replies | Done | `backend/templates.py`, verified in eval + live smoke test |
| Bonus: voice follow-up for non-responders | Simulation | Browser Web Speech API button in `/ops` & `/chat/:token` (no paid telephony) |

## Known pilot limitations

- **Gemini Free Tier privacy:** Google may use free-tier API prompts to improve its products. This pilot keeps PII and addresses away from the model via local parsing and masking, but a production rollout must move to paid billing with a proper DPA.
- **No real `DELIVERED` scans in sandbox:** Re-attempt success rate stays blank (`No deliveries yet`) instead of counting booked re-attempts as deliveries.
- **Single-instance locks/scheduler:** `_CONV_LOCKS` and the reminder timer live in memory—fine for one Render instance, needs Postgres advisory locks and a durable job table before scaling horizontally.

## AI usage log

Used an AI coding assistant during development to scaffold and iterate on the FastAPI backend, React UI, test suite, and documentation. All TMS API shapes were verified directly against the live sandbox (`docs/tms_notes.md`), and all claims in this README match commands run locally and against the deployed Render URL. At runtime, Gemini 3.5 Flash-Lite is used strictly as a masked JSON intent classifier fallback.
