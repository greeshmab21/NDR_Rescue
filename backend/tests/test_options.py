"""Every question offers numbered options; the chat page gets buttons from them."""
from tests.test_api import env, say, start  # noqa: F401
from tests.test_messy_chats import ndr


def test_confirm_step_lists_yes_no_and_accepts_numbers(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    r = say(c, cid, "2")[0]
    assert r.endswith("1. Yes\n2. No")
    assert "Monday, 21 Dec" in say(c, cid, "2")[0]  # 2 = No: back to picking a date
    assert fake.shipments["DLVTEST000000"]["status"] == "NDR"


def test_tapped_option_text_works(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    say(c, cid, "2. Cancel the order")
    say(c, cid, "1. Yes")
    assert fake.shipments["DLVTEST000000"]["status"] == "RTO_CONFIRMED"


def test_chat_api_returns_buttons_or_text_box(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    v = c.get(f"/api/chat/{cid}").json()
    assert v["input"] == "choice" and [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "2. Cancel the order"}).json()
    assert [o["label"] for o in v["options"]] == ["Yes", "No"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "1. Yes"}).json()
    assert v["input"] == "none"

    awb = ndr(fake, "DLVAD0009", reason="ADDRESS_ISSUE")
    cid = start(c, awb)
    v = c.get(f"/api/chat/{cid}").json()
    assert v["input"] == "text" and v["options"] == []
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "Flat 4, Lake View Apts, MG Road"}).json()
    assert v["input"] == "text" and v["quick"] == ["No landmark"]


def test_offer_after_address_has_no_thanks_option(env):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVAD0010", reason="ADDRESS_ISSUE")
    cid = start(c, awb)
    say(c, cid, "Flat 4, Lake View Apts, near SBI ATM, 400013")
    r = say(c, cid, "1")[0]
    assert "5. No, the next run is fine" in r
    assert say(c, cid, "5")[0].startswith("Thank you")
    assert fake.shipments[awb]["next_attempt"] is None


def test_hinglish_opener_and_buttons(env):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVHG0001", lang="hinglish")
    cid = start(c, awb)
    v = c.get(f"/api/chat/{cid}").json()
    assert [o["label"] for o in v["options"]] == ["Nayi date par delivery", "Order cancel karna"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "2. Order cancel karna"}).json()
    assert [o["label"] for o in v["options"]] == ["Haan", "Nahi"]
