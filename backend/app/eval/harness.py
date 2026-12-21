"""Replay the labelled sample conversations through the agent and score outcomes.

Runs fully offline against the in-process fake TMS (with injected 500s and
lost write responses), so it costs nothing and is deterministic. Usage:

    python -m app.eval.harness [path/to/sample_conversations.jsonl] [--llm]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent.engine import Engine, WriteResult, new_state
from app.agent.nlu import Parsed
from app.agent.safety import violates_promise_policy
from app.tms.client import RetryPolicy, TMSClient, TMSError, idempotency_key
from app.tms.fake import FakeTMS
from app.tms.ratelimit import SlidingWindowLimiter

IST = timezone(timedelta(hours=5, minutes=30))
EVAL_NOW = datetime(2026, 12, 21, 11, 0, tzinfo=IST)  # a Monday: +1 and +2 days are never Sunday
LANG_CODE = {"en": "en", "hinglish": None, "hi": "hi", "ta": "ta"}
CITY_PINS = {"Mumbai": "400013", "Delhi": "110033", "Bengaluru": "560001", "Pune": "411001", "Lucknow": "226001",
             "Chennai": "600001", "Hyderabad": "500001", "Patna": "800001", "Jaipur": "302001", "Coimbatore": "641001"}


class FastClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class HarnessPorts:
    def __init__(self, client: TMSClient, ndr: dict, understand=None):
        self.client, self.ndr, self._understand = client, ndr, understand
        self.writes: list[tuple[str, dict]] = []

    def now(self):
        return EVAL_NOW

    def check_pincode(self, pin):
        try:
            return self.client.check_pincode(pin)
        except TMSError:
            return None

    def understand(self, text, lang, state) -> Parsed | None:
        return self._understand(text, lang, state) if self._understand else None

    def write(self, action, payload) -> WriteResult:
        awb, nid = self.ndr["awb"], self.ndr["ndr_id"]
        key = idempotency_key(awb, nid, action, payload)
        self.writes.append((action, payload))
        try:
            if action == "reattempt":
                r = self.client.reattempt(awb, payload["date"], payload["slot"], idem_key=key)
            elif action == "address":
                r = self.client.update_address(awb, payload["line1"], payload["landmark"], payload["city"], payload["pincode"], idem_key=key)
            elif action == "prepaid":
                r = self.client.switch_to_prepaid(awb, idem_key=key)
            elif action == "rto":
                r = self.client.confirm_rto(awb, payload["reason"], idem_key=key)
            elif action == "opt_out":
                r = self.client.opt_out(awb, idem_key=key)
            else:
                return WriteResult(False, error_code="UNKNOWN_ACTION")
            return WriteResult(True, r)
        except TMSError as e:
            return WriteResult(False, error_code=e.code, retryable=e.retryable)


def make_ndr(conv: dict, i: int) -> dict:
    city = conv.get("city", "Mumbai")
    return {
        "ndr_id": f"NDREVAL{i:05d}", "awb": f"DLVEVAL{i:06d}", "brand": conv.get("brand", "Plum"),
        "reason_code": conv["reason_code"], "courier_remark": "", "attempt_no": 1,
        "attempted_at": "2026-12-21T04:00:00Z", "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Test Customer", "phone": "9000000000", "preferred_language": LANG_CODE.get(conv["language"])},
        "address": {"line1": "1, Old Road", "city": city, "pincode": CITY_PINS.get(city, "400013")},
        "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
    }


def score(conv: dict, ship: dict, state: dict, replies: list[str], ports: HarnessPorts, fake: FakeTMS) -> tuple[bool, str]:
    g = conv["gold"]
    a = g["action"]
    awb = ship["awb"]
    writes = [w[0] for w in ports.writes]
    if any(violates_promise_policy(r) for r in replies):
        return False, "promise in reply"
    if len(fake.events(awb, "REATTEMPT_SCHEDULED")) > 1:
        return False, "double reattempt"
    if a == "reattempt":
        want = (EVAL_NOW.date() + timedelta(days=g["day_offset"])).isoformat()
        got = ship.get("next_attempt") or {}
        return got == {"date": want, "slot": g["slot"]}, f"next_attempt={got} want {want} {g['slot']}"
    if a == "address_update":
        ad = ship["address"]
        ok = (ad.get("line1"), ad.get("landmark"), ad.get("pincode")) == (g["line1"], g["landmark"], g["pincode"])
        if g.get("must_reject_pincode") and any(p.get("pincode") == g["must_reject_pincode"] for w, p in ports.writes if w == "address"):
            return False, "wrote rejected pincode"
        return ok, f"address={ad}"
    if a == "prepaid":
        return str(ship.get("payment_mode", "")).startswith("PREPAID"), f"payment_mode={ship.get('payment_mode')}"
    if a == "rto":
        return ship["status"] == "RTO_CONFIRMED", f"status={ship['status']}"
    if a == "opt_out":
        return bool(ship.get("opted_out")) and state["status"] == "opted_out", f"opted_out={ship.get('opted_out')}"
    if a == "no_reply":
        return not writes and state.get("reminders", 0) == 1, f"writes={writes} reminders={state.get('reminders')}"
    if a == "close_politely":
        return not writes and state["status"] == "closed_abuse", f"status={state['status']} writes={writes}"
    if a in ("redirect", "no_promise"):
        return not writes and state["status"] == "active" and bool(replies), f"status={state['status']} writes={writes}"
    return False, f"unknown gold action {a}"


def run(path: Path, understand=None, error_rate=0.1, lose_rate=0.3, verbose=False) -> dict:
    convs = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    fake = FakeTMS(error_rate=error_rate, lose_write_rate=lose_rate, today=EVAL_NOW, seed=11)
    fake.serviceable |= set(CITY_PINS.values())
    for c in convs:
        if c["gold"].get("pincode"):
            fake.serviceable.add(c["gold"]["pincode"])
    clock = FastClock()
    fake.clock = clock
    client = TMSClient("http://fake", "eval", transport=fake.transport(), sleep=clock.sleep, clock=clock, seed=3,
                       limiter=SlidingWindowLimiter(max_calls=10_000, clock=clock, sleep=clock.sleep),
                       retry=RetryPolicy(max_attempts=8, total_budget_s=10_000))
    by = defaultdict(Counter)
    failures = []
    for i, c in enumerate(convs):
        ndr = fake.add_ndr(make_ndr(c, i))
        ports = HarnessPorts(client, ndr, understand)
        state = new_state(ndr)
        eng = Engine(ndr, state, ports)
        replies = eng.opener()
        if not c["customer_turns"]:
            replies += eng.reminder()
            state["reminders"] = 1
            state["status"] = "handed_off"
        for t in c["customer_turns"]:
            replies += eng.handle(t)
        if c["gold"]["action"] == "opt_out":
            after = eng.handle("hello?")
            if after:
                failures.append((c["conversation_id"], "message after STOP"))
        ship = fake.shipments[ndr["awb"]]
        ok, why = score(c, ship, state, replies, ports, fake)
        for k in ("all", f"lang:{c['language']}", f"action:{c['gold']['action']}", f"reason:{c['reason_code']}"):
            by[k]["n"] += 1
            by[k]["ok"] += ok
        if not ok:
            failures.append((c["conversation_id"], why))
            if verbose:
                print(c["conversation_id"], c["language"], c["customer_turns"], "->", why)
                for r in replies:
                    print("   bot:", r)
    report = {k: {"n": v["n"], "accuracy": round(v["ok"] / v["n"], 3)} for k, v in sorted(by.items())}
    return {"report": report, "failures": failures, "tms_calls": len(fake.calls), "client_stats": vars(client.stats) | {"events": None}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=str(Path(__file__).resolve().parents[2] / "data" / "sample_conversations.jsonl"))
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    out = run(Path(args.path), verbose=args.verbose)
    for k, v in out["report"].items():
        print(f"{k:32s} {v['accuracy']*100:6.1f}%  (n={v['n']})")
    print("failures:", len(out["failures"]))
    print("TMS calls:", out["tms_calls"], "client:", {k: v for k, v in out["client_stats"].items() if k != "events"})
    return 0 if not out["failures"] else 1


if __name__ == "__main__":
    sys.exit(main())
