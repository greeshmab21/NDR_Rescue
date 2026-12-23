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

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001", auto_call=True)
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


def test_voice_off_without_a_test_phone():
    assert not BolnaClient("k", "agent", test_phone="", allow_real=False).enabled
    assert BolnaClient("k", "agent", test_phone="+919800000001").enabled


def test_calls_ring_only_the_test_phone(env):  # noqa: F811
    import json
    c, fake, clock, svc = env
    bodies = []

    def handler(req: httpx.Request):
        if req.url.path == "/call":
            bodies.append(json.loads(req.content))
            return httpx.Response(200, json={"status": "queued", "execution_id": "ex-9"})
        return httpx.Response(200, json={"status": "queued"})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="98000 00001")
    cid = start(c, "DLVTEST000001")
    assert c.post(f"/api/console/conversations/{cid}/call").json()["execution_id"] == "ex-9"
    assert bodies[0]["recipient_phone_number"] == "+919800000001"   # never the customer's number
    assert "9000000000" not in json.dumps(bodies[0])
    assert c.post(f"/api/console/conversations/{cid}/call").json()["execution_id"] == "ex-9"  # no second call while one runs
    assert len(bodies) == 1


def test_transcript_fallback_and_chat_confirmation(env):  # noqa: F811
    c, fake, clock, svc = env
    transcript = "assistant: Hello, when should we deliver?\nuser: kal shaam ko bhej do\nassistant: Tomorrow evening, right?\nuser: haan"

    def handler(req: httpx.Request):
        if req.url.path == "/call":
            return httpx.Response(200, json={"status": "queued", "execution_id": "ex-2"})
        return httpx.Response(200, json={"status": "completed", "extracted_data": None, "transcript": transcript,
                                         "conversation_duration": 48, "total_cost": 0.06})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001")
    cid = start(c, "DLVTEST000003")
    c.post(f"/api/console/conversations/{cid}/call")
    c.post("/api/console/tick")
    assert fake.shipments["DLVTEST000003"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
    v = c.get(f"/api/chat/{cid}").json()
    assert "booked for Tuesday, 22 Dec, evening" in v["messages"][-1]["text"]
    assert v["input"] == "none"


def test_daily_call_cap(env):  # noqa: F811
    c, fake, clock, svc = env

    def handler(req: httpx.Request):
        return httpx.Response(200, json={"status": "queued", "execution_id": "ex-" + str(len(req.content))})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001", max_per_day=1)
    a, b = start(c, "DLVTEST000001"), start(c, "DLVTEST000002")
    assert c.post(f"/api/console/conversations/{a}/call").status_code == 200
    assert c.post(f"/api/console/conversations/{b}/call").status_code == 409


def test_no_automatic_calls_by_default(env):  # noqa: F811
    from datetime import timedelta as td
    c, fake, clock, svc = env
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        return httpx.Response(200, json={"status": "queued", "execution_id": "ex-3"})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001")
    cid = start(c, "DLVTEST000004")
    for _ in range(3):
        clock.now += td(minutes=31)
        c.post("/api/console/tick")
    assert calls == []  # reminder and hand-off happen, but no call is placed on its own
    assert c.get(f"/api/chat/{cid}").json()["status"] == "handed_off"


def test_total_call_cap(env):  # noqa: F811
    c, fake, clock, svc = env
    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "queued", "execution_id": "x"})),
                            test_phone="+919800000001", max_per_day=10, max_total=1)
    a, b = start(c, "DLVTEST000001"), start(c, "DLVTEST000002")
    assert c.post(f"/api/console/conversations/{a}/call").status_code == 200
    assert c.post(f"/api/console/conversations/{b}/call").status_code == 409


def test_extraction_nested_by_category():
    from datetime import date
    from app.voice import outcome_from_extraction
    today = date(2026, 12, 21)
    nested = {"Delivery": {"outcome": {"objective": "reattempt", "confidence": 0.9},
                           "day_offset": {"objective": "1", "confidence": 0.8},
                           "slot": {"objective": "Evening", "confidence": 0.85}}}
    assert outcome_from_extraction(nested, today) == ("reattempt", {"date": "2026-12-22", "slot": "evening", "note": "Booked on voice call"})
    unsure = {"Delivery": {"outcome": {"objective": "rto", "confidence": 0.3}}}
    assert outcome_from_extraction(unsure, today) is None
    assert outcome_from_extraction({"outcome": "rto"}, today)[0] == "rto"


def test_transcript_yes_to_read_back():
    from datetime import date
    from app.voice import outcome_from_transcript
    today = date(2026, 12, 21)
    t = "assistant: नमस्ते, डिलीवरी कब करें?\nuser: कल\nassistant: कल शाम को ठीक रहेगा?\nuser: हाँ"
    assert outcome_from_transcript(t, today) == ("reattempt", {"date": "2026-12-22", "slot": "evening", "note": "Booked on voice call"})
    t2 = "assistant: Kal shaam ko bhej dein?\nuser: haan ji"
    assert outcome_from_transcript(t2, today)[1]["slot"] == "evening"
    t3 = "assistant: Kal shaam ko bhej dein?\nuser: nahi"
    assert outcome_from_transcript(t3, today) is None


def test_waits_for_transcript_then_explains_unclear(env):  # noqa: F811
    from datetime import timedelta as td
    c, fake, clock, svc = env
    state = {"transcript": None}

    def handler(req: httpx.Request):
        if req.url.path == "/call":
            return httpx.Response(200, json={"status": "queued", "execution_id": "ex-7"})
        return httpx.Response(200, json={"status": "completed", "extracted_data": None, "transcript": state["transcript"],
                                         "conversation_duration": 40, "total_cost": 0.0})

    svc.voice = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001")
    cid = start(c, "DLVTEST000003")
    c.post(f"/api/console/conversations/{cid}/call")
    c.post("/api/console/tick")
    assert not any(e["type"] == "VOICE_CALL_RESULT" for e in c.get(f"/api/console/conversations/{cid}").json()["timeline"])
    state["transcript"] = "assistant: Hello?\nuser: hmm what is this about"
    clock.now += td(minutes=1)
    c.post("/api/console/tick")
    tl = c.get(f"/api/console/conversations/{cid}").json()["timeline"]
    res = [e for e in tl if e["type"] == "VOICE_CALL_RESULT"][0]["detail"]
    assert res["why"] == "no clear choice in what the customer said" and res["customer_lines"] == 1
    hand = [e for e in tl if e["type"] == "HANDED_TO_OPS"][-1]["detail"]
    assert "unclear" in hand["reason"]


def test_call_starts_in_chat_language_with_fallback():
    import json
    bodies = []

    def handler(req: httpx.Request):
        b = json.loads(req.content)
        bodies.append(b)
        if b.get("agent_data", {}).get("language") == "ta":
            return httpx.Response(400, json={"error": 400, "message": "language not configured; allowed: hi, en"})
        return httpx.Response(200, json={"status": "queued", "execution_id": "ex-l"})

    v = BolnaClient("k", "agent", transport=httpx.MockTransport(handler), test_phone="+919800000001")
    assert v.place_call(None, {}, language="en") == "ex-l"
    assert bodies[-1]["agent_data"] == {"language": "en"}
    v.place_call(None, {}, language="hinglish")
    assert bodies[-1]["agent_data"] == {"language": "hi"}
    bodies.clear()
    assert v.place_call(None, {}, language="ta") == "ex-l"   # 400 queues nothing, so retry in the default
    assert len(bodies) == 2 and "agent_data" not in bodies[1]


def test_yes_to_welcome_books_nothing():
    from datetime import date
    from app.voice import outcome_from_transcript
    today = date(2026, 12, 21)
    w = "assistant: Hello Asha, I'm calling from Dellivery about your Mamaearth order. We couldn't deliver it. Is this a good time to talk?\nuser: yes"
    assert outcome_from_transcript(w, today) is None
    assert outcome_from_transcript("assistant: Can we deliver tomorrow?\nuser: yes", today) is None
    assert outcome_from_transcript(w + "\nassistant: Shall we deliver tomorrow evening?\nuser: yes please", today)[1]["slot"] == "evening"
