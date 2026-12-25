"""Resilient TMS HTTP client.

Features:
- Per-API-key async token bucket strictly below 30 requests/minute (default 26 rpm).
- Interactive priority ahead of background sync (dual semaphore / priority waiter queue).
- Honours Retry-After on HTTP 429.
- Exponential backoff with jitter on 5xx / network errors, bounded total wait.
- Full pagination helper for GET /v1/ndr.
- Safe write verification helper when a write hits timeout/5xx/lost response.
"""
from __future__ import annotations

import asyncio
import hashlib
import heapq
import logging
import random
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class TMSError(Exception):
    """Raised on unrecoverable TMS errors."""

    def __init__(self, message: str, *, status_code: int | None = None, outcome_unknown: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.outcome_unknown = outcome_unknown


class _PriorityRateLimiter:
    """Async per-key token bucket giving priority 0 (interactive) ahead of priority 1 (background)."""

    def __init__(self, rate_per_minute: float = 26.0, burst: float = 4.0) -> None:
        self.rate_per_sec = rate_per_minute / 60.0
        self.capacity = burst
        self.tokens = burst
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._seq = 0
        self._dispatcher_running = False

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_sec)
        self.last_refill = now

    async def acquire(self, *, interactive: bool = True, max_wait: float = 45.0) -> None:
        loop = asyncio.get_running_loop()
        priority = 0 if interactive else 1
        fut: asyncio.Future[None] = loop.create_future()
        async with self._lock:
            self._refill()
            if not self._waiters and self.tokens >= 1.0:
                self.tokens -= 1.0
                return
            self._seq += 1
            heapq.heappush(self._waiters, (priority, self._seq, fut))
            if not self._dispatcher_running:
                self._dispatcher_running = True
                asyncio.create_task(self._dispatch())
        try:
            await asyncio.wait_for(fut, timeout=max_wait)
        except asyncio.TimeoutError as exc:
            raise TMSError("Timed out waiting for TMS rate limiter", outcome_unknown=False) from exc

    async def _dispatch(self) -> None:
        while True:
            async with self._lock:
                self._refill()
                while self._waiters and self._waiters[0][2].done():
                    heapq.heappop(self._waiters)
                if not self._waiters:
                    self._dispatcher_running = False
                    return
                if self.tokens >= 1.0:
                    _, _, fut = heapq.heappop(self._waiters)
                    if not fut.done():
                        self.tokens -= 1.0
                        fut.set_result(None)
                    continue
                wait = max(0.02, (1.0 - self.tokens) / self.rate_per_sec)
            await asyncio.sleep(wait)


# Shared per-key limiters across client instances (keyed by SHA-256 of api key, never raw key).
_KEY_LIMITERS: dict[str, _PriorityRateLimiter] = {}


def get_key_limiter(api_key: str, rpm: float = 26.0) -> _PriorityRateLimiter:
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
    limiter = _KEY_LIMITERS.get(digest)
    if limiter is None:
        limiter = _PriorityRateLimiter(rate_per_minute=rpm, burst=4.0)
        _KEY_LIMITERS[digest] = limiter
    return limiter


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        return None


def shipment_matches_action(shipment: dict[str, Any], action: str, payload: dict[str, Any]) -> bool:
    """Inspect GET /v1/shipments/{awb} to confirm whether a write actually landed."""
    status = str(shipment.get("status") or "").upper()
    if action == "reattempt":
        na = shipment.get("next_attempt") or {}
        if (
            status == "REATTEMPT_SCHEDULED"
            and na.get("date") == payload.get("date")
            and na.get("slot") == payload.get("slot")
        ):
            return True
        target = f"{payload.get('date')} {payload.get('slot')}"
        return any(
            ev.get("event") == "REATTEMPT_SCHEDULED" and target in str(ev.get("detail") or "")
            for ev in (shipment.get("timeline") or [])
        )
    if action == "address":
        addr = shipment.get("address") or {}
        want_lm = str(payload.get("landmark") or "").strip()
        got_lm = str(addr.get("landmark") or "").strip()
        return (
            str(addr.get("line1") or "").strip() == str(payload.get("line1") or "").strip()
            and str(addr.get("pincode") or "").strip() == str(payload.get("pincode") or "").strip()
            and (not want_lm or got_lm == want_lm)
        )
    if action == "payment-mode":
        pm = str(shipment.get("payment_mode") or "").upper()
        return pm in ("PREPAID_PENDING", "PREPAID")
    if action == "rto":
        return status == "RTO_CONFIRMED"
    if action == "opt-out":
        return bool(shipment.get("opted_out")) is True
    return False


class TMSClient:
    """Async client for the Dellivery TMS REST API."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_per_minute: float = 26.0,
        timeout_seconds: float = 12.0,
        max_total_wait: float = 35.0,
        max_retries: int = 4,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._transport = transport
        self._timeout = timeout_seconds
        self._max_total_wait = max_total_wait
        self._max_retries = max_retries
        # Custom transports (FakeTMS in tests) can use a dedicated high-speed limiter
        # or test real limiting when explicitly set.
        if transport is not None and rate_per_minute >= 1000:
            self._limiter = _PriorityRateLimiter(rate_per_minute=rate_per_minute, burst=50.0)
        else:
            self._limiter = get_key_limiter(api_key, rpm=rate_per_minute)
        self._pincode_cache: dict[str, dict[str, Any]] = {}

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        interactive: bool = True,
    ) -> dict[str, Any]:
        started = time.monotonic()
        last_err: Exception | None = None
        is_write = method.upper() != "GET"

        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=self._timeout, transport=self._transport
        ) as client:
            for attempt in range(self._max_retries + 1):
                elapsed = time.monotonic() - started
                if elapsed >= self._max_total_wait:
                    break
                remaining = max(0.5, self._max_total_wait - elapsed)
                await self._limiter.acquire(interactive=interactive, max_wait=remaining)
                try:
                    resp = await client.request(
                        method,
                        path,
                        params=params,
                        json=json_body,
                        headers=self._headers(idempotency_key),
                    )
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_err = exc
                    logger.warning("TMS %s %s network error (attempt %d): %s", method, path, attempt + 1, type(exc).__name__)
                    # For writes, return immediately on timeout/network error so caller can READ
                    # shipment state before deciding whether to retry with the same Idempotency-Key.
                    if is_write or attempt == self._max_retries:
                        break
                    await self._backoff(attempt, started)
                    continue

                if resp.status_code == 429:
                    ra = _parse_retry_after(resp.headers.get("Retry-After"))
                    delay = ra if ra is not None else min(10.0, 1.5 * (2**attempt))
                    logger.warning("TMS 429 on %s %s, waiting %.2fs", method, path, delay)
                    if time.monotonic() - started + delay > self._max_total_wait:
                        last_err = TMSError("TMS rate limited beyond wait budget", status_code=429)
                        break
                    await asyncio.sleep(delay + random.uniform(0.05, 0.25))
                    last_err = TMSError("TMS rate limited (429)", status_code=429)
                    continue

                if resp.status_code >= 500:
                    last_err = TMSError(f"TMS {resp.status_code}", status_code=resp.status_code, outcome_unknown=is_write)
                    logger.warning("TMS %d on %s %s (attempt %d)", resp.status_code, method, path, attempt + 1)
                    if is_write or attempt == self._max_retries:
                        break
                    await self._backoff(attempt, started)
                    continue

                if resp.status_code >= 400:
                    raise TMSError(
                        f"TMS client error {resp.status_code}",
                        status_code=resp.status_code,
                        outcome_unknown=False,
                    )

                try:
                    return resp.json()
                except ValueError as exc:
                    last_err = TMSError("TMS returned invalid JSON", status_code=resp.status_code, outcome_unknown=is_write)
                    break

        raise TMSError(
            f"TMS {method} {path} failed after retries: {last_err}",
            status_code=getattr(last_err, "status_code", None),
            outcome_unknown=is_write,
        )

    async def _backoff(self, attempt: int, started: float) -> None:
        base = min(6.0, 0.5 * (2**attempt))
        jitter = random.uniform(0.05, 0.35)
        wait = min(base + jitter, max(0.05, self._max_total_wait - (time.monotonic() - started)))
        await asyncio.sleep(wait)

    async def get_ndr_page(
        self,
        *,
        status: str | None = "open",
        page: int = 1,
        per_page: int = 50,
        awb: str | None = None,
        interactive: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if awb:
            params = {"awb": awb}
        elif status:
            params["status"] = status
        return await self._request("GET", "/v1/ndr", params=params, interactive=interactive)

    async def get_ndr_by_awb(self, awb: str, *, interactive: bool = True) -> dict[str, Any] | None:
        body = await self.get_ndr_page(awb=awb, status=None, interactive=interactive)
        items = body.get("data") or []
        return items[0] if items else None

    async def list_all_open_ndrs(self, *, max_pages: int = 100, per_page: int = 50) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page: int | None = 1
        seen_pages = 0
        while page is not None and seen_pages < max_pages:
            body = await self.get_ndr_page(status="open", page=page, per_page=per_page, interactive=False)
            results.extend(body.get("data") or [])
            next_p = body.get("next_page")
            page = int(next_p) if next_p else None
            seen_pages += 1
        return results

    async def get_shipment(self, awb: str, *, interactive: bool = True) -> dict[str, Any]:
        return await self._request("GET", f"/v1/shipments/{awb}", interactive=interactive)

    async def check_pincode(self, pincode: str, *, interactive: bool = True) -> dict[str, Any]:
        cached = self._pincode_cache.get(pincode)
        if cached is not None:
            return cached
        res = await self._request("GET", f"/v1/pincodes/{pincode}", interactive=interactive)
        self._pincode_cache[pincode] = res
        return res

    async def register_webhook(self, url: str) -> dict[str, Any]:
        return await self._request("POST", "/v1/webhooks", json_body={"url": url}, interactive=False)

    async def create_sandbox_ndr(
        self, *, reason_code: str, language: str | None, customer_name: str
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"reason_code": reason_code, "customer_name": customer_name}
        if language is not None:
            body["language"] = language
        return await self._request("POST", "/v1/sandbox/ndr", json_body=body, interactive=True)

    async def execute_write_with_verify(
        self,
        *,
        awb: str,
        action: str,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str,
        interactive: bool = True,
    ) -> tuple[str, dict[str, Any] | None, str | None]:
        """Execute a TMS write with idempotency key and lost-response recovery.

        Returns (status, response_snapshot, error_message) where status is:
        - "confirmed": write succeeded (or verified present on shipment after timeout/5xx)
        - "unknown": response lost and verification read could not confirm yet
        - "failed": deterministic 4xx client error
        """
        try:
            resp = await self._request(
                "POST",
                endpoint,
                json_body=payload,
                idempotency_key=idempotency_key,
                interactive=interactive,
            )
            return "confirmed", resp, None
        except TMSError as exc:
            if not exc.outcome_unknown:
                return "failed", None, str(exc)
            # Timeout / 5xx / lost response: READ the shipment before retrying!
            logger.warning("TMS write outcome unknown for %s %s; verifying shipment state", awb, action)
            try:
                shipment = await self.get_shipment(awb, interactive=interactive)
                if shipment_matches_action(shipment, action, payload):
                    logger.info("Verified write landed on %s for %s despite lost response", awb, action)
                    return "confirmed", shipment, None
            except TMSError:
                return "unknown", None, "Write timed out and verification read failed"

            # Not landed yet — retry ONCE with the exact same Idempotency-Key.
            try:
                resp = await self._request(
                    "POST",
                    endpoint,
                    json_body=payload,
                    idempotency_key=idempotency_key,
                    interactive=interactive,
                )
                return "confirmed", resp, None
            except TMSError as retry_exc:
                if retry_exc.outcome_unknown:
                    try:
                        shipment2 = await self.get_shipment(awb, interactive=interactive)
                        if shipment_matches_action(shipment2, action, payload):
                            return "confirmed", shipment2, None
                    except TMSError:
                        pass
                    return "unknown", None, str(retry_exc)
                return "failed", None, str(retry_exc)
