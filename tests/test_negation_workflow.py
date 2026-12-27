from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy.orm import sessionmaker

from backend.clock import IST, FixedClock
from backend.db import Base, build_engine
from backend.orchestrator import Orchestrator, get_or_create_conversation, upsert_ndr_event
from backend.seed import ensure_seed_data
from backend.tms_client import TMSClient
from tests.fake_tms import FakeTMS


def _make_session():
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


async def _make_conversation(awb: str):
    db = _make_session()
    tenant = ensure_seed_data(db)
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    tms = FakeTMS()
    raw_ndr = tms.seed_ndr(awb=awb, ndr_id=f"NDR-{awb}", preferred_language="en")
    event, _ = upsert_ndr_event(db, tenant.id, raw_ndr)
    conversation, _ = get_or_create_conversation(db, event, clock=clock)
    orchestrator = Orchestrator(clock=clock)
    client = TMSClient("https://fake.tms", "test-negation", transport=tms, rate_per_minute=2000.0)
    return db, conversation, orchestrator, client, tms


@pytest.mark.asyncio
async def test_negated_cancel_during_rto_confirmation_cannot_write_return():
    db, conversation, orchestrator, client, tms = await _make_conversation("DLVNEG-RTO")

    confirm = await orchestrator.handle_customer_message(
        db, conversation.id, "Cancel my order", tms_client=client, allow_llm=False
    )
    assert "confirm" in confirm[0].lower()

    await orchestrator.handle_customer_message(
        db, conversation.id, "please do not cancel my order", tms_client=client, allow_llm=False
    )
    await orchestrator.handle_customer_message(db, conversation.id, "yes", tms_client=client, allow_llm=False)

    assert not [write for write in tms.write_calls if write["action"] == "rto"]


@pytest.mark.asyncio
async def test_negated_date_clears_pending_reattempt_before_yes():
    db, conversation, orchestrator, client, tms = await _make_conversation("DLVNEG-DATE")

    confirm = await orchestrator.handle_customer_message(
        db, conversation.id, "Deliver tomorrow morning", tms_client=client, allow_llm=False
    )
    assert "confirm" in confirm[0].lower()

    await orchestrator.handle_customer_message(
        db, conversation.id, "kal mat aana", tms_client=client, allow_llm=False
    )
    await orchestrator.handle_customer_message(db, conversation.id, "yes", tms_client=client, allow_llm=False)

    assert not [write for write in tms.write_calls if write["action"] == "reattempt"]