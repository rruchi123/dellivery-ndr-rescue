# Ops Runbook — Investigating & Fixing a Wrong Reschedule

## Trigger
A customer, brand manager, or courier reports that a shipment was rescheduled to the **wrong date**, **wrong slot**, or **duplicate run** (e.g., Sunday booked, wrong day offset, or outdated slot).

## Step 1 — Gather Identifiers (2 minutes)
- Collect the **AWB**, **brand**, and **reported wrong date/slot**.
- Open `/ops` → search by **AWB** → click the conversation.

## Step 2 — Inspect the Per-Shipment Timeline & Outbox (3 minutes)
Check three sections in order:
1. **Conversation transcript:**
   - What did the customer actually write (check language/phrase — e.g., `parso`, `kal`, `நாளை மறுநாள்`)?
   - What did the agent read back in the confirmation turn?
   - Did the customer confirm with `Yes` / `Haan` / `हाँ` / `ஆம்`?
2. **Per-Shipment Timeline:**
   - Look for `DECISION`, `LLM_CLASSIFIED`, `DATE_REJECTED`, `TMS_WRITE_ATTEMPT`, `TMS_WRITE_CONFIRMED`, `TMS_WRITE_UNKNOWN`.
   - Note whether a fallback LLM call occurred (`LLM_CLASSIFIED`).
3. **TMS Outbox panel:**
   - Verify `action=reattempt`, `status`, `attempts`, and `idempotency_key` prefix.
   - If `attempts > 1` with the **same** key, it was a safe idempotent retry (not a double write).
   - If two separate outbox rows exist with **different** `payload_hash` values, the customer confirmed two different date/slot payloads.

## Step 3 — Verify Ground Truth in the TMS (2 minutes)
Run (never log or commit the API key):
```bash
curl -s -H "Authorization: Bearer $TMS_API_KEY" \
  "https://d2fx6o52qv8n2b.cloudfront.net/v1/shipments/<AWB>" | jq '{status, next_attempt, timeline}'
```
Compare `next_attempt` and the last `REATTEMPT_SCHEDULED` timeline entry against the customer's request.

## Step 4 — Mitigate for the Customer (Immediate)
1. In `/ops`, click **Take Over** so automation stays silent.
2. Call or reply manually to confirm the correct IST date (today to +3, never Sunday) and slot (`morning`/`afternoon`/`evening`).
3. Update the TMS using a **fresh, unique `Idempotency-Key`** (e.g., `ops-fix-<awb>-<YYYYMMDD>-<slot>`):
   ```bash
   curl -X POST \
     -H "Authorization: Bearer $TMS_API_KEY" \
     -H "Idempotency-Key: ops-fix-<AWB>-<DATE>-<SLOT>" \
     -H "Content-Type: application/json" \
     -d '{"date":"<YYYY-MM-DD>","slot":"<morning|afternoon|evening>","note":"Ops correction"}' \
     "https://d2fx6o52qv8n2b.cloudfront.net/v1/shipments/<AWB>/reattempt"
   ```
4. Re-read `GET /v1/shipments/<AWB>` to verify the fix landed, then send a polite confirmation to the customer (unless `opted_out=true`).

## Step 5 — Root-Cause & Prevent Recurrence
- **Parser bug** (e.g., phrase order or Indic script boundary): add the anonymized paraphrase to `tests/test_adversarial.py`, fix `backend/parsers.py`, re-run `pytest` + `scripts/eval.py`.
- **Clock/timezone bug**: verify `backend/clock.py` IST offset (`UTC+05:30`) and add a weekday regression test in `tests/test_clock.py`.
- **Duplicate write**: verify `_CONV_LOCKS`, `uq_outbox_conv_action_payload`, and that `Idempotency-Key` was sent on every retry.
- **Unresolved `unknown` outbox row**: run **Sync TMS** in `/ops` (calls `reconcile_unknown_outbox`).

## Step 6 — Communicate to Ritu (Ops Head)
Share: (1) what happened in one sentence, (2) customer impact & fix status, (3) exact root cause from timeline/outbox, and (4) the regression test preventing recurrence.
