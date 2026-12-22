"""Language detection for customer messages.

Script decides Tamil and Hindi. Roman-script text is Hinglish when it carries
enough common Hindi words, else English.
"""
from __future__ import annotations

import re

LANGS = ("en", "hinglish", "hi", "ta")

_HINGLISH_WORDS = {
    "hai", "hain", "haan", "han", "nahi", "nahin", "nhi", "kal", "parso", "parson", "subah", "shaam", "sham",
    "dopahar", "dopehar", "mein", "main", "mujhe", "ghar", "pe", "par", "tha", "thi", "kya", "kar", "karo",
    "karna", "karta", "karti", "sakta", "sakti", "do", "dijiye", "bhej", "bhejo", "aa", "jao", "jaiye", "theek",
    "thik", "sahi", "galat", "chahiye", "wapas", "kyun", "kaun", "kab", "abhi", "toh", "lunga", "lungi", "bhaiya",
    "ji", "ke", "paas", "ka", "ki", "ko", "nai", "accha", "acha", "aaj", "baar", "pagal", "ho", "le", "lo", "raha",
    "rahi", "hoon", "hu", "hun", "kijiye", "bilkul", "matlab", "yaar", "bhai", "paise", "nakad", "jeeta",
}
# Short replies that people type in English whatever language they chat in.
# On their own they should not switch the conversation language.
_NEUTRAL = {"yes", "yeah", "yep", "ya", "ok", "okay", "k", "no", "nope", "sure", "done", "thanks", "thank", "u",
            "fine", "confirm", "confirmed", "correct", "right", "cancel", "stop"}
# Romanised Tamil ("naalai evening deliver pannunga"). Replies go out in Tamil script.
_TANGLISH_WORDS = {
    "naalai", "nalai", "naalaiku", "nalaiku", "naalaikku", "nalaikku", "innaiku", "inniku", "aamaa", "aama", "aamam",
    "sari", "seri", "illa", "illai", "vendam", "venda", "venum", "pannunga", "panunga", "anuppunga", "anupunga",
    "kodunga", "kudunga", "vaanga", "enna", "epdi", "eppo", "romba", "nandri", "kaalai", "maalai", "madhiyam",
    "veetla", "veettula", "irukken", "illainga", "sollunga", "theriyala", "vanakkam",
}
_EN_STRONG = {"the", "is", "please", "will", "tomorrow", "want", "deliver", "yes", "it", "my", "you", "i", "can", "and"}


def detect(text: str) -> str | None:
    """Return 'ta', 'hi', 'hinglish', 'en' or None (no signal, e.g. 'STOP' or a pincode)."""
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return None
    if all(w in _NEUTRAL for w in words):
        return None
    tang = sum(1 for w in words if w in _TANGLISH_WORDS)
    hing = sum(1 for w in words if w in _HINGLISH_WORDS)
    if tang and tang >= hing:
        return "ta"
    eng = sum(1 for w in words if w in _EN_STRONG)
    if hing >= 2 or (hing >= 1 and hing > eng):
        return "hinglish"
    if len(words) <= 1 and not eng:
        return None
    return "en"


def opener_language(preferred: str | None, city: str | None) -> str:
    """Language for the first message, before the customer has written anything."""
    if preferred in ("en", "hi", "ta"):
        return preferred
    if preferred in ("hinglish",):
        return "hinglish"
    if (city or "").lower() in {"chennai", "coimbatore", "madurai", "trichy", "tiruchirappalli", "salem"}:
        return "ta"
    if (city or "").lower() in {"delhi", "lucknow", "patna", "jaipur", "gurugram", "noida", "kanpur", "varanasi"}:
        return "hinglish"
    return "en"
