from datetime import date, timedelta

import httpx

from app.voice import BolnaClient, outcome_from_extraction
from tests.test_api import env, start  # noqa: F401  (fixture reuse)

MON = date(2026, 12, 21)


def test_mapping():
    assert outcome_from_extraction({"outcome": "reattempt", "day_offset": 1, "slot": "evening"}, MON)[1]["date"] == "2026-12-22"
    assert outcome_from_extraction({"outcome": "reattempt", "day_offset": 6, "slot": "evening"}, MON) is None  # Sunday / too far
    assert outcome_from_extraction({"outcome": "rto"}, MON)[0] == "rto"
    assert outcome_from_extraction({"outcome": "maybe"}, MON) is None
    assert outcome_from_extraction(None, MON) is None


def test_voice_call_after_no_reply(env):  # noqa: F811
    c, fake, clock, svc = env
    calls = []

    def handler(req: httpx.Request):
        if req.url.path == "/call":
            calls.append(req)
            return httpx.Response(200, json={"status": "queued", "execution_id": "ex-1"})
        return httpx.Response(200, json={"status": "completed", "extracted_data": {"outcome": "reattempt", "day_offset": 2, "slot": "morning"}})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler))
    cid = start(c, "DLVTEST000002")
    clock.now += timedelta(minutes=31)
    c.post("/api/console/tick")
    clock.now += timedelta(minutes=31)
    c.post("/api/console/tick")  # places the call
    assert len(calls) == 1
    c.post("/api/console/tick")  # reads the result and writes
    assert fake.shipments["DLVTEST000002"]["next_attempt"] == {"date": "2026-12-23", "slot": "morning"}
    conv = c.get(f"/api/console/conversations/{cid}").json()
    assert conv["status"] == "resolved"
    assert "VOICE_CALL_PLACED" in [e["type"] for e in conv["timeline"]]
