"""Address updates: parts in any order, city from the pincode, landmark kept, fix one part after a no."""
import pytest

from tests.test_api import env, say, start  # noqa: F401
from tests.test_messy_chats import ndr


@pytest.fixture
def addr_env(env):  # noqa: F811
    c, fake, clock, svc = env
    fake.serviceable |= {"560076", "600040", "110016", "411001", "500034", "800012"}
    return env


def chat(env, lang, msgs, awb="DLVADR00001"):
    c, fake, clock, svc = env
    a = ndr(fake, awb, reason="ADDRESS_ISSUE", lang=lang)   # old address: Mumbai 400013
    cid = start(c, a)
    replies = [say(c, cid, m)[0] for m in msgs]
    return fake.shipments[a]["address"], replies, c.get(f"/api/chat/{cid}").json()


def test_replay_of_the_stuck_chat(addr_env):
    addr, r, v = chat(addr_env, "en", ["685, btm layout , 560076", "lalitha ladies pg"])
    assert "685, btm layout, near lalitha ladies pg, Bengaluru 560076" in r[-1]   # not Mumbai; landmark shown


def test_no_then_fix_only_the_city(addr_env):
    addr, r, v = chat(addr_env, "en", ["House 9, MG Road", "near temple", "110016", "no", "4", "Gurgaon", "yes"])
    assert "4. City" in r[3]
    assert addr == {"line1": "House 9, MG Road", "landmark": "temple", "city": "Gurugram", "pincode": "110016"}


def test_typed_correction_at_the_read_back(addr_env):
    addr, r, v = chat(addr_env, "en", ["685, btm layout , 560076", "lalitha ladies pg", "No", "bangalore", "yes"])
    assert addr == {"line1": "685, btm layout", "landmark": "lalitha ladies pg", "city": "Bengaluru", "pincode": "560076"}


def test_hinglish_no_pincode_first_keeps_language_and_landmark(addr_env):
    addr, r, v = chat(addr_env, "hinglish", ["685, btm layout , bangalore", "kidzee", "560076", "haan"])
    assert r[0].startswith("Shukriya") and r[1].startswith("Shukriya") and r[2].startswith("Confirm kar dein")
    assert addr == {"line1": "685, btm layout", "landmark": "kidzee", "city": "Bengaluru", "pincode": "560076"}


def test_hindi_any_order(addr_env):
    addr, r, v = chat(addr_env, "hi", ["मकान 12, राम नगर, मंदिर के पास", "600040", "हाँ"])
    assert addr == {"line1": "मकान 12, राम नगर", "landmark": "मंदिर", "city": "Chennai", "pincode": "600040"}


def test_tamil_one_message(addr_env):
    addr, r, v = chat(addr_env, "ta", ["12, Anna Nagar, கோயில் அருகில், 600040", "ஆம்"])
    assert addr["city"] == "Chennai" and addr["landmark"] == "கோயில்"


def test_no_commas_city_from_pincode(addr_env):
    addr, r, v = chat(addr_env, "en", ["Plot 7 road no 3 banjara hills 500034", "near KFC", "yes"])
    assert addr == {"line1": "Plot 7 road no 3 banjara hills", "landmark": "KFC", "city": "Hyderabad", "pincode": "500034"}


def test_unknown_area_pincode_asks_the_city(addr_env):
    c, fake, clock, svc = addr_env
    fake.serviceable.add("673001")
    addr, r, v = chat(addr_env, "en", ["Door 4, Beach Road, near lighthouse, 673001", "Kozhikode", "yes"])
    assert "Which city" in r[0]
    assert addr["city"] == "Kozhikode"


def test_keeps_asking_then_hands_over(addr_env):
    addr, r, v = chat(addr_env, "en", ["???", "hmm", "idk"])
    assert "member of our team" in r[-1] and v["status"] == "handed_off"


def test_yes_to_unserviceable_pincode_goes_to_a_person(addr_env):
    addr, r, v = chat(addr_env, "hinglish", ["ghar 22, sector 5 , noida", "nahi", "201301", "haan"])
    assert "deliver nahi karte" in r[2] and v["status"] == "handed_off"


def test_pincode_given_for_landmark_asks_landmark_again(addr_env):
    addr, r, v = chat(addr_env, "hinglish", ["685, btm layout , bangalore", "560076", "kidzee", "haan"])
    assert "landmark" in r[1].lower() and r[2].startswith("Confirm kar dein")
    assert addr["landmark"] == "kidzee"


def test_landmark_typed_at_the_read_back(addr_env):
    addr, r, v = chat(addr_env, "en", ["685, btm layout, bangalore 560076", "no landmark", "kidzee", "yes"])
    assert "near kidzee" in r[2]
    assert addr["landmark"] == "kidzee"


def test_house_number_alone_asks_for_the_street(addr_env):
    addr, r, v = chat(addr_env, "ta", ["685", "btm layout", "இல்லை", "560076", "ஆம்"])
    assert "தெரு" in r[0]
    assert addr["line1"] == "685, btm layout" and addr["city"] == "Bengaluru"


def test_filler_is_not_a_landmark(addr_env):
    addr, r, v = chat(addr_env, "ta", ["685, btm layout, bangalore", "hmm", "ok", "kidzee", "560076", "ஆம்"])
    assert "அடையாளம்" in r[1] and "அடையாளம்" in r[2]
    assert addr["landmark"] == "kidzee"
