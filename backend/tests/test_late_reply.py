"""A chat handed to ops only because the customer never replied comes back to life on a late reply."""
from datetime import timedelta

from app.db import Conversation
from tests.test_api import env, say, start  # noqa: F401


def handed_off(c, clock):
    cid = start(c)
    clock.now += timedelta(minutes=31)
    c.post("/api/console/tick")          # reminder
    clock.now += timedelta(minutes=31)
    assert c.post("/api/console/tick").json()["handoffs"] == 1
    return cid


def test_late_reply_shows_buttons_and_rescues(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = handed_off(c, clock)
    v = c.get(f"/api/chat/{cid}").json()
    assert v["status"] == "handed_off" and v["input"] == "choice"
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
    assert "What would you like to do?" in v["prompt"] or "1. Get it delivered" in v["prompt"]
    with svc.db.Session() as s:  # looking at the chat changes nothing
        assert s.get(Conversation, cid).status == "handed_off"

    v = c.post(f"/api/chat/{cid}/messages", json={"text": "1. Get it delivered on a new date"}).json()
    assert v["status"] == "active" and len(v["options"]) == 4
    c.post(f"/api/chat/{cid}/messages", json={"text": "2"})
    c.post(f"/api/chat/{cid}/messages", json={"text": "3"})
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "1. Yes"}).json()
    assert v["status"] == "resolved"
    assert fake.shipments["DLVTEST000000"]["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
    with svc.db.Session() as s:
        conv = s.get(Conversation, cid)
        assert conv.needs_attention is False


def test_taken_over_chat_stays_with_the_person(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = handed_off(c, clock)
    c.post(f"/api/console/conversations/{cid}/takeover", json={"on": True})
    v = c.get(f"/api/chat/{cid}").json()
    assert v["input"] == "text" and v["options"] == []
    assert say(c, cid, "1") == []
    assert fake.shipments["DLVTEST000000"]["status"] == "NDR"


def test_revived_chat_gets_a_fresh_reminder_cycle(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = handed_off(c, clock)
    say(c, cid, "1")
    clock.now += timedelta(minutes=1)
    assert c.post("/api/console/tick").json()["handoffs"] == 0  # not handed off again straight away


def test_reminder_repeats_the_main_options(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    clock.now += timedelta(minutes=31)
    c.post("/api/console/tick")
    v = c.get(f"/api/chat/{cid}").json()
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]


def make_legacy(svc, cid):
    """Turn a chat into one started before numbered options existed."""
    from sqlalchemy.orm.attributes import flag_modified
    from sqlalchemy import select
    from app.db import Message
    with svc.db.Session() as s:
        conv = s.get(Conversation, cid)
        st = dict(conv.state)
        for k in ("menu", "last_menu", "menu_dates", "input", "quick"):
            st.pop(k, None)
        conv.state = st
        flag_modified(conv, "state")
        for m in s.scalars(select(Message).where(Message.conversation_id == cid)).all():
            if m.direction == "out":
                m.text = "Hi, this is Dellivery. Do you still want it? Tell us a day and time: morning, afternoon or evening."
        s.commit()


def test_legacy_active_chat_shows_buttons_and_accepts_taps(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = start(c)
    make_legacy(svc, cid)
    v = c.get(f"/api/chat/{cid}").json()
    assert v["input"] == "choice" and [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "1. Get it delivered on a new date"}).json()
    assert len(v["options"]) == 4


def test_legacy_handed_off_chat_retry_lists_every_option(env):  # noqa: F811
    c, fake, clock, svc = env
    cid = handed_off(c, clock)
    make_legacy(svc, cid)
    v = c.get(f"/api/chat/{cid}").json()
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "hi"}).json()
    assert v["messages"][-1]["text"].startswith("Hi! This is Dellivery about your Plum order.\n1. Get it delivered")
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
    v = c.post(f"/api/chat/{cid}/messages", json={"text": "hmm"}).json()
    assert v["messages"][-1]["text"].startswith("Sorry, I didn't get that.\n1. Get it delivered")
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]


def test_retry_messages_put_options_on_their_own_lines():
    from app.agent.templates import render
    for lang in ("en", "hinglish", "hi", "ta"):
        for key in ("not_understood", "redirect", "identity"):
            out = render(key, lang, question="1. A\n2. B", brand="Plum")
            assert "\n1. A\n2. B" in out


def test_old_glued_retry_message_still_gets_all_buttons(env):  # noqa: F811
    from sqlalchemy import select
    from app.db import Message
    c, fake, clock, svc = env
    cid = start(c)
    say(c, cid, "hi")
    with svc.db.Session() as s:
        m = s.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.id.desc())).first()
        m.text = "Sorry, I didn't get that. 1. Get it delivered on a new date\n2. Cancel the order\nReply 1 or 2."
        s.commit()
    v = c.get(f"/api/chat/{cid}").json()
    assert [o["label"] for o in v["options"]] == ["Get it delivered on a new date", "Cancel the order"]
