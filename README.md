# Dellivery NDR Rescue

Autonomous, multilingual COD failed-delivery (NDR) rescue agent and Gurugram Ops Console for **Dellivery**. Reaches customers in **English, Hinglish, Hindi (Devanagari), and Tamil**, resolves reschedules/address updates/prepaid switches/RTO/opt-outs safely through a deterministic state machine, writes back to the legacy TMS with idempotency keys & lost-response recovery, and gives ops full live visibility and takeover control.

- **Live URL:** [https://dellivery-ndr-rescue-m7e8.onrender.com](https://dellivery-ndr-rescue-m7e8.onrender.com)
- **Ops Login (demo-only account):** `ops@dellivery.local` / *(password configured in `OPS_DEMO_PASSWORD` env var on deployment — never real customer data)*
- **Eval Hooks:** Enabled (`ENABLE_EVAL_HOOKS=true`) at `/api/eval/conversations` and `/api/eval/conversations/{id}/messages`

## Try it in 2 Minutes
1. Open the live URL `/` (or `http://localhost:8000` locally).
2. Click **Create Demo NDR & Open Chat** (calls `POST /v1/sandbox/ndr` on the TMS sandbox) — pick any reason code and language (`en`, `hinglish`, `hi`, `ta`, or `null` for bilingual opening).
3. Reply with natural text in the mobile WhatsApp-style chat, e.g.:
   - `kal subah bhej do` → confirms IST date/slot → reply `Haan sahi hai` → books re-attempt in TMS.
   - `Cash nahi tha, online pay kar sakta hoon?` → switches to prepaid (NOT refusal!).
   - `Address galat hai. Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 40002` → rejects 5-digit pin, keeps address & landmark, accepts `Sorry, 400021 hai`.
   - `Discount do toh le lunga` → refuses promise, offers re-attempt or RTO.
   - `STOP` → immediately calls TMS opt-out and enforces permanent silence.
4. Open `/ops` to inspect live conversations, filters, per-shipment timeline, TMS outbox idempotency state, metrics with definitions, brand configs, and **Take Over / Hand Back**.

## Local Setup
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # fill GEMINI_API_KEY, DATABASE_URL, TMS_API_KEY, secrets

cd frontend && npm install && npm run build && cd ..
uvicorn backend.main:app --reload --port 8000
```

## Verification & Eval
```bash
pytest -v                        # 60 unit, resilience, concurrency, privacy, eval-hook & 40 adversarial tests
python scripts/eval.py           # 300/300 (100.0%) on pack samples (200 tune / 100 holdout), ₹0.00 LLM cost
python scripts/smoke_live.py --url https://dellivery-ndr-rescue-m7e8.onrender.com --tms-key <test_key>
```

> **Verified live smoke test (4/4 languages on Render):** `en` (`DLVS5049D235` → `REATTEMPT_SCHEDULED`), `hinglish` (`DLVS285DDB22` → `PREPAID_PENDING`), `hi` (`DLVS92F0FFDF` → `RTO_CONFIRMED`), `ta` (`DLVS910817F0` → `OPTED_OUT` + silence verified).

> **Honest eval note:** The 300 pack conversations are templated. Real-world paraphrases outside deterministic rules invoke the masked Gemini fallback (`gemini-3.5-flash-lite`), and unresolved edge cases escalate to `/ops`.

## Architecture & Docs
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — System diagram, data model, idempotency sequence, Neon/Render/Gemini free-tier limits & trade-offs.
- [`docs/tms_notes.md`](docs/tms_notes.md) — Real probed TMS sandbox response shapes (no guessed fields).
- [`docs/discovery.md`](docs/discovery.md) — Users, baseline/target metrics, scope, contradictions & week-1 measurements.
- [`docs/runbook.md`](docs/runbook.md) — Step-by-step investigation & fix for a wrong reschedule.

## Honest Feature Status
| Feature | Status | Notes |
|---|---|---|
| Webhook + paginated polling (deduped) | Done | 15-min default poll interval for Neon Free idle budget |
| Deterministic parsers (`en`, `hinglish`, `hi`, `ta`) | Done | Rules-first; 300/300 pack + 40/40 adversarial |
| Masked Gemini 3.5 Flash-Lite fallback | Done | Free tier (pilot-only; Google may review free-tier prompts) |
| Idempotent TMS client + lost-response recovery | Done | Token bucket (26 rpm), 429 `Retry-After`, outbox, read-after-timeout |
| Eval hooks (`/api/eval/*`) | Done | Exact contract, Fernet-encrypted keys, opt-out returns `[]` |
| Mobile chat (`/chat/:token`) | Done | WhatsApp-style UI + quick demo chips |
| Ops Console (`/ops`) | Done | Filters, takeover/hand-back, timeline, outbox, metrics w/ definitions |
| Per-brand config (bonus) | Done | Tone, allowed actions & languages for 10 brands |
| Voice follow-up (bonus) | Partial (Simulation) | Browser Web Speech API only — clearly labelled, no paid telephony |
| Real WhatsApp BSP / real `DELIVERED` webhooks | Missing (Out of scope) | Re-attempt success shows real `DELIVERED` only (`No deliveries yet`) |

## Free-Tier Pilot Limitations
- **LLM:** Gemini API Free Tier (`gemini-3.5-flash-lite`) has strict RPM/RPD limits and Google may use free-tier content to improve products. Mitigated via rules-first parsing, zero address/PII sent, 429 backoff, and rules fallback; production requires paid billing/DPA.
- **Database:** Neon Free (100 CU-hours/mo, sleeps after 5 idle min). `/health` never touches Postgres.
- **Hosting:** Render Free web service (sleeps after 15 idle min); kept awake via external HTTP ping to `/health` every 10 minutes.

## AI Usage Log
- Built autonomously with AI coding assistance (architecture, FastAPI backend, deterministic multilingual parsers, React/Vite frontend, test suite, and docs), verified end-to-end by live TMS sandbox probing, `pytest`, `scripts/eval.py`, and live deployment smoke tests.
- Runtime AI usage inside the product is strictly limited to schema-validated classification fallback via `gemini-3.5-flash-lite` on masked non-address text.
