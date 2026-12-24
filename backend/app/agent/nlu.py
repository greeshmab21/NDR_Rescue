"""Rule-based understanding of customer messages in English, Hinglish, Hindi and Tamil.

Rules run first because they are free, fast and predictable. The LLM is only
asked when the rules find nothing (see llm.py).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


@dataclass
class Parsed:
    stop: bool = False
    affirm: bool = False
    negate: bool = False
    abuse: bool = False
    discount: bool = False
    refuse: bool = False
    prepaid: bool = False
    wants_delivery: bool = False
    human: bool = False
    identity: bool = False             # "who is this?", "is this a scam?"
    address_change: bool = False       # "my address is wrong"
    dom: int | None = None             # explicit day of month: "23rd", "24 dec", "22/12"
    month: int | None = None
    greeting: bool = False             # only "hi" / "namaste" / "vanakkam"
    status_q: bool = False             # "where is my parcel?", "kab aayega?"
    complaint: bool = False            # "your delivery guy never called me"
    day_offset: int | None = None
    weekday: int | None = None
    slot: str | None = None
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None          # any 5-7 digit candidate the customer gave
    city: str | None = None
    unknown: bool = False
    source: str = "rules"
    notes: list[str] = field(default_factory=list)

    @property
    def has_slot_info(self) -> bool:
        return self.day_offset is not None or self.weekday is not None or self.slot is not None or self.dom is not None

    @property
    def has_address_info(self) -> bool:
        return bool(self.line1 or self.landmark or self.pincode)

    @property
    def actionable(self) -> bool:
        return self.refuse or self.prepaid or self.has_slot_info or self.has_address_info or self.wants_delivery


def norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text).strip()
    return re.sub(r"\s+", " ", t)


# Words worth correcting when misspelled ("tomorow evning", "cancell", "wednsday afternon").
_VOCAB = ["tomorrow", "today", "morning", "afternoon", "evening", "monday", "tuesday", "wednesday", "thursday",
          "friday", "saturday", "sunday", "cancel", "deliver", "delivery", "refund", "discount", "address",
          "landmark", "pincode", "payment", "online", "please", "correct", "order", "return", "unsubscribe"]
_KEEP = set(_VOCAB) | {"never", "evenings", "orders", "money", "mornings", "corrected", "delivered", "cancelled",
                       "canceled", "returned", "someday", "sundays", "address", "addresses", "online"}


def fix_typos(text_l: str) -> str:
    """Collapse stretched letters ("yesss", "pleaseee") and snap misspelled key words to the
    closest known word. Only Latin words of 5+ letters are touched, and only when one known
    word is clearly closest, so Hinglish words and names are left alone."""
    import difflib

    def fix(m: re.Match) -> str:
        w = m.group(0)
        short = re.sub(r"(.)\1+", r"\1", w)             # yess / yesss -> yes, okk -> ok
        if short != w and short in ("yes", "ok", "okay", "no", "nope", "sure", "yup", "yep"):
            return short
        w = re.sub(r"(.)\1{2,}", r"\1", w)              # pleaseee -> please
        if len(w) < 5 or w in _KEEP or any(re.fullmatch(re.escape(v) + r"(s|es|ed|d|ing|er|ers|ies|y|ly|led|ling)", w) for v in _VOCAB):
            return w  # "ordered", "delivered", "evenings" are real words, not typos
        best = difflib.get_close_matches(w, _VOCAB, n=1, cutoff=0.8)
        return best[0] if best else w

    return re.sub(r"[a-z]+", fix, text_l)


def _has(text_l: str, patterns) -> bool:
    return any(re.search(p, text_l) for p in patterns)


# ------------------------------------------------------------------ lexicons
STOP_PAT = [
    r"^\s*(stop|unsubscribe|opt[ -]?out|stop all|stop messages?|stop messaging( me)?)\s*[.!]*\s*$",
    r"^\s*(बंद करो|बंद कीजिए|रोको|स्टॉप)\s*[।.!]*\s*$",
    r"^\s*(நிறுத்து|நிறுத்துங்கள்|ஸ்டாப்)\s*[.!]*\s*$",
    r"\b(don'?t|do not) (message|text|contact) me\b",
    r"\bmessage(s)? (mat|band) (karo|bhejo)\b",
    r"\bstop (sending|messaging|texting)\b",
    r"^\s*stop\b(?!\s+(wasting|it\b|that\b|being|the delivery|delivery))",
    r"\b(bhejna band|message band|msg band|messages? bhejna band)\b",
    r"(मैसेज (मत|बंद)|संदेश (मत|बंद))",
    r"(மெசேஜ் அனுப்ப வேண்டாம்|செய்தி அனுப்ப வேண்டாம்)",
]

AFFIRM_PAT = [
    r"^\s*(yes|yeah|yep|yup|yea|yah|ya|yaa|ok|okay|okk|okey|k|sure|correct|right|confirm(ed)?|done|fine|perfect|go ahead)\b",
    r"^\s*(👍|👌|✅|✔)",
    r"\b(yes,? (correct|right|please|that'?s right)|that'?s (correct|right)|sounds good)\b",
    r"^\s*(haan|han|haa|ha|ji|ji haan|haanji|theek|thik|sahi|bilkul|kar do|kardo)\b",
    r"\b(sahi hai|theek hai|thik hai|haan sahi)\b",
    r"^\s*(हाँ|हां|हा|जी|ठीक|सही|बिल्कुल)",
    r"(सही है|ठीक है)",
    r"^\s*(ஆம்|ஆமா|சரி|ஓகே|ok)",
    r"^\s*(aamaa|aama|aamam|ama|sari|seri|sariyaana)\b",
    r"(சரி\s*$|சரியானது)",
]
NEGATE_PAT = [
    r"^\s*(no|nope|nah|not correct|wrong|incorrect)\b",
    r"^\s*(👎|❌)",
    r"^\s*(nahi|nahin|nhi|na|galat)\b",
    r"^\s*(नहीं|ना|गलत)",
    r"^\s*(இல்லை|வேண்டாம்|தவறு)",
    r"^\s*(illa|illai|ille|thappu)\b",
]

ABUSE_PAT = [
    r"\b(worst|go to hell|hell|hate you|idiot|idiots|stupid|useless|nonsense|bloody|shut up|fool|fools|moron|bastard|damn|rubbish|pathetic|fuck\w*|shit|bullshit)\b",
    r"\bf[\*#@%$]{2,}",  # masked profanity like "f***"
    r"\b(chutiya|chutiye|chutia|madarchod|behenchod|bhenchod|bsdk|bhosdike|kutte|kutta|kamina|saala|saale)\b",
    r"\b(pagal|bewakoof|bakwas|bakwaas|chup|harami|kamine|kameene|ullu|gadha|bekaar|bekar|tang mat)\b",
    r"(बेकार|पागल|बकवास|बेवकूफ|परेशान मत|चुप|हरामी|उल्लू|घटिया|भाड़ में)",
    r"(பயனற்ற|முட்டாள|தொல்லை|லூசு|போடா|மோசமான)",
]

DISCOUNT_PAT = [
    r"\b(discount|refund|cashback|cash back|free delivery|free|compensation|coupon|voucher|offer|\d+\s*%|percent off|waive|waiver)\b",
    r"\b(chhoot|chhut|chut|paisa wapas|paise wapas)\b",
    r"(छूट|रिफंड|डिस्काउंट|मुफ्त|पैसे वापस)",
    r"(தள்ளுபடி|ரீஃபண்ட்|இலவச|கேஷ்பேக்)",
]

REFUSE_PAT = [
    r"\b(never ordered|not ordered|didn'?t order|did not order|i never placed|not my order|wrong order)\b",
    r"\b(don'?t want|do not want|no longer want|not interested|cancel( it| the order| this)?|return it|send it back|take it back)\b",
    r"\b(order (hi )?nahi? kiya|maine order nahi|nahi chahiye|nahin chahiye|nhi chahiye|cancel kar|wapas le ja|wapas bhej|mat bhejo)\b",
    r"(ऑर्डर नहीं किया|आर्डर नहीं किया|नहीं चाहिए|रद्द|वापस ले|वापस भेज|कैंसल)",
    r"(ஆர்டர் செய்யவில்லை|வேண்டாம்|ரத்து|திருப்பி அனுப்ப|கேன்சல்)",
    r"\b(vendam|venda|veandam|thiruppi anuppunga)\b",
]

PREPAID_PAT = [
    r"\b(pay online|online payment|pay (it )?online|prepaid|upi|gpay|google pay|phonepe|paytm|payment link|pay link|card|net ?banking|pay now|online pay)\b",
    r"\b(online (pay|bhugtan|kar)|link bhej|link send)\b",
    r"(ऑनलाइन|यूपीआई|भुगतान|पेमेंट लिंक)",
    r"(ஆன்லைன|யுபிஐ|செலுத்த|லிங்க)",
]
NO_CASH_PAT = [r"\b(no cash|didn'?t have cash|cash nahi|paise nahi)\b", r"(नकद नहीं|पैसे नहीं|कैश नहीं)", r"(பணம் இல்லை|காசு இல்லை)"]

WANTS_PAT = [
    r"\b(yes,? i want|i want it|i still want|want the (parcel|order|product)|deliver (it|again)|please deliver|send (it )?again|re-?attempt|redeliver)\b",
    r"\b(haan chahiye|chahiye|bhej do|bhejo|le lunga|le lungi|aa jao|aa jaiye)\b",
    r"\b(asap|as soon as possible|earliest|quickly|jaldi|jaldi se|seekiram|sikiram)\b|जल्दी|சீக்கிரம்",
    r"(चाहिए|भेज दीजिए|आ जाइए|ले लूँगा|ले लूंगा)",
    r"(வேண்டும்|அனுப்புங்கள்|வாருங்கள்|கொண்டு வாருங்கள்)",
    r"\b(venum|vennum|anuppunga|anupunga|kondu vaanga|deliver pannunga|deliver panunga|kudunga|kodunga)\b",
]

HUMAN_PAT = [r"\b(talk to (a )?(human|person|agent|someone)|call me|customer care|real person|executive)\b",
             # A payment dispute needs a person: the bot can't check payments.
             r"\b(already paid|paid already|i have paid|i paid (for )?(it|this|the order)|paisa de diya|paise de diye|payment (ho gaya|kar diya|kar di))\b",
             r"(पैसे दे दिए|भुगतान कर दिया|पेमेंट कर दिया)", r"(பணம் செலுத்திவிட்டேன்|ஏற்கனவே செலுத்தி)",
             r"\b(insaan|agent se baat|call karo)\b", r"(किसी से बात|कॉल करो|कॉल कीजिए)", r"(அழைக்கவும்|பேச வேண்டும்)"]

# Day words: longest first so "day after tomorrow" wins over "tomorrow".
DAY_WORDS = [
    # Longer phrases that contain "tomorrow" / "kal" / "naalai" come first.
    (r"\b(in|after) (3|three) days\b|\b(3|three) days (from (now|today)|later)\b", 3),
    (r"\b(teen|3) din (baad|ke baad|mein)\b|तीन दिन (बाद|में)|3 दिन (बाद|में)", 3),
    (r"மூன்று நாள் கழித்து|\b(moonu|3) naal (kazhichu|kalichu)\b", 3),
    (r"\b(in|after) (2|two) days\b|\b(2|two) days (from (now|today)|later)\b", 2),
    (r"\b(the )?day (after|following|next to|post) (tomorrow|tmrw|tmr)\b|\bafter tomorrow\b|\bnext to next day\b|\btomorrow'?s next day\b", 2),
    (r"\b(kal ke baad|kal ke bad|kal ke agle din|do din baad|do din ke baad|2 din baad)\b|कल के बाद|कल के अगले दिन|दो दिन (बाद|में)|2 दिन बाद", 2),
    (r"நாளைக்கு அப்புறம்|நாளைக்கு அடுத்த நாள்|நாளைக்கு மறுநாள்|இரண்டு நாள் கழித்து|\b(naalaikku apram|nalaiku apram|naalaiku aprom|naalai apram|rendu naal (kazhichu|kalichu))\b", 2),
    (r"day after tomorrow|day after tmrw|overmorrow", 2),
    (r"\b(parso|parson|parsoon)\b", 2),
    (r"परसों|परसो", 2),
    (r"நாளை மறுநாள்|நாளைமறுநாள்|நாளன்னைக்கு|நாளை மறு நாள்", 2),
    (r"\b(naalanniku|nalanniku|naala marunaal|nalai marunal)\b", 2),
    (r"\b(tomorrow|tmrw|tmr|tomm?orow|next day)\b", 1),
    (r"\b(kal)\b", 1),
    (r"कल", 1),
    (r"நாளை|நாளைக்கு", 1),
    (r"\b(naalai|nalai|naalaiku|nalaiku|naalaikku|nalaikku|naleku)\b", 1),
    (r"\b(next week|next month|after a week|in a week)\b", 7),
    (r"\b(agle (hafte|hafta|week)|next week mein|ek hafte baad)\b|अगले हफ्ते|अगले सप्ताह|एक हफ्ते बाद", 7),
    (r"அடுத்த வாரம்|\b(adutha vaaram|adutha varam|next week la)\b", 7),
    (r"\b(today|tonight|aaj|aj)\b", 0),
    (r"आज", 0),
    (r"இன்று|இன்னைக்கு", 0),
    (r"\b(innaiku|inniku|innaikku|indru)\b", 0),
]
WEEKDAYS = [
    (r"\b(monday|mon|somvar|somwar)\b|सोमवार|திங்கள்", 0),
    (r"\b(tuesday|tue|tues|mangalvar|mangalwar)\b|मंगलवार|செவ்வாய்", 1),
    (r"\b(wednesday|wed|budhvar|budhwar)\b|बुधवार|புதன்", 2),
    (r"\b(thursday|thu|thurs|guruvar|guruwar|brihaspativar)\b|गुरुवार|வியாழன்", 3),
    (r"\b(friday|fri|shukravar|shukrawar)\b|शुक्रवार|வெள்ளி", 4),
    (r"\b(saturday|sat|shanivar|shaniwar|weekend)\b|शनिवार|சனி", 5),
    (r"\b(sunday|sun|ravivar|raviwar|itwar|itvaar)\b|रविवार|ஞாயிறு", 6),
]
SLOT_WORDS = [
    (r"\b(morning|mrng|morn|subah|subha|savere|sunrise|first thing|before (noon|lunch))\b|सुबह|காலை|காலையில்|\b(kaalai|kalai|kaalaila)\b", "morning"),
    (r"\b(afternoon|aftn|noon|dopahar|dopehar|lunch ?time)\b|दोपहर|மதியம்|\b(madhiyam|mathiyam|madhyanam)\b", "afternoon"),
    (r"\b(evening|evng|eve|shaam|sham|night|raat|after office|after work|sunset|sun goes down|sun sets|after dark|dusk|office ke baad|suraj dhalne)\b|शाम|रात|सूरज ढलने|மாலை|இரவு|சாயங்காலம்|\b(maalai|malai|saayangaalam|sayangalam)\b", "evening"),
]

LANDMARK_SUFFIX = [r"\s+ke\s+(paas|pass|saamne|samne|peeche)$", r"\s*के\s+(पास|सामने|पीछे)$", r"\s*(அருகில்|அருகே|எதிரில்|பக்கத்தில்)$"]
LANDMARK_PREFIX = [r"^(near|nr\.?|opposite|opp\.?|behind|next to|beside|close to)\s+", r"^landmark\s*(is|:)?\s*", r"^(लैंडमार्क|landmark)\s*[:\-]?\s*"]
PIN_MARK = r"(pin\s*code|pincode|pin|zip|postal code|पिनकोड|पिन कोड|पिन|பின்கோடு|பின் கோடு|அஞ்சல் குறியீடு)\s*(is|hai|:|-)?\s*"
PREAMBLE = [
    r"^(the )?(new |correct |full |right )?address( is|:)?\s*", r"^it'?s\s+", r"^it is\s+", r"^full address\s*:?\s*",
    r"^(my )?(house|flat) (no|number) is\s+", r"^(naya |sahi )?address\s*(hai|:)?\s*", r"^(पता|नया पता)\s*[:\-]?\s*",
    r"^(முகவரி)\s*[:\-]?\s*", r"^please (deliver )?(to|at)\s+", r"^deliver (to|at)\s+",
]
KNOWN_CITIES = {"mumbai", "delhi", "new delhi", "bengaluru", "bangalore", "pune", "hyderabad", "lucknow", "patna", "chennai",
                "coimbatore", "jaipur", "kolkata", "gurugram", "gurgaon", "noida", "ahmedabad"}
GREETING_RE = re.compile(r"^\s*(hi+|hello+|hey+|hlo|helo|namaste|namaskar|vanakkam|good (morning|afternoon|evening)|नमस्ते|नमस्कार|வணக்கம்)(\s+(sir|madam|ji|there|bhai|anna))?\s*[!.,🙏😊]*\s*$", re.I)
STATUS_PAT = [r"\b(where is (my|the) (parcel|order|package|shipment)|where'?s my (parcel|order|package)|status of (my|the) (order|parcel)|order status|track(ing)?|when will (it|my (order|parcel)) (come|arrive|be delivered))\b",
              r"\b(kab (aayega|aaega|ayega|milega|tak)|kahan (hai|h) (mera|meri)|kidhar hai|status kya)\b",
              r"(कब आएगा|कब मिलेगा|कहाँ है|कहां है)", r"(எப்போ வரும்|எப்போது வரும்|எங்கே இருக்கு|எங்க இருக்கு)", r"\b(eppo varum|enga irukku)\b"]
COMPLAINT_PAT = [r"\b(rude|never (called|came|came by)|didn'?t (call|come|ring)|did not (call|come)|no one came|nobody came|fake (attempt|remark|reason)|lied|lying|was home|i was at home|bad service|worst service|pathetic|harass)\b",
                 r"\b(call nahi kiya|koi nahi aaya|aaya hi nahi|jhooth|jhoot|main ghar pe tha|ghar par tha)\b",
                 r"(कॉल नहीं किया|कोई नहीं आया|झूठ|मैं घर पर था)", r"(யாரும் வரவில்லை|கால் பண்ணல|பொய்|வீட்டில் தான் இருந்தேன்)"]
IDENTITY_PAT = [r"\b(who (are|r) (you|u)|who is this|who'?s this|is this (a )?(scam|fraud|fake|real|genuine|legit)|scam|fraud|fake|are you a bot|is this a bot|kaun (ho|hai|bol))\b",
                r"(आप कौन|कौन बोल|कौन है|फ़्रॉड|फ्रॉड|धोखा)", r"(நீங்கள் யார்|யார் நீங்க|யார் பேசுவது|மோசடி)"]
OFFTOPIC_PAT = [r"\b(cricket|match|score|weather|movie|ipl|election|joke|song|news)\b",
                r"(मैच|क्रिकेट|मौसम|फिल्म)", r"(மேட்ச்|கிரிக்கெட்|வானிலை|படம்)"]


_NEGATOR_AFTER = r"\s*,?\s*(nahi|nahin|nhi|na|mat|not|no|vendam|venda|veandam|वेंडम|नहीं|नही|मत|வேண்டாம்|வேணாம்|இல்லை)\b"
_NEGATOR_BEFORE = r"\b(not|no|except|but not|nahi|naa)\s+(on\s+|in\s+the\s+|the\s+)?$"


def _strip_negated_times(tl: str) -> tuple[str, bool]:
    """Remove day/slot words the customer rules out: "not tomorrow", "kal nahi", "subah mat",
    "naalai vendam". Returns (text without them, whether any were removed). Hindi and Tamil put
    the negation after the word, English before it."""
    removed = False
    for pat in [p for p, _ in DAY_WORDS] + [p for p, _ in WEEKDAYS] + [p for p, _ in SLOT_WORDS]:
        for m in list(re.finditer(pat, tl)):
            after = re.match(_NEGATOR_AFTER, tl[m.end():])
            before = re.search(_NEGATOR_BEFORE, tl[: m.start()])
            if after or before:
                start = before.start() if before else m.start()
                end = m.end() + (after.end() if after else 0)
                tl = tl[:start] + " " * (end - start) + tl[end:]
                removed = True
    return tl, removed


_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def _parse_date(tl: str) -> tuple[int | None, int | None]:
    """An explicit calendar date: "23rd", "24 dec", "dec 24", "22/12", "22-12"."""
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", tl)
    if m:
        return int(m.group(1)), _MONTHS[m.group(2)]
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", tl)
    if m:
        return int(m.group(2)), _MONTHS[m.group(1)]
    m = re.search(r"(?<![\d/])(\d{1,2})[/-](\d{1,2})(?![\d/])", tl)
    if m and 1 <= int(m.group(2)) <= 12:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(\d{1,2})(st|nd|rd|th)\b", tl)
    if m:
        return int(m.group(1)), None
    m = re.search(r"\b(\d{1,2})\s*(tarikh|taarikh|tareekh)\b|(\d{1,2})\s*(तारीख)|(\d{1,2})\s*(தேதி|ஆம் தேதி)", tl)
    if m:
        return int(next(g for g in m.groups() if g and g.isdigit())), None
    return None, None


ADDRESS_CHANGE_PAT = [r"\b(address (is )?(wrong|incorrect|changed|galat|not correct)|wrong address|change (my |the )?address|new address|update (my |the )?address|shifted|moved (house|to))\b",
                      r"\b(pata galat|address badal|naya address|address change)\b", r"(पता गलत|पता बदल|नया पता)", r"(முகவரி தவறு|முகவரி மாற்ற|புது முகவரி)"]


def _parse_time_slot(t: str) -> str | None:
    m = re.search(r"\b(\d{1,2})(?::\d{2})?\s*(am|pm|baje)?\b", t)
    if not m or not (m.group(2) or "baje" in t):
        return None
    h = int(m.group(1))
    if m.group(2) == "pm" and h < 12:
        h += 12
    if m.group(2) is None and h < 8:  # "6 baje" usually means evening
        h += 12
    if 7 <= h < 12:
        return "morning"
    if 12 <= h < 16:
        return "afternoon"
    if 16 <= h <= 23:
        return "evening"
    return None


def parse_address(text: str) -> tuple[str | None, str | None, str | None, str | None]:
    """Return (line1, landmark, pincode, city) from a free-text address message."""
    # Keep the sentence(s) that look like an address: contains a comma list or a digit.
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+|[।]", text) if s.strip()]
    addr_sents = [s for s in sentences if re.search(r"\d", s) or s.count(",") >= 2]
    if not addr_sents:
        return None, None, None, None
    body = " ".join(addr_sents)
    if ":" in body and body.index(":") < 30:
        body = body.split(":", 1)[1]
    body = body.strip().rstrip(".।! ")
    for p in PREAMBLE:
        body = re.sub(p, "", body, flags=re.I).strip()
    if "," not in body:
        # "flat 12 sunshine apts mg road near city mall 400013": no commas, so split it ourselves
        m = re.search(r"\s+(?:pin\s*code|pincode|pin)?\s*:?\s*(\d{5,7})\s*$", body, flags=re.I)
        if m:
            body = body[: m.start()] + ", " + m.group(1)
        body = re.sub(r"\s+(near|nr\.?|opposite|opp\.?|behind|next to|beside|close to)\s+", r", \1 ", body, count=1, flags=re.I)
    parts = [p.strip(" .") for p in body.split(",") if p.strip(" .")]
    line_parts, landmark, pincode, city = [], None, None, None
    for part in parts:
        pl = part.lower()
        pm = re.search(r"(?<!\d)(\d{5,7})(?!\d)", part)
        if pm and len(parts) >= 3 and part is parts[-1] and not re.search(PIN_MARK, pl) and re.search(r"\s(\d{6})\s*$", part) and not re.fullmatch(r"\s*\d{5,7}\s*", part):
            # "..., Andheri East 400069": locality then pincode in the last part
            pincode = re.search(r"\s(\d{6})\s*$", part).group(1)
            rest = part[: part.rindex(pincode)].strip(" -:")
            if rest.lower() in KNOWN_CITIES:
                city = rest.title()
            elif rest:
                line_parts.append(rest)
            continue
        if pm and (re.search(PIN_MARK, pl) or re.fullmatch(r"\s*\d{5,7}\s*", part)):
            pincode = pm.group(1)
            rest = re.sub(PIN_MARK, "", re.sub(r"\d{5,7}", "", part), flags=re.I).strip(" -:")
            if rest and rest.lower() in KNOWN_CITIES:
                city = rest.title()
            continue
        lm = None
        for p in LANDMARK_PREFIX:
            if re.search(p, pl):
                lm = re.sub(p, "", part, flags=re.I).strip()
                break
        if lm is None:
            for p in LANDMARK_SUFFIX:
                if re.search(p, part, flags=re.I):
                    lm = re.sub(p, "", part, flags=re.I).strip()
                    break
        if lm is not None:
            landmark = lm
            continue
        if pl in KNOWN_CITIES:
            city = part.title()
            continue
        line_parts.append(part)
    line1 = ", ".join(line_parts) if line_parts else None
    if line1 and not re.search(r"\d", line1) and len(line_parts) < 2:
        line1 = None  # "SBI ATM" alone is not a house address
    return line1, landmark, pincode, city


def parse(text: str) -> Parsed:
    t = norm(text)
    tl = fix_typos(t.lower())
    p = Parsed()
    if _has(tl, STOP_PAT):
        p.stop = True
        return p
    if GREETING_RE.match(t):
        p.greeting = True  # "good morning" is a greeting here, not a slot
        return p
    p.abuse = _has(tl, ABUSE_PAT)
    p.discount = _has(tl, DISCOUNT_PAT)
    p.human = _has(tl, HUMAN_PAT)
    p.identity = _has(tl, IDENTITY_PAT)
    p.status_q = _has(tl, STATUS_PAT)
    p.complaint = _has(tl, COMPLAINT_PAT)
    p.refuse = _has(tl, REFUSE_PAT)
    p.prepaid = _has(tl, PREPAID_PAT)
    p.wants_delivery = _has(tl, WANTS_PAT)
    p.affirm = _has(tl, AFFIRM_PAT)
    p.negate = _has(tl, NEGATE_PAT)
    if p.negate and p.affirm:
        # "haan sahi hai" vs "nahi, galat" - whichever comes first wins
        a = min((m.start() for pat in AFFIRM_PAT for m in [re.search(pat, tl)] if m), default=999)
        n = min((m.start() for pat in NEGATE_PAT for m in [re.search(pat, tl)] if m), default=999)
        p.affirm, p.negate = a < n, n <= a
    # Tamil "வேண்டாம்" alone is both refuse and negate; "வேண்டும்" means wants.
    if p.refuse and p.wants_delivery and not re.search(r"(nahi chahiye|नहीं चाहिए|வேண்டாம்|don'?t want|cancel|रद्द|ரத்து)", tl):
        p.refuse = False
    if p.wants_delivery and re.search(r"(nahi chahiye|नहीं चाहिए|don'?t want|do not want|வேண்டாம்|திருப்பி அனுப்ப|वापस|wapas|return it|send it back)", tl):
        p.wants_delivery = False
    if _has(tl, NO_CASH_PAT) and p.prepaid:
        p.prepaid = True

    tl_times, negated_time = _strip_negated_times(tl)
    if negated_time and p.refuse and not re.search(r"(order|parcel|पार्सल|ऑर्डर|ஆர்டர்|பார்சல்|cancel|रद्द|ரத்து)", tl_times):
        # "naalai vendam" / "kal nahi chahiye" rules out a day, not the parcel.
        p.refuse = False
    p.address_change = _has(tl, ADDRESS_CHANGE_PAT)
    for pat, off in DAY_WORDS:
        if re.search(pat, tl_times):
            p.day_offset = off
            break
    if p.day_offset is None:
        for pat, wd in WEEKDAYS:
            if re.search(pat, tl_times):
                p.weekday = wd
                break
    for pat, slot in SLOT_WORDS:
        if re.search(pat, tl_times):
            p.slot = slot
            break
    if p.slot is None:
        p.slot = _parse_time_slot(tl_times)

    line1, landmark, pincode, city = parse_address(t)
    if pincode or (line1 and (landmark or re.search(r"\b(flat|house|plot|h\.? ?no|block|sector|lane|road|street|nagar|colony|apartment|floor)\b", tl))):
        p.line1, p.landmark, p.pincode, p.city = line1, landmark, pincode, city
    elif landmark and re.search(r"(landmark|near|ke paas|के पास|அருகில்)", tl):
        p.landmark = landmark
    if p.has_address_info and p.slot and not (p.day_offset is not None or p.weekday is not None):
        # "after 6" inside an address is unlikely; drop time parsing noise from house numbers
        if _parse_time_slot(tl) and not _has(tl, [pat for pat, _ in SLOT_WORDS]):
            p.slot = None
    # "the day after Wednesday", "two days before Friday": we don't do arithmetic on weekdays,
    # so drop the day rather than book the wrong one; the customer then picks from the day menu.
    if re.search(r"\b(day|days|din)\s+(after|before|following|ke baad|pehle)\s+(the\s+)?(today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b"
                 r"|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|somvar|mangalvar|budhvar|guruvar|shukravar|shanivar)\s+(ke baad|ke pehle|se pehle)\b", tl_times):
        p.day_offset = p.weekday = None
        p.notes.append("relative_weekday")
    if not p.has_address_info and p.day_offset is None and p.weekday is None:
        p.dom, p.month = _parse_date(tl_times)
    # A bare number like "411021" or "Sorry, 411021 hai" is a pincode correction.
    if not p.pincode:
        m = re.search(r"(?<!\d)(\d{5,7})(?!\d)", t)
        if m and len(re.sub(r"[^\w]", "", re.sub(r"\d", "", t))) < 25:
            p.pincode = m.group(1)

    offtopic = _has(tl, OFFTOPIC_PAT)
    if offtopic and not (p.slot or p.wants_delivery or p.has_address_info or p.refuse or p.prepaid):
        p.day_offset = p.weekday = None
    if not (p.actionable or p.affirm or p.negate or p.abuse or p.discount or p.human or p.identity
            or p.greeting or p.status_q or p.complaint or p.address_change):
        p.unknown = True
        if offtopic:
            p.notes.append("offtopic")
    return p
