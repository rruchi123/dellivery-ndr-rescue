# Discovery Note — Dellivery NDR Rescue Pilot

## 1. Users & Stakeholders
- **Ritu Malhotra** (Head of Last-Mile Ops, sponsor): cares about RTO %, re-attempt success, median resolve time, and cost ≤ ₹10 per rescued shipment.
- **Fatima & Gurugram NDR Desk** (40 agents): currently calls from spreadsheets; needs live visibility, quick filters, escalation queue, and one-click takeover.
- **Karan** (TMS Engineer): owns legacy TMS API (30 req/min/key, flaky 5xx, drops webhooks, requires `Idempotency-Key` on writes).
- **COD Customers**: multilingual across English, Hinglish (Roman Hindi), Hindi (Devanagari), and Tamil; expect short, respectful chat without spam.

## 2. Today's Process & Pain
- ~18% of COD orders fail on first attempt (NDR).
- Desk calls manually from a spreadsheet, reaching only **~35%** of customers — often *after* the courier marks the shipment for return.
- Each RTO costs **₹150–200** in two-way freight; brands are churning over high RTO rates.
- Manual retries caused a prior vendor to double-book courier re-attempts.

## 3. Target Metrics (4-Week Pilot)
| Metric | Baseline | 4-Week Target | Measurement Rule |
|---|---|---|---|
| RTO rate (pilot brands) | 31% | < 24% | Confirmed `RTO_CONFIRMED` / total pilot COD shipments |
| Re-attempt success rate | Unmeasured | > 70% | **Real `DELIVERED` status only** (never booked re-attempts) |
| Median time to resolve | Hours / days | < 2 hours | `resolved_at - first_contact_at` |
| Contacted within 30 min | Low (<35% reached) | High pilot share | `first_contact_at - attempted_at <= 30m` |
| LLM + messaging cost / rescued | Manual desk salary | ≤ ₹10 | Gemini token cost + ₹0.80/conv utility assumption |

## 4. Pilot Scope vs Non-Scope
- **In scope:** Webhook + paginated poll ingestion, deduplication, multilingual web chat (`/chat/:token`), deterministic parsers + masked Gemini fallback, all 5 reason codes, pincode serviceability check, idempotent TMS write-back with outbox & lost-response recovery, 1 reminder then ops handoff, `/ops` console with takeover/hand-back/timeline/metrics, per-brand config, browser voice simulation.
- **Out of scope:** Real WhatsApp BSP / DLT templates, paid telephony/IVR, automated discounts/refunds, ERP billing, multi-region HA cluster, real delivery-partner GPS tracking.

## 5. Contradictions & Data Reality Discovered
1. **Missing `preferred_language`:** 613 / 2,000 events (30.7%) have `null` → resolved with short bilingual opening (English + Tamil for Chennai/Coimbatore; English + Hinglish elsewhere).
2. **"Not ordered" is not a reason code:** appears as `courier_remark` under `CUSTOMER_REFUSED` (130 events) or in customer text.
3. **No `landmark` field in NDR payload:** landmark must be extracted from free-text replies and added on `POST /v1/shipments/{awb}/address`.
4. **Abuse vs Opt-out:** `"stop wasting my time"` contains the word `stop` but is abusive frustration (`close_politely`), NOT an opt-out.
5. **Pincode serviceability quirk:** `GET /v1/pincodes/{pin}` always returns HTTP 200 with `valid` and `serviceable` booleans; 6-digit unserviceable codes return `valid: true, serviceable: false`.
6. **Webhook reliability:** Karan confirmed webhooks drop events, so polling must coexist with webhooks (deduplicated by `ndr_id`).
7. **Free-tier privacy tension:** Legal forbids PII in third-party AI logs, while Gemini Free Tier may review prompts → mitigated strictly by rules-first parsing, local address parsing, and PII masking before any fallback call. Production must use paid billing / enterprise DPA.

## 6. Key Risks & Mitigations
- **Double-booking on TMS retries:** mitigated via DB outbox + deterministic `Idempotency-Key` + read-after-timeout verification + per-conversation lock.
- **Unauthorized brand promises:** eliminated by reviewed templates only; LLM never generates customer-facing text.
- **Backlog blast on launch:** startup cutoff timestamp ensures only fresh NDRs auto-start outreach; historical backlog requires manual trigger.
- **Spamming non-responders / opted-out users:** hard cap of 1 reminder then ops handoff; `STOP` writes TMS opt-out immediately and enforces permanent silence.

## 7. Week-1 Measurements to Instrument
1. Real customer reach rate within 30 minutes (p50 / p95).
2. Fallback LLM invocation rate (% of turns needing Gemini vs deterministic parser).
3. Top unhandled paraphrases & pincode rejection reasons from timeline logs.
4. TMS 5xx / 429 / lost-response rate and outbox reconciliation latency.
5. Opt-out rate, abuse rate, and desk takeover rate by brand and language.
6. Actual courier `DELIVERED` rate on scheduled re-attempts (once TMS feeds delivery scans).
