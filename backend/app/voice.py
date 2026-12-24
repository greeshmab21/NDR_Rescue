"""Bonus: outbound voice call (Bolna) for customers who don't reply to chat.

When a conversation would be handed to ops after the reminder, and voice is
configured, we place one call through Bolna instead. The Bolna agent asks the
same questions and returns structured `extracted_data`; we write the outcome
through the same idempotent TMS path. Anything unclear goes to ops.

Privacy note: placing a call means the phone number goes to the telephony
provider. Voice is off unless BOLNA_API_KEY and BOLNA_AGENT_ID are set, it is
never used for opted-out customers, and the number is never sent to an LLM.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta

import httpx

log = logging.getLogger("voice")

BOLNA_URL = "https://api.bolna.ai"


class BolnaClient:
    """Calls go only to VOICE_TEST_PHONE unless VOICE_ALLOW_REAL_NUMBERS=true.

    The sandbox's customer phone numbers are made up (many NDRs share one), and a Bolna
    trial account can only call verified numbers, so demo calls ring the tester's own
    verified phone. Caps (VOICE_MAX_CALLS_PER_DAY, VOICE_MAX_CALLS_TOTAL) protect the call
    credit, and calls are manual ("Call now") unless VOICE_AUTO_CALL=true."""

    def __init__(self, api_key: str | None = None, agent_id: str | None = None, transport: httpx.BaseTransport | None = None,
                 test_phone: str | None = None, allow_real: bool | None = None, max_per_day: int | None = None,
                 max_total: int | None = None, auto_call: bool | None = None):
        self.api_key = api_key or os.getenv("BOLNA_API_KEY")
        self.agent_id = agent_id or os.getenv("BOLNA_AGENT_ID")
        self.test_phone = test_phone if test_phone is not None else (os.getenv("VOICE_TEST_PHONE") or None)
        self.allow_real = allow_real if allow_real is not None else os.getenv("VOICE_ALLOW_REAL_NUMBERS", "").lower() == "true"
        self.max_per_day = max_per_day if max_per_day is not None else int(os.getenv("VOICE_MAX_CALLS_PER_DAY", "2"))
        self.max_total = max_total if max_total is not None else int(os.getenv("VOICE_MAX_CALLS_TOTAL", "20"))
        # Calls are placed only when ops presses "Call now", unless VOICE_AUTO_CALL=true, so
        # reminders, new shipments and eval runs never spend call credit on their own.
        self.auto_call = auto_call if auto_call is not None else os.getenv("VOICE_AUTO_CALL", "").lower() == "true"
        self._http = httpx.Client(base_url=BOLNA_URL, timeout=20, transport=transport,
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.agent_id and (self.test_phone or self.allow_real))

    def target(self, phone: str | None) -> str | None:
        """The number we actually dial: the test phone, or the customer's only if allowed."""
        num = self.test_phone or (phone if self.allow_real else None)
        if not num:
            return None
        num = re.sub(r"[^\d+]", "", num)
        return num if num.startswith("+") else f"+91{num[-10:]}"

    def place_call(self, phone: str | None, user_data: dict, language: str | None = None) -> str:
        """Queue a call. language is the chat's language code (en, hi, ta, hinglish); Bolna
        starts the call in it if the agent has that language configured (agent_data.language).
        Bolna answers 400 and queues nothing when the agent doesn't have it, or has only one
        language, so we then retry once in the agent's default language."""
        num = self.target(phone)
        if num is None:
            raise RuntimeError("no number we are allowed to call")
        body = {"agent_id": self.agent_id, "recipient_phone_number": num, "user_data": user_data}
        code = {"hinglish": "hi"}.get(language or "", language)
        if code:
            r = self._http.post("/call", json={**body, "agent_data": {"language": code}})
            if r.status_code != 400:
                r.raise_for_status()
                return r.json()["execution_id"]
        r = self._http.post("/call", json=body)
        r.raise_for_status()
        return r.json()["execution_id"]

    def get_execution(self, execution_id: str) -> dict:
        r = self._http.get(f"/executions/{execution_id}")
        r.raise_for_status()
        return r.json()


def _flatten_extraction(data: dict) -> dict:
    """Bolna's extractions nest each field under its category, and each value is an object:
    {"Delivery": {"outcome": {"objective": "reattempt", "confidence": 0.9}}}. Older agents
    return flat keys ({"outcome": "reattempt"}). Return flat {field: value} for both; a value
    with confidence under 0.5 is dropped so an unsure answer goes to the desk."""
    flat: dict = {}

    def value(v):
        if isinstance(v, dict) and ("objective" in v or "subjective" in v):
            conf = v.get("confidence")
            if isinstance(conf, (int, float)) and conf < 0.5:
                return None
            got = v.get("objective")
            return got if got not in (None, "") else v.get("subjective")
        return v

    for k, v in data.items():
        if isinstance(v, dict) and not ("objective" in v or "subjective" in v):
            for k2, v2 in v.items():
                flat.setdefault(k2, value(v2))
        else:
            flat[k] = value(v)
    return flat


def outcome_from_extraction(extracted: dict | None, today: date) -> tuple[str, dict] | None:
    """Map the voice agent's extracted_data to (action, payload), or None if unclear.

    Expected keys (configured in the Bolna agent's extraction prompt):
      outcome: reattempt | prepaid | rto | opt_out | unclear
      day_offset: 0-3, slot: morning|afternoon|evening
    """
    if not isinstance(extracted, dict):
        return None
    extracted = _flatten_extraction(extracted)
    out = str(extracted.get("outcome", "")).lower()
    if out == "reattempt":
        try:
            off = int(extracted.get("day_offset"))
        except (TypeError, ValueError):
            return None
        slot = str(extracted.get("slot") or "").strip().lower()
        d = today + timedelta(days=off)
        if slot not in ("morning", "afternoon", "evening") or not 0 <= off <= 3 or d.weekday() == 6:
            return None
        return "reattempt", {"date": d.isoformat(), "slot": slot, "note": "Booked on voice call"}
    if out == "prepaid":
        return "prepaid", {"mode": "prepaid"}
    if out == "rto":
        return "rto", {"reason": "Customer declined on voice call"}
    if out == "opt_out":
        return "opt_out", {}
    return None


def transcript_turns(transcript: str | None) -> list[tuple[str, str]]:
    """[(role, text)] from Bolna's "assistant: ...\nuser: ..." transcript; role is bot or customer."""
    turns = []
    for m in re.finditer(r"^\s*(assistant|agent|bot|user|customer|caller)\s*:\s*(.+)$", transcript or "", re.I | re.M):
        turns.append(("bot" if m.group(1).lower() in ("assistant", "agent", "bot") else "customer", m.group(2)))
    return turns


def outcome_from_transcript(transcript: str | None, today: date) -> tuple[str, dict] | None:
    """Fallback when the agent returns no extracted_data: read the customer's own lines of
    the call transcript with the same rules as chat (no LLM), and use the last clear answer.
    A plain "yes" to the agent's read-back ("tomorrow evening, right?") takes the day and
    slot from that read-back, because on calls customers mostly just confirm."""
    turns = transcript_turns(transcript)
    if not turns:
        return None
    from .agent import dates as D
    from .agent.nlu import parse

    day = slot = None
    result = None
    last_bot = None
    for role, line in turns:
        if role == "bot":
            last_bot = parse(line)
            continue
        p = parse(line)
        if p.stop:
            result = ("opt_out", {})
        elif p.refuse and not p.wants_delivery:
            result = ("rto", {"reason": "Customer declined on voice call"})
        elif p.prepaid:
            result = ("prepaid", {"mode": "prepaid"})
        d = D.resolve(today, p.day_offset, p.weekday, p.dom, p.month)
        if d is not None:
            day = d
        if p.slot:
            slot = p.slot
        if p.affirm and not p.negate and last_bot is not None and not (p.stop or p.refuse or p.prepaid):
            # Only a full read-back (a day AND a slot) counts, so a "yes" to "Is this a good
            # time to talk?" or "Can we deliver tomorrow?" books nothing on its own.
            bd = D.resolve(today, last_bot.day_offset, last_bot.weekday, last_bot.dom, last_bot.month)
            if bd is not None and last_bot.slot and d is None and not p.slot:
                day, slot = bd, last_bot.slot
        if day is not None and slot and (result is None or result[0] == "reattempt"):
            ok, _ = D.check(today, day)
            if ok:
                result = ("reattempt", {"date": day.isoformat(), "slot": slot, "note": "Booked on voice call"})
    return result
