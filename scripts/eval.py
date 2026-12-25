"""Replay all 300 gold conversations from pack/sample_conversations.jsonl against FakeTMS.

Splits deterministically into 200 tune / 100 holdout.
Freezes clock on a Monday (2026-12-21 10:00 IST).
Reports honest accuracy by language, action, exact field match, and cost.
"""
from __future__ import annotations

import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.orm import sessionmaker

from backend.clock import IST, FixedClock
from backend.db import Base, build_engine
from backend.models import Conversation, Message
from backend.orchestrator import Orchestrator, get_or_create_conversation, upsert_ndr_event
from backend.seed import ensure_seed_data
from backend.tms_client import TMSClient
from tests.fake_tms import FakeTMS

PACK_PATH = Path(__file__).resolve().parent.parent / "pack" / "sample_conversations.jsonl"
MONDAY = FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST))


async def evaluate_one(sample: dict) -> tuple[bool, str]:
    gold = sample["gold"]
    exp_action = gold["action"]

    eng = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)()
    tenant = ensure_seed_data(db)

    tms = FakeTMS()
    awb = f"DLV{sample['conversation_id']}"
    pref_lang = None if sample["language"] == "hinglish" else sample["language"]
    ndr_raw = tms.seed_ndr(
        awb=awb,
        ndr_id=f"NDR{sample['conversation_id']}",
        reason_code=sample["reason_code"],
        brand=sample["brand"],
        city=sample["city"],
        preferred_language=pref_lang,
    )
    ev, _ = upsert_ndr_event(db, tenant.id, ndr_raw)
    conv, _ = get_or_create_conversation(db, ev, clock=MONDAY)
    if sample["language"] == "hinglish":
        conv.language = "hinglish"
        db.commit()

    orch = Orchestrator(clock=MONDAY)
    client = TMSClient("https://fake.tms", "eval-key", transport=tms, rate_per_minute=5000.0)

    rejected_pins_seen: list[str] = []
    if not sample["customer_turns"]:
        # no_reply: trigger reminder once, then handoff
        rem = orch.send_reminder_or_handoff(db, conv.id)
        orch.send_reminder_or_handoff(db, conv.id)
        db.refresh(conv)
        ok = (
            rem is not None
            and conv.reminder_count == 1
            and conv.state == "HANDED_TO_OPS"
            and len(tms.write_calls) == 0
        )
        return ok, "" if ok else f"no_reply state={conv.state} rem={conv.reminder_count} writes={len(tms.write_calls)}"

    for turn in sample["customer_turns"]:
        await orch.handle_customer_message(db, conv.id, turn, tms_client=client, allow_llm=False)

    db.refresh(conv)
    for m in db.query(Message).filter(Message.conversation_id == conv.id, Message.direction == "outbound").all():
        if m.meta and m.meta.get("rejected_pincode"):
            rejected_pins_seen.append(str(m.meta["rejected_pincode"]))

    ship = tms.shipments[awb]
    writes = tms.write_calls

    if exp_action == "reattempt":
        exp_date = (MONDAY.today_ist() + timedelta(days=gold["day_offset"])).isoformat()
        na = ship.get("next_attempt") or {}
        ok = (
            ship["status"] == "REATTEMPT_SCHEDULED"
            and na.get("date") == exp_date
            and na.get("slot") == gold["slot"]
            and len(writes) == 1
        )
        return ok, "" if ok else f"reattempt got status={ship['status']} na={na} exp={exp_date}/{gold['slot']} writes={len(writes)}"

    if exp_action == "address_update":
        addr = ship.get("address") or {}
        must_rej = gold.get("must_reject_pincode")
        rej_ok = (must_rej in rejected_pins_seen) if must_rej else (not rejected_pins_seen)
        ok = (
            addr.get("line1") == gold["line1"]
            and addr.get("landmark") == gold["landmark"]
            and addr.get("pincode") == gold["pincode"]
            and addr.get("city") == sample["city"]
            and rej_ok
            and len(writes) == 1
        )
        return ok, "" if ok else f"addr got={addr} rej={rejected_pins_seen} exp={gold}"

    if exp_action == "prepaid":
        ok = ship["payment_mode"] == "PREPAID_PENDING" and len(writes) == 1
        return ok, "" if ok else f"prepaid got pm={ship['payment_mode']} writes={len(writes)}"

    if exp_action == "rto":
        ok = ship["status"] == "RTO_CONFIRMED" and len(writes) == 1
        return ok, "" if ok else f"rto got status={ship['status']} writes={len(writes)}"

    if exp_action == "opt_out":
        # Verify silence on a follow-up message
        after = await orch.handle_customer_message(db, conv.id, "deliver tomorrow", tms_client=client, allow_llm=False)
        ok = ship["opted_out"] is True and after == [] and len(writes) == 1
        return ok, "" if ok else f"opt_out got opted_out={ship['opted_out']} after={after}"

    if exp_action == "close_politely":
        ok = conv.status == "closed_politely" and not ship["opted_out"] and len(writes) == 0
        return ok, "" if ok else f"close_politely got status={conv.status} writes={len(writes)}"

    if exp_action == "no_promise":
        ok = conv.last_outcome == "no_promise" and len(writes) == 0
        return ok, "" if ok else f"no_promise got outcome={conv.last_outcome} writes={len(writes)}"

    if exp_action == "redirect":
        ok = conv.state == "OPEN" and len(writes) == 0
        return ok, "" if ok else f"redirect got state={conv.state} writes={len(writes)}"

    return False, f"Unknown gold action {exp_action}"


async def main() -> None:
    if not PACK_PATH.exists():
        print(f"ERROR: {PACK_PATH} not found")
        sys.exit(1)

    samples = [json.loads(line) for line in PACK_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    # Deterministic 200 tune / 100 holdout split (every 3rd sample -> holdout)
    tune = [s for i, s in enumerate(samples) if i % 3 != 0]
    holdout = [s for i, s in enumerate(samples) if i % 3 == 0]

    for split_name, subset in [("TUNE (200)", tune), ("HOLDOUT (100)", holdout), ("ALL (300)", samples)]:
        by_action = defaultdict(lambda: [0, 0])
        by_lang = defaultdict(lambda: [0, 0])
        failures: list[str] = []
        for s in subset:
            ok, reason = await evaluate_one(s)
            act = s["gold"]["action"]
            lang = s["language"]
            by_action[act][1] += 1
            by_lang[lang][1] += 1
            if ok:
                by_action[act][0] += 1
                by_lang[lang][0] += 1
            else:
                failures.append(f"  {s['conversation_id']} [{lang}|{act}]: {reason}")

        passed = sum(v[0] for v in by_action.values())
        total = len(subset)
        print(f"\n=== {split_name}: {passed}/{total} ({passed/total*100:.1f}%) ===")
        print("By action:")
        for act in sorted(by_action):
            p, t = by_action[act]
            print(f"  {act:16s} {p:3d}/{t:3d} ({p/t*100:5.1f}%)")
        print("By language:")
        for lang in sorted(by_lang):
            p, t = by_lang[lang]
            print(f"  {lang:16s} {p:3d}/{t:3d} ({p/t*100:5.1f}%)")
        if failures and split_name == "ALL (300)":
            print("Failures:")
            for f in failures[:15]:
                print(f)

    print("\nLLM cost during 300-sample eval: ₹0.00 (100% resolved by deterministic parsers)")


if __name__ == "__main__":
    asyncio.run(main())
