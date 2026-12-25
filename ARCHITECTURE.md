# Architecture — Dellivery NDR Rescue

## System Overview

```mermaid
flowchart LR
    TMS["Dellivery TMS API\n(30 rpm, flaky 5xx)"]
    WH["Secret Webhook\nPOST /api/webhooks/tms/{secret}"]
    POLL["Background Poller\n(15m interval, bounded pages)"]
    DB[("Postgres (Neon Free)\nSQLite in tests")]
    CHAT["Mobile Web Chat\n/chat/:token"]
    OPS["Ops Console\n/ops (auth + tenant isolated)"]
    EVAL["Eval Hooks\n/api/eval/*"]
    ORCH["Orchestrator\n(Pure State Machine + Per-Conv Lock)"]
    PARSE["Deterministic Parsers\n(en / hinglish / hi / ta)"]
    LLM["Gemini 3.5 Flash-Lite\n(masked fallback only)"]
    OUTBOX["TMS Outbox\n(Idempotency-Key + verify)"]

    TMS -->|ndr.created| WH --> DB
    POLL <-->|token bucket < 26 rpm| TMS
    POLL --> DB
    CHAT --> ORCH
    OPS --> DB
    EVAL --> ORCH
    ORCH --> PARSE
    PARSE -->|unsure & no PII/addr| LLM
    ORCH --> OUTBOX -->|read-after-timeout| TMS
    ORCH --> DB
```

## Core Design Principle: Understanding vs Deciding
- **Deterministic parsers run first** (`backend/parsers.py`): opt-out (`STOP`), abuse, refund/discount demands, yes/no, dates (`kal`/`parso`/`நாளை மறுநாள்` longest-first), slots, local address + landmark + pincode extraction, and language detection across `en`, `hinglish`, `hi`, `ta`.
- **LLM is strictly a fallback** (`backend/llm.py`): called only when parsers return `confident=False` and the message contains no address signal. Inputs are PII-masked first; outputs are schema-validated JSON (`intent`, `language`, `day_phrase`, `slot`, `confidence`). It never generates customer-facing prose.
- **State machine decides and writes** (`backend/orchestrator.py`): all outbound replies come from reviewed multilingual templates (`backend/templates.py`). The system stays fully functional even if Gemini is down or rate-limited (`429`).

## Data Model (`backend/models.py`)
- `tenants` — Encrypted TMS API key (Fernet), SHA-256 hash, `startup_cutoff_at` (anti-backlog guard).
- `ops_users` — Scrypt-hashed credentials scoped to `tenant_id`.
- `brand_configs` — Per-brand tone, allowed actions, and languages (10 pilot brands).
- `ndr_events` — Deduplicated by `(tenant_id, ndr_id)`; stores source (`poll`/`webhook`/`sandbox`/`eval`) and shipment status.
- `conversations` — Unique `(tenant_id, awb)`, unguessable `chat_token`, encrypted optional `tms_key_override_enc` for eval keys, state machine columns, `opted_out`, `taken_over`, `needs_attention`, `reminder_count`, SLA timestamps.
- `messages` — Ordered inbound/outbound transcript with sender (`customer`/`agent`/`ops`).
- `timeline_events` — Full per-shipment audit trail (NDR received, decision, rejected pincode, TMS attempt/result, takeover/handback, reminder/handoff).
- `tms_outbox` — Unique `idempotency_key` and unique `(conversation_id, action, payload_hash)`. Written **before** every TMS POST.
- `llm_usage` — Token counts and estimated INR cost per fallback call.

## Idempotency & Lost-Response Recovery Sequence

```mermaid
sequenceDiagram
    participant C as Customer
    participant O as Orchestrator (Conv Lock)
    participant DB as DB (tms_outbox)
    participant T as TMS API

    C->>O: "Yes, correct" (or 2 concurrent taps)
    O->>DB: INSERT tms_outbox (status=pending, deterministic Idempotency-Key)
    O->>T: POST /v1/shipments/{awb}/reattempt + Idempotency-Key
    alt Lost response (ReadTimeout / 5xx)
        O->>T: GET /v1/shipments/{awb}
        alt Write actually landed
            T-->>O: status=REATTEMPT_SCHEDULED (matches date & slot)
            O->>DB: UPDATE outbox=confirmed, conv=RESOLVED
            O-->>C: "Your re-attempt is scheduled..."
        else Not landed yet
            O->>T: Retry POST with SAME Idempotency-Key
        end
    else Still unknown
        O->>DB: UPDATE outbox=unknown, conv=PENDING_WRITE, needs_attention=true
        O-->>C: "Being processed, we'll confirm shortly" (never says done!)
    end
```

- Key derivation: `ndr-{action}-{sha256(tenant_id|ndr_id|action|canonical_payload)[:32]}`.
- Unique DB constraints + per-conversation `asyncio.Lock` prevent concurrent double-booking.

## Free-Tier Constraints & Neon Scale-to-Zero
- **Neon Free** (100 CU-hours/month, sleeps after 5 idle min): `/health` **never** queries the DB; background poll & reconcile default to 900s (15 min); reminders run from an in-memory `asyncio` schedule reloaded once at startup.
- **Render Free**: sleeps after 15 idle min; kept awake via external uptime ping to `/health` every 10 minutes.
- **Gemini Free Tier**: low RPM/RPD and Google may use free-tier prompts to improve products — mitigated by rules-first architecture, zero address/PII sent, 429 backoff, and rules fallback. Documented as a pilot-only limitation (production requires paid billing/DPA).

## Trade-offs & Known Limits
- **Single-process locking**: `_CONV_LOCKS` and `ReminderScheduler` live in-memory (fine for 1 Render instance); horizontal scaling would replace them with Postgres advisory locks / `SELECT FOR UPDATE`.
- **Browser voice simulation**: Web Speech API only; no paid telephony/IVR.
- **Templated eval set**: 300/300 on the pack samples does not guarantee 100% on unseen paraphrases, which rely on the Gemini fallback and ops escalation queue.
- **Delivery outcome**: TMS sandbox does not emit real `DELIVERED` webhooks, so re-attempt success stays blank (`No deliveries yet`) instead of falsely counting booked re-attempts as deliveries.
