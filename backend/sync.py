"""Background sync, reconciliation, and Neon-friendly in-memory reminder scheduler.

Neon Free sleeps after 5 idle minutes (100 CU-hours/month), so:
- `/health` NEVER touches the database.
- Background poll and reconcile intervals default to 900s (15 min).
- Reminders run from an in-memory schedule loaded once at startup and updated
  only when conversations are created/replied to.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.clock import Clock
from backend.config import get_settings
from backend.db import get_session_factory
from backend.models import Conversation, NDREvent, Tenant, TMSOutbox
from backend.orchestrator import (
    Orchestrator,
    get_or_create_conversation,
    upsert_ndr_event,
)
from backend.seed import DEFAULT_TENANT_ID
from backend.tms_client import TMSClient, TMSError, shipment_matches_action

logger = logging.getLogger(__name__)


class ReminderScheduler:
    """In-memory reminder schedule reloaded from DB at startup (zero idle DB polling)."""

    def __init__(self, orchestrator: Orchestrator) -> None:
        self._orchestrator = orchestrator
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def schedule(self, conv_id: str, run_at: datetime | None) -> None:
        self.cancel(conv_id)
        if run_at is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        delay = max(1.0, (run_at - datetime.now(timezone.utc)).total_seconds())
        self._tasks[conv_id] = loop.create_task(self._fire(conv_id, delay))

    def cancel(self, conv_id: str) -> None:
        task = self._tasks.pop(conv_id, None)
        if task and not task.done():
            task.cancel()

    def cancel_all(self) -> None:
        for task in list(self._tasks.values()):
            if not task.done():
                task.cancel()
        self._tasks.clear()

    async def _fire(self, conv_id: str, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            factory = get_session_factory()
            with factory() as db:
                conv = db.get(Conversation, conv_id)
                if not conv or conv.opted_out or conv.taken_over:
                    return
                if conv.next_reminder_at is None:
                    return
                self._orchestrator.send_reminder_or_handoff(db, conv_id)
                db.refresh(conv)
                next_at = conv.next_reminder_at
            if next_at is not None:
                self.schedule(conv_id, next_at)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Reminder task failed for %s: %s", conv_id, type(exc).__name__)

    def reload_from_db(self, db: Session) -> int:
        rows = db.execute(
            select(Conversation.id, Conversation.next_reminder_at).where(
                Conversation.next_reminder_at.is_not(None),
                Conversation.opted_out.is_(False),
                Conversation.taken_over.is_(False),
                Conversation.is_eval.is_(False),
            )
        ).all()
        for conv_id, run_at in rows:
            self.schedule(conv_id, run_at)
        return len(rows)


async def sync_open_ndrs_for_tenant(
    db: Session,
    tenant: Tenant,
    *,
    clock: Clock,
    scheduler: ReminderScheduler | None = None,
    auto_start_new: bool = True,
    max_pages: int = 3,
) -> dict[str, int]:
    """Poll open NDRs (bounded pages to respect 30 rpm & avoid backlog blast)."""
    settings = get_settings()
    api_key = settings.decrypt_secret(tenant.tms_api_key_enc)
    if not api_key or api_key == "unconfigured-demo-key":
        return {"fetched": 0, "new": 0, "auto_started": 0}

    client = TMSClient(settings.tms_base_url, api_key)
    fetched = 0
    created_count = 0
    auto_started = 0
    cutoff = tenant.startup_cutoff_at

    pages_to_read = [1]
    pages = 0
    while pages_to_read and pages < max_pages:
        page = pages_to_read.pop(0)
        try:
            body = await client.get_ndr_page(status="open", page=page, per_page=50, interactive=False)
        except TMSError as exc:
            logger.warning("Background NDR poll error: %s", exc)
            break
        items = body.get("data") or []
        fetched += len(items)
        for raw in items:
            ev, created = upsert_ndr_event(db, tenant.id, raw, source="poll")
            if created:
                created_count += 1
            # Anti-backlog guard: ONLY auto-start outreach for NDRs arriving AFTER startup cutoff!
            is_fresh = cutoff is not None and ev.attempted_at >= cutoff
            if auto_start_new and is_fresh:
                conv, msgs = get_or_create_conversation(db, ev, clock=clock, send_opening=True)
                if msgs:
                    auto_started += 1
                    if scheduler and conv.next_reminder_at:
                        scheduler.schedule(conv.id, conv.next_reminder_at)
        if pages == 0:
            total = body.get("total")
            per_page = int(body.get("per_page") or 50)
            if total is not None and per_page > 0:
                last_page = max(1, (int(total) + per_page - 1) // per_page)
                first_tail_page = max(2, last_page - max_pages + 2)
                pages_to_read.extend(range(first_tail_page, last_page + 1))
            else:
                next_page = body.get("next_page")
                if next_page:
                    start_page = int(next_page)
                    pages_to_read.extend(range(start_page, start_page + max_pages - 1))
        pages += 1

    return {"fetched": fetched, "new": created_count, "auto_started": auto_started}


async def reconcile_unknown_outbox(db: Session) -> dict[str, int]:
    """Check outbox rows with status='unknown' against the TMS and retry with same Idempotency-Key."""
    settings = get_settings()
    rows = db.execute(
        select(TMSOutbox).where(TMSOutbox.status == "unknown").limit(20)
    ).scalars().all()
    if not rows:
        return {"checked": 0, "resolved": 0}

    resolved = 0
    for ob in rows:
        conv = db.get(Conversation, ob.conversation_id)
        if not conv:
            continue
        if conv.tms_key_override_enc:
            api_key = settings.decrypt_secret(conv.tms_key_override_enc)
        else:
            tenant = db.get(Tenant, ob.tenant_id)
            if not tenant:
                continue
            api_key = settings.decrypt_secret(tenant.tms_api_key_enc)
        if not api_key or api_key == "unconfigured-demo-key":
            continue

        client = TMSClient(settings.tms_base_url, api_key)
        try:
            shipment = await client.get_shipment(ob.awb, interactive=False)
            if shipment_matches_action(shipment, ob.action, ob.payload):
                ob.status = "confirmed"
                ob.response_snapshot = shipment
                conv.needs_attention = False
                if ob.action == "rto":
                    conv.state = "RTO_CONFIRMED"
                    conv.status = "rto"
                elif ob.action == "opt-out":
                    conv.state = "OPTED_OUT"
                    conv.status = "opted_out"
                else:
                    conv.state = "RESOLVED"
                    conv.status = "resolved"
                conv.resolved_at = datetime.now(timezone.utc)
                db.commit()
                resolved += 1
                continue
        except TMSError:
            continue

        # Not landed yet -> safe retry with the exact same Idempotency-Key
        status, resp, err = await client.execute_write_with_verify(
            awb=ob.awb,
            action=ob.action,
            endpoint=ob.endpoint,
            payload=ob.payload,
            idempotency_key=ob.idempotency_key,
            interactive=False,
        )
        ob.attempts += 1
        ob.status = status
        ob.last_error = err[:250] if err else None
        if resp:
            ob.response_snapshot = resp
        if status == "confirmed":
            conv.needs_attention = False
            conv.state = "RTO_CONFIRMED" if ob.action == "rto" else ("OPTED_OUT" if ob.action == "opt-out" else "RESOLVED")
            conv.status = "rto" if ob.action == "rto" else ("opted_out" if ob.action == "opt-out" else "resolved")
            conv.resolved_at = datetime.now(timezone.utc)
            resolved += 1
        db.commit()

    return {"checked": len(rows), "resolved": resolved}


async def background_loop(orchestrator: Orchestrator, scheduler: ReminderScheduler) -> None:
    """Low-frequency background poll + reconcile loop (defaults to every 15 min for Neon Free)."""
    settings = get_settings()
    interval = settings.background_poll_interval_seconds
    while True:
        await asyncio.sleep(interval)
        try:
            factory = get_session_factory()
            with factory() as db:
                tenant = db.get(Tenant, DEFAULT_TENANT_ID)
                if tenant:
                    await sync_open_ndrs_for_tenant(
                        db, tenant, clock=orchestrator.clock, scheduler=scheduler, auto_start_new=True, max_pages=3
                    )
                await reconcile_unknown_outbox(db)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Background sync iteration error: %s", type(exc).__name__)
