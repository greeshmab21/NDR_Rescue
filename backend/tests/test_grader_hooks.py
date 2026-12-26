"""Grader-style runs of the eval hooks against a misbehaving TMS: random 5xx, 429s, and
writes that land on the server but whose response is lost (500 or timeout)."""
from datetime import timezone

import pytest
from fastapi.testclient import TestClient

from app.agent.llm import LLMRouter
from app.config import Settings
from app.db import Database
from app.main import create_app
from app.service import Service
from app.tms.fake import FakeTMS
from tests.test_api import IST, Clock


def make(tmp_path, monkeypatch, **fake_kw):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("AUTO_CREATE_TENANT", "false")
    clock = Clock()
    fake = FakeTMS(today=clock.now.astimezone(IST), seed=fake_kw.pop("seed", 3), **fake_kw)
    fake.clock = clock.m
    fake.seed_sample(6)
    fake.ndrs[1]["reason_code"] = "ADDRESS_ISSUE"
    fake.ndrs[2]["reason_code"] = "COD_NOT_READY"
    st = Settings(database_url=f"sqlite:///{tmp_path}/g.db", eval_hooks_enabled=True, worker_enabled=False, tms_rpm=1000)
    svc = Service(st, Database(st.database_url), transport=fake.transport(), llm=LLMRouter(), clock=clock, sleep=clock.sleep, mono=clock.m)
    app = create_app(st, svc, start_worker=False)
    return TestClient(app), fake, clock, svc


def start(c, awb):
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "grader-key"})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"], [m["text"] for m in r.json()["messages"]]


def say(c, cid, text):
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


FLOWS = {
    "reattempt": ("DLVTEST000000", ["tomorrow evening", "yes"], "REATTEMPT_SCHEDULED"),
    "address": ("DLVTEST000001", ["Flat 4, Hill Road, near SBI ATM, 400052", "yes", "5"], "ADDRESS_UPDATED"),
    "prepaid": ("DLVTEST000002", ["I'll pay online", "yes"], "PAYMENT_MODE_CHANGED"),
    "rto": ("DLVTEST000003", ["I don't want it", "yes"], "RTO_CONFIRMED"),
    "opt_out": ("DLVTEST000004", ["STOP"], "OPTED_OUT"),
}

MODES = {
    "lost_as_500": dict(lose_write_rate=1.0),
    "lost_as_timeout": dict(lose_write_rate=1.0, lose_as_timeout=True),
    "lost_no_idempotency": dict(lose_write_rate=1.0, honour_idempotency=False),
    "flaky_and_rate_limited": dict(error_rate=0.3, lose_write_rate=0.5, rpm=6),
}


@pytest.mark.parametrize("mode", list(MODES))
@pytest.mark.parametrize("flow", list(FLOWS))
def test_every_action_lands_exactly_once(tmp_path, monkeypatch, mode, flow):
    c, fake, clock, svc = make(tmp_path, monkeypatch, **MODES[mode])
    awb, msgs, event = FLOWS[flow]
    with c:
        cid, opener = start(c, awb)
        assert opener
        replies = []
        for m in msgs:
            replies += say(c, cid, m)
        say(c, cid, msgs[-1])  # graders repeat themselves
        names = [e["event"] for e in fake.shipments[awb]["timeline"]]
        assert names.count(event) == 1, names
        if flow != "opt_out":
            assert not any("couldn't" in r.lower() or "try again" in r.lower() for r in replies), replies
        if flow == "opt_out":
            assert say(c, cid, "hello?") == []


def test_tms_down_never_claims_success(tmp_path, monkeypatch):
    c, fake, clock, svc = make(tmp_path, monkeypatch)
    with c:
        cid, _ = start(c, "DLVTEST000000")
        say(c, cid, "tomorrow evening")
        fake.error_rate = 1.0
        r = say(c, cid, "yes")
        assert fake.shipments["DLVTEST000000"]["next_attempt"] is None
        assert not any("booked" in x.lower() for x in r), r
        assert r  # the customer is told something


def test_start_survives_flaky_reads(tmp_path, monkeypatch):
    c, fake, clock, svc = make(tmp_path, monkeypatch, error_rate=0.6, seed=9)
    with c:
        cid, opener = start(c, "DLVTEST000005")
        assert cid and opener


def test_unknown_conversation_is_404(tmp_path, monkeypatch):
    c, *_ = make(tmp_path, monkeypatch)
    with c:
        assert c.post("/api/eval/conversations/nope/messages", json={"text": "hi"}).status_code == 404
