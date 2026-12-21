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
from datetime import date, timedelta

import httpx

log = logging.getLogger("voice")

BOLNA_URL = "https://api.bolna.ai"


class BolnaClient:
    def __init__(self, api_key: str | None = None, agent_id: str | None = None, transport: httpx.BaseTransport | None = None):
        self.api_key = api_key or os.getenv("BOLNA_API_KEY")
        self.agent_id = agent_id or os.getenv("BOLNA_AGENT_ID")
        self._http = httpx.Client(base_url=BOLNA_URL, timeout=20, transport=transport,
                                  headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.agent_id)

    def place_call(self, phone: str, user_data: dict) -> str:
        num = phone if phone.startswith("+") else f"+91{phone[-10:]}"
        r = self._http.post("/call", json={"agent_id": self.agent_id, "recipient_phone_number": num, "user_data": user_data})
        r.raise_for_status()
        return r.json()["execution_id"]

    def get_execution(self, execution_id: str) -> dict:
        r = self._http.get(f"/executions/{execution_id}")
        r.raise_for_status()
        return r.json()


def outcome_from_extraction(extracted: dict | None, today: date) -> tuple[str, dict] | None:
    """Map the voice agent's extracted_data to (action, payload), or None if unclear.

    Expected keys (configured in the Bolna agent's extraction prompt):
      outcome: reattempt | prepaid | rto | opt_out | unclear
      day_offset: 0-3, slot: morning|afternoon|evening
    """
    if not isinstance(extracted, dict):
        return None
    out = str(extracted.get("outcome", "")).lower()
    if out == "reattempt":
        try:
            off = int(extracted.get("day_offset"))
        except (TypeError, ValueError):
            return None
        slot = extracted.get("slot")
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
