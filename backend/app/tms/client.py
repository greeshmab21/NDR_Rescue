"""Client for the Dellivery TMS sandbox.

Handles the three ways the TMS misbehaves:
  * 30 requests/minute per key  -> per-key limiter + Retry-After on 429
  * random 5xx / timeouts        -> exponential backoff with jitter
  * writes whose response is lost -> every write carries a stable
    Idempotency-Key, and after an ambiguous failure we read the shipment back
    to see whether the change already landed before trying again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

import httpx

from .ratelimit import RateLimitTimeout, SlidingWindowLimiter, limiter_for

log = logging.getLogger("tms")

RETRYABLE_STATUS = {500, 502, 503, 504}


class TMSError(Exception):
    def __init__(self, status: int | None, code: str, message: str, body: Any = None):
        super().__init__(f"TMS {status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.body = body

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status in RETRYABLE_STATUS or self.status == 429


def idempotency_key(awb: str, ndr_id: str | None, action: str, payload: dict | None = None) -> str:
    """Stable key for one business outcome. Same outcome -> same key, forever."""
    raw = json.dumps([awb, ndr_id or "", action, payload or {}], sort_keys=True, ensure_ascii=False)
    return f"ndr-{action}-{hashlib.sha256(raw.encode()).hexdigest()[:32]}"


@dataclass
class RetryPolicy:
    max_attempts: int = 5
    base_delay_s: float = 0.5
    max_delay_s: float = 8.0
    total_budget_s: float = 90.0  # eval hook must answer within a request timeout

    def delay(self, attempt: int, rng: random.Random) -> float:
        cap = min(self.max_delay_s, self.base_delay_s * (2 ** (attempt - 1)))
        return rng.uniform(cap / 2, cap)  # "equal jitter"


@dataclass
class CallStats:
    requests: int = 0
    retries: int = 0
    rate_limited: int = 0
    server_errors: int = 0
    verified_after_failure: int = 0
    events: list[dict] = field(default_factory=list)


class TMSClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout_s: float = 15.0,
        retry: RetryPolicy | None = None,
        limiter: SlidingWindowLimiter | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        seed: int | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.retry = retry or RetryPolicy()
        self.limiter = limiter or limiter_for(api_key)
        self._sleep = sleep
        self._clock = clock
        self._rng = random.Random(seed)
        self.stats = CallStats()
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_s,
            transport=transport,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )

    # ------------------------------------------------------------------ core
    def close(self) -> None:
        self._http.close()

    def _send_once(self, method: str, path: str, *, params=None, body=None, idem_key=None) -> Any:
        headers = {"Idempotency-Key": idem_key} if idem_key else None
        self.stats.requests += 1
        try:
            resp = self._http.request(method, path, params=params, json=body, headers=headers)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TMSError(None, "NETWORK", type(exc).__name__) from exc
        if resp.status_code < 400:
            return resp.json() if resp.content else None
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        e = TMSError(resp.status_code, err.get("code", "HTTP_ERROR"), err.get("message", resp.text[:200]), err)
        if resp.status_code == 429:
            retry_after = float(resp.headers.get("Retry-After", "30") or 30)
            self.limiter.block_for(retry_after)
            e.retry_after = retry_after  # type: ignore[attr-defined]
        raise e

    def _request(
        self,
        method: str,
        path: str,
        *,
        params=None,
        body=None,
        idem_key: str | None = None,
        verify: Callable[[], Any] | None = None,
    ) -> Any:
        """Send with rate limiting and retries.

        For writes, `verify` is called after an ambiguous failure (5xx/network):
        it returns the current shipment if the write already landed, else None.
        """
        is_write = method != "GET"
        if is_write and not idem_key:
            raise ValueError("writes must carry an Idempotency-Key")
        start = self._clock()
        attempt = 0
        last: TMSError | None = None
        while True:
            attempt += 1
            budget_left = self.retry.total_budget_s - (self._clock() - start)
            try:
                self.limiter.acquire(max_wait_s=max(0.0, budget_left))
            except RateLimitTimeout as exc:
                raise TMSError(429, "RATE_BUDGET", str(exc)) from exc
            try:
                return self._send_once(method, path, params=params, body=body, idem_key=idem_key)
            except TMSError as e:
                last = e
                if not e.retryable:
                    raise
                if e.status == 429:
                    self.stats.rate_limited += 1
                else:
                    self.stats.server_errors += 1
                    # Ambiguous failure on a write: the change may have landed.
                    if is_write and verify is not None:
                        try:
                            landed = verify()
                        except TMSError:
                            landed = None
                        if landed is not None:
                            self.stats.verified_after_failure += 1
                            log.info("write %s %s landed despite %s", method, path, e.code)
                            return landed
            if attempt >= self.retry.max_attempts:
                raise last
            delay = getattr(last, "retry_after", None) if last.status == 429 else self.retry.delay(attempt, self._rng)
            if self._clock() - start + (delay or 0) > self.retry.total_budget_s:
                raise last
            self.stats.retries += 1
            if last.status != 429:  # 429 wait is enforced by the limiter itself
                self._sleep(delay)

    # ------------------------------------------------------------------ reads
    def iter_ndrs(self, status: str = "open", per_page: int = 50) -> Iterator[dict]:
        page: int | None = 1
        while page is not None:
            data = self._request("GET", "/v1/ndr", params={"status": status, "page": page, "per_page": per_page})
            yield from data.get("data", [])
            page = data.get("next_page")

    def get_ndr(self, awb: str) -> dict | None:
        data = self._request("GET", "/v1/ndr", params={"awb": awb})
        rows = data.get("data", [])
        return rows[0] if rows else None

    def get_shipment(self, awb: str) -> dict:
        return self._request("GET", f"/v1/shipments/{awb}")

    def check_pincode(self, pincode: str) -> dict:
        return self._request("GET", f"/v1/pincodes/{pincode}")

    # ----------------------------------------------------------------- writes
    def _write(self, awb: str, action: str, path_suffix: str, body: dict, idem_key: str, landed: Callable[[dict], bool]):
        def verify():
            ship = self.get_shipment(awb)
            return ship if landed(ship) else None

        return self._request("POST", f"/v1/shipments/{awb}/{path_suffix}", body=body, idem_key=idem_key, verify=verify)

    def reattempt(self, awb: str, date: str, slot: str, note: str = "", *, idem_key: str) -> dict:
        body = {"date": date, "slot": slot, "note": note}
        return self._write(
            awb, "reattempt", "reattempt", body, idem_key,
            lambda s: (s.get("next_attempt") or {}) == {"date": date, "slot": slot},
        )

    def update_address(self, awb: str, line1: str, landmark: str, city: str, pincode: str, *, idem_key: str) -> dict:
        body = {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
        return self._write(
            awb, "address", "address", body, idem_key,
            lambda s: (s.get("address") or {}).get("line1") == line1 and (s.get("address") or {}).get("pincode") == pincode,
        )

    def switch_to_prepaid(self, awb: str, *, idem_key: str) -> dict:
        return self._write(
            awb, "prepaid", "payment-mode", {"mode": "prepaid"}, idem_key,
            lambda s: str(s.get("payment_mode", "")).upper().startswith("PREPAID"),
        )

    def confirm_rto(self, awb: str, reason: str, *, idem_key: str) -> dict:
        return self._write(awb, "rto", "rto", {"reason": reason}, idem_key, lambda s: s.get("status") == "RTO_CONFIRMED")

    def opt_out(self, awb: str, *, idem_key: str) -> dict:
        return self._write(awb, "opt_out", "opt-out", {}, idem_key, lambda s: bool(s.get("opted_out")))

    # ---------------------------------------------------------------- sandbox
    def create_sandbox_ndr(self, reason_code: str, language: str = "en", customer_name: str = "Test Customer") -> dict:
        key = idempotency_key("sandbox", None, "create_ndr", {"r": reason_code, "t": time.time_ns()})
        return self._request(
            "POST", "/v1/sandbox/ndr",
            body={"reason_code": reason_code, "language": language, "customer_name": customer_name},
            idem_key=key,
        )

    @staticmethod
    def create_tenant(base_url: str, name: str, transport: httpx.BaseTransport | None = None) -> dict:
        with httpx.Client(base_url=base_url.rstrip("/"), timeout=15, transport=transport) as c:
            for attempt in range(5):
                r = c.post("/v1/sandbox/tenants", json={"name": name})
                if r.status_code < 500:
                    r.raise_for_status()
                    return r.json()
                time.sleep(0.5 * 2 ** attempt)
            r.raise_for_status()
            return r.json()
