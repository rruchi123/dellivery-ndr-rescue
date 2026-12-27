"""FastAPI application entrypoint for Dellivery NDR Rescue.

Serves:
- GET /health (NEVER touches DB — safe for Render uptime monitor + Neon scale-to-zero)
- Eval hooks (EXACT contract when ENABLE_EVAL_HOOKS=true):
    POST /api/eval/conversations
    POST /api/eval/conversations/{id}/messages
- Public chat API (/api/chat/{token})
- Secret webhook receiver (/api/webhooks/tms/{secret})
- Ops Console API (/api/ops/*, cookie/bearer authenticated, tenant-isolated)
- Built React SPA static assets from frontend/dist (single service / single Dockerfile)
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import statistics
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.auth import (
    COOKIE_NAME,
    create_session_token,
    get_current_ops_user,
    verify_password,
)
from backend.clock import Clock
from backend.config import get_settings
from backend.db import get_db, get_session_factory, init_db
from backend.models import (
    BrandConfig,
    Conversation,
    LLMUsage,
    Message,
    NDREvent,
    OpsUser,
    Tenant,
    TimelineEvent,
    TMSOutbox,
)
from backend.orchestrator import (
    Orchestrator,
    get_or_create_conversation,
    upsert_ndr_event,
)
from backend.privacy import configure_logging
from backend.seed import DEFAULT_TENANT_ID, ensure_seed_data
from backend.sync import (
    ReminderScheduler,
    background_loop,
    reconcile_unknown_outbox,
    sync_open_ndrs_for_tenant,
)
from backend.tms_client import TMSClient, TMSError

configure_logging()
logger = logging.getLogger(__name__)

# Global app state (clock & transport can be overridden cleanly by tests)
_clock = Clock()
_orchestrator = Orchestrator(clock=_clock)
_scheduler = ReminderScheduler(_orchestrator)
_tms_transport_override = None


def set_test_overrides(*, clock: Clock | None = None, tms_transport=None) -> None:
    global _clock, _orchestrator, _scheduler, _tms_transport_override
    if clock is not None:
        _clock = clock
        _orchestrator = Orchestrator(clock=_clock)
        _scheduler = ReminderScheduler(_orchestrator)
    _tms_transport_override = tms_transport


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    factory = get_session_factory()
    with factory() as db:
        ensure_seed_data(db)
        reloaded = _scheduler.reload_from_db(db)
        logger.info("Startup complete; reloaded %d pending reminders into memory", reloaded)

    if settings.app_base_url.lower().startswith("https://"):
        webhook_url = f"{settings.app_base_url}/api/webhooks/tms/{settings.webhook_secret}"
        try:
            await TMSClient(settings.tms_base_url, settings.tms_api_key).register_webhook(webhook_url)
        except Exception as exc:
            logger.warning("TMS webhook registration failed: %s", type(exc).__name__)

    bg_task = None
    if settings.enable_background_sync and settings.tms_api_key:
        bg_task = asyncio.create_task(background_loop(_orchestrator, _scheduler))
    try:
        yield
    finally:
        _scheduler.cancel_all()
        if bg_task:
            bg_task.cancel()


app = FastAPI(title="Dellivery NDR Rescue", version="1.0.0", lifespan=lifespan)

# No request body logging anywhere — keeps customer phone/address & API keys out of logs.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------- HEALTH (NO DB TOUCH!) --------------------
@app.get("/health")
async def health():
    return {"status": "ok"}


# -------------------- PYDANTIC SCHEMAS --------------------
class EvalCreateConvIn(BaseModel):
    awb: str = Field(min_length=3, max_length=64)
    tms_api_key: str = Field(min_length=3, max_length=256)


class EvalMessageIn(BaseModel):
    text: str = Field(min_length=0, max_length=1500)


class ChatMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=160)


class OpsReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class DemoCreateIn(BaseModel):
    reason_code: str = Field(default="CUSTOMER_NOT_REACHABLE")
    language: str | None = Field(default="en")
    customer_name: str = Field(default="Demo Customer", max_length=80)


class BrandConfigIn(BaseModel):
    tone: str = Field(pattern="^(warm|formal|concise)$")
    allowed_actions: list[str]
    languages: list[str]


# -------------------- EVAL HOOKS (EXACT CONTRACT) --------------------
def _require_eval_enabled() -> None:
    if not get_settings().enable_eval_hooks:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eval hooks disabled")


def _get_or_create_eval_tenant(db: Session, tms_api_key: str) -> Tenant:
    settings = get_settings()
    key_hash = hashlib.sha256(tms_api_key.encode("utf-8")).hexdigest()
    tenant_id = f"eval_{key_hash[:16]}"
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        tenant = Tenant(
            id=tenant_id,
            name=f"Eval Tenant {key_hash[:8]}",
            tms_api_key_enc=settings.encrypt_secret(tms_api_key),
            tms_api_key_hash=key_hash,
            is_eval_tenant=True,
        )
        db.add(tenant)
        db.commit()
        db.refresh(tenant)
    return tenant


@app.post("/api/eval/conversations")
async def eval_create_conversation(body: EvalCreateConvIn, db: Session = Depends(get_db)):
    _require_eval_enabled()
    settings = get_settings()
    tenant = _get_or_create_eval_tenant(db, body.tms_api_key)

    # Check if we already have this NDR locally (saves TMS calls!).
    existing_ndr = db.execute(
        select(NDREvent).where(NDREvent.tenant_id == tenant.id, NDREvent.awb == body.awb)
    ).scalar_one_or_none()
    if existing_ndr is None:
        client = TMSClient(
            settings.tms_base_url,
            body.tms_api_key,
            transport=_tms_transport_override,
            rate_per_minute=2000.0 if _tms_transport_override else 26.0,
        )
        try:
            raw_ndr = await client.get_ndr_by_awb(body.awb, interactive=True)
        except TMSError as exc:
            raise HTTPException(status_code=502, detail=f"Failed to read NDR from TMS: {exc}") from exc
        if not raw_ndr:
            raise HTTPException(status_code=404, detail="NDR not found for AWB")
        existing_ndr, _ = upsert_ndr_event(db, tenant.id, raw_ndr, source="eval")

    conv, opening_msgs = get_or_create_conversation(
        db,
        existing_ndr,
        clock=_clock,
        is_eval=True,
        tms_key_override=body.tms_api_key,
        send_opening=True,
    )
    if conv.opted_out:
        return {"conversation_id": conv.id, "messages": []}

    # If conversation already existed before this call, return the opening message list cleanly.
    if not opening_msgs:
        opening_msgs = [m.text for m in conv.messages if m.direction == "outbound"][:1]
    return {"conversation_id": conv.id, "messages": [{"text": t} for t in opening_msgs]}


@app.post("/api/eval/conversations/{conv_id}/messages")
async def eval_send_message(conv_id: str, body: EvalMessageIn, db: Session = Depends(get_db)):
    _require_eval_enabled()
    conv = db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if conv.opted_out or conv.status == "opted_out":
        # Opted-out customer: record inbound for audit if desired, return empty messages list!
        await _orchestrator.handle_customer_message(db, conv_id, body.text, allow_llm=False)
        return {"messages": []}

    settings = get_settings()
    client = None
    if conv.tms_key_override_enc:
        key = settings.decrypt_secret(conv.tms_key_override_enc)
        client = TMSClient(
            settings.tms_base_url,
            key,
            transport=_tms_transport_override,
            rate_per_minute=2000.0 if _tms_transport_override else 26.0,
        )

    replies = await _orchestrator.handle_customer_message(
        db, conv_id, body.text, tms_client=client, allow_llm=True
    )
    return {"messages": [{"text": t} for t in replies]}


# -------------------- TMS WEBHOOK (SECRET URL, DEDUPLICATED) --------------------
@app.post("/api/webhooks/tms/{secret}")
async def tms_webhook(secret: str, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    if not hmac.compare_digest(secret, settings.webhook_secret):
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # Support both {"event": "ndr.created", "data": {...}} and raw NDR object
    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict) or not data.get("ndr_id") or not data.get("awb"):
        return {"ok": True, "ignored": True}

    tenant = ensure_seed_data(db)
    ev, created = upsert_ndr_event(db, tenant.id, data, source="webhook")
    conv, msgs = get_or_create_conversation(db, ev, clock=_clock, send_opening=True)
    if msgs and conv.next_reminder_at:
        _scheduler.schedule(conv.id, conv.next_reminder_at)
    return {"ok": True, "created": created, "conversation_id": conv.id}


# -------------------- PUBLIC CHAT (/chat/:token) --------------------
def _serialize_chat(db: Session, conv: Conversation) -> dict[str, Any]:
    ndr = db.get(NDREvent, conv.ndr_event_id)
    return {
        "conversation_id": conv.id,
        "awb": conv.awb,
        "brand": ndr.brand if ndr else "",
        "reason_code": ndr.reason_code if ndr else "",
        "cod_amount": ndr.cod_amount if ndr else 0,
        "city": ndr.address_city if ndr else "",
        "language": conv.language,
        "status": conv.status,
        "state": conv.state,
        "opted_out": conv.opted_out,
        "taken_over": conv.taken_over,
        "payment_link": conv.payment_link,
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "sender": m.sender,
                "text": m.text,
                "created_at": m.created_at.isoformat(),
            }
            for m in conv.messages
        ],
    }


@app.get("/api/chat/{token}")
def get_chat(token: str, db: Session = Depends(get_db)):
    conv = db.execute(select(Conversation).where(Conversation.chat_token == token)).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Chat link not found")
    return _serialize_chat(db, conv)


@app.post("/api/chat/{token}/messages")
async def post_chat_message(token: str, body: ChatMessageIn, db: Session = Depends(get_db)):
    conv = db.execute(select(Conversation).where(Conversation.chat_token == token)).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Chat link not found")
    _scheduler.cancel(conv.id)
    replies = await _orchestrator.handle_customer_message(db, conv.id, body.text, allow_llm=True)
    db.refresh(conv)
    return {"replies": replies, "chat": _serialize_chat(db, conv)}


# -------------------- OPS AUTH --------------------
@app.post("/api/ops/login")
def ops_login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.execute(select(OpsUser).where(OpsUser.email == body.email.strip().lower())).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_session_token(user)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=get_settings().app_base_url.startswith("https://"),
        max_age=60 * 60 * 12,
    )
    return {
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "tenant_id": user.tenant_id},
        "token": token,
    }


@app.post("/api/ops/logout")
def ops_logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@app.get("/api/ops/me")
def ops_me(user: OpsUser = Depends(get_current_ops_user)):
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "tenant_id": user.tenant_id}


# -------------------- OPS CONSOLE API (TENANT-ISOLATED) --------------------
@app.get("/api/ops/conversations")
def list_ops_conversations(
    status_filter: str | None = Query(default=None, alias="status"),
    reason: str | None = Query(default=None),
    language: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    attention: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    user: OpsUser = Depends(get_current_ops_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Conversation, NDREvent)
        .join(NDREvent, Conversation.ndr_event_id == NDREvent.id)
        .where(Conversation.tenant_id == user.tenant_id)
    )
    if status_filter:
        stmt = stmt.where(Conversation.status == status_filter)
    if reason:
        stmt = stmt.where(NDREvent.reason_code == reason)
    if language:
        stmt = stmt.where(Conversation.language == language)
    if brand:
        stmt = stmt.where(NDREvent.brand == brand)
    if attention is True:
        stmt = stmt.where(Conversation.needs_attention.is_(True))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where((Conversation.awb.ilike(like)) | (NDREvent.customer_name.ilike(like)))
    stmt = stmt.order_by(desc(Conversation.updated_at)).limit(limit)

    rows = db.execute(stmt).all()
    items = []
    for conv, ndr in rows:
        items.append(
            {
                "id": conv.id,
                "awb": conv.awb,
                "ndr_id": ndr.ndr_id,
                "brand": ndr.brand,
                "reason_code": ndr.reason_code,
                "city": ndr.address_city,
                "cod_amount": ndr.cod_amount,
                "customer_name": ndr.customer_name,
                "language": conv.language,
                "preferred_language": ndr.preferred_language,
                "state": conv.state,
                "status": conv.status,
                "last_outcome": conv.last_outcome,
                "opted_out": conv.opted_out,
                "taken_over": conv.taken_over,
                "needs_attention": conv.needs_attention,
                "reminder_count": conv.reminder_count,
                "chat_token": conv.chat_token,
                "attempted_at": ndr.attempted_at.isoformat(),
                "first_contact_at": conv.first_contact_at.isoformat() if conv.first_contact_at else None,
                "resolved_at": conv.resolved_at.isoformat() if conv.resolved_at else None,
                "updated_at": conv.updated_at.isoformat(),
            }
        )
    return {"items": items}


@app.get("/api/ops/conversations/{conv_id}")
def get_ops_conversation(
    conv_id: str,
    user: OpsUser = Depends(get_current_ops_user),
    db: Session = Depends(get_db),
):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    ndr = db.get(NDREvent, conv.ndr_event_id)
    timeline = db.execute(
        select(TimelineEvent)
        .where(TimelineEvent.conversation_id == conv.id, TimelineEvent.tenant_id == user.tenant_id)
        .order_by(TimelineEvent.id)
    ).scalars().all()
    outbox = db.execute(
        select(TMSOutbox)
        .where(TMSOutbox.conversation_id == conv.id, TMSOutbox.tenant_id == user.tenant_id)
        .order_by(TMSOutbox.id)
    ).scalars().all()

    return {
        "id": conv.id,
        "awb": conv.awb,
        "chat_token": conv.chat_token,
        "state": conv.state,
        "status": conv.status,
        "language": conv.language,
        "last_outcome": conv.last_outcome,
        "opted_out": conv.opted_out,
        "taken_over": conv.taken_over,
        "taken_over_by": conv.taken_over_by,
        "needs_attention": conv.needs_attention,
        "reminder_count": conv.reminder_count,
        "payment_link": conv.payment_link,
        "ndr": {
            "ndr_id": ndr.ndr_id,
            "brand": ndr.brand,
            "reason_code": ndr.reason_code,
            "courier_remark": ndr.courier_remark,
            "attempt_no": ndr.attempt_no,
            "attempted_at": ndr.attempted_at.isoformat(),
            "payment_mode": ndr.payment_mode,
            "cod_amount": ndr.cod_amount,
            "customer_name": ndr.customer_name,
            "preferred_language": ndr.preferred_language,
            "address_city": ndr.address_city,
            "address_pincode": ndr.address_pincode,
            "shipment_status": ndr.shipment_status,
            "source": ndr.source,
        } if ndr else None,
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "sender": m.sender,
                "text": m.text,
                "language": m.language,
                "created_at": m.created_at.isoformat(),
            }
            for m in conv.messages
        ],
        "timeline": [
            {
                "id": t.id,
                "event_type": t.event_type,
                "summary": t.summary,
                "details": t.details,
                "created_at": t.created_at.isoformat(),
            }
            for t in timeline
        ],
        "outbox": [
            {
                "id": o.id,
                "action": o.action,
                "endpoint": o.endpoint,
                "status": o.status,
                "attempts": o.attempts,
                "idempotency_key": o.idempotency_key[:20] + "...",
                "last_error": o.last_error,
                "updated_at": o.updated_at.isoformat(),
            }
            for o in outbox
        ],
    }


@app.post("/api/ops/conversations/{conv_id}/takeover")
def ops_takeover(conv_id: str, user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.taken_over = True
    conv.taken_over_by = user.name
    conv.next_reminder_at = None
    _scheduler.cancel(conv.id)
    db.add(
        TimelineEvent(
            tenant_id=user.tenant_id,
            conversation_id=conv.id,
            awb=conv.awb,
            event_type="OPS_TAKEOVER",
            summary=f"Taken over by {user.name}; automated agent silenced",
            details={},
        )
    )
    db.commit()
    return {"ok": True, "taken_over": True}


@app.post("/api/ops/conversations/{conv_id}/handback")
def ops_handback(conv_id: str, user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.taken_over = False
    conv.taken_over_by = None
    db.add(
        TimelineEvent(
            tenant_id=user.tenant_id,
            conversation_id=conv.id,
            awb=conv.awb,
            event_type="OPS_HANDBACK",
            summary=f"Handed back to automation by {user.name}",
            details={},
        )
    )
    db.commit()
    return {"ok": True, "taken_over": False}


@app.post("/api/ops/conversations/{conv_id}/reply")
def ops_reply(conv_id: str, body: OpsReplyIn, user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.opted_out:
        raise HTTPException(status_code=400, detail="Cannot message opted-out customer")
    msg = Message(
        conversation_id=conv.id,
        direction="outbound",
        sender="ops",
        text=body.text.strip(),
        language=conv.language,
        meta={"ops_user": user.email},
    )
    db.add(msg)
    db.add(
        TimelineEvent(
            tenant_id=user.tenant_id,
            conversation_id=conv.id,
            awb=conv.awb,
            event_type="OPS_REPLY",
            summary=f"Manual reply sent by {user.name}",
            details={},
        )
    )
    db.commit()
    return {"ok": True, "message_id": msg.id}


@app.post("/api/ops/conversations/{conv_id}/remind")
def ops_trigger_reminder(conv_id: str, user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    sent = _orchestrator.send_reminder_or_handoff(db, conv.id)
    return {"ok": True, "sent": sent is not None, "message": sent}


@app.post("/api/ops/sync")
async def ops_manual_sync(user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    res = await sync_open_ndrs_for_tenant(
        db, tenant, clock=_clock, scheduler=_scheduler, auto_start_new=False, max_pages=1
    )
    rec = await reconcile_unknown_outbox(db)
    return {"sync": res, "reconcile": rec}


@app.post("/api/ops/ndr/{ndr_event_id}/start")
def ops_manual_start_outreach(ndr_event_id: int, user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    ndr = db.get(NDREvent, ndr_event_id)
    if not ndr or ndr.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="NDR event not found")
    conv, msgs = get_or_create_conversation(db, ndr, clock=_clock, send_opening=True)
    if msgs and conv.next_reminder_at:
        _scheduler.schedule(conv.id, conv.next_reminder_at)
    return {"conversation_id": conv.id, "chat_token": conv.chat_token, "started": bool(msgs)}


@app.get("/api/ops/metrics")
def ops_metrics(user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    convs = db.execute(
        select(Conversation, NDREvent)
        .join(NDREvent, Conversation.ndr_event_id == NDREvent.id)
        .where(Conversation.tenant_id == user.tenant_id)
    ).all()

    total_convs = len(convs)
    contacted = 0
    within_30m = 0
    resolved = 0
    rescued = 0
    rto_confirmed = 0
    opted_out = 0
    needs_attention = 0
    resolve_minutes: list[float] = []
    delivered_after_reattempt = 0
    reattempt_booked = 0

    for conv, ndr in convs:
        if conv.first_contact_at:
            contacted += 1
            diff_m = (conv.first_contact_at - ndr.attempted_at).total_seconds() / 60.0
            if 0 <= diff_m <= 30.0:
                within_30m += 1
        if conv.status == "resolved":
            resolved += 1
            rescued += 1
        if conv.last_outcome == "reattempt":
            reattempt_booked += 1
            if ndr.shipment_status.upper() == "DELIVERED":
                delivered_after_reattempt += 1
        if conv.status == "rto":
            resolved += 1
            rto_confirmed += 1
        if conv.opted_out:
            opted_out += 1
        if conv.needs_attention:
            needs_attention += 1
        if conv.resolved_at and conv.first_contact_at:
            rm = (conv.resolved_at - conv.first_contact_at).total_seconds() / 60.0
            if rm >= 0:
                resolve_minutes.append(rm)

    total_llm_cost = float(
        db.execute(
            select(func.coalesce(func.sum(LLMUsage.cost_inr), 0.0)).where(LLMUsage.tenant_id == user.tenant_id)
        ).scalar_one()
    )
    msg_cost = contacted * get_settings().whatsapp_cost_inr_per_conv
    llm_cost_per_rescued = (total_llm_cost / rescued) if rescued > 0 else 0.0
    total_cost_per_rescued = ((total_llm_cost + msg_cost) / rescued) if rescued > 0 else 0.0

    return {
        "total_conversations": total_convs,
        "contacted": contacted,
        "within_30m_count": within_30m,
        "within_30m_pct": round((within_30m / contacted * 100.0), 1) if contacted else 0.0,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_pct": round((rescued / contacted * 100.0), 1) if contacted else 0.0,
        "rto_confirmed": rto_confirmed,
        "opted_out": opted_out,
        "needs_attention": needs_attention,
        "median_time_to_resolve_min": round(statistics.median(resolve_minutes), 1) if resolve_minutes else None,
        "reattempt_booked": reattempt_booked,
        "reattempt_success_pct": round((delivered_after_reattempt / reattempt_booked * 100.0), 1) if delivered_after_reattempt > 0 else None,
        "total_llm_cost_inr": round(total_llm_cost, 4),
        "llm_cost_per_rescued_inr": round(llm_cost_per_rescued, 4),
        "total_cost_per_rescued_inr": round(total_cost_per_rescued, 2),
        "definitions": {
            "contacted": "Conversations where an opening outreach message has been sent.",
            "resolved": "Confirmed TMS outcome reached (re-attempt booked, address updated, prepaid switched, or RTO confirmed).",
            "rescued_pct": "Share of contacted conversations with a non-RTO confirmed save (re-attempt, address update, or prepaid).",
            "median_time_to_resolve_min": "Median minutes from first outreach message to confirmed TMS write-back.",
            "within_30m_pct": "Share of contacted conversations messaged within 30 minutes of the courier's attempted_at timestamp.",
            "reattempt_success_pct": "Calculated ONLY from shipments whose TMS status actually became DELIVERED. A booked re-attempt is NOT counted as a delivery.",
            "llm_cost_per_rescued_inr": "Sum of Gemini token cost (₹) divided by rescued shipments. Separate from estimated ₹0.80/conv messaging assumption.",
        },
    }


@app.get("/api/ops/pincodes/{pincode}")
async def ops_check_pincode(
    pincode: str,
    user: OpsUser = Depends(get_current_ops_user),
    db: Session = Depends(get_db),
):
    pin = pincode.strip()
    if not pin.isdigit() or len(pin) > 7:
        raise HTTPException(status_code=400, detail="Enter digits only (up to 7)")
    settings = get_settings()
    tenant = db.get(Tenant, user.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    api_key = settings.decrypt_secret(tenant.tms_api_key_enc)
    if not api_key or api_key == "unconfigured-demo-key":
        raise HTTPException(status_code=503, detail="TMS key not configured")
    client = TMSClient(settings.tms_base_url, api_key, transport=_tms_transport_override)
    try:
        return await client.check_pincode(pin, interactive=True)
    except TMSError as exc:
        raise HTTPException(status_code=502, detail=f"TMS pincode error: {exc}") from exc


@app.post("/api/ops/conversations/{conv_id}/voice-sim")
def ops_log_voice_sim(
    conv_id: str,
    user: OpsUser = Depends(get_current_ops_user),
    db: Session = Depends(get_db),
):
    conv = db.get(Conversation, conv_id)
    if not conv or conv.tenant_id != user.tenant_id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.opted_out:
        raise HTTPException(status_code=400, detail="Customer opted out — do not call")
    ndr = db.get(NDREvent, conv.ndr_event_id)
    script = (
        f"Hello, this is a simulated follow-up call from Dellivery regarding your "
        f"{ndr.brand if ndr else ''} order {conv.awb}. "
        f"Please reply on the chat link to pick a delivery slot, update your address, switch to prepaid, or confirm return."
    )
    db.add(
        TimelineEvent(
            tenant_id=user.tenant_id,
            conversation_id=conv.id,
            awb=conv.awb,
            event_type="VOICE_FOLLOWUP_SIM",
            summary=f"Browser voice follow-up simulation triggered by {user.name} (no paid telephony)",
            details={"simulation": True},
        )
    )
    db.commit()
    return {"ok": True, "script": script, "language": conv.language, "simulation": True}


@app.get("/api/ops/brands")
def list_brands(user: OpsUser = Depends(get_current_ops_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(BrandConfig).where(BrandConfig.tenant_id == user.tenant_id).order_by(BrandConfig.brand)
    ).scalars().all()
    return {
        "items": [
            {"brand": r.brand, "tone": r.tone, "allowed_actions": r.allowed_actions, "languages": r.languages}
            for r in rows
        ]
    }


@app.put("/api/ops/brands/{brand}")
def update_brand(
    brand: str,
    body: BrandConfigIn,
    user: OpsUser = Depends(get_current_ops_user),
    db: Session = Depends(get_db),
):
    cfg = db.execute(
        select(BrandConfig).where(BrandConfig.tenant_id == user.tenant_id, BrandConfig.brand == brand)
    ).scalar_one_or_none()
    if not cfg:
        raise HTTPException(status_code=404, detail="Brand config not found")
    cfg.tone = body.tone
    cfg.allowed_actions = body.allowed_actions
    cfg.languages = body.languages
    db.commit()
    return {"ok": True, "brand": cfg.brand, "tone": cfg.tone, "allowed_actions": cfg.allowed_actions, "languages": cfg.languages}


# -------------------- TRY A DEMO (PUBLIC BUTTON -> SANDBOX NDR) --------------------
@app.post("/api/demo/ndr")
async def create_demo_ndr(body: DemoCreateIn, db: Session = Depends(get_db)):
    settings = get_settings()
    tenant = ensure_seed_data(db)
    api_key = settings.decrypt_secret(tenant.tms_api_key_enc)
    if not api_key or api_key == "unconfigured-demo-key":
        raise HTTPException(status_code=503, detail="TMS sandbox key is not configured on this deployment")

    valid_reasons = {
        "CUSTOMER_NOT_REACHABLE",
        "ADDRESS_ISSUE",
        "FUTURE_DELIVERY_REQUESTED",
        "CUSTOMER_REFUSED",
        "COD_NOT_READY",
    }
    reason = body.reason_code if body.reason_code in valid_reasons else "CUSTOMER_NOT_REACHABLE"
    lang = body.language if body.language in ("en", "hi", "ta", "hinglish", None) else "en"
    # TMS sandbox supports en, hi, ta, null — pass null/en if hinglish selected then follow hinglish replies
    tms_lang = "en" if lang == "hinglish" else lang

    client = TMSClient(settings.tms_base_url, api_key, transport=_tms_transport_override)
    try:
        raw = await client.create_sandbox_ndr(
            reason_code=reason, language=tms_lang, customer_name=body.customer_name
        )
    except TMSError as exc:
        raise HTTPException(status_code=502, detail=f"TMS sandbox error: {exc}") from exc

    ev, _ = upsert_ndr_event(db, tenant.id, raw, source="sandbox")
    conv, msgs = get_or_create_conversation(db, ev, clock=_clock, send_opening=True)
    if lang == "hinglish":
        conv.language = "hinglish"
        db.commit()
    if msgs and conv.next_reminder_at:
        _scheduler.schedule(conv.id, conv.next_reminder_at)

    return {
        "conversation_id": conv.id,
        "awb": ev.awb,
        "chat_token": conv.chat_token,
        "chat_url": f"/chat/{conv.chat_token}",
        "reason_code": ev.reason_code,
        "language": lang,
    }


# -------------------- STATIC REACT SPA --------------------
DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if (DIST_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(DIST_DIR / "assets")), name="assets")


@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found")
    candidate = DIST_DIR / full_path
    if full_path and candidate.is_file():
        return FileResponse(str(candidate))
    index_file = DIST_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"service": "Dellivery NDR Rescue", "status": "ok", "frontend": "not built yet"})
