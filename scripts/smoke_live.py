"""Live smoke test hitting eval hooks on the deployed URL across 4 languages.

Usage:
  python scripts/smoke_live.py --url https://your-app.onrender.com --tms-key <test_key>
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import httpx
from dotenv import load_dotenv

load_dotenv()


def run_smoke(base_url: str, tms_base: str, tms_key: str) -> None:
    base_url = base_url.rstrip("/")
    tms_base = tms_base.rstrip("/")
    tms_headers = {"Authorization": f"Bearer {tms_key}"}

    print(f"1. Checking GET {base_url}/health ...")
    r = httpx.get(f"{base_url}/health", timeout=60)
    assert r.status_code == 200 and r.json().get("status") == "ok", f"Health failed: {r.status_code} {r.text}"
    print("   OK:", r.json())

    cases = [
        ("en", "CUSTOMER_NOT_REACHABLE", ["Deliver tomorrow morning please", "Yes, correct"], "REATTEMPT_SCHEDULED"),
        ("hinglish", "COD_NOT_READY", ["Cash nahi tha, online pay kar sakta hoon?", "Haan sahi hai"], "PREPAID_PENDING"),
        ("hi", "CUSTOMER_REFUSED", ["मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", "हाँ, सही है"], "RTO_CONFIRMED"),
        ("ta", "CUSTOMER_NOT_REACHABLE", ["STOP", "நாளை காலை"], "OPTED_OUT"),
    ]

    with httpx.Client(timeout=60) as c:
        for label, reason, turns, expected in cases:
            time.sleep(2.3)
            sbx_lang = "en" if label == "hinglish" else label
            sr = c.post(
                f"{tms_base}/v1/sandbox/ndr",
                headers=tms_headers,
                json={"reason_code": reason, "language": sbx_lang, "customer_name": f"Smoke {label}"},
            )
            assert sr.status_code in (200, 201), f"Sandbox create failed: {sr.status_code} {sr.text}"
            awb = sr.json()["awb"]
            print(f"2. [{label}] Created sandbox NDR AWB={awb}")

            cr = c.post(f"{base_url}/api/eval/conversations", json={"awb": awb, "tms_api_key": tms_key})
            assert cr.status_code == 200, f"Eval create failed: {cr.status_code} {cr.text}"
            cid = cr.json()["conversation_id"]
            assert len(cr.json()["messages"]) == 1

            for idx, text in enumerate(turns):
                mr = c.post(f"{base_url}/api/eval/conversations/{cid}/messages", json={"text": text})
                assert mr.status_code == 200, f"Eval msg failed: {mr.status_code} {mr.text}"
                msgs = mr.json()["messages"]
                if expected == "OPTED_OUT" and idx == 1:
                    assert msgs == [], f"Expected silence after opt-out, got {msgs}"
                else:
                    assert len(msgs) >= 1, f"Expected reply for {label} turn {idx}"

            time.sleep(2.3)
            chk = c.get(f"{tms_base}/v1/shipments/{awb}", headers=tms_headers)
            assert chk.status_code == 200
            ship = chk.json()
            if expected == "REATTEMPT_SCHEDULED":
                assert ship["status"] == "REATTEMPT_SCHEDULED", ship
            elif expected == "PREPAID_PENDING":
                assert ship["payment_mode"] == "PREPAID_PENDING", ship
            elif expected == "RTO_CONFIRMED":
                assert ship["status"] == "RTO_CONFIRMED", ship
            elif expected == "OPTED_OUT":
                assert ship["opted_out"] is True, ship
            print(f"   PASS [{label}] -> TMS verified {expected}")

    print("\nALL 4 LIVE SMOKE TESTS PASSED!")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=os.getenv("APP_BASE_URL", "http://localhost:8000"))
    p.add_argument("--tms-base", default=os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"))
    p.add_argument("--tms-key", default=os.getenv("TMS_TEST_API_KEY", ""))
    args = p.parse_args()
    if not args.tms_key:
        print("ERROR: provide --tms-key or set TMS_TEST_API_KEY")
        sys.exit(1)
    run_smoke(args.url, args.tms_base, args.tms_key)
