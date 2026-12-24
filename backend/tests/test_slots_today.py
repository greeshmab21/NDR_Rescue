"""Slots that are over today are never offered or booked; tapping an option keeps the language."""
from datetime import datetime, timezone

from tests.test_api import env, say, start  # noqa: F401
from tests.test_messy_chats import ndr


def at_ist(clock, h, m=0):
    # IST = UTC + 5:30
    total = h * 60 + m - 330
    clock.now = datetime(2026, 12, 21, total // 60, total % 60, tzinfo=timezone.utc)


def test_tapping_an_option_keeps_the_chat_language(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, ndr(fake, "DLVSLOT00001", lang="hinglish"))
    say(c, cid, "1. Nayi date par delivery")
    r = say(c, cid, "2. Tuesday, 22 Dec")[0]
    assert "Kis time" in r or "slot" in r.lower() or "subah" in r
    r = say(c, cid, "3. shaam (4 se 8)")[0]
    assert r.startswith("Confirm kar dein")
    assert say(c, cid, "1. Haan")[0].startswith("Ho gaya")
    # typed English still switches
    cid2 = start(c, ndr(fake, "DLVSLOT00002", lang="hinglish"))
    assert "Which day" in say(c, cid2, "I want it delivered please")[0]


def test_past_slots_today_are_not_offered(env):  # noqa: F811
    c, fake, clock, svc = env
    at_ist(clock, 15, 27)
    awb = ndr(fake, "DLVSLOT00003")
    cid = start(c, awb)
    say(c, cid, "1")
    r = say(c, cid, "1")[0]       # today, Monday 21 Dec
    assert "evening" in r and "morning" not in r and "afternoon" not in r
    assert "Is that correct" in say(c, cid, "1")[0]   # option 1 is now the evening
    say(c, cid, "yes")
    assert fake.shipments[awb]["next_attempt"] == {"date": "2026-12-21", "slot": "evening"}


def test_typed_past_slot_today_is_refused(env):  # noqa: F811
    c, fake, clock, svc = env
    at_ist(clock, 15, 27)
    awb = ndr(fake, "DLVSLOT00004")
    cid = start(c, awb)
    r = say(c, cid, "today morning")[0]
    assert "already passed" in r and "1. evening" in r
    r = say(c, cid, "today afternoon")[0]
    assert "already passed" in r   # 15:27 is less than an hour before 16:00


def test_today_dropped_when_no_slot_left(env):  # noqa: F811
    c, fake, clock, svc = env
    at_ist(clock, 19, 30)
    cid = start(c, ndr(fake, "DLVSLOT00005"))
    r = say(c, cid, "1")[0]
    assert "21 Dec" not in r and "1. Tuesday, 22 Dec" in r
    r = say(c, cid, "today evening")[0]
    assert "already passed" in r and "21 Dec" not in r


def test_slot_running_out_while_confirming(env):  # noqa: F811
    c, fake, clock, svc = env
    at_ist(clock, 10, 30)
    awb = ndr(fake, "DLVSLOT00006")
    cid = start(c, awb)
    assert "Is that correct" in say(c, cid, "today morning")[0]
    at_ist(clock, 11, 5)
    r = say(c, cid, "yes")[0]
    assert fake.shipments[awb].get("next_attempt") is None
    assert "already passed" in r and "1. afternoon" in r and "9 am" not in r.split("\n", 1)[1]
