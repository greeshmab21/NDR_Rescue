"""Loose address reading for chat: parts in any order, with or without commas.

The TMS pincode endpoint only says whether a pincode is valid and serviceable; it returns no
city. So the city comes from what the customer typed, or from the pincode's first digits for
the big cities, and the shipment's old city is reused only when the new pincode is in the
same area (same first three digits) as the old one.
"""
from __future__ import annotations

import re

CITY_ALIASES = {
    "Bengaluru": ["bengaluru", "bangalore", "bangaluru", "blr", "बेंगलुरु", "बैंगलोर", "பெங்களூர்", "பெங்களூரு"],
    "Mumbai": ["mumbai", "bombay", "मुंबई", "மும்பை"],
    "Delhi": ["new delhi", "delhi", "दिल्ली", "नई दिल्ली", "டெல்லி"],
    "Chennai": ["chennai", "madras", "चेन्नई", "சென்னை"],
    "Hyderabad": ["hyderabad", "secunderabad", "हैदराबाद", "ஹைதராபாத்"],
    "Pune": ["pune", "poona", "पुणे"],
    "Kolkata": ["kolkata", "calcutta", "कोलकाता"],
    "Lucknow": ["lucknow", "लखनऊ"],
    "Patna": ["patna", "पटना"],
    "Jaipur": ["jaipur", "जयपुर"],
    "Ahmedabad": ["ahmedabad", "अहमदाबाद"],
    "Coimbatore": ["coimbatore", "kovai", "கோயம்புத்தூர்", "கோவை"],
    "Madurai": ["madurai", "மதுரை"],
    "Gurugram": ["gurugram", "gurgaon", "गुरुग्राम", "गुड़गांव"],
    "Noida": ["noida", "नोएडा"],
    "Kanpur": ["kanpur", "कानपुर"],
    "Varanasi": ["varanasi", "banaras", "वाराणसी"],
    "Thane": ["thane", "ठाणे"],
}
# First digits of the pincode -> city, for the big cities only (longest prefix wins).
PIN_PREFIX_CITY = {
    "560": "Bengaluru", "400": "Mumbai", "4006": "Thane", "110": "Delhi", "600": "Chennai", "500": "Hyderabad",
    "411": "Pune", "700": "Kolkata", "226": "Lucknow", "800": "Patna", "302": "Jaipur", "380": "Ahmedabad",
    "641": "Coimbatore", "625": "Madurai", "122": "Gurugram", "208": "Kanpur", "221": "Varanasi",
}

_LM_PREFIX = r"(?:near|nr\.?|opposite|opp\.?|behind|next to|beside|close to|in front of|landmark(?:\s*is)?\s*:?)"
_LM_SUFFIX = r"(?:ke\s+(?:paas|pass|saamne|samne|peeche)|के\s+(?:पास|सामने|पीछे)|அருகில்|அருகே|எதிரில்|பக்கத்தில்)"
_FILLER = re.compile(r"^(?:(?:(?:sorry|ok|okay|yes|no|haan|ha|ji|it is|it's|its|my|the|new|correct|full|address|addr|pata|is|hai)\b|[:,-])\s*)+", re.I)
_PIN_WORD = re.compile(r"\b(?:pin\s*code|pincode|pin|zip|postal code)\b\s*(?:is|hai|:|-)?|पिनकोड|पिन कोड|பின்கோடு|பின் கோடு", re.I)
_STREET = re.compile(r"\b(flat|house|plot|h\.? ?no|block|sector|lane|road|rd|street|st|nagar|colony|apartment|apts?|floor|layout|cross|main|phase|stage|society|chawl|gali|mohalla|marg|vihar|enclave|tower|wing|villa|residency)\b|\d", re.I)


def city_for_pin(pin: str | None) -> str | None:
    if not pin:
        return None
    for n in (4, 3):
        if pin[:n] in PIN_PREFIX_CITY:
            return PIN_PREFIX_CITY[pin[:n]]
    return None


def find_city(text: str) -> tuple[str | None, str]:
    """(city, text without it)."""
    for city, names in CITY_ALIASES.items():
        for n in sorted(names, key=len, reverse=True):
            m = re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text, re.I)
            if m:
                return city, (text[: m.start()] + " " + text[m.end():])
    return None, text


def _tidy(t: str) -> str:
    t = re.sub(r"\s*,\s*(,\s*)*", ", ", t)
    t = re.sub(r"\s+", " ", t)
    t = t.strip(" ,.;:-।")
    return _FILLER.sub("", t).strip(" ,.;:-।") if _FILLER.match(t) else t


def extract(text: str) -> dict:
    """{line1, landmark, pincode, city, bad_pin}: whatever parts the message holds.

    The comma-list reader in nlu.parse_address (tuned on the 300 sample chats, including
    lead-in sentences like "Address galat hai.") wins for the street and landmark when it
    finds them; this reader fills in the rest (city names, pincodes anywhere, no commas)."""
    from .nlu import parse_address
    out = _extract(text)
    line1, landmark, pincode, city = parse_address(text)
    if line1 and out.get("line1") and not re.search(r"\d{5,7}", line1):
        out["line1"] = line1
    if landmark:
        out["landmark"] = landmark
    return out


def _extract(text: str) -> dict:
    out = {"line1": None, "landmark": None, "pincode": None, "city": None, "bad_pin": None}
    t = text.strip()
    t = _PIN_WORD.sub(" ", t)
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", t)
    if m:
        out["pincode"] = m.group(1)
        t = t[: m.start()] + " " + t[m.end():]
    else:
        m = re.search(r"(?:^|[,\s])(\d{5}|\d{7})\s*[.!]?\s*(?:,|$)", t)
        if m and (len(re.findall(r"\d", t)) == len(m.group(1)) or _PIN_WORD.search(text) or t.rstrip(" .").endswith(m.group(1))):
            out["bad_pin"] = m.group(1)
            t = t[: m.start(1)] + " " + t[m.end(1):]
    out["city"], t = find_city(t)
    m = re.search(rf"(?:^|[,\s]){_LM_PREFIX}\s+([^,]+)", t, re.I)
    if m:
        out["landmark"] = _tidy(m.group(1))
        t = t[: m.start()] + " , " + t[m.end():]
    else:
        m = re.search(rf"([^,]+?)\s*{_LM_SUFFIX}", t, re.I)
        if m:
            out["landmark"] = _tidy(m.group(1))
            t = t[: m.start()] + " , " + t[m.end():]
    rest = _tidy(t)
    if rest and (_STREET.search(rest) or len(rest.split()) >= 2):
        out["line1"] = rest
    elif rest:
        out["rest"] = rest
    return out
