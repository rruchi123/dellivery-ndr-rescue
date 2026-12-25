"""In-process Fake TMS ASGI transport with configurable fault injection.

Matches the real probed TMS sandbox shapes in docs/tms_notes.md.
Fault switches:
- fail_500_count: return 500 for the next N requests
- fail_429_count: return 429 + Retry-After for the next N requests
- timeout_count: raise httpx.ReadTimeout for the next N requests
- lose_response_after_write_count: APPLY the write, then raise httpx.ReadTimeout!
- per_page pagination on GET /v1/ndr
- Idempotency-Key deduplication (exact match with real TMS contract)
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class FakeTMS(httpx.AsyncBaseTransport):
    def __init__(self, *, serviceable_pincodes: set[str] | None = None) -> None:
        self.ndrs: dict[str, dict[str, Any]] = {}  # awb -> ndr dict
        self.shipments: dict[str, dict[str, Any]] = {}  # awb -> shipment dict
        self.idempotency_cache: dict[tuple[str, str], dict[str, Any]] = {}  # (endpoint, key) -> resp
        self.write_calls: list[dict[str, Any]] = []  # every write that actually executed (non-replayed)
        self.all_requests: list[tuple[str, str]] = []
        self.serviceable_pincodes = serviceable_pincodes

        # Fault switches
        self.fail_500_count: int = 0
        self.fail_429_count: int = 0
        self.retry_after_seconds: str = "0.05"
        self.timeout_count: int = 0
        self.lose_response_after_write_count: int = 0
        self.lose_response_on_actions: set[str] = set()
        self.fail_write_500_count: int = 0

    def seed_ndr(
        self,
        *,
        awb: str,
        ndr_id: str,
        reason_code: str = "CUSTOMER_NOT_REACHABLE",
        brand: str = "Wakefit",
        city: str = "Bengaluru",
        pincode: str = "560038",
        preferred_language: str | None = "en",
        customer_name: str = "Test Customer",
        phone: str = "9876543210",
        cod_amount: int = 799,
        line1: str = "108, Civil Lines",
        attempted_at: str | None = None,
    ) -> dict[str, Any]:
        ndr = {
            "ndr_id": ndr_id,
            "awb": awb,
            "brand": brand,
            "reason_code": reason_code,
            "courier_remark": "Test remark",
            "attempt_no": 1,
            "attempted_at": attempted_at or _now_iso(),
            "payment_mode": "COD",
            "cod_amount": cod_amount,
            "customer": {
                "name": customer_name,
                "phone": phone,
                "preferred_language": preferred_language,
            },
            "address": {"line1": line1, "city": city, "pincode": pincode},
            "items": [{"sku": "SKU1", "name": "Item", "qty": 1}],
        }
        self.ndrs[awb] = ndr
        self.shipments[awb] = {
            "awb": awb,
            "brand": brand,
            "status": "NDR",
            "payment_mode": "COD",
            "cod_amount": cod_amount,
            "address": {"line1": line1, "city": city, "pincode": pincode},
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"at": ndr["attempted_at"], "event": "DELIVERY_FAILED", "detail": reason_code}],
        }
        return ndr

    def _json_response(self, status_code: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> httpx.Response:
        return httpx.Response(status_code, json=body, headers=headers or {})

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        parsed = urlparse(str(request.url))
        path = parsed.path
        qs = parse_qs(parsed.query)
        method = request.method.upper()
        self.all_requests.append((method, path))

        if self.fail_429_count > 0:
            self.fail_429_count -= 1
            return self._json_response(429, {"error": "rate_limited"}, {"Retry-After": self.retry_after_seconds})

        if self.timeout_count > 0:
            self.timeout_count -= 1
            raise httpx.ReadTimeout("Injected timeout")

        if self.fail_500_count > 0:
            self.fail_500_count -= 1
            return self._json_response(500, {"error": "internal_error"})

        # GET /v1/ndr
        if method == "GET" and path == "/v1/ndr":
            if "awb" in qs:
                awb = qs["awb"][0]
                item = self.ndrs.get(awb)
                data = [{**item, "status": "open" if self.shipments[awb]["status"] == "NDR" else "closed"}] if item else []
                return self._json_response(200, {"data": data, "page": 1, "per_page": 1, "total": len(data), "next_page": None})
            status_f = qs.get("status", ["open"])[0]
            page = int(qs.get("page", ["1"])[0])
            per_page = int(qs.get("per_page", ["50"])[0])
            all_items = [
                n
                for awb, n in self.ndrs.items()
                if (status_f == "open" and self.shipments[awb]["status"] == "NDR")
                or (status_f == "closed" and self.shipments[awb]["status"] != "NDR")
            ]
            start = (page - 1) * per_page
            chunk = all_items[start : start + per_page]
            next_page = page + 1 if start + per_page < len(all_items) else None
            return self._json_response(
                200, {"data": chunk, "page": page, "per_page": per_page, "total": len(all_items), "next_page": next_page}
            )

        # GET /v1/pincodes/{pin}
        m_pin = re.fullmatch(r"/v1/pincodes/([^/]+)", path)
        if method == "GET" and m_pin:
            pin = m_pin.group(1)
            valid = bool(re.fullmatch(r"\d{6}", pin))
            if self.serviceable_pincodes is not None:
                serviceable = valid and (pin in self.serviceable_pincodes)
            else:
                serviceable = valid and pin not in ("999999", "000000", "123456")
            return self._json_response(200, {"pincode": pin, "valid": valid, "serviceable": serviceable})

        # GET /v1/shipments/{awb}
        m_get = re.fullmatch(r"/v1/shipments/([^/]+)", path)
        if method == "GET" and m_get:
            awb = m_get.group(1)
            if awb not in self.shipments:
                return self._json_response(404, {"error": "not_found"})
            return self._json_response(200, self.shipments[awb])

        # POST /v1/shipments/{awb}/{action}
        m_act = re.fullmatch(r"/v1/shipments/([^/]+)/(reattempt|address|payment-mode|rto|opt-out)", path)
        if method == "POST" and m_act:
            awb, action = m_act.group(1), m_act.group(2)
            if awb not in self.shipments:
                return self._json_response(404, {"error": "not_found"})
            if self.fail_write_500_count > 0:
                self.fail_write_500_count -= 1
                return self._json_response(500, {"error": "write_failed"})

            body = json.loads(request.content.decode("utf-8") or "{}")
            idem_key = request.headers.get("Idempotency-Key")
            if idem_key and (path, idem_key) in self.idempotency_cache:
                return self._json_response(200, self.idempotency_cache[(path, idem_key)])

            ship = self.shipments[awb]
            self.write_calls.append({"awb": awb, "action": action, "payload": body, "idempotency_key": idem_key})

            if action == "reattempt":
                ship["status"] = "REATTEMPT_SCHEDULED"
                ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
                ship["timeline"].append({"at": _now_iso(), "event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}: {body.get('note','')}"})
            elif action == "address":
                ship["address"] = {
                    "line1": body["line1"],
                    "landmark": body.get("landmark", ""),
                    "city": body["city"],
                    "pincode": body["pincode"],
                }
                ship["timeline"].append({"at": _now_iso(), "event": "ADDRESS_UPDATED", "detail": f"{body['line1']}, {body['pincode']}"})
            elif action == "payment-mode":
                ship["payment_mode"] = "PREPAID_PENDING"
                ship["payment_link"] = f"https://pay.dellivery.example/{awb}"
                ship["timeline"].append({"at": _now_iso(), "event": "PAYMENT_LINK_SENT", "detail": ship["payment_link"]})
            elif action == "rto":
                ship["status"] = "RTO_CONFIRMED"
                ship["timeline"].append({"at": _now_iso(), "event": "RTO_CONFIRMED", "detail": body.get("reason", "")})
            elif action == "opt-out":
                ship["opted_out"] = True
                ship["timeline"].append({"at": _now_iso(), "event": "CUSTOMER_OPTED_OUT", "detail": ""})

            resp_body = {
                "awb": ship["awb"],
                "status": ship["status"],
                "next_attempt": ship["next_attempt"],
                "address": ship["address"],
                "payment_mode": ship["payment_mode"],
                "payment_link": ship.get("payment_link"),
                "opted_out": ship["opted_out"],
            }
            if idem_key:
                self.idempotency_cache[(path, idem_key)] = resp_body

            if self.lose_response_after_write_count > 0 or action in self.lose_response_on_actions:
                if self.lose_response_after_write_count > 0:
                    self.lose_response_after_write_count -= 1
                self.lose_response_on_actions.discard(action)
                raise httpx.ReadTimeout("Simulated lost response after write succeeded!")

            return self._json_response(200, resp_body)

        # POST /v1/sandbox/ndr
        if method == "POST" and path == "/v1/sandbox/ndr":
            body = json.loads(request.content.decode("utf-8") or "{}")
            awb = f"DLVFAKE{len(self.ndrs) + 1:05d}"
            ndr_id = f"NDRFAKE{len(self.ndrs) + 1:05d}"
            ndr = self.seed_ndr(
                awb=awb,
                ndr_id=ndr_id,
                reason_code=body.get("reason_code", "CUSTOMER_NOT_REACHABLE"),
                preferred_language=body.get("language"),
                customer_name=body.get("customer_name", "Demo"),
            )
            return self._json_response(201, ndr)

        return self._json_response(404, {"error": "unknown_route"})
