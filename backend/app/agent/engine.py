"""Conversation engine: one NDR, one customer, one outcome.

The engine is pure logic. It talks to the outside world through `Ports`
(TMS writes, pincode checks, optional LLM, clock), which keeps it testable and
lets the service layer own idempotency, timeline and persistence.

Flow: opener -> collect -> validate -> read back -> customer says yes -> one
write -> close. Address fixes are written first, then a slot is offered.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Protocol

from . import dates as D
from .lang import detect, opener_language
from .nlu import Parsed, parse
from .safety import violates_promise_policy
from .templates import fmt_address, fmt_date, fmt_menu, fmt_options, fmt_slot, fmt_slot_menu, render

log = logging.getLogger("agent")

TERMINAL = {"rto", "opted_out", "closed_abuse"}

_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789")
_CHOICE = re.compile(r"^\s*(?:option|opt|no\.?|number|num|choice|day|date|slot|time|#)?\s*(?:no\.?|number|#)?\s*([1-9])\s*(?:st|nd|rd|th)?\s*[.)]?\s*(?:please|pls|plz)?\s*[.!]?\s*$", re.I)


_TAPPED = re.compile(r"^\s*([1-9])\.\s+\S")  # a tapped option arrives as "2. Cancel the order"


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "first": 1, "second": 2, "third": 3, "fourth": 4,
                 "ek": 1, "do": 2, "teen": 3, "char": 4, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
                 "onnu": 1, "rendu": 2, "moonu": 3, "naalu": 4, "ஒன்று": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4}


def parse_choice(text: str) -> int | None:
    t = (text or "").translate(_DIGITS)
    w = re.sub(r"[^\w\u0900-\u0bff]+", " ", t.lower()).strip()
    w = re.sub(r"^(option|number|no\.?)\s+", "", w)
    if w in _NUMBER_WORDS:
        return _NUMBER_WORDS[w]
    m = _CHOICE.match(t) or _TAPPED.match(t)
    return int(m.group(1)) if m else None

_FORMAL_EN = [("Hi ", "Dear "), ("Great. ", "Thank you. "), ("Done. ", "This is now complete. "), ("No problem. ", "Certainly. "),
              ("Sure. ", "Certainly. "), ("Thanks. ", "Thank you. "), ("Okay, ", "Certainly, ")]
_FORMAL_HINGLISH = [("Theek hai. ", "Ji, theek hai. "), ("Ho gaya. ", "Ji, ho gaya. "), ("Koi baat nahi. ", "Ji, koi baat nahi. ")]


def apply_formal_tone(text: str, lang: str) -> str:
    """Brand tone 'formal': more deferential wording. Hindi and Tamil templates are already formal (aap / நீங்கள்)."""
    pairs = _FORMAL_EN if lang == "en" else _FORMAL_HINGLISH if lang == "hinglish" else []
    for a, b in pairs:
        if text.startswith(a) or f"\n{a}" in text:
            text = text.replace(a, b, 1)
    return text


@dataclass
class WriteResult:
    ok: bool
    result: dict | None = None
    error_code: str | None = None
    retryable: bool = False


class Ports(Protocol):
    def write(self, action: str, payload: dict) -> WriteResult: ...
    def check_pincode(self, pincode: str) -> dict | None: ...
    def understand(self, text: str, lang: str, state: dict) -> Parsed | None: ...
    def now(self) -> datetime: ...


@dataclass
class BrandConfig:
    tone: str = "friendly"
    allowed_actions: tuple[str, ...] = ("reattempt", "address", "prepaid", "rto")
    languages: tuple[str, ...] = ("en", "hinglish", "hi", "ta")
    ops_contact: str = "1800-123-4567"


def new_state(ndr: dict) -> dict:
    reason = ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE")
    goal = {"ADDRESS_ISSUE": "address", "COD_NOT_READY": "cod_choice"}.get(reason, "reattempt")
    return {
        "lang": opener_language((ndr.get("customer") or {}).get("preferred_language"), (ndr.get("address") or {}).get("city")),
        "stage": "await_reply",
        "goal": goal,
        "status": "active",          # active | resolved | rto | opted_out | closed_abuse | handed_off
        "pending": None,             # {"action", "payload"} waiting for the customer's yes
        "slot": {},                  # {"date": iso, "slot": str}
        "addr": {},                  # {"line1", "landmark", "pincode", "city"}
        "landmark_asked": False,
        "done": [],                  # actions written to the TMS
        "outcome": None,
        "unknown_count": 0,
        "inbound": 0,
    }


class Engine:
    def __init__(self, ndr: dict, state: dict, ports: Ports, brand: BrandConfig | None = None):
        self.ndr = ndr
        self.s = state
        self.ports = ports
        self.brand = brand or BrandConfig()
        self._last_text = ""

    # ------------------------------------------------------------- helpers
    @property
    def L(self) -> str:
        lang = self.s["lang"]
        return lang if lang in self.brand.languages else self.brand.languages[0]

    def _today(self) -> date:
        return D.today_ist(self.ports.now())

    def _dates(self) -> list[date]:
        return D.allowed_dates(self._today(), self.ports.now())

    def _open_slots(self, d: date) -> list[str]:
        return D.open_slots(d, self.ports.now())

    def _opts(self) -> str:
        return fmt_options(self._dates(), self.L)

    def _ctx(self) -> dict[str, Any]:
        cust = self.ndr.get("customer") or {}
        items = self.ndr.get("items") or [{}]
        first = (cust.get("name") or "").split(" ")[0] or "there"
        return {
            "name": first, "brand": self.ndr.get("brand", "your"), "item": items[0].get("name", "parcel"),
            "cod": self.ndr.get("cod_amount", ""), "ops_contact": self.brand.ops_contact,
            "last_day": fmt_date(self._dates()[-1], self.L),
        }

    def say(self, key: str, **kw) -> str:
        ctx = {**self._ctx(), **kw}
        if self.brand.tone == "formal":
            # Respectful forms of address per language.
            ctx["name"] = {"hi": f"{ctx['name']} जी", "hinglish": f"{ctx['name']} ji", "ta": f"{ctx['name']} அவர்களே"}.get(self.L, ctx["name"])
        text = render(key, self.L, **ctx)
        if self.brand.tone == "formal":
            text = apply_formal_tone(text, self.L)
        if violates_promise_policy(text):  # defence in depth; templates never should
            log.error("blocked promise-like text for template %s", key)
            text = render("human_handoff", self.L)
        return text

    def _day_menu(self) -> str:
        dates = self._dates()
        self.s["menu"], self.s["menu_dates"] = "day", [d.isoformat() for d in dates]
        return fmt_menu(dates, self.L)

    def _slot_menu(self) -> str:
        d = self.s["slot"].get("date")
        slots = self._open_slots(date.fromisoformat(d)) if d else list(D.SLOTS)
        self.s["menu"], self.s["menu_slots"] = "slot", slots
        return fmt_slot_menu(self.L, slots)

    def _allowed(self, action: str) -> bool:
        return action in self.brand.allowed_actions

    def current_question(self) -> str:
        s = self.s
        if s["stage"] == "confirm" and s["pending"]:
            return self._confirm_text()
        if s["goal"] == "address" and "address" not in s["done"]:
            a = s["addr"]
            if a.get("line1") and a.get("landmark") is not None and not a.get("pincode"):
                return self.say("ask_pincode")
            return self.say("ask_address")
        legacy = "menu" not in s and "last_menu" not in s  # chat started before numbered options
        if (s.get("last_menu") == "main" or s.get("menu") == "main" or legacy) and s["stage"] == "await_reply":
            return self._main_question()
        if s["goal"] == "cod_choice":
            return self._main_question()
        draft = s.get("slot") or {}
        if draft.get("date") and not draft.get("slot"):
            return self.say("ask_slot", date=fmt_date(date.fromisoformat(draft["date"]), self.L), slots=self._slot_menu())
        if draft.get("slot") and not draft.get("date"):
            return self.say("ask_day", slot=fmt_slot(draft["slot"], self.L), options=self._day_menu())
        return self.say("ask_day_slot", options=self._day_menu())

    # ------------------------------------------------------------- opener
    def _opener_text(self) -> str:
        reason = self.ndr.get("reason_code", "CUSTOMER_NOT_REACHABLE")
        if reason != "ADDRESS_ISSUE":
            self.s["menu"] = "main"
        try:
            return self.say(f"open_{reason}")
        except KeyError:
            return self.say("open_CUSTOMER_NOT_REACHABLE")

    def _main_question(self) -> str:
        """The numbered main options without the greeting."""
        return self._opener_text().split("\n", 1)[-1]

    def opener(self) -> list[str]:
        return self._finish([self._opener_text()])

    def reminder(self) -> list[str]:
        s = self.s
        msg = self.say("reminder")
        if s["status"] == "active":
            msg += "\n\n" + self.current_question()
        return self._finish([msg])

    # ------------------------------------------------------------- answer shape
    def _finish(self, msgs: list[str]) -> list[str]:
        """Make sure every question ends with numbered options the customer can tap, and
        record whether the chat page should show buttons ("choice"), a text box ("text",
        for an address or pincode) or nothing ("none", the chat is over)."""
        s = self.s
        address_open = s["goal"] == "address" and "address" not in s["done"]
        if s["status"] in TERMINAL or s["status"] in ("handed_off", "opted_out") or (s["stage"] == "closed"):
            s["menu"], s["input"] = None, "none"
        elif s["stage"] == "confirm" and s["pending"]:
            s["menu"], s["input"] = "confirm", "choice"
            yes_no = render("yes_no", self.L)
            if msgs and not msgs[-1].endswith(yes_no):
                msgs[-1] = msgs[-1] + "\n" + yes_no
        elif s.get("menu"):
            s["input"] = "choice"
        else:
            s["input"] = "text"  # an address, landmark or pincode is typed
        a = s.get("addr") or {}
        s["quick"] = ([render("no_landmark", self.L)] if s["input"] == "text" and address_open and s["landmark_asked"]
                      and a.get("line1") and a.get("landmark") is None else [])
        return msgs

    def voice_confirmation(self, action: str, payload: dict, result: dict) -> str | None:
        """Chat message confirming what was agreed on a voice call."""
        if action == "reattempt":
            d = date.fromisoformat(payload["date"])
            return self.say("reattempt_done", date=fmt_date(d, self.L), slot=fmt_slot(payload["slot"], self.L))
        if action == "rto":
            return self.say("rto_done")
        if action == "prepaid":
            return self.say("prepaid_done", link=result.get("payment_link") or "the link we'll send by SMS")
        if action == "opt_out":
            return None  # they asked for no more messages
        return None

    # ------------------------------------------------------------- late replies
    def revivable(self) -> bool:
        """Handed to ops only because the customer never replied: a late reply restarts the bot."""
        return self.s["status"] == "handed_off" and self.s.get("outcome") == "no_reply"

    def revive(self) -> None:
        s = self.s
        s["status"], s["outcome"] = "active", None
        if s.get("pending"):
            s["stage"] = "confirm"
        elif s["goal"] == "address" and "address" not in s["done"]:
            s["stage"] = "collect"
        elif (s.get("slot") or {}).get("date") or (s.get("slot") or {}).get("slot"):
            s["stage"] = "collect"
        else:
            s["stage"], s["last_menu"] = "await_reply", "main"
        if s["stage"] == "confirm":
            s["menu"] = "confirm"
        elif s["stage"] == "await_reply":
            s["menu"] = "main"
        else:
            self.current_question()  # sets the menu for the half-filled answer

    def preview_question(self) -> tuple[str, str]:
        """The question this chat would ask now (reviving it if it went quiet), and the
        input it needs ("choice" or "text"), without changing anything."""
        import copy
        eng = Engine(self.ndr, copy.deepcopy(self.s), self.ports, self.brand)
        if eng.revivable():
            eng.revive()
        q = eng._finish([eng.current_question()])[0]
        return q, eng.s.get("input") or "text"

    # ------------------------------------------------------------- main
    def handle(self, text: str) -> list[str]:
        return self._finish(self._handle(text))

    def _handle(self, text: str) -> list[str]:
        s = self.s
        s["inbound"] += 1
        self._last_text = text
        # A tapped option ("2. Friday, 25 Dec") is our own text, in whatever language the
        # option labels use, so it says nothing about the customer's language.
        lang = detect(text) if parse_choice(text) is None else None
        if lang and lang in self.brand.languages:
            s["lang"] = lang
        if s["status"] == "opted_out":
            return []
        if self.revivable():
            self.revive()
        p = parse(text)
        if p.unknown:
            llm = self.ports.understand(text, self.L, s)
            if llm is not None:
                p = llm
        if p.stop:
            return self._opt_out()
        if s["status"] in TERMINAL:
            return [self.say("already_done")]
        if s["status"] == "handed_off":
            return []  # a human owns this conversation now
        if s["status"] == "resolved" and s["stage"] == "closed":
            return [self.say("already_done")]
        if p.abuse and not p.actionable and not (s["stage"] == "confirm" and p.affirm):
            s["status"], s["outcome"], s["stage"] = "closed_abuse", "closed_politely", "closed"
            return [self.say("abuse_close")]
        if p.human:
            s["status"], s["stage"] = "handed_off", "human"
            return [self.say("human_handoff")]

        choice = parse_choice(text)
        if choice is not None and not s.get("menu") and s["status"] == "active":
            # Chats started before numbered options existed have no menu yet: use the one
            # the chat page shows for them (see preview_question).
            self.current_question()
        menu = s.get("menu")
        s["menu"] = None  # a handler that shows a menu sets it again
        s["last_menu"] = menu
        if p.identity and not p.actionable and choice is None:
            return [self.say("identity", question=self.current_question())]
        if choice is None and not (p.actionable or p.stop or p.abuse or p.discount or p.human or p.affirm or p.negate):
            if p.complaint:
                s.setdefault("flags", []).append("complaint")
                return [self.say("complaint", question=self.current_question())]
            if p.status_q:
                return [self.say("status", question=self.current_question())]
            if p.greeting:
                return [self.say("greeting", question=self.current_question())]
        if menu == "confirm" and choice is not None and s["stage"] == "confirm" and s["pending"]:
            if choice in (1, 2):
                p = Parsed(affirm=choice == 1, negate=choice == 2)
            else:
                s["menu"] = "confirm"
                return [self.say("not_understood", question=self._confirm_text())]
        elif choice is not None and menu and not (s["stage"] == "confirm" and s["pending"]):
            return self._menu_choice(menu, choice)

        replies: list[str] = []
        if p.discount:
            replies.append(self.say("no_promise"))
            p.refuse = False  # "discount do warna nahi chahiye" is not a firm refusal
            if not (p.has_slot_info or p.has_address_info or p.prepaid):
                s["unknown_count"] = 0
                s["menu"] = menu  # the numbered options shown before still apply
                if s["stage"] == "confirm" and s["pending"]:
                    return [replies[0] + "\n" + self._confirm_text()]
                q = self._main_question() if menu in (None, "main") and s["goal"] != "address" else self.current_question()
                return [replies[0] + "\n" + q]

        if s["stage"] == "confirm" and s["pending"]:
            changed = p.has_slot_info or p.has_address_info or p.refuse or p.prepaid
            if p.affirm and not changed:
                return replies + self._execute()
            if p.negate and not changed:
                pending = s["pending"]["action"]
                s["pending"], s["stage"] = None, "collect"
                if pending == "rto":
                    s["goal"] = "reattempt"
                    return replies + [self.say("ask_day_slot", options=self._day_menu())]
                if pending == "address":
                    s["addr"], s["landmark_asked"] = {}, False
                    return replies + [self.say("what_to_change") + " " + self.say("ask_address")]
                if pending == "reattempt":
                    s["slot"] = {}
                    return replies + [self.say("what_to_change") + "\n" + self.say("ask_day_slot", options=self._day_menu())]
                s["goal"] = "cod_choice" if self.ndr.get("reason_code") == "COD_NOT_READY" else s["goal"]
                return replies + [self.say("what_to_change") + "\n" + self._main_question()]
            if not changed and not p.negate:
                if p.wants_delivery and s["pending"]["action"] == "rto":
                    s["pending"], s["stage"], s["goal"] = None, "collect", "reattempt"
                    return replies + [self.say("ask_day_slot", options=self._day_menu())]
                s["unknown_count"] += 1
                return replies + [self.say("not_understood", question=self._confirm_text())]
            s["pending"] = None  # new info replaces the pending outcome

        return replies + self._route(p)

    # ------------------------------------------------------------- numbered menus
    def _menu_choice(self, menu: str, n: int) -> list[str]:
        s = self.s
        if menu == "main":
            cod = self.ndr.get("reason_code") == "COD_NOT_READY"
            options = ["prepaid", "deliver", "cancel"] if cod else ["deliver", "cancel"]
            if n <= len(options):
                pick = options[n - 1]
                if pick == "deliver":
                    return self._route(Parsed(wants_delivery=True))
                if pick == "cancel":
                    return self._route(Parsed(refuse=True))
                return self._route(Parsed(prepaid=True))
            s["menu"] = "main"
            return [self.say("not_understood", question=self._main_question())]
        if menu == "day":
            dates = s.get("menu_dates") or []
            if s["stage"] == "offer_slot" and n == len(dates) + 1:
                s["stage"] = "closed"
                return [self.say("closing_thanks")]
            if 1 <= n <= len(dates):
                s["slot"]["date"] = dates[n - 1]
                return self._slot_flow(Parsed())
            return [self.say("not_understood", question=self.say("ask_day_slot", options=self._day_menu()))]
        if menu == "slot":
            slots = s.get("menu_slots") or list(D.SLOTS)
            if 1 <= n <= len(slots):
                return self._slot_flow(Parsed(slot=slots[n - 1]))
            return [self.say("not_understood", question=self._slot_menu())]
        return [self.say("not_understood", question=self.current_question())]

    # ------------------------------------------------------------- routing
    def _route(self, p: Parsed) -> list[str]:
        s = self.s
        if p.refuse and not p.wants_delivery and self._allowed("rto"):
            s["pending"] = {"action": "rto", "payload": {"reason": "Customer declined the order on chat"}}
            s["stage"] = "confirm"
            return [self.say("confirm_rto")]
        if p.prepaid:
            if self._allowed("prepaid") and "prepaid" not in s["done"]:
                s["pending"] = {"action": "prepaid", "payload": {"mode": "prepaid"}}
                s["stage"] = "confirm"
                return [self.say("confirm_prepaid")]
            if not self._allowed("prepaid"):
                s["goal"] = "reattempt"
                return [self.say("prepaid_unavailable", options=self._day_menu())]
        if p.address_change and "address" not in s["done"] and self._allowed("address") and s["stage"] != "confirm":
            s["goal"] = "address"
        need_address = s["goal"] == "address" and "address" not in s["done"]
        if p.address_change and need_address and not p.has_address_info:
            return [self.say("ask_address")]
        if p.has_address_info or (need_address and (p.line1 or p.landmark or p.pincode)):
            if p.has_slot_info:
                self._merge_slot(p)
            return self._address_flow(p)
        if need_address and s["addr"] and s["landmark_asked"] and s["addr"].get("landmark") is None and (p.negate or p.unknown):
            s["addr"]["landmark"] = ""
            return self._address_flow(Parsed())
        if p.has_slot_info or p.wants_delivery or (p.affirm and s["goal"] != "address"):
            if need_address:
                self._merge_slot(p)
                return [self.say("ask_address")]
            if s["goal"] == "cod_choice":
                s["goal"] = "reattempt"
            return self._slot_flow(p)
        if s["stage"] == "offer_slot" and (p.negate or p.affirm):
            s["stage"] = "closed"
            return [self.say("closing_thanks")] if p.negate else [self.say("ask_day_slot", options=self._day_menu())]
        if need_address and (p.affirm or re.search(r"(address|addr|pata|पता|முகவரி|location)", self._last_text, re.I)):
            return [self.say("ask_address")]
        # Nothing usable: steer back to the delivery.
        s["unknown_count"] += 1
        if "offtopic" in p.notes:
            return [self.say("redirect", question=self.current_question())]
        return [self.say("not_understood", question=self.current_question())]

    # ------------------------------------------------------------- slot
    def _merge_slot(self, p: Parsed) -> None:
        today = self._today()
        d = D.resolve(today, p.day_offset, p.weekday, p.dom, p.month)
        if d is not None:
            self.s["slot"]["date"] = d.isoformat()
            self.s["slot"].pop("adjusted", None)
        if p.slot:
            self.s["slot"]["slot"] = p.slot

    def _slot_flow(self, p: Parsed) -> list[str]:
        s = self.s
        s["goal"] = "reattempt"
        self._merge_slot(p)
        draft = s["slot"]
        today = self._today()
        if draft.get("date"):
            d = date.fromisoformat(draft["date"])
            ok, why = D.check(today, d)
            if not ok and why == "sunday":
                nxt = D.next_allowed(today, d)
                if nxt is None:
                    draft.pop("date")
                    return [self.say("date_out_of_range", options=self._day_menu())]
                draft["date"] = nxt.isoformat()
                if draft.get("slot"):
                    s["pending"] = {"action": "reattempt", "payload": dict(draft)}
                    s["stage"] = "confirm"
                    return [self.say("date_sunday", date=fmt_date(nxt, self.L), slot=fmt_slot(draft["slot"], self.L))]
            elif not ok:
                draft.pop("date")
                return [self.say("date_out_of_range", options=self._day_menu())]
        if draft.get("date") and draft.get("slot") and not D.slot_open(date.fromisoformat(draft["date"]), draft["slot"], self.ports.now()):
            # Today's slot is already over (or about to be): never offer or book it.
            gone = draft.pop("slot")
            d = date.fromisoformat(draft["date"])
            s["stage"] = "collect"
            if self._open_slots(d):
                q = self.say("ask_slot", date=fmt_date(d, self.L), slots=self._slot_menu())
            else:
                draft.pop("date")
                draft["slot"] = gone
                q = self.say("ask_day", slot=fmt_slot(gone, self.L), options=self._day_menu())
            return [self.say("slot_passed", slot=fmt_slot(gone, self.L), question=q)]
        if draft.get("date") and draft.get("slot"):
            s["pending"] = {"action": "reattempt", "payload": {"date": draft["date"], "slot": draft["slot"]}}
            s["stage"] = "confirm"
            return [self._confirm_text()]
        s["stage"] = "collect"
        if draft.get("date"):
            return [self.say("ask_slot", date=fmt_date(date.fromisoformat(draft["date"]), self.L), slots=self._slot_menu())]
        if draft.get("slot"):
            return [self.say("ask_day", slot=fmt_slot(draft["slot"], self.L), options=self._day_menu())]
        return [self.say("ask_day_slot", options=self._day_menu())]

    # ------------------------------------------------------------- address
    def _address_flow(self, p: Parsed) -> list[str]:
        s = self.s
        s["goal"] = "address"
        a = s["addr"]
        if p.line1:
            a["line1"] = p.line1
        if p.landmark:
            a["landmark"] = p.landmark
        if p.city:
            a["city"] = p.city
        if p.pincode:
            pin = p.pincode
            if not (pin.isdigit() and len(pin) == 6):
                a.pop("pincode", None)
                s["stage"] = "collect"
                return [self.say("pincode_invalid", pin=pin)]
            info = self.ports.check_pincode(pin)
            if info is not None and not info.get("valid", True):
                a.pop("pincode", None)
                return [self.say("pincode_invalid", pin=pin)]
            if info is not None and not info.get("serviceable", True):
                a.pop("pincode", None)
                return [self.say("pincode_unserviceable", pin=pin)]
            a["pincode"] = pin
        s["stage"] = "collect"
        if not a.get("line1"):
            return [self.say("ask_line1") if (a.get("pincode") or a.get("landmark")) else self.say("ask_address")]
        if a.get("landmark") is None:
            if not s["landmark_asked"]:
                s["landmark_asked"] = True
                return [self.say("ask_landmark")]
            a["landmark"] = ""
        if not a.get("pincode"):
            return [self.say("ask_pincode")]
        city = a.get("city") or (self.ndr.get("address") or {}).get("city", "")
        s["pending"] = {"action": "address", "payload": {"line1": a["line1"], "landmark": a.get("landmark") or "", "city": city, "pincode": a["pincode"]}}
        s["stage"] = "confirm"
        return [self._confirm_text()]

    # ------------------------------------------------------------- confirm/execute
    def _confirm_text(self) -> str:
        pend = self.s["pending"]
        act, pl = pend["action"], pend["payload"]
        if act == "reattempt":
            d = date.fromisoformat(pl["date"])
            return self.say("confirm_reattempt", date=fmt_date(d, self.L), slot=fmt_slot(pl["slot"], self.L))
        if act == "address":
            return self.say("confirm_address", addr=fmt_address(pl["line1"], pl["landmark"], pl["city"], pl["pincode"], self.L))
        if act == "rto":
            return self.say("confirm_rto")
        return self.say("confirm_prepaid")

    def _execute(self) -> list[str]:
        s = self.s
        pend = s["pending"]
        act, pl = pend["action"], pend["payload"]
        if act in s["done"] and act != "reattempt":
            s["pending"], s["stage"] = None, "closed"
            return [self.say("already_done")]
        if act == "reattempt" and not D.slot_open(date.fromisoformat(pl["date"]), pl["slot"], self.ports.now()):
            # The slot ran out while the customer was confirming: offer what's left instead.
            s["pending"] = None
            s["slot"] = {"date": pl["date"], "slot": pl["slot"]}
            return self._slot_flow(Parsed())
        res = self.ports.write(act, pl)
        if not res.ok:
            if res.error_code in ("BAD_DATE", "BAD_SLOT"):
                s["pending"], s["slot"] = None, {}
                s["stage"] = "collect"
                return [self.say("date_out_of_range", options=self._day_menu())]
            if res.error_code == "NOT_SERVICEABLE":
                s["pending"] = None
                s["addr"].pop("pincode", None)
                s["stage"] = "collect"
                return [self.say("pincode_unserviceable", pin=pl.get("pincode", ""))]
            s["status"], s["stage"] = "handed_off", "human"
            s["outcome"] = f"{act}_write_pending"
            return [self.say("write_failed")]
        s["done"].append(act)
        s["pending"] = None
        if act == "reattempt":
            s["status"], s["stage"], s["outcome"] = "resolved", "closed", "reattempt"
            d = date.fromisoformat(pl["date"])
            return [self.say("reattempt_done", date=fmt_date(d, self.L), slot=fmt_slot(pl["slot"], self.L))]
        if act == "address":
            s["status"], s["outcome"] = "resolved", "address_update"
            draft = s["slot"]
            if draft.get("date") and draft.get("slot"):
                s["goal"] = "reattempt"
                return self._slot_flow(Parsed())
            s["goal"], s["stage"] = "reattempt", "offer_slot"
            menu = self._day_menu()
            n = len(self.s["menu_dates"]) + 1
            return [self.say("address_done_offer_slot", options=menu + f"\n{n}. " + render("no_thanks", self.L))]
        if act == "prepaid":
            s["status"], s["stage"], s["outcome"] = "resolved", "closed", "prepaid"
            link = (res.result or {}).get("payment_link") or "the link we'll send by SMS"
            return [self.say("prepaid_done", link=link)]
        if act == "rto":
            s["status"], s["stage"], s["outcome"] = "rto", "closed", "rto"
            return [self.say("rto_done")]
        return []

    def _opt_out(self) -> list[str]:
        s = self.s
        res = self.ports.write("opt_out", {})
        s["status"], s["stage"], s["outcome"] = "opted_out", "closed", "opt_out"
        s["pending"] = None
        if not res.ok:
            log.warning("opt-out write failed, kept locally and queued: %s", res.error_code)
        msg = self.say("optout_done")
        if self.L != "en":  # "STOP" carries no language signal: confirm in English too
            msg += "\n" + render("optout_done", "en")
        return [msg]
