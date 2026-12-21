"""End-to-end through the HTTP API, with the eval hooks and a failing fake TMS."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.agent.llm import LLMRouter
from app.config import Settings
from app.db import Database
from app.main import create_app
from app.service import Service
from app.tms.fake import FakeTMS

IST = timezone(timedelta(hours=5, minutes=30))


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # Monday 10:30 IST
        self.mono = 0.0

    def __call__(self):
        return self.now

    def m(self):
        return self.mono

    def sleep(self, s):
        self.mono += s


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    clock = Clock()
    fake = FakeTMS(today=clock.now.astimezone(IST), error_rate=0.15, lose_write_rate=0.5, seed=5)
    fake.clock = clock.m
    fake.seed_sample(5)
    st = Settings(database_url=f"sqlite:///{tmp_path}/t.db", eval_hooks_enabled=True, worker_enabled=False, tms_rpm=1000)
    svc = Service(st, Database(st.database_url), transport=fake.transport(), llm=LLMRouter(), clock=clock, sleep=clock.sleep, mono=clock.m)
    monkeypatch.setenv("AUTO_CREATE_TENANT", "false")
    app = create_app(st, svc, start_worker=False)
    with TestClient(app) as c:
        yield c, fake, clock, svc


def start(c, awb="DLVTEST000000"):
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "grader-key"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["conversation_id"] and body["messages"][0]["text"]
    return body["conversation_id"]


def say(c, cid, text):
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


def test_eval_reschedule_exactly_once(env):
    c, fake, _, _ = env
    cid = start(c)
    say(c, cid, "Main ghar pe nahi tha, kal shaam theek hai")
    out = say(c, cid, "Haan sahi hai")
    assert out and "book" in out[0].lower() or "ho gaya" in out[0].lower()
    ship = fake.shipments["DLVTEST000000"]
    assert ship["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
    assert len(fake.events("DLVTEST000000", "REATTEMPT_SCHEDULED")) == 1
    say(c, cid, "Haan sahi hai")  # graders may repeat themselves
    assert len(fake.events("DLVTEST000000", "REATTEMPT_SCHEDULED")) == 1


def test_eval_start_twice_returns_same_conversation(env):
    c, *_ = env
    assert start(c) == start(c)


def test_unknown_awb_is_404(env):
    c, *_ = env
    r = c.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "grader-key"})
    assert r.status_code == 404


def test_stop_then_silence(env):
    c, fake, _, _ = env
    cid = start(c, "DLVTEST000001")
    assert say(c, cid, "STOP")
    assert fake.shipments["DLVTEST000001"]["opted_out"] is True
    assert say(c, cid, "kal subah aa jao") == []


def test_reminder_then_handoff(env):
    c, fake, clock, svc = env
    cid = start(c, "DLVTEST000002")
    clock.now += timedelta(minutes=29)
    assert c.post("/api/console/tick").json()["reminders"] == 0
    clock.now += timedelta(minutes=2)
    assert c.post("/api/console/tick").json()["reminders"] == 1
    clock.now += timedelta(minutes=10)
    assert c.post("/api/console/tick").json()["reminders"] == 0  # only one reminder
    clock.now += timedelta(minutes=25)
    assert c.post("/api/console/tick").json()["handoffs"] == 1
    conv = c.get(f"/api/console/conversations/{cid}").json()
    assert conv["status"] == "handed_off" and conv["needs_attention"]
    assert sum(1 for m in conv["messages"] if m["author"] == "bot") == 2
    assert fake.shipments["DLVTEST000002"]["status"] == "NDR"


def test_takeover_silences_bot_and_agent_can_act(env):
    c, fake, _, _ = env
    cid = start(c, "DLVTEST000003")
    c.post(f"/api/console/conversations/{cid}/takeover", json={"on": True})
    assert say(c, cid, "kal subah") == []
    assert c.post(f"/api/console/conversations/{cid}/messages", json={"text": "Hi, this is Priya from Dellivery."}).json()["ok"]
    r = c.post(f"/api/console/conversations/{cid}/actions", json={"action": "reattempt", "payload": {"date": "2026-12-22", "slot": "morning"}})
    assert r.json()["ok"]
    assert fake.shipments["DLVTEST000003"]["next_attempt"]["slot"] == "morning"


def test_timeline_and_metrics(env):
    c, fake, _, _ = env
    cid = start(c, "DLVTEST000004")
    say(c, cid, "tomorrow morning")
    say(c, cid, "yes")
    conv = c.get(f"/api/console/conversations/{cid}").json()
    types = [e["type"] for e in conv["timeline"]]
    for t in ("NDR_RECEIVED", "CONVERSATION_STARTED", "MESSAGE_OUT", "MESSAGE_IN", "WRITE_ATTEMPT", "WRITE_CONFIRMED", "STATUS_CHANGED"):
        assert t in types, t
    assert "9000000000" not in str(conv)  # phone masked in console
    m = c.get("/api/console/metrics").json()
    assert m["contacted"] >= 1 and m["rescued"] >= 1 and m["tms_writes"]["done"] >= 1
    lst = c.get("/api/console/conversations", params={"status": "resolved"}).json()
    assert any(i["id"] == cid for i in lst["items"])


def test_eval_hooks_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTO_CREATE_TENANT", "false")
    st = Settings(database_url=f"sqlite:///{tmp_path}/d.db", eval_hooks_enabled=False, worker_enabled=False)
    with TestClient(create_app(st, start_worker=False)) as c:
        assert c.post("/api/eval/conversations", json={"awb": "x", "tms_api_key": "y"}).status_code == 404
