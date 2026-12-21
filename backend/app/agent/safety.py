"""PII masking and the no-false-promise guard."""
from __future__ import annotations

import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PIN6 = re.compile(r"(?<!\d)\d{6}(?!\d)")
DIGITS = re.compile(r"\d+")


def mask(text: str, *, name: str | None = None, address: dict | None = None, aggressive: bool = False) -> str:
    """Mask PII before text reaches an LLM prompt or a log line.

    aggressive=True also hides every digit run (house numbers, pincodes), which
    is what we send to third-party LLMs.
    """
    if not text:
        return text
    out = PHONE.sub("<PHONE>", text)
    out = EMAIL.sub("<EMAIL>", out)
    if name:
        for part in {name, *name.split()}:
            if len(part) >= 3:
                out = re.sub(re.escape(part), "<NAME>", out, flags=re.I)
    if address:
        for key in ("line1", "landmark"):
            v = (address or {}).get(key)
            if v and len(v) >= 4:
                out = re.sub(re.escape(v), "<ADDRESS>", out, flags=re.I)
    out = PIN6.sub("<PIN>", out)
    if aggressive:
        out = DIGITS.sub("<NUM>", out)
    return out


def mask_phone_for_display(phone: str | None) -> str:
    if not phone:
        return ""
    return f"{phone[:2]}******{phone[-2:]}" if len(phone) >= 6 else "****"


# Outbound guard: these words must never appear as an offer.
_PROMISE = re.compile(
    r"\b(we (will|can|'ll) (give|offer|provide|refund|waive)|you (will|'ll) (get|receive) (a )?(refund|discount|cashback|voucher))"
    r"|\b(\d+\s*%\s*off|free delivery is (yours|applied)|discount (applied|of)|refund (initiated|processed|of))",
    re.I,
)


def violates_promise_policy(text: str) -> bool:
    return bool(_PROMISE.search(text or ""))
