"""Orchestrator: ties the TMS, the conversation engine and the database together.

Every customer-visible message, every TMS write attempt and every state change
lands on the shipment's timeline.
"""
from __future__ import annotations

import copy
import logging
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Callable

import httpx
from sqlalchemy import event, func, select
from sqlalchemy.orm.attributes import flag_modified

from .agent.dates import IST, slot_open
from .agent.engine import BrandConfig, Engine, WriteResult, new_state
from .agent.lang import detect
from .agent.llm import LLMRouter
from .agent.safety import mask
from .config import Settings
from .db import BrandSetting, Conversation, Database, Message, Tenant, TimelineEvent, TmsWrite, utcnow
from .tms.client import RetryPolicy, TMSClient, TMSError, idempotency_key
from .tms.ratelimit import SlidingWindowLimiter
from .voice import BolnaClient, outcome_from_extraction, outcome_from_transcript, transcript_turns

log = logging.getLogger("service")

TERMINAL_TMS = {"RTO_CONFIRMED", "DELIVERED"}


class NotFound(Exception):
    pass


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


class Service:
    def __init__(self, settings: Settings, db: Database, *, transport: httpx.BaseTransport | None = None,
                 llm: LLMRouter | None = None, clock: Callable[[], datetime] | None = None,
                 sleep: Callable[[float], None] | None = None, mono: Callable[[], float] | None = None):
        self.settings = settings
        self.db = db
        self.transport = transport
        self.llm = llm if llm is not None else LLMRouter()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._sleep, self._mono = sleep, mono
        self._clients: dict[str, TMSClient] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()
        self.listeners: list[Callable[[dict], None]] = []
        self.voice = BolnaClient()
        # The worker sleeps until the next timer is due so the database can scale to zero.
        # Anything that creates new timed work (a message, a pending write) sets `wake`.
        self.wake = threading.Event()
        self.next_due: datetime | None = None
        self._full_tenants: set[str] = set()  # tenants that reached AUTOSTART_LIMIT: nothing left to poll

        def _after_commit(session):
            # Wake only after the commit, so the worker sees the new rows when it looks.
            if session.info.pop("wake", False):
                self.wake.set()

        event.listen(db.Session, "after_commit", _after_commit)

    # ------------------------------------------------------------------ infra
    def client(self, api_key: str) -> TMSClient:
        with self._glock:
            c = self._clients.get(api_key)
            if c is None:
                kw = {}
                if self._sleep:
                    kw["sleep"] = self._sleep
                if self._mono:
                    kw["clock"] = self._mono
                lim = SlidingWindowLimiter(max_calls=self.settings.tms_rpm, **({"clock": self._mono, "sleep": self._sleep} if self._mono else {}))
                c = TMSClient(self.settings.tms_base_url, api_key, transport=self.transport, limiter=lim,
                              retry=RetryPolicy(max_attempts=6, total_budget_s=self.settings.request_budget_s), **kw)
                self._clients[api_key] = c
            return c

    def lock(self, conv_id: str) -> threading.Lock:
        with self._glock:
            return self._locks.setdefault(conv_id, threading.Lock())

    def emit(self, kind: str, **data) -> None:
        for fn in list(self.listeners):
            try:
                fn({"kind": kind, **data})
            except Exception:  # noqa: BLE001
                pass

    def tenant_for_key(self, api_key: str, name: str = "eval", default: bool = False) -> Tenant:
        with self.db.Session() as s:
            t = s.scalar(select(Tenant).where(Tenant.api_key == api_key))
            if t is None:
                t = Tenant(name=name, api_key=api_key, is_default=default)
                s.add(t)
                s.commit()
            elif default and not t.is_default:
                t.is_default = True
                s.commit()
            return t

    def brand_config(self, brand: str | None) -> BrandConfig:
        with self.db.Session() as s:
            row = s.get(BrandSetting, brand) if brand else None
        if row is None:
            return BrandConfig(ops_contact=self.settings.ops_contact)
        return BrandConfig(tone=row.tone, allowed_actions=tuple(row.allowed_actions or ()),
                           languages=tuple(row.languages or ("en",)), ops_contact=row.ops_contact or self.settings.ops_contact)

    def timeline(self, s, conv: Conversation | None, type_: str, *, awb: str | None = None, tenant_id: str | None = None, **detail) -> None:
        s.add(TimelineEvent(tenant_id=tenant_id or conv.tenant_id, awb=awb or conv.awb,
                            conversation_id=conv.id if conv else None, type=type_, detail=detail, created_at=self.clock()))

    def _add_msgs(self, s, conv: Conversation, texts: list[str], author: str, direction: str) -> None:
        now = self.clock()
        for t in texts:
            s.add(Message(conversation_id=conv.id, direction=direction, author=author, text=t,
                          language=detect(t), created_at=now))
            self.timeline(s, conv, "MESSAGE_OUT" if direction == "out" else "MESSAGE_IN", author=author,
                          preview=mask(t, name=(conv.ndr.get("customer") or {}).get("name"), address=conv.ndr.get("address"))[:140])
        if direction == "out" and texts:
            conv.last_outbound_at = now
            conv.first_contact_at = conv.first_contact_at or now
        if texts:
            s.info["wake"] = True  # wakes the worker once this session commits

    # ------------------------------------------------------------- engine glue
    def _ports(self, s, conv: Conversation, tenant: Tenant):
        svc = self
        client = self.client(tenant.api_key)

        class P:
            def now(self_inner):
                return svc.clock().astimezone(IST)

            def check_pincode(self_inner, pin):
                try:
                    info = client.check_pincode(pin)
                except TMSError as e:
                    svc.timeline(s, conv, "PINCODE_CHECK_FAILED", pincode=pin, error=e.code)
                    return None
                svc.timeline(s, conv, "PINCODE_CHECKED", pincode=pin, valid=info.get("valid"), serviceable=info.get("serviceable"))
                return info

            def understand(self_inner, text, lang, state):
                before = svc.llm.usage.calls, svc.llm.usage.input_tokens, svc.llm.usage.output_tokens
                p = svc.llm.understand(text, lang, state, name=(conv.ndr.get("customer") or {}).get("name"), address=conv.ndr.get("address"))
                after = svc.llm.usage.calls, svc.llm.usage.input_tokens, svc.llm.usage.output_tokens
                conv.llm_calls += after[0] - before[0]
                conv.llm_input_tokens += after[1] - before[1]
                conv.llm_output_tokens += after[2] - before[2]
                if after[0] > before[0]:
                    svc.timeline(s, conv, "LLM_USED", tokens_in=after[1] - before[1], tokens_out=after[2] - before[2])
                return p

            def write(self_inner, action, payload):
                return svc._write(s, conv, tenant, action, payload)

        return P()

    def _write(self, s, conv: Conversation, tenant: Tenant, action: str, payload: dict) -> WriteResult:
        if conv.state.get("status") in ("rto", "opted_out") and action != "opt_out":
            self.timeline(s, conv, "WRITE_BLOCKED", action=action, reason=f"conversation is {conv.state.get('status')}")
            return WriteResult(False, error_code="BLOCKED")
        key = idempotency_key(conv.awb, conv.ndr_id, action, payload)
        row = s.scalar(select(TmsWrite).where(TmsWrite.idem_key == key))
        if row is not None and row.status == "done":
            self.timeline(s, conv, "WRITE_DEDUPED", action=action, idem_key=key)
            return WriteResult(True, row.result)
        s.info["wake"] = True
        if row is None:
            row = TmsWrite(tenant_id=tenant.id, conversation_id=conv.id, awb=conv.awb, action=action, payload=payload, idem_key=key)
            s.add(row)
            s.flush()
        return self._attempt(s, conv, row, tenant.api_key)

    def _attempt(self, s, conv: Conversation | None, row: TmsWrite, api_key: str) -> WriteResult:
        client = self.client(api_key)
        before = client.stats.verified_after_failure, client.stats.server_errors, client.stats.retries
        row.attempts += 1
        self.timeline(s, conv, "WRITE_ATTEMPT", awb=row.awb, tenant_id=row.tenant_id, action=row.action, idem_key=row.idem_key, attempt=row.attempts, payload=row.payload)
        p = row.payload
        try:
            if row.action == "reattempt":
                res = client.reattempt(row.awb, p["date"], p["slot"], p.get("note", "Booked by NDR agent"), idem_key=row.idem_key)
            elif row.action == "address":
                res = client.update_address(row.awb, p["line1"], p.get("landmark", ""), p.get("city", ""), p["pincode"], idem_key=row.idem_key)
            elif row.action == "prepaid":
                res = client.switch_to_prepaid(row.awb, idem_key=row.idem_key)
            elif row.action == "rto":
                res = client.confirm_rto(row.awb, p.get("reason", "Customer declined"), idem_key=row.idem_key)
            elif row.action == "opt_out":
                res = client.opt_out(row.awb, idem_key=row.idem_key)
            else:
                raise TMSError(None, "UNKNOWN_ACTION", row.action)
        except TMSError as e:
            row.last_error = f"{e.status} {e.code}"[:200]
            row.status = "pending" if e.retryable else "failed"
            self.timeline(s, conv, "WRITE_FAILED", awb=row.awb, tenant_id=row.tenant_id, action=row.action, error=e.code, status=e.status, will_retry=e.retryable)
            return WriteResult(False, error_code=e.code, retryable=e.retryable)
        row.status, row.result, row.last_error = "done", res, None
        after = client.stats.verified_after_failure, client.stats.server_errors, client.stats.retries
        self.timeline(s, conv, "WRITE_CONFIRMED", awb=row.awb, tenant_id=row.tenant_id, action=row.action, idem_key=row.idem_key,
                      tms_status=(res or {}).get("status"), recovered_lost_response=after[0] > before[0],
                      server_errors=after[1] - before[1], retries=after[2] - before[2])
        return WriteResult(True, res)

    def _sync_conv(self, conv: Conversation, state: dict) -> None:
        # Deep copy + explicit flag: in-place edits of nested JSON are invisible to SQLAlchemy otherwise.
        conv.state = copy.deepcopy(state)
        flag_modified(conv, "state")
        conv.status = state["status"]
        conv.stage = state["stage"]
        conv.outcome = state.get("outcome")
        conv.language = state.get("lang")
        now = self.clock()
        if state["status"] in ("resolved", "rto", "opted_out", "closed_abuse") and conv.resolved_at is None:
            conv.resolved_at = now
        if state["status"] == "handed_off":
            conv.needs_attention = True
            conv.handed_off_at = conv.handed_off_at or now

    # ------------------------------------------------------------- public API
    def start(self, api_key: str, awb: str, *, channel: str = "web", ndr: dict | None = None, send_opener: bool = True) -> tuple[Conversation, list[str]]:
        tenant = self.tenant_for_key(api_key)
        client = self.client(api_key)
        if ndr is None:
            ndr = client.get_ndr(awb)
            if ndr is None:
                raise NotFound(f"no NDR for {awb}")
        with self.db.Session() as s:
            conv = s.scalar(select(Conversation).where(Conversation.tenant_id == tenant.id, Conversation.ndr_id == ndr["ndr_id"]))
            if conv is not None:
                msgs = [m.text for m in s.scalars(select(Message).where(Message.conversation_id == conv.id, Message.direction == "out").order_by(Message.id))]
                return conv, msgs[:1]
            conv = Conversation(tenant_id=tenant.id, awb=ndr["awb"], ndr_id=ndr["ndr_id"], brand=ndr.get("brand"),
                                reason_code=ndr.get("reason_code"), city=(ndr.get("address") or {}).get("city"),
                                ndr=ndr, channel=channel, attempted_at=_parse_ts(ndr.get("attempted_at")), created_at=self.clock())
            state = new_state(ndr)
            conv.state = copy.deepcopy(state)
            s.add(conv)
            s.flush()
            self.timeline(s, conv, "NDR_RECEIVED", reason=ndr.get("reason_code"), attempt_no=ndr.get("attempt_no"),
                          remark=ndr.get("courier_remark"), attempted_at=ndr.get("attempted_at"))
            replies: list[str] = []
            if send_opener:
                replies = Engine(ndr, state, self._ports(s, conv, tenant), self.brand_config(conv.brand)).opener()
                self._add_msgs(s, conv, replies, "bot", "out")
                self.timeline(s, conv, "CONVERSATION_STARTED", language=state["lang"], channel=channel)
            self._sync_conv(conv, state)
            s.commit()
            self.emit("conversation", id=conv.id)
            return conv, replies

    def customer_message(self, conv_id: str, text: str) -> list[str]:
        text = (text or "").strip()[:2000]
        with self.lock(conv_id):
            with self.db.Session() as s:
                conv = s.get(Conversation, conv_id)
                if conv is None:
                    raise NotFound(conv_id)
                tenant = s.get(Tenant, conv.tenant_id)
                conv.last_inbound_at = self.clock()
                self._add_msgs(s, conv, [text], "customer", "in")
                if not text:
                    s.commit()
                    return []
                state = copy.deepcopy(conv.state)
                if conv.human_takeover and state.get("status") != "opted_out":
                    # A person owns the chat; still honour STOP.
                    from .agent.nlu import parse
                    if not parse(text).stop:
                        s.commit()
                        self.emit("message", id=conv.id)
                        return []
                prev_status = state.get("status")
                eng = Engine(conv.ndr, state, self._ports(s, conv, tenant), self.brand_config(conv.brand))
                flags_before = len(state.get("flags") or [])
                replies = eng.handle(text)
                self._add_msgs(s, conv, replies, "bot", "out")
                if len(state.get("flags") or []) > flags_before and "complaint" in state["flags"][flags_before:]:
                    # The courier's attempt is disputed: ops should see it even if the bot rebooks.
                    self.timeline(s, conv, "CUSTOMER_COMPLAINT")
                if prev_status == "handed_off" and state.get("status") != "handed_off":
                    # A late reply to a no-reply hand-off: the bot is back, ops no longer needs to act,
                    # and the reminder cycle starts again.
                    conv.needs_attention = False
                    conv.reminder_sent_at = None
                    self.timeline(s, conv, "CUSTOMER_RETURNED")
                if state.get("status") != prev_status:
                    self.timeline(s, conv, "STATUS_CHANGED", frm=prev_status, to=state.get("status"), outcome=state.get("outcome"))
                if state.get("status") == "opted_out" and prev_status != "opted_out":
                    self.timeline(s, conv, "OPTED_OUT")
                self._sync_conv(conv, state)
                s.commit()
                self.emit("message", id=conv.id)
                return replies

    def agent_message(self, conv_id: str, text: str, agent: str = "ops") -> None:
        with self.lock(conv_id):
            with self.db.Session() as s:
                conv = s.get(Conversation, conv_id)
                if conv is None:
                    raise NotFound(conv_id)
                if conv.state.get("status") == "opted_out":
                    raise PermissionError("customer opted out; no messages allowed")
                self._add_msgs(s, conv, [text], "agent", "out")
                self.timeline(s, conv, "AGENT_MESSAGE", agent=agent)
                s.commit()
                self.emit("message", id=conv.id)

    def set_takeover(self, conv_id: str, on: bool, agent: str = "ops") -> None:
        with self.lock(conv_id):
            with self.db.Session() as s:
                conv = s.get(Conversation, conv_id)
                if conv is None:
                    raise NotFound(conv_id)
                conv.human_takeover = on
                st = copy.deepcopy(conv.state)
                if on:
                    conv.needs_attention = False
                elif st.get("status") == "handed_off":
                    st["status"], st["stage"] = "active", "collect"
                    self._sync_conv(conv, st)
                self.timeline(s, conv, "TAKEOVER_ON" if on else "TAKEOVER_OFF", agent=agent)
                s.commit()
                self.emit("conversation", id=conv.id)

    def agent_action(self, conv_id: str, action: str, payload: dict, agent: str = "ops") -> WriteResult:
        """Ops writes an outcome directly from the console (same idempotent path)."""
        with self.lock(conv_id):
            with self.db.Session() as s:
                conv = s.get(Conversation, conv_id)
                tenant = s.get(Tenant, conv.tenant_id)
                res = self._write(s, conv, tenant, action, payload)
                if res.ok:
                    st = copy.deepcopy(conv.state)
                    st.setdefault("done", []).append(action)
                    st["status"] = {"rto": "rto", "opt_out": "opted_out"}.get(action, "resolved")
                    st["outcome"], st["stage"] = action if action != "address" else "address_update", "closed"
                    self._sync_conv(conv, st)
                    conv.needs_attention = False
                self.timeline(s, conv, "AGENT_ACTION", agent=agent, action=action, ok=res.ok)
                s.commit()
                self.emit("conversation", id=conv.id)
                return res

    # ------------------------------------------------------------- worker jobs
    def tick(self) -> dict:
        """Reminders, hand-offs and the retry queue. Safe to run every few seconds."""
        now = self.clock()
        rem_after = timedelta(minutes=self.settings.reminder_after_min)
        hand_after = timedelta(minutes=self.settings.handoff_after_min)
        stats = {"reminders": 0, "handoffs": 0, "retried": 0}
        with self.db.Session() as s:
            active = s.scalars(select(Conversation).where(Conversation.status == "active", Conversation.human_takeover.is_(False),
                                                          Conversation.first_contact_at.is_not(None))).all()
            ids = [(c.id, c.reminder_sent_at, c.last_inbound_at, c.last_outbound_at) for c in active]
        for cid, rem, last_in, last_out in ids:
            last_out, last_in, rem = _aware(last_out), _aware(last_in), _aware(rem)
            waiting = last_out and (last_in is None or last_in < last_out)
            if not waiting:
                continue
            with self.lock(cid), self.db.Session() as s:
                conv = s.get(Conversation, cid)
                if rem is None and now - last_out >= rem_after:
                    eng = Engine(conv.ndr, copy.deepcopy(conv.state), self._ports(s, conv, s.get(Tenant, conv.tenant_id)), self.brand_config(conv.brand))
                    msgs = eng.reminder()
                    self._add_msgs(s, conv, msgs, "bot", "out")
                    conv.reminder_sent_at = now
                    self.timeline(s, conv, "REMINDER_SENT")
                    stats["reminders"] += 1
                elif rem is not None and now - rem >= hand_after:
                    st = copy.deepcopy(conv.state)
                    if self.voice.enabled and self.voice.auto_call and not st.get("voice_execution_id"):
                        if self.place_voice_call(s, conv, now, why="no reply after reminder"):
                            stats["voice_calls"] = stats.get("voice_calls", 0) + 1
                            s.commit()
                            continue
                        st = copy.deepcopy(conv.state)
                    if st.get("voice_execution_id"):
                        continue  # waiting for the call result
                    st["status"], st["stage"], st["outcome"] = "handed_off", "human", "no_reply"
                    self._sync_conv(conv, st)
                    self.timeline(s, conv, "HANDED_TO_OPS", reason="no reply after reminder")
                    stats["handoffs"] += 1
                s.commit()
        if self.voice.enabled:
            self._voice_results(stats)
        # Retry queue: same idempotency key, so a retry can never double-book.
        with self.db.Session() as s:
            pending = s.scalars(select(TmsWrite).where(TmsWrite.status == "pending", TmsWrite.attempts < 8).limit(10)).all()
            for row in pending:
                if row.updated_at and now - _aware(row.updated_at) < timedelta(seconds=30 * row.attempts):
                    continue
                conv = s.get(Conversation, row.conversation_id) if row.conversation_id else None
                tenant = s.get(Tenant, row.tenant_id)
                res = self._attempt(s, conv, row, tenant.api_key)
                stats["retried"] += 1
                if res.ok and conv is not None:
                    st = copy.deepcopy(conv.state)
                    st.setdefault("done", []).append(row.action)
                    st["outcome"] = {"address": "address_update"}.get(row.action, row.action)
                    st["status"] = {"rto": "rto", "opt_out": "opted_out"}.get(row.action, "resolved")
                    self._sync_conv(conv, st)
                    conv.needs_attention = False
            s.commit()
        self.next_due = self._next_due(now)
        if any(stats.values()):
            self.emit("tick", **stats)
        return stats

    def _next_due(self, now: datetime) -> datetime | None:
        """When tick() next has something to do, or None if nothing is waiting."""
        rem_after = timedelta(minutes=self.settings.reminder_after_min)
        hand_after = timedelta(minutes=self.settings.handoff_after_min)
        due: list[datetime] = []
        with self.db.Session() as s:
            rows = s.execute(select(Conversation.reminder_sent_at, Conversation.last_inbound_at, Conversation.last_outbound_at,
                                    Conversation.state)
                             .where(Conversation.status == "active", Conversation.human_takeover.is_(False),
                                    Conversation.first_contact_at.is_not(None))).all()
            for rem, last_in, last_out, st in rows:
                rem, last_in, last_out = _aware(rem), _aware(last_in), _aware(last_out)
                if not last_out or (last_in is not None and last_in >= last_out):
                    continue
                if rem is None:
                    due.append(last_out + rem_after)
                elif not (st or {}).get("voice_execution_id"):
                    due.append(rem + hand_after)
                elif self.voice.enabled and not (st or {}).get("voice_done"):
                    due.append(now + timedelta(seconds=30))
            if self.voice.enabled:
                for (st,) in s.execute(select(Conversation.state).where(Conversation.status.in_(("active", "handed_off")))).all():
                    if (st or {}).get("voice_execution_id") and not (st or {}).get("voice_done"):
                        due.append(now + timedelta(seconds=30))
                        break
            for upd, attempts in s.execute(select(TmsWrite.updated_at, TmsWrite.attempts)
                                           .where(TmsWrite.status == "pending", TmsWrite.attempts < 8)).all():
                due.append((_aware(upd) or now) + timedelta(seconds=30 * (attempts or 0)))
        return min(due) if due else None

    # ------------------------------------------------------------------ voice (bonus)
    def calls_today(self, s) -> int:
        start = self.clock().astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
        return s.scalar(select(func.count()).select_from(TimelineEvent).where(
            TimelineEvent.type == "VOICE_CALL_PLACED", TimelineEvent.created_at >= start)) or 0

    def place_voice_call(self, s, conv: Conversation, now: datetime, why: str) -> str | None:
        """Place one Bolna call for this conversation. Returns the execution id, or None
        (voice off, daily cap reached, opted out, or the call failed)."""
        st = copy.deepcopy(conv.state)
        if not self.voice.enabled or st.get("status") in ("opted_out", "rto", "closed_abuse"):
            return None
        if self.calls_today(s) >= self.voice.max_per_day:
            self.timeline(s, conv, "VOICE_CALL_SKIPPED", reason="daily call cap reached")
            return None
        total = s.scalar(select(func.count()).select_from(TimelineEvent).where(TimelineEvent.type == "VOICE_CALL_PLACED")) or 0
        if total >= self.voice.max_total:
            self.timeline(s, conv, "VOICE_CALL_SKIPPED", reason="total call cap reached")
            return None
        cust = conv.ndr.get("customer") or {}
        try:
            ex = self.voice.place_call(cust.get("phone"), {
                "customer_first_name": (cust.get("name") or "").split(" ")[0],
                "brand": conv.brand, "item": (conv.ndr.get("items") or [{}])[0].get("name"),
                "reason": (conv.reason_code or "").replace("_", " ").lower(), "language": {"hinglish": "Hinglish", "hi": "Hindi", "ta": "Tamil"}.get(st.get("lang"), "English"),
                "cod_amount": conv.ndr.get("cod_amount"), "today": now.astimezone(IST).strftime("%A, %d %B %Y")},
                language=st.get("lang") or "en")
        except Exception as e:  # noqa: BLE001
            self.timeline(s, conv, "VOICE_CALL_FAILED", error=type(e).__name__)
            return None
        st["voice_execution_id"], st["voice_done"] = ex, False
        conv.state = copy.deepcopy(st)
        flag_modified(conv, "state")
        self.timeline(s, conv, "VOICE_CALL_PLACED", provider="bolna", execution_id=ex, why=why)
        s.info["wake"] = True  # the worker polls for the result
        return ex

    def call_now(self, conv_id: str) -> str | None:
        """Console 'Call now': ring the customer straight away (test phone in the demo)."""
        with self.lock(conv_id), self.db.Session() as s:
            conv = s.get(Conversation, conv_id)
            if conv is None:
                raise NotFound(conv_id)
            st = conv.state or {}
            if st.get("voice_execution_id") and not st.get("voice_done"):
                return st["voice_execution_id"]  # a call is already in progress
            ex = self.place_voice_call(s, conv, self.clock(), why="ops pressed Call now")
            s.commit()
            return ex

    def _voice_results(self, stats: dict) -> None:
        with self.db.Session() as s:
            waiting = [c.id for c in s.scalars(select(Conversation).where(Conversation.status.in_(("active", "handed_off")))).all()
                       if (c.state or {}).get("voice_execution_id") and not (c.state or {}).get("voice_done")]
        for cid in waiting:
            with self.lock(cid), self.db.Session() as s:
                conv = s.get(Conversation, cid)
                st = copy.deepcopy(conv.state)
                try:
                    ex = self.voice.get_execution(st["voice_execution_id"])
                except Exception:  # noqa: BLE001
                    continue
                status = ex.get("status")
                if status not in ("completed", "call-disconnected", "no-answer", "busy", "failed", "canceled", "error", "stopped", "balance-low"):
                    continue
                if status == "call-disconnected":
                    continue  # extracted data only arrives at "completed"
                turns = transcript_turns(ex.get("transcript"))
                if status == "completed" and not turns and not ex.get("extracted_data"):
                    # Bolna can mark the call completed a little before the transcript and
                    # extractions are saved: wait up to 10 minutes for them.
                    first = st.setdefault("voice_completed_at", self.clock().isoformat())
                    if self.clock() - datetime.fromisoformat(first) < timedelta(minutes=10):
                        continue
                st["voice_done"] = True
                today = self.clock().astimezone(IST).date()
                mapped = None
                via = None
                if status == "completed":
                    mapped = outcome_from_extraction(ex.get("extracted_data"), today)
                    via = "extraction" if mapped else None
                    if not mapped:
                        mapped = outcome_from_transcript(ex.get("transcript"), today)
                        via = "transcript" if mapped else None
                customer_lines = sum(1 for r, _ in turns if r == "customer")
                slot_gone = False
                if mapped and mapped[0] == "reattempt" and not slot_open(date.fromisoformat(mapped[1]["date"]), mapped[1]["slot"], self.clock()):
                    mapped, slot_gone = None, True  # agreed on the call, but that slot is over today
                if slot_gone:
                    why = "the slot agreed on the call is already over today"
                elif mapped:
                    why = None
                elif status != "completed":
                    why = f"call {status}"
                elif not turns:
                    why = "Bolna returned no transcript"
                elif customer_lines == 0:
                    why = "customer said nothing on the call"
                else:
                    why = "no clear choice in what the customer said"
                # Counts only, never the transcript text: it can hold the address or phone number.
                self.timeline(s, conv, "VOICE_CALL_RESULT", status=status, outcome=(mapped or ("unclear",))[0], via=via, why=why,
                              customer_lines=customer_lines, extraction=bool(ex.get("extracted_data")),
                              duration=ex.get("conversation_duration"), cost=ex.get("total_cost"))
                tenant = s.get(Tenant, conv.tenant_id)
                if mapped:
                    action, payload = mapped
                    res = self._write(s, conv, tenant, action, payload)
                    if res.ok:
                        st.setdefault("done", []).append(action)
                        st["status"] = {"rto": "rto", "opt_out": "opted_out"}.get(action, "resolved")
                        st["outcome"], st["stage"], st["pending"], st["input"], st["menu"] = action, "closed", None, "none", None
                        # Confirm in the chat too, so the customer has it in writing.
                        eng = Engine(conv.ndr, st, self._ports(s, conv, tenant), self.brand_config(conv.brand))
                        note = eng.voice_confirmation(action, payload, (res.result or {}))
                        if note:
                            self._add_msgs(s, conv, [note], "bot", "out")
                        conv.needs_attention = False
                        self._sync_conv(conv, st)
                        s.commit()
                        continue
                st["status"], st["stage"], st["outcome"] = "handed_off", "human", ("voice_unclear" if customer_lines else "no_reply")
                self._sync_conv(conv, st)
                self.timeline(s, conv, "HANDED_TO_OPS", reason=("voice call was unclear: " + why) if customer_lines else ("no reply on chat or voice" if status != "completed" else f"voice call: {why}"))
                stats["handoffs"] += 1
                s.commit()

    def poll(self, tenant: Tenant, max_pages: int | None = None) -> dict:
        """Pull open NDRs page by page (the webhook drops events) and start conversations."""
        if tenant.id in self._full_tenants and max_pages is None:
            return {"seen": 0, "started": 0, "next_page": tenant.poll_page, "full": True}
        client = self.client(tenant.api_key)
        pages = max_pages or self.settings.poll_pages_per_tick
        started = seen = 0
        page = tenant.poll_page or 1
        with self.db.Session() as s:
            total = s.scalar(select(Conversation.id).where(Conversation.tenant_id == tenant.id).limit(1))
            count = len(s.scalars(select(Conversation.id).where(Conversation.tenant_id == tenant.id)).all()) if total else 0
        if count >= self.settings.autostart_limit:
            self._full_tenants.add(tenant.id)  # the limit only grows, so stop polling this tenant
            return {"seen": 0, "started": 0, "next_page": page, "full": True}
        for _ in range(pages):
            try:
                data = client._request("GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": 50})
            except TMSError as e:
                log.warning("poll failed: %s", e)
                break
            for ndr in data.get("data", []):
                seen += 1
                if count + started >= self.settings.autostart_limit:
                    break
                with self.db.Session() as s:
                    exists = s.scalar(select(Conversation.id).where(Conversation.tenant_id == tenant.id, Conversation.ndr_id == ndr["ndr_id"]))
                if exists:
                    continue
                self.start(tenant.api_key, ndr["awb"], ndr=ndr)
                started += 1
            page = data.get("next_page") or 1
            if data.get("next_page") is None:
                break
        with self.db.Session() as s:
            t = s.get(Tenant, tenant.id)
            t.poll_page = page
            s.commit()
        return {"seen": seen, "started": started, "next_page": page}
