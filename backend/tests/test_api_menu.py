from tests.test_api import env, say, start  # noqa: F401


def test_menu_state_persists_between_requests(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    assert "1. Monday, 21 Dec" in say(c, cid, "1")[0]
    assert "3. evening" in say(c, cid, "2")[0]
    assert "correct" in say(c, cid, "3")[0]
    say(c, cid, "yes")
    assert fake.shipments["DLVTEST000000"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_cancel_via_api(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, "DLVTEST000001")
    assert "correct" in say(c, cid, "2")[0]
    assert fake.shipments["DLVTEST000001"]["status"] == "NDR"
    say(c, cid, "yes")
    assert fake.shipments["DLVTEST000001"]["status"] == "RTO_CONFIRMED"


def test_nested_draft_persists(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, "DLVTEST000002")
    say(c, cid, "tomorrow")      # only the nested slot draft changes
    say(c, cid, "evening")
    say(c, cid, "yes")
    assert fake.shipments["DLVTEST000002"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
