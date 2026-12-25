"""Resilience & concurrency tests against FakeTMS with fault injection."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.clock import IST, FixedClock
from backend.db import Base, build_engine
from backend.models import TMSOutbox
from backend.orchestrator import Orchestrator, get_or_create_conversation, upsert_ndr_event
from backend.seed import ensure_seed_data
from backend.tms_client import TMSClient
from tests.fake_tms import FakeTMS


def _make_session():
    eng = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=eng)
    return sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)()


@pytest.mark.asyncio
async def test_pagination_429_500_recovery():
    tms = FakeTMS()
    for i in range(5):
        tms.seed_ndr(awb=f"DLVP{i:03d}", ndr_id=f"NDRP{i:03d}")
    tms.fail_429_count = 1
    tms.fail_500_count = 1
    client = TMSClient("https://fake.tms", "test-key-pag", transport=tms, rate_per_minute=2000.0)
    rows = await client.list_all_open_ndrs(per_page=2)
    assert len(rows) == 5


@pytest.mark.asyncio
async def test_lost_response_after_write_results_in_single_write():
    db = _make_session()
    tenant = ensure_seed_data(db)
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    tms = FakeTMS()
    ndr_raw = tms.seed_ndr(awb="DLVLOST001", ndr_id="NDRLOST001", preferred_language="en")
    tms.lose_response_after_write_count = 1  # apply write, then drop response!

    ev, _ = upsert_ndr_event(db, tenant.id, ndr_raw)
    conv, _ = get_or_create_conversation(db, ev, clock=clock)
    orch = Orchestrator(clock=clock)
    client = TMSClient("https://fake.tms", "key-lost", transport=tms, rate_per_minute=2000.0)

    r1 = await orch.handle_customer_message(db, conv.id, "Tomorrow morning please", tms_client=client, allow_llm=False)
    assert "confirm" in r1[0].lower()

    r2 = await orch.handle_customer_message(db, conv.id, "Yes, correct", tms_client=client, allow_llm=False)
    assert "scheduled" in r2[0].lower()
    # Exactly ONE write landed despite lost response!
    assert len([w for w in tms.write_calls if w["action"] == "reattempt"]) == 1
    outbox = db.execute(select(TMSOutbox).where(TMSOutbox.conversation_id == conv.id)).scalar_one()
    assert outbox.status == "confirmed"


@pytest.mark.asyncio
async def test_concurrent_yes_produces_single_tms_write():
    db = _make_session()
    tenant = ensure_seed_data(db)
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    tms = FakeTMS()
    ndr_raw = tms.seed_ndr(awb="DLVCONC001", ndr_id="NDRCONC001", preferred_language="en")

    ev, _ = upsert_ndr_event(db, tenant.id, ndr_raw)
    conv, _ = get_or_create_conversation(db, ev, clock=clock)
    orch = Orchestrator(clock=clock)
    client = TMSClient("https://fake.tms", "key-conc", transport=tms, rate_per_minute=2000.0)

    await orch.handle_customer_message(db, conv.id, "Deliver tomorrow evening", tms_client=client, allow_llm=False)

    # Fire two simultaneous "Yes" confirmations
    res1, res2 = await asyncio.gather(
        orch.handle_customer_message(db, conv.id, "Yes", tms_client=client, allow_llm=False),
        orch.handle_customer_message(db, conv.id, "Yes", tms_client=client, allow_llm=False),
    )
    writes = [w for w in tms.write_calls if w["action"] == "reattempt"]
    assert len(writes) == 1, f"Expected exactly 1 write, got {len(writes)}"
    assert len(res1) == 1 or len(res2) == 1


@pytest.mark.asyncio
async def test_friday_parso_sunday_trap_offers_valid_dates():
    db = _make_session()
    tenant = ensure_seed_data(db)
    friday = FixedClock(datetime(2026, 12, 25, 11, 0, tzinfo=IST))
    tms = FakeTMS()
    ndr_raw = tms.seed_ndr(awb="DLVFRI001", ndr_id="NDRFRI001", preferred_language="en")
    ev, _ = upsert_ndr_event(db, tenant.id, ndr_raw)
    conv, _ = get_or_create_conversation(db, ev, clock=friday)
    orch = Orchestrator(clock=friday)
    client = TMSClient("https://fake.tms", "key-fri", transport=tms, rate_per_minute=2000.0)

    reply = await orch.handle_customer_message(
        db, conv.id, "Deliver day after tomorrow evening", tms_client=client, allow_llm=False
    )
    assert "sunday" in reply[0].lower()
    assert len(tms.write_calls) == 0


@pytest.mark.asyncio
async def test_unconfirmed_write_never_says_done():
    db = _make_session()
    tenant = ensure_seed_data(db)
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    tms = FakeTMS()
    ndr_raw = tms.seed_ndr(awb="DLVUNK001", ndr_id="NDRUNK001", preferred_language="en")
    ev, _ = upsert_ndr_event(db, tenant.id, ndr_raw)
    conv, _ = get_or_create_conversation(db, ev, clock=clock)
    orch = Orchestrator(clock=clock)
    client = TMSClient("https://fake.tms", "key-unk", transport=tms, rate_per_minute=2000.0, max_retries=0, max_total_wait=2.0)

    await orch.handle_customer_message(db, conv.id, "Tomorrow afternoon please", tms_client=client, allow_llm=False)
    tms.fail_write_500_count = 10
    tms.fail_500_count = 0
    reply = await orch.handle_customer_message(db, conv.id, "Yes", tms_client=client, allow_llm=False)
    assert "scheduled" not in reply[0].lower()
    assert "being processed" in reply[0].lower() or "couldn't update" in reply[0].lower()
    db.refresh(conv)
    assert conv.needs_attention is True
