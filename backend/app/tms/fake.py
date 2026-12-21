"""In-process fake of the Dellivery TMS for tests and offline dev.

Reproduces the sandbox's documented behaviour plus the failure modes the
graders use: random 5xx, 429 after N calls/min, and writes that succeed on the
server but whose response is lost (returned as 500 or a timeout).
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class FakeTMS:
    error_rate: float = 0.0          # chance a request fails with 500 before doing anything
    lose_write_rate: float = 0.0     # chance a write is applied but its response is lost
    lose_as_timeout: bool = False    # lost response surfaces as a timeout instead of 500
    honour_idempotency: bool = True
    rpm: int | None = None           # rate limit per minute, None = unlimited
    today: datetime | None = None    # IST "today" override for date-window tests
    seed: int = 7
    clock: callable = time.monotonic
    shipments: dict = field(default_factory=dict)
    ndrs: list = field(default_factory=list)
    idem: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)
    serviceable: set = field(default_factory=lambda: {"400013", "400021", "110016", "110033", "226010", "560038", "600020", "641012", "800012", "411021", "400012", "400052"})

    def __post_init__(self):
        self._rng = random.Random(self.seed)
        self._window: list[float] = []

    # ----------------------------------------------------------- seeding
    def add_ndr(self, ndr: dict) -> dict:
        ndr = json.loads(json.dumps(ndr))
        self.ndrs.append(ndr)
        self.shipments[ndr["awb"]] = {
            "awb": ndr["awb"], "brand": ndr.get("brand"), "status": "NDR",
            "payment_mode": ndr.get("payment_mode", "COD"), "cod_amount": ndr.get("cod_amount"),
            "address": dict(ndr["address"]), "next_attempt": None, "opted_out": False, "payment_link": None,
            "timeline": [{"at": ndr.get("attempted_at"), "event": "DELIVERY_FAILED", "detail": ndr["reason_code"]}],
        }
        return ndr

    def seed_sample(self, n: int = 3, prefix: str = "DLVTEST") -> list[dict]:
        out = []
        for i in range(n):
            out.append(self.add_ndr({
                "ndr_id": f"NDRTEST{i:05d}", "awb": f"{prefix}{i:06d}", "brand": "Plum",
                "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off",
                "attempt_no": 1, "attempted_at": "2026-12-21T04:00:00Z", "payment_mode": "COD", "cod_amount": 499,
                "customer": {"name": "Test Customer", "phone": "9000000000", "preferred_language": "en"},
                "address": {"line1": "1, Test Road", "city": "Mumbai", "pincode": "400013"},
                "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
            }))
        return out

    def events(self, awb: str, event: str) -> list[dict]:
        return [t for t in self.shipments[awb]["timeline"] if t["event"] == event]

    # ----------------------------------------------------------- transport
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def _json(self, status: int, body, headers=None) -> httpx.Response:
        return httpx.Response(status, json=body, headers=headers)

    def _err(self, status: int, code: str, msg: str, headers=None) -> httpx.Response:
        return self._json(status, {"error": {"code": code, "message": msg}}, headers)

    def _today(self):
        return (self.today or datetime.now(IST)).date()

    def handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        now = self.clock()
        if self.rpm is not None:
            self._window = [t for t in self._window if now - t < 60]
            if len(self._window) >= self.rpm:
                wait = int(60 - (now - self._window[0])) + 1
                return self._err(429, "RATE_LIMITED", "Too many requests", {"Retry-After": str(wait)})
            self._window.append(now)
        if self._rng.random() < self.error_rate:
            return self._err(500, "INTERNAL", "Upstream timeout")

        parts = [p for p in path.split("/") if p]
        q = request.url.params
        if method == "GET" and parts == ["v1", "ndr"]:
            if "awb" in q:
                rows = [n for n in self.ndrs if n["awb"] == q["awb"]]
                return self._json(200, {"data": rows, "page": 1, "per_page": 50, "total": len(rows), "next_page": None})
            status = q.get("status", "open")
            rows = [n for n in self.ndrs if (self.shipments[n["awb"]]["status"] == "NDR") == (status == "open")]
            page, per = int(q.get("page", 1)), int(q.get("per_page", 50))
            chunk = rows[(page - 1) * per: page * per]
            nxt = page + 1 if page * per < len(rows) else None
            return self._json(200, {"data": chunk, "page": page, "per_page": per, "total": len(rows), "next_page": nxt})
        if method == "GET" and parts[:2] == ["v1", "pincodes"] and len(parts) == 3:
            pin = parts[2]
            valid = pin.isdigit() and len(pin) == 6
            return self._json(200, {"pincode": pin, "valid": valid, "serviceable": valid and pin in self.serviceable})
        if parts[:2] == ["v1", "shipments"] and len(parts) >= 3:
            awb = parts[2]
            ship = self.shipments.get(awb)
            if ship is None:
                return self._err(404, "NOT_FOUND", "No such shipment")
            if method == "GET" and len(parts) == 3:
                return self._json(200, ship)
            if method == "POST" and len(parts) == 4:
                return self._write(request, ship, parts[3])
        return self._err(404, "NOT_FOUND", "No route")

    def _write(self, request: httpx.Request, ship: dict, action: str) -> httpx.Response:
        key = request.headers.get("Idempotency-Key")
        if key and self.honour_idempotency and key in self.idem:
            return self._json(200, self.idem[key])
        body = json.loads(request.content or b"{}")
        at = datetime.now(timezone.utc).isoformat()
        if action == "reattempt":
            today = self._today()
            try:
                d = datetime.strptime(body.get("date", ""), "%Y-%m-%d").date()
            except ValueError:
                return self._err(422, "BAD_DATE", "date must be YYYY-MM-DD")
            if not (today <= d <= today + timedelta(days=3)) or d.weekday() == 6:
                return self._err(422, "BAD_DATE", f"date must be between {today} and {today + timedelta(days=3)}, not Sunday")
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return self._err(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
            ship["status"] = "REATTEMPT_SCHEDULED"
            ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            ship["timeline"].append({"at": at, "event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}"})
        elif action == "address":
            pin = str(body.get("pincode", ""))
            if not (pin.isdigit() and len(pin) == 6) or pin not in self.serviceable:
                return self._err(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
            ship["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode")}
            ship["timeline"].append({"at": at, "event": "ADDRESS_UPDATED", "detail": pin})
        elif action == "payment-mode":
            ship["payment_mode"] = "PREPAID_PENDING"
            ship["payment_link"] = f"https://pay.dellivery.example/{ship['awb']}"
            ship["timeline"].append({"at": at, "event": "PAYMENT_MODE_CHANGED", "detail": "prepaid"})
        elif action == "rto":
            ship["status"] = "RTO_CONFIRMED"
            ship["timeline"].append({"at": at, "event": "RTO_CONFIRMED", "detail": body.get("reason", "")})
        elif action == "opt-out":
            ship["opted_out"] = True
            ship["timeline"].append({"at": at, "event": "OPTED_OUT", "detail": ""})
        else:
            return self._err(404, "NOT_FOUND", "No route")
        result = {k: ship[k] for k in ("awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out")}
        result = json.loads(json.dumps(result))
        if key:
            self.idem[key] = result
        if self._rng.random() < self.lose_write_rate:
            if self.lose_as_timeout:
                raise httpx.ReadTimeout("response lost", request=request)
            return self._err(500, "INTERNAL", "Upstream timeout")
        return self._json(200, result)
