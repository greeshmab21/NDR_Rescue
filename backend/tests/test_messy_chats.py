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


@pytest.mark.parametrize("lang,text,expect", [
    ("en", "hello", "Hi! This is Dellivery"),
    ("en", "good morning", "Hi! This is Dellivery"),           # a greeting, not the morning slot
    ("ta", "வணக்கம்", "வணக்கம்!"),
    ("en", "where is my parcel right now?", "is with our courier"),
    ("hinglish", "bhai kab aayega mera order", "courier ke paas hai"),
    ("hi", "मेरा ऑर्डर कब आएगा", "कूरियर के पास"),
    ("en", "your delivery guy was rude and never called me", "passed it on to our delivery team"),
    ("en", "will you waive the COD charge if I take it?", "can't offer any discount"),
    ("en", "next week please", "up to 3 days ahead"),
    ("en", "deliver on the weekend", "up to 3 days ahead"),
    ("en", "asap", "Which day should we deliver?"),
])
def test_unusual_first_messages(env, lang, text, expect):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, ndr(fake, "DLVODD000001", lang=lang))
    r = say(c, cid, text)[0]
    assert expect in r
    assert c.get(f"/api/chat/{cid}").json()["status"] == "active"


def test_complaint_is_logged_for_ops(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, ndr(fake, "DLVODD000002"))
    say(c, cid, "nobody came, I was home all day")
    assert any(e["type"] == "CUSTOMER_COMPLAINT" for e in c.get(f"/api/console/conversations/{cid}").json()["timeline"])


def test_already_paid_goes_to_a_person(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, ndr(fake, "DLVODD000003", lang="hinglish"))
    say(c, cid, "maine payment kar diya hai already")
    assert c.get(f"/api/chat/{cid}").json()["status"] == "handed_off"


@pytest.mark.parametrize("lang,msgs,booked", [
    ("en", ["not tomorrow, wednesday evening", "yes"], {"date": "2026-12-23", "slot": "evening"}),
    ("hinglish", ["kal subah nahi, shaam ko", "haan"], {"date": "2026-12-22", "slot": "evening"}),
    ("hinglish", ["kal mat bhejna, budhvar ko bhejna shaam", "haan"], {"date": "2026-12-23", "slot": "evening"}),
    ("hi", ["कल नहीं, परसों सुबह", "हाँ"], {"date": "2026-12-23", "slot": "morning"}),
    ("ta", ["naalai vendam, wednesday evening", "sari"], {"date": "2026-12-23", "slot": "evening"}),  # not a cancel
    ("en", ["23rd evening", "yes"], {"date": "2026-12-23", "slot": "evening"}),
    ("en", ["deliver on 22/12 afternoon", "yes"], {"date": "2026-12-22", "slot": "afternoon"}),
    ("en", ["24 dec morning", "yes"], {"date": "2026-12-24", "slot": "morning"}),
    ("en", ["one", "two", "three", "yes"], {"date": "2026-12-22", "slot": "evening"}),
])
def test_ruled_out_days_dates_and_number_words(env, lang, msgs, booked):  # noqa: F811
    c, fake, clock, svc = env
    awb = ndr(fake, "DLVODD000010", lang=lang)
    cid = start(c, awb)
    for m in msgs:
        say(c, cid, m)
    assert fake.shipments[awb]["next_attempt"] == booked


def test_my_address_is_wrong_asks_for_the_address(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c, ndr(fake, "DLVODD000011"))
    assert "full address" in say(c, cid, "my address is wrong")[0]
    from app.agent.nlu import parse
    p = parse("Flat 12, Shanti Apts, near SBI ATM, Andheri East 400069")
    assert p.pincode == "400069" and "Andheri East" in p.line1



@pytest.mark.parametrize("text,offset,slot", [
    ("my cousin will be home once the sun goes down the day following tomorrow", 2, "evening"),
    ("after tomorrow morning", 2, "morning"),
    ("in two days, evening", 2, "evening"),
    ("3 days from now afternoon", 3, "afternoon"),
    ("kal ke baad shaam ko", 2, "evening"),
    ("do din baad subah", 2, "morning"),
    ("कल के बाद शाम", 2, "evening"),
    ("दो दिन बाद सुबह", 2, "morning"),
    ("naalaikku apram maalai", 2, "evening"),
    ("நாளைக்கு அப்புறம் மாலை", 2, "evening"),
    ("rendu naal kazhichu kaalai", 2, "morning"),
    ("tomorrow evening", 1, "evening"),
    ("kal shaam", 1, "evening"),
    ("naalai maalai", 1, "evening"),
])
def test_longer_phrases_around_tomorrow(text, offset, slot):
    p = parse(text)
    assert (p.day_offset, p.slot) == (offset, slot)


def test_day_after_a_weekday_is_not_guessed():
    p = parse("the day after wednesday, evening")
    assert p.day_offset is None and p.weekday is None and p.slot == "evening"
