from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.clock import IST, FixedClock
from backend.db import Base, build_engine
from backend.models import Message
from backend.orchestrator import Orchestrator, get_or_create_conversation, upsert_ndr_event
from backend.seed import ensure_seed_data
from backend.tms_client import TMSClient
from tests.fake_tms import FakeTMS


def _make_session():
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


async def _make_resolved_conversation(awb: str):
    db = _make_session()
    tenant = ensure_seed_data(db)
    clock = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))
    tms = FakeTMS()
    raw_ndr = tms.seed_ndr(awb=awb, ndr_id=f"NDR-{awb}", preferred_language="en")
    event, _ = upsert_ndr_event(db, tenant.id, raw_ndr)
    conversation, _ = get_or_create_conversation(db, event, clock=clock)
    orchestrator = Orchestrator(clock=clock)
    client = TMSClient("https://fake.tms", f"key-{awb}", transport=tms, rate_per_minute=2000.0)
    await orchestrator.handle_customer_message(
        db, conversation.id, "Deliver tomorrow morning", tms_client=client, allow_llm=False
    )
    await orchestrator.handle_customer_message(db, conversation.id, "Yes", tms_client=client, allow_llm=False)
    return db, conversation, orchestrator, client, tms


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "language", "reply_fragment"),
    [
        ("Please change the delivery date", "en", "operations team"),
        ("Date badalni hai", "hinglish", "ops team"),
        ("तारीख बदलनी है", "hi", "ऑपरेशन्स टीम"),
        ("தேதியை மாற்ற வேண்டும்", "ta", "செயல்பாட்டுக் குழு"),
    ],
)
async def test_change_after_confirmed_outcome_hands_off_without_tms_write(text, language, reply_fragment):
    db, conversation, orchestrator, client, tms = await _make_resolved_conversation(f"DLVCHANGE-{language}")
    writes_before = len(tms.write_calls)

    replies = await orchestrator.handle_customer_message(
        db, conversation.id, text, tms_client=client, allow_llm=False
    )

    db.refresh(conversation)
    assert conversation.needs_attention is True
    assert conversation.language == language
    assert len(replies) == 1
    assert reply_fragment in replies[0]
    assert len(tms.write_calls) == writes_before


@pytest.mark.asyncio
async def test_pleasantries_stay_silent_after_confirmed_outcome():
    db, conversation, orchestrator, client, tms = await _make_resolved_conversation("DLVTHANKS")
    writes_before = len(tms.write_calls)

    assert await orchestrator.handle_customer_message(
        db, conversation.id, "Thanks", tms_client=client, allow_llm=False
    ) == []
    assert await orchestrator.handle_customer_message(
        db, conversation.id, "ok", tms_client=client, allow_llm=False
    ) == []

    db.refresh(conversation)
    assert conversation.needs_attention is False
    assert len(tms.write_calls) == writes_before


@pytest.mark.asyncio
async def test_opted_out_customer_gets_no_change_request_reply_or_write():
    db, conversation, orchestrator, client, tms = await _make_resolved_conversation("DLVOPTOUT")
    await orchestrator.handle_customer_message(db, conversation.id, "STOP", tms_client=client, allow_llm=False)
    writes_after_opt_out = len(tms.write_calls)
    outbound_before = db.execute(
        select(Message).where(Message.conversation_id == conversation.id, Message.direction == "outbound")
    ).scalars().all()

    assert await orchestrator.handle_customer_message(
        db, conversation.id, "Please change the delivery date", tms_client=client, allow_llm=False
    ) == []

    outbound_after = db.execute(
        select(Message).where(Message.conversation_id == conversation.id, Message.direction == "outbound")
    ).scalars().all()
    assert len(outbound_after) == len(outbound_before)
    assert len(tms.write_calls) == writes_after_opt_out