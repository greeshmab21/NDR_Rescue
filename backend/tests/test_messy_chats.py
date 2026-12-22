"""Messy real-world chats: typos, mixed languages, trust questions, emoji, profanity."""
import pytest

from app.agent.lang import detect
from app.agent.nlu import fix_typos, parse
from tests.test_api import env, say, start  # noqa: F401


def ndr(fake, awb, reason="CUSTOMER_NOT_REACHABLE", lang="en", city="Mumbai"):
    fake.add_ndr({
        "ndr_id": "NDR" + awb, "awb": awb, "brand": "Plum", "reason_code": reason, "courier_remark": "-",
        "attempt_no": 1, "attempted_at": "2026-12-21T04:00:00Z", "payment_mode": "COD", "cod_amount": 499,
        "customer": {"name": "Asha Rao", "phone": "9000000000", "preferred_language": lang},
        "address": {"line1": "1, Test Road", "city": city, "pincode": "400013"},
        "items": [{"sku": "S", "name": "Kurta", "qty": 1}],
    })
    return awb


@pytest.mark.parametrize("text,expect", [
    ("tomorow evning", "tomorrow evening"),
    ("deliever on wednsday afternon", "deliver on wednesday afternoon"),
    ("cancell the order", "cancel the order"),
    ("yess", "yes"),
    ("never ordered this", "never ordered this"),   # real words are not "corrected"
    ("cancelled it", "cancelled it"),
    ("kal shaam ko bhej do", "kal shaam ko bhej do"),  # Hinglish untouched
])
def test_typo_fixing(text, expect):
    assert fix_typos(text) == expect


def test_typos_book_the_right_slot(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    assert "Wednesday, 23 Dec, afternoon" in say(c, cid, "deliever on wednsday afternon")[0]
    say(c, cid, "yess")
    assert fake.shipments["DLVTEST000000"]["next_attempt"] == {"date": "2026-12-23", "slot": "afternoon"}


def test_day_and_slot_words_with_numbers(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    say(c, cid, "option 1")
    say(c, cid, "day 2")
    assert "correct" in say(c, cid, "slot 3")[0]
    say(c, cid, "👍")
    assert fake.shipments["DLVTEST000000"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_trust_question_is_answered_not_closed(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    r = say(c, cid, "who are you? is this a scam?")[0]
    assert "never ask for an OTP" in r and "1. Get it delivered on a new date" in r
    assert "2. Cancel" in r
    assert "correct" in say(c, cid, "2")[0]  # the main menu still works


def test_masked_profanity_closes_politely(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    assert "support team" in say(c, cid, "f*** off")[0]
    assert fake.shipments["DLVTEST000000"]["status"] == "NDR"


def test_discount_then_menu_number(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    assert "can't offer any discount" in say(c, cid, "can i get a discount")[0]
    assert "1. Monday, 21 Dec" in say(c, cid, "1")[0]


def test_off_topic_keeps_the_chosen_date(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    say(c, cid, "tomorrow")
    r = say(c, cid, "what is the weather")[0]
    assert "Tuesday, 22 Dec" in r and "3. evening" in r  # asks for the time, not the day again


def test_tanglish_is_understood_and_answered_in_tamil(env):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVTA0001", lang="ta", city="Chennai")
    cid = start(c, awb)
    assert detect("naalai evening deliver pannunga") == "ta"
    r = say(c, cid, "naalai evening deliver pannunga")[0]
    assert "மாலை" in r
    say(c, cid, "aamaa")
    assert fake.shipments[awb]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}


def test_address_without_commas_rejects_short_pincode(env):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVAD0001", reason="ADDRESS_ISSUE")
    cid = start(c, awb)
    assert "6 digits" in say(c, cid, "flat 12 sunshine apts mg road near city mall 40001")[0]
    r = say(c, cid, "400013")[0]
    assert "flat 12 sunshine apts mg road" in r and "city mall" in r
    say(c, cid, "yes")
    a = fake.shipments[awb]["address"]
    assert a["pincode"] == "400013" and a["landmark"] == "city mall"


def test_address_complaint_just_asks_for_address(env):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVAD0002", reason="ADDRESS_ISSUE", lang="hinglish")
    cid = start(c, awb)
    r = say(c, cid, "ghar ka address galat hai")[0]
    assert r.startswith("Please poora address")


def test_unclear_reply_says_so_politely(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    r = say(c, cid, "???")[0]
    assert r.startswith("Sorry, I didn't get that") and "1. Get it delivered" in r
