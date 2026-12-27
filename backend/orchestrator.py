"""Pure-decision state machine + transactional DB outbox orchestrator.

Key guarantees:
- Per-conversation async lock + unique DB constraints prevent double writes under concurrency.
- Outbox row with deterministic Idempotency-Key saved BEFORE every TMS write.
- Key is derived from (tenant_id, ndr_id, action, normalized_payload) and reused across retries/restarts.
- Never says "done" before the TMS confirms the write (or verification read proves it landed).
- Opted-out customers receive zero further outbound messages.
- Ops takeover keeps the agent completely silent until handed back.
- In-memory reminder schedule reloaded from DB at startup (friendly to Neon scale-to-zero).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import templates
from backend.clock import Clock, format_options_text, is_slot_available, valid_day_options
from backend.config import get_settings
from backend.llm import GeminiClassifier, estimate_cost_inr
from backend.models import (
    BrandConfig,
    Conversation,
    LLMUsage,
    Message,
    NDREvent,
    Tenant,
    TimelineEvent,
    TMSOutbox,
)
from backend.parsers import parse_date_and_slot, parse_message
from backend.tms_client import TMSClient

logger = logging.getLogger(__name__)

# Per-conversation locks to serialize concurrent messages (e.g., double-tap "Yes").
_CONV_LOCKS: dict[str, asyncio.Lock] = {}
CHANGE_REQUEST_RE = re.compile(
    r"(?i)(?:\b(?:change|different|update|modify|reschedule|switch|cancel|return|new\s+date|new\s+address)\b|"
    r"\b(?:badal\w*|naya\s+address|nayi\s+date|wapas)\b|बदल|नई\s+तारीख|नया\s+पता|वापस|रद्द|"
    r"மாற்ற|தேதி|முகவரி|திருப்பி)"
)


def _get_conv_lock(conv_id: str) -> asyncio.Lock:
    lock = _CONV_LOCKS.get(conv_id)
    if lock is None:
        lock = asyncio.Lock()
        _CONV_LOCKS[conv_id] = lock
    return lock


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_idempotency_key(tenant_id: str, ndr_id: str, action: str, payload: dict[str, Any]) -> tuple[str, str]:
    p_hash = canonical_payload_hash(payload)
    raw = f"{tenant_id}|{ndr_id}|{action}|{p_hash}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"ndr-{action}-{digest}", p_hash


def parse_iso_dt(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    s = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _initial_language(preferred: str | None, city: str) -> tuple[str, bool]:
    if preferred in ("en", "hi", "ta", "hinglish"):
        return preferred, True
    if city.strip().lower() in ("chennai", "coimbatore"):
        return "en", False
    return "en", False


def _add_timeline(
    db: Session,
    conv: Conversation,
    event_type: str,
    summary: str,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        TimelineEvent(
            tenant_id=conv.tenant_id,
            conversation_id=conv.id,
            awb=conv.awb,
            event_type=event_type,
            summary=summary[:250],
            details=details or {},
        )
    )


def _add_message(
    db: Session,
    conv: Conversation,
    direction: str,
    sender: str,
    text: str,
    *,
    meta: dict[str, Any] | None = None,
) -> Message:
    msg = Message(
        conversation_id=conv.id,
        direction=direction,
        sender=sender,
        text=text,
        language=conv.language,
        meta=meta or {},
    )
    db.add(msg)
    return msg


def _brand_config(db: Session, tenant_id: str, brand: str) -> BrandConfig | None:
    return db.execute(
        select(BrandConfig).where(BrandConfig.tenant_id == tenant_id, BrandConfig.brand == brand)
    ).scalar_one_or_none()


def upsert_ndr_event(
    db: Session,
    tenant_id: str,
    raw: dict[str, Any],
    *,
    source: str = "poll",
) -> tuple[NDREvent, bool]:
    """Deduplicated upsert of a TMS NDR event payload. Returns (event, created)."""
    ndr_id = str(raw["ndr_id"])
    existing = db.execute(
        select(NDREvent).where(NDREvent.tenant_id == tenant_id, NDREvent.ndr_id == ndr_id)
    ).scalar_one_or_none()
    if existing:
        return existing, False

    cust = raw.get("customer") or {}
    addr = raw.get("address") or {}
    ev = NDREvent(
        tenant_id=tenant_id,
        ndr_id=ndr_id,
        awb=str(raw["awb"]),
        brand=str(raw.get("brand") or "Unknown"),
        reason_code=str(raw.get("reason_code") or "CUSTOMER_NOT_REACHABLE"),
        courier_remark=str(raw.get("courier_remark") or ""),
        attempt_no=int(raw.get("attempt_no") or 1),
        attempted_at=parse_iso_dt(raw.get("attempted_at")),
        payment_mode=str(raw.get("payment_mode") or "COD"),
        cod_amount=int(raw.get("cod_amount") or 0),
        customer_name=str(cust.get("name") or ""),
        customer_phone=str(cust.get("phone") or ""),
        preferred_language=cust.get("preferred_language"),
        address_line1=str(addr.get("line1") or ""),
        address_city=str(addr.get("city") or ""),
        address_pincode=str(addr.get("pincode") or ""),
        items=list(raw.get("items") or []),
        source=source,
        shipment_status="NDR",
    )
    db.add(ev)
    try:
        db.commit()
        db.refresh(ev)
        return ev, True
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            select(NDREvent).where(NDREvent.tenant_id == tenant_id, NDREvent.ndr_id == ndr_id)
        ).scalar_one()
        return existing, False


def get_or_create_conversation(
    db: Session,
    ndr: NDREvent,
    *,
    clock: Clock,
    is_eval: bool = False,
    tms_key_override: str | None = None,
    send_opening: bool = True,
    reminder_delay_minutes: int = 45,
) -> tuple[Conversation, list[str]]:
    """Create a conversation for an NDR event (idempotent per tenant+awb) and emit opening."""
    existing = db.execute(
        select(Conversation).where(Conversation.tenant_id == ndr.tenant_id, Conversation.awb == ndr.awb)
    ).scalar_one_or_none()
    if existing:
        if tms_key_override:
            existing.tms_key_override_enc = get_settings().encrypt_secret(tms_key_override)
            db.commit()
        if not existing.messages and send_opening and not existing.opted_out:
            return existing, _emit_opening(db, existing, ndr, clock, reminder_delay_minutes)
        return existing, []

    lang, locked = _initial_language(ndr.preferred_language, ndr.address_city)
    conv = Conversation(
        id="conv_" + secrets.token_hex(8),
        tenant_id=ndr.tenant_id,
        ndr_event_id=ndr.id,
        awb=ndr.awb,
        chat_token=secrets.token_urlsafe(24),
        tms_key_override_enc=get_settings().encrypt_secret(tms_key_override) if tms_key_override else None,
        is_eval=is_eval,
        state="OPEN",
        status="active",
        language=lang,
        language_locked=locked,
        pending_payload={},
    )
    db.add(conv)
    try:
        db.commit()
        db.refresh(conv)
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            select(Conversation).where(Conversation.tenant_id == ndr.tenant_id, Conversation.awb == ndr.awb)
        ).scalar_one()
        return existing, []

    _add_timeline(
        db,
        conv,
        "NDR_RECEIVED",
        f"NDR received ({ndr.reason_code}, attempt #{ndr.attempt_no}, source={ndr.source})",
        {"ndr_id": ndr.ndr_id, "brand": ndr.brand, "reason_code": ndr.reason_code},
    )
    db.commit()

    if send_opening:
        return conv, _emit_opening(db, conv, ndr, clock, reminder_delay_minutes)
    return conv, []


def _emit_opening(
    db: Session,
    conv: Conversation,
    ndr: NDREvent,
    clock: Clock,
    reminder_delay_minutes: int,
) -> list[str]:
    cfg = _brand_config(db, conv.tenant_id, ndr.brand)
    tone = cfg.tone if cfg else "warm"
    text = templates.opening_message(
        lang=conv.language,
        preferred_language=ndr.preferred_language,
        brand=ndr.brand,
        awb=ndr.awb,
        reason_code=ndr.reason_code,
        cod_amount=ndr.cod_amount,
        city=ndr.address_city,
        tone=tone,
    )
    now = clock.now_utc()
    conv.first_contact_at = now
    conv.next_reminder_at = now + timedelta(minutes=reminder_delay_minutes)
    _add_message(db, conv, "outbound", "agent", text, meta={"kind": "opening"})
    _add_timeline(db, conv, "OUTREACH_SENT", f"Opening message sent ({conv.language if ndr.preferred_language else 'bilingual'})")
    db.commit()
    return [text]


class Orchestrator:
    """Coordinates parsing, optional Gemini fallback, state machine, outbox, and TMS writes."""

    def __init__(self, clock: Clock | None = None, classifier: GeminiClassifier | None = None) -> None:
        self.clock = clock or Clock()
        self.classifier = classifier or GeminiClassifier()

    def _build_tms_client(
        self,
        db: Session,
        conv: Conversation,
        transport=None,
        rate_per_minute: float | None = None,
    ) -> TMSClient:
        settings = get_settings()
        api_key = ""
        if conv.tms_key_override_enc:
            api_key = settings.decrypt_secret(conv.tms_key_override_enc)
        else:
            tenant = db.get(Tenant, conv.tenant_id)
            if tenant:
                api_key = settings.decrypt_secret(tenant.tms_api_key_enc)
        rpm = rate_per_minute if rate_per_minute is not None else 26.0
        return TMSClient(settings.tms_base_url, api_key, transport=transport, rate_per_minute=rpm)

    async def handle_customer_message(
        self,
        db: Session,
        conv_id: str,
        raw_text: str,
        *,
        tms_client: TMSClient | None = None,
        allow_llm: bool = True,
    ) -> list[str]:
        """Process a single customer message synchronously through state machine & TMS write-back."""
        lock = _get_conv_lock(conv_id)
        async with lock:
            return await self._process_locked(db, conv_id, raw_text, tms_client=tms_client, allow_llm=allow_llm)

    async def _process_locked(
        self,
        db: Session,
        conv_id: str,
        raw_text: str,
        *,
        tms_client: TMSClient | None = None,
        allow_llm: bool = True,
    ) -> list[str]:
        conv = db.get(Conversation, conv_id)
        if not conv:
            return []
        ndr = db.get(NDREvent, conv.ndr_event_id)
        if not ndr:
            return []

        cleaned = (raw_text or "").strip()[:1000]
        # Record inbound customer message first (even if opted out, for audit trail).
        _add_message(db, conv, "inbound", "customer", cleaned)
        conv.next_reminder_at = None  # customer replied; cancel pending reminder
        db.commit()

        # Hard legal silence rule: opted-out customers NEVER receive another message.
        if conv.opted_out or conv.status == "opted_out":
            _add_timeline(db, conv, "IGNORED_OPTED_OUT", "Customer already opted out; stayed silent")
            db.commit()
            return []

        # Ops takeover keeps the automated agent completely silent.
        if conv.taken_over:
            _add_timeline(db, conv, "HELD_FOR_OPS", "Conversation taken over by ops; agent silent")
            db.commit()
            return []

        # Closed politely: stay silent unless customer explicitly sends STOP.
        awaiting_pin = bool(conv.pending_payload.get("awaiting_pincode"))
        parsed = parse_message(
            cleaned,
            self.clock,
            state=conv.state,
            pending_action=conv.pending_action,
            awaiting_pincode_only=awaiting_pin,
        )

        # Follow customer language (bare ok/number/STOP does not change it).
        if parsed.language and parsed.intent != "opt_out":
            conv.language = parsed.language
            conv.language_locked = True

        # Closed politely only acts on opt_out.
        if conv.status == "closed_politely" and parsed.intent != "opt_out":
            _add_timeline(db, conv, "IGNORED_CLOSED", "Conversation previously closed politely")
            db.commit()
            return []

        # Already resolved or RTO confirmed: only act on opt_out.
        if conv.state in ("RESOLVED", "RTO_CONFIRMED", "PENDING_WRITE") and parsed.intent != "opt_out":
            if conv.state == "PENDING_WRITE":
                msg = templates.write_pending_message(conv.language)
                _add_message(db, conv, "outbound", "agent", msg)
                db.commit()
                return [msg]
            if parsed.intent in {"reattempt", "address_update", "prepaid", "rto"} or CHANGE_REQUEST_RE.search(cleaned):
                conv.needs_attention = True
                _add_timeline(db, conv, "CHANGE_REQUEST_AFTER_CONFIRMATION", "Customer requested a change after the outcome was confirmed")
                msg = templates.ops_followup_message(conv.language)
                _add_message(db, conv, "outbound", "agent", msg, meta={"kind": "ops_handoff"})
                db.commit()
                return [msg]
            _add_timeline(db, conv, "IGNORED_FINAL", f"Conversation already in state {conv.state}")
            db.commit()
            return []

        # Optional Gemini fallback ONLY when deterministic parsers were unsure.
        if not parsed.confident and allow_llm and not parsed.address.has_address_signal:
            llm_res, in_tok, out_tok, llm_status = await self.classifier.classify(
                cleaned,
                customer_name=ndr.customer_name,
                phone=ndr.customer_phone,
                address_line1=ndr.address_line1,
                pincode=ndr.address_pincode,
            )
            if llm_status != "skipped":
                db.add(
                    LLMUsage(
                        tenant_id=conv.tenant_id,
                        conversation_id=conv.id,
                        model=get_settings().gemini_model,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cost_inr=estimate_cost_inr(in_tok, out_tok),
                        status=llm_status,
                    )
                )
                db.commit()
            if llm_res and llm_res.confidence >= 0.55:
                if llm_res.language and not conv.language_locked:
                    conv.language = llm_res.language
                parsed.intent = llm_res.intent
                if llm_res.day_phrase and parsed.target_date is None:
                    doff, tdate, sl = parse_date_and_slot(llm_res.day_phrase, self.clock)
                    parsed.day_offset = doff
                    parsed.target_date = tdate
                    if not parsed.slot:
                        parsed.slot = sl
                if llm_res.slot and not parsed.slot:
                    parsed.slot = llm_res.slot
                _add_timeline(
                    db,
                    conv,
                    "LLM_CLASSIFIED",
                    f"Fallback LLM classified intent={parsed.intent} (conf={llm_res.confidence:.2f})",
                    {"tokens_in": in_tok, "tokens_out": out_tok, "status": llm_status},
                )
                db.commit()

        # Check brand allowed actions (bonus config support)
        cfg = _brand_config(db, conv.tenant_id, ndr.brand)
        allowed_actions = set(cfg.allowed_actions) if cfg else {"reattempt", "address_update", "prepaid", "rto"}

        client = tms_client or self._build_tms_client(db, conv)
        replies: list[str] = []

        # ----- STATE MACHINE TRANSITIONS -----
        intent = parsed.intent

        # 1. OPT-OUT (immediate TMS write + silence forever)
        if intent == "opt_out":
            conv.opted_out = True
            conv.status = "opted_out"
            conv.state = "OPTED_OUT"
            conv.pending_action = None
            conv.pending_payload = {}
            conv.last_outcome = "opt_out"
            conv.resolved_at = self.clock.now_utc()
            db.commit()
            _add_timeline(db, conv, "DECISION", "Intent opt_out → immediate TMS opt-out")
            write_status, _, err = await self._execute_outbox_write(
                db, conv, ndr, client, action="opt-out", endpoint=f"/v1/shipments/{ndr.awb}/opt-out", payload={}
            )
            if write_status != "confirmed":
                conv.needs_attention = True
                _add_timeline(db, conv, "OPT_OUT_WRITE_PENDING", f"Opt-out TMS write {write_status}: {err or ''}")
            reply = templates.opt_out_confirmed(conv.language)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "opt_out"})
            db.commit()
            return [reply]

        # 2. ABUSE → close politely, no RTO, no opt-out, no write-back
        if intent == "close_politely":
            conv.status = "closed_politely"
            conv.state = "CLOSED_POLITELY"
            conv.last_outcome = "close_politely"
            conv.pending_action = None
            conv.pending_payload = {}
            conv.resolved_at = self.clock.now_utc()
            _add_timeline(db, conv, "DECISION", "Abusive message without STOP → close_politely (no write-back)")
            reply = templates.close_politely_reply(conv.language)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "close_politely"})
            db.commit()
            return [reply]

        # 3. DISCOUNT / REFUND DEMAND → promise nothing, offer reattempt or RTO
        if intent == "no_promise":
            conv.last_outcome = "no_promise"
            _add_timeline(db, conv, "DECISION", "Discount/refund demand → no_promise (no write-back)")
            reply = templates.no_promise_reply(conv.language)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "no_promise"})
            db.commit()
            return [reply]

        # 4. CONFIRM YES → commit the pending action to TMS via outbox!
        if intent == "confirm_yes" and conv.state == "AWAIT_CONFIRM" and conv.pending_action:
            return await self._commit_pending_action(db, conv, ndr, client)

        # 5. CONFIRM NO → clear pending action & ask what they prefer
        if intent == "confirm_no" and conv.state == "AWAIT_CONFIRM":
            conv.state = "OPEN"
            conv.pending_action = None
            conv.pending_payload = {}
            _add_timeline(db, conv, "DECISION", "Customer rejected confirmation read-back")
            reply = templates.cancelled_confirm_message(conv.language)
            _add_message(db, conv, "outbound", "agent", reply)
            db.commit()
            return [reply]

        # 6. PREPAID SWITCH
        if intent == "prepaid":
            if "prepaid" not in allowed_actions:
                conv.needs_attention = True
                conv.status = "needs_attention"
                reply = templates.write_failed_message(conv.language)
                _add_message(db, conv, "outbound", "agent", reply)
                db.commit()
                return [reply]
            conv.pending_action = "prepaid"
            conv.pending_payload = {"mode": "prepaid"}
            conv.state = "AWAIT_CONFIRM"
            _add_timeline(db, conv, "DECISION", "Intent prepaid → read-back confirmation")
            reply = templates.confirm_prepaid(conv.language, ndr.cod_amount)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "confirm"})
            db.commit()
            return [reply]

        # 7. ADDRESS UPDATE (local parse + TMS pincode check!)
        if intent == "address_update":
            if "address_update" not in allowed_actions:
                conv.needs_attention = True
                conv.status = "needs_attention"
                reply = templates.write_failed_message(conv.language)
                _add_message(db, conv, "outbound", "agent", reply)
                db.commit()
                return [reply]
            return await self._handle_address_step(db, conv, ndr, parsed.address, client)

        # 8. REATTEMPT (date & slot validation with IST clock & no Sundays)
        if intent == "reattempt":
            return self._handle_reattempt_step(
                db, conv, parsed.target_date, parsed.slot, clear_existing=parsed.date_negated
            )

        # 9. RTO ("not ordered" / "don't want it") → confirm once, no arguing
        if intent == "rto":
            conv.pending_action = "rto"
            conv.pending_payload = {"reason": "Customer refused / not ordered"}
            conv.state = "AWAIT_CONFIRM"
            _add_timeline(db, conv, "DECISION", "Intent rto → confirm once without arguing")
            reply = templates.confirm_rto(conv.language)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "confirm"})
            db.commit()
            return [reply]

        # 10. REDIRECT / APOLOGY / UNKNOWN → stay on the exact same step!
        conv.last_outcome = conv.last_outcome or "redirect"
        _add_timeline(db, conv, "DECISION", f"Off-topic / redirect ({'apology' if parsed.is_apology_only else intent}); staying in state {conv.state}")
        reply = templates.redirect_reply(conv.language)
        _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "redirect"})
        db.commit()
        replies.append(reply)
        return replies

    def _handle_reattempt_step(
        self,
        db: Session,
        conv: Conversation,
        target_date: date | None,
        slot: str | None,
        *,
        clear_existing: bool = False,
    ) -> list[str]:
        payload = (
            {}
            if clear_existing
            else dict(conv.pending_payload or {}) if conv.pending_action == "reattempt" else {}
        )
        if target_date is not None:
            payload["date"] = target_date.isoformat()
        if slot is not None:
            payload["slot"] = slot

        conv.pending_action = "reattempt"
        conv.pending_payload = payload

        options = valid_day_options(self.clock)
        opts_txt = format_options_text(options, conv.language)

        saved_date = date.fromisoformat(payload["date"]) if payload.get("date") else None
        saved_slot = payload.get("slot")

        # Validate date even before slot is provided (e.g. Sunday trap!).
        if saved_date is not None:
            probe_slot = saved_slot or "evening"
            ok, reason = is_slot_available(saved_date, probe_slot, self.clock)
            if not ok and reason in ("sunday", "past_date", "too_far"):
                payload.pop("date", None)
                conv.pending_payload = payload
                conv.state = "AWAIT_DETAILS"
                _add_timeline(db, conv, "DATE_REJECTED", f"Rejected date {saved_date.isoformat()} ({reason})")
                reply = templates.invalid_date_message(conv.language, reason, opts_txt)
                _add_message(db, conv, "outbound", "agent", reply)
                db.commit()
                return [reply]
            if saved_slot is not None and not ok:
                payload.pop("slot", None)
                conv.pending_payload = payload
                conv.state = "AWAIT_DETAILS"
                _add_timeline(db, conv, "SLOT_REJECTED", f"Rejected slot {saved_slot} on {saved_date.isoformat()} ({reason})")
                reply = templates.invalid_date_message(conv.language, reason or "slot_over", opts_txt)
                _add_message(db, conv, "outbound", "agent", reply)
                db.commit()
                return [reply]

        if not saved_date and not saved_slot:
            conv.state = "AWAIT_DETAILS"
            reply = templates.ask_reattempt_details(conv.language, opts_txt)
            _add_message(db, conv, "outbound", "agent", reply)
            db.commit()
            return [reply]

        if saved_date and not saved_slot:
            conv.state = "AWAIT_DETAILS"
            matching = next((o for o in options if o.date_iso == saved_date.isoformat()), None)
            slots_txt = "/".join(matching.slots) if matching else "morning/afternoon/evening"
            reply = templates.ask_slot_only(conv.language, saved_date.isoformat(), slots_txt)
            _add_message(db, conv, "outbound", "agent", reply)
            db.commit()
            return [reply]

        if saved_slot and not saved_date:
            conv.state = "AWAIT_DETAILS"
            reply = templates.ask_date_only(conv.language, saved_slot, opts_txt)
            _add_message(db, conv, "outbound", "agent", reply)
            db.commit()
            return [reply]

        assert saved_date is not None and saved_slot is not None
        conv.state = "AWAIT_CONFIRM"
        _add_timeline(
            db,
            conv,
            "DECISION",
            f"Prepared reattempt read-back: {saved_date.isoformat()} {saved_slot}",
            {"date": saved_date.isoformat(), "slot": saved_slot},
        )
        reply = templates.confirm_reattempt(conv.language, saved_date.isoformat(), saved_date.strftime("%a"), saved_slot)
        _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "confirm"})
        db.commit()
        return [reply]

    async def _handle_address_step(
        self,
        db: Session,
        conv: Conversation,
        ndr: NDREvent,
        parsed_addr,
        client: TMSClient,
    ) -> list[str]:
        payload = dict(conv.pending_payload or {}) if conv.pending_action == "address_update" else {}
        if parsed_addr.line1:
            payload["line1"] = parsed_addr.line1
        if parsed_addr.landmark:
            payload["landmark"] = parsed_addr.landmark
        payload["city"] = ndr.address_city  # ALWAYS keep existing city!
        conv.pending_action = "address_update"

        # If customer supplied an invalid (e.g. 5-digit) pincode, reject it while keeping line1 & landmark!
        if parsed_addr.invalid_pincode and not parsed_addr.pincode:
            payload["awaiting_pincode"] = True
            payload.pop("pincode", None)
            conv.pending_payload = payload
            conv.state = "AWAIT_DETAILS"
            _add_timeline(
                db,
                conv,
                "PINCODE_REJECTED",
                f"Rejected invalid pincode format: {parsed_addr.invalid_pincode}",
                {"rejected": parsed_addr.invalid_pincode},
            )
            reply = templates.invalid_pincode_message(conv.language, parsed_addr.invalid_pincode, unserviceable=False)
            _add_message(db, conv, "outbound", "agent", reply, meta={"rejected_pincode": parsed_addr.invalid_pincode})
            db.commit()
            return [reply]

        # If a 6-digit pincode was provided, verify serviceability via TMS endpoint!
        if parsed_addr.pincode:
            pin = parsed_addr.pincode
            try:
                pin_resp = await client.check_pincode(pin, interactive=True)
                valid = bool(pin_resp.get("valid", True))
                serviceable = bool(pin_resp.get("serviceable", False))
            except Exception as exc:
                logger.warning("Pincode check error for %s: %s", pin, type(exc).__name__)
                conv.pending_payload = payload
                conv.needs_attention = True
                _add_timeline(db, conv, "PINCODE_CHECK_ERROR", f"TMS pincode check failed for {pin}")
                reply = templates.write_failed_message(conv.language)
                _add_message(db, conv, "outbound", "agent", reply)
                db.commit()
                return [reply]

            if not valid or not serviceable:
                payload["awaiting_pincode"] = True
                payload.pop("pincode", None)
                conv.pending_payload = payload
                conv.state = "AWAIT_DETAILS"
                _add_timeline(
                    db,
                    conv,
                    "PINCODE_REJECTED",
                    f"Rejected pincode {pin} (valid={valid}, serviceable={serviceable})",
                    {"rejected": pin, "valid": valid, "serviceable": serviceable},
                )
                reply = templates.invalid_pincode_message(conv.language, pin, unserviceable=(valid and not serviceable))
                _add_message(db, conv, "outbound", "agent", reply, meta={"rejected_pincode": pin})
                db.commit()
                return [reply]

            payload["pincode"] = pin
            payload.pop("awaiting_pincode", None)

        conv.pending_payload = payload
        missing = [k for k in ("line1", "landmark", "pincode") if not payload.get(k)]
        if missing:
            conv.state = "AWAIT_DETAILS"
            if missing == ["pincode"]:
                payload["awaiting_pincode"] = True
                conv.pending_payload = payload
            reply = templates.ask_address_missing(conv.language, missing)
            _add_message(db, conv, "outbound", "agent", reply)
            db.commit()
            return [reply]

        conv.state = "AWAIT_CONFIRM"
        _add_timeline(
            db,
            conv,
            "DECISION",
            f"Prepared address read-back (pincode={payload['pincode']})",
            {"pincode": payload["pincode"], "city": payload["city"]},
        )
        reply = templates.confirm_address(
            conv.language, payload["line1"], payload["landmark"], payload["city"], payload["pincode"]
        )
        _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "confirm"})
        db.commit()
        return [reply]

    async def _commit_pending_action(
        self,
        db: Session,
        conv: Conversation,
        ndr: NDREvent,
        client: TMSClient,
    ) -> list[str]:
        p_action = conv.pending_action
        p_data = dict(conv.pending_payload or {})

        if p_action == "reattempt":
            tms_action = "reattempt"
            endpoint = f"/v1/shipments/{ndr.awb}/reattempt"
            tms_payload = {
                "date": p_data["date"],
                "slot": p_data["slot"],
                "note": "Customer confirmed via NDR chat",
            }
            outcome_name = "reattempt"
            final_state = "RESOLVED"
            final_status = "resolved"
        elif p_action == "address_update":
            tms_action = "address"
            endpoint = f"/v1/shipments/{ndr.awb}/address"
            tms_payload = {
                "line1": p_data["line1"],
                "landmark": p_data["landmark"],
                "city": p_data.get("city") or ndr.address_city,
                "pincode": p_data["pincode"],
            }
            outcome_name = "address_update"
            final_state = "RESOLVED"
            final_status = "resolved"
        elif p_action == "prepaid":
            tms_action = "payment-mode"
            endpoint = f"/v1/shipments/{ndr.awb}/payment-mode"
            tms_payload = {"mode": "prepaid"}
            outcome_name = "prepaid"
            final_state = "RESOLVED"
            final_status = "resolved"
        elif p_action == "rto":
            tms_action = "rto"
            endpoint = f"/v1/shipments/{ndr.awb}/rto"
            tms_payload = {"reason": p_data.get("reason") or "Customer refused / not ordered"}
            outcome_name = "rto"
            final_state = "RTO_CONFIRMED"
            final_status = "rto"
        else:
            return []

        write_status, resp, err = await self._execute_outbox_write(
            db, conv, ndr, client, action=tms_action, endpoint=endpoint, payload=tms_payload
        )

        if write_status == "confirmed":
            conv.state = final_state
            conv.status = final_status
            conv.last_outcome = outcome_name
            conv.pending_action = None
            conv.pending_payload = {}
            conv.needs_attention = False
            conv.resolved_at = self.clock.now_utc()
            if tms_action == "payment-mode" and resp:
                conv.payment_link = resp.get("payment_link")
            if resp and resp.get("status"):
                ndr.shipment_status = str(resp["status"])

            if outcome_name == "reattempt":
                reply = templates.reattempt_confirmed(conv.language, tms_payload["date"], tms_payload["slot"])
            elif outcome_name == "address_update":
                reply = templates.address_confirmed(conv.language, tms_payload["line1"], tms_payload["pincode"])
            elif outcome_name == "prepaid":
                reply = templates.prepaid_confirmed(conv.language, conv.payment_link)
            else:
                reply = templates.rto_confirmed(conv.language)

            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "confirmed", "action": outcome_name})
            db.commit()
            return [reply]

        if write_status == "unknown":
            # NEVER say "done" when write outcome is unknown!
            conv.state = "PENDING_WRITE"
            conv.status = "needs_attention"
            conv.needs_attention = True
            _add_timeline(db, conv, "WRITE_UNKNOWN", f"TMS write {tms_action} outcome unknown; queued for reconcile")
            reply = templates.write_pending_message(conv.language)
            _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "pending"})
            db.commit()
            return [reply]

        # Deterministic failure (4xx)
        conv.state = "HANDED_TO_OPS"
        conv.status = "needs_attention"
        conv.needs_attention = True
        _add_timeline(db, conv, "WRITE_FAILED", f"TMS write {tms_action} failed: {err or 'error'}")
        reply = templates.write_failed_message(conv.language)
        _add_message(db, conv, "outbound", "agent", reply, meta={"kind": "failed"})
        db.commit()
        return [reply]

    async def _execute_outbox_write(
        self,
        db: Session,
        conv: Conversation,
        ndr: NDREvent,
        client: TMSClient,
        *,
        action: str,
        endpoint: str,
        payload: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None, str | None]:
        """Save outbox row with deterministic Idempotency-Key BEFORE calling TMS."""
        idem_key, p_hash = build_idempotency_key(conv.tenant_id, ndr.ndr_id, action, payload)

        outbox = db.execute(
            select(TMSOutbox).where(TMSOutbox.idempotency_key == idem_key)
        ).scalar_one_or_none()
        if outbox is None:
            outbox = TMSOutbox(
                tenant_id=conv.tenant_id,
                conversation_id=conv.id,
                ndr_id=ndr.ndr_id,
                awb=ndr.awb,
                action=action,
                endpoint=endpoint,
                payload=payload,
                payload_hash=p_hash,
                idempotency_key=idem_key,
                status="pending",
                attempts=0,
            )
            db.add(outbox)
            try:
                db.commit()
                db.refresh(outbox)
            except IntegrityError:
                db.rollback()
                outbox = db.execute(
                    select(TMSOutbox).where(TMSOutbox.idempotency_key == idem_key)
                ).scalar_one()

        if outbox.status == "confirmed":
            return "confirmed", outbox.response_snapshot, None

        outbox.attempts += 1
        db.commit()
        _add_timeline(
            db,
            conv,
            "TMS_WRITE_ATTEMPT",
            f"Calling {endpoint} (attempt #{outbox.attempts})",
            {"action": action, "idempotency_key": idem_key[:20] + "..."},
        )
        db.commit()

        write_status, resp, err = await client.execute_write_with_verify(
            awb=ndr.awb,
            action=action,
            endpoint=endpoint,
            payload=payload,
            idempotency_key=idem_key,
            interactive=True,
        )
        outbox.status = write_status
        outbox.last_error = err[:250] if err else None
        if resp:
            outbox.response_snapshot = resp
        _add_timeline(
            db,
            conv,
            f"TMS_WRITE_{write_status.upper()}",
            f"TMS write {action} -> {write_status}",
            {"action": action, "error": err[:120] if err else None},
        )
        db.commit()
        return write_status, resp, err

    def send_reminder_or_handoff(self, db: Session, conv_id: str) -> str | None:
        """Exactly ONE reminder, then hand to ops. Never messages opted-out or taken-over convs."""
        conv = db.get(Conversation, conv_id)
        if not conv or conv.opted_out or conv.taken_over:
            return None
        if conv.state not in ("OPEN", "AWAIT_DETAILS", "AWAIT_CONFIRM"):
            return None
        ndr = db.get(NDREvent, conv.ndr_event_id)
        if not ndr:
            return None

        if conv.reminder_count == 0:
            conv.reminder_count = 1
            conv.next_reminder_at = self.clock.now_utc() + timedelta(minutes=60)
            msg = templates.reminder_message(conv.language, ndr.brand, ndr.awb)
            _add_message(db, conv, "outbound", "agent", msg, meta={"kind": "reminder"})
            _add_timeline(db, conv, "REMINDER_SENT", "Sent single reminder (no reply yet)")
            db.commit()
            return msg

        conv.state = "HANDED_TO_OPS"
        conv.status = "handed_to_ops"
        conv.needs_attention = True
        conv.last_outcome = "no_reply"
        conv.next_reminder_at = None
        _add_timeline(db, conv, "HANDED_TO_OPS", "No reply after 1 reminder → handed to ops desk")
        db.commit()
        return None
