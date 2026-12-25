"""Tests exact /api/eval/conversations & /api/eval/conversations/{id}/messages contracts."""
from __future__ import annotations

import os
from datetime import datetime

from fastapi.testclient import TestClient

os.environ["ENABLE_EVAL_HOOKS"] = "true"
os.environ["ENABLE_BACKGROUND_SYNC"] = "false"

from backend.clock import IST, FixedClock
from backend.config import get_settings
from backend.db import Base, build_engine, set_engine
from backend.main import app, set_test_overrides
from tests.fake_tms import FakeTMS


def test_eval_hooks_contract_and_opt_out_returns_empty(tmp_path):
    get_settings.cache_clear()
    eng = build_engine(f"sqlite:///{tmp_path / 'eval_test.db'}")
    set_engine(eng)
    Base.metadata.create_all(bind=eng)

    tms = FakeTMS()
    tms.seed_ndr(awb="DLVEVAL001", ndr_id="NDREVAL001", preferred_language="hinglish")
    tms.seed_ndr(awb="DLVEVAL002", ndr_id="NDREVAL002", preferred_language="en")
    set_test_overrides(clock=FixedClock(datetime(2026, 12, 21, 10, 0, tzinfo=IST)), tms_transport=tms)

    with TestClient(app) as client:
        # 1. Reattempt flow
        r = client.post("/api/eval/conversations", json={"awb": "DLVEVAL001", "tms_api_key": "eval-secret-key-1"})
        assert r.status_code == 200
        body = r.json()
        assert "conversation_id" in body and isinstance(body["messages"], list) and len(body["messages"]) == 1
        assert "text" in body["messages"][0]
        cid = body["conversation_id"]

        r2 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "kal subah bhej do"})
        assert r2.status_code == 200
        assert len(r2.json()["messages"]) == 1

        r3 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Haan sahi hai"})
        assert r3.status_code == 200
        assert tms.shipments["DLVEVAL001"]["status"] == "REATTEMPT_SCHEDULED"

        # 2. Opt-out flow returns empty messages on subsequent call
        o1 = client.post("/api/eval/conversations", json={"awb": "DLVEVAL002", "tms_api_key": "eval-secret-key-2"})
        assert o1.status_code == 200
        ocid = o1.json()["conversation_id"]

        o2 = client.post(f"/api/eval/conversations/{ocid}/messages", json={"text": "STOP"})
        assert o2.status_code == 200
        assert len(o2.json()["messages"]) == 1
        assert tms.shipments["DLVEVAL002"]["opted_out"] is True

        o3 = client.post(f"/api/eval/conversations/{ocid}/messages", json={"text": "Hello?"})
        assert o3.status_code == 200
        assert o3.json()["messages"] == []

        # 3. Health endpoint returns ok
        h = client.get("/health")
        assert h.status_code == 200 and h.json() == {"status": "ok"}
