"""HTTP API: eval hooks, customer chat, ops console."""
from __future__ import annotations

import copy
import json
import logging
import os
import queue
import re
import threading
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from . import metrics as M
from .agent.engine import Engine
from .agent.safety import mask, mask_phone_for_display
from .config import Settings, settings as default_settings
from .db import BrandSetting, Conversation, Database, Message, Tenant, TimelineEvent, TmsWrite
from .service import NotFound, Service
from .tms.client import TMSClient, TMSError

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("api")


_HEX_ID = re.compile(r"\b[0-9a-f]{16,32}\b")


def _mask_log_text(text: str) -> str:
    """mask() for log lines, but keep our own hex ids (conversation ids) readable: digit runs
    inside them are not pincodes or phone numbers."""
    ids = []

    def keep(m):
        ids.append(m.group(0))
        return f"\x00{len(ids) - 1}\x00"

    out = mask(_HEX_ID.sub(keep, text))
    return re.sub(r"\x00(\d+)\x00", lambda m: ids[int(m.group(1))], out)


class PIIFilter(logging.Filter):
    """Last line of defence: mask phones, emails and pincodes in every log line.

    Formatters such as uvicorn's access log read record.args by position (client, method,
    path, version, status), so mask each argument in place instead of flattening the
    message and dropping the args."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.args, tuple) and record.args:
                record.args = tuple(_mask_log_text(a) if isinstance(a, str) else a for a in record.args)
                if isinstance(record.msg, str):
                    record.msg = _mask_log_text(record.msg)
            elif isinstance(record.args, dict) and record.args:
                record.args = {k: _mask_log_text(v) if isinstance(v, str) else v for k, v in record.args.items()}
            else:
                msg = record.getMessage()
                masked = _mask_log_text(msg)
                if masked != msg:
                    record.msg, record.args = masked, ()
        except Exception:  # noqa: BLE001 - logging must never fail because of masking
            pass
        return True


for _h in logging.getLogger().handlers:
    _h.addFilter(PIIFilter())
for _name in ("uvicorn.access", "uvicorn.error", "httpx"):
    logging.getLogger(_name).addFilter(PIIFilter())


class StartIn(BaseModel):
    awb: str
    tms_api_key: str


class TextIn(BaseModel):
    text: str


class TakeoverIn(BaseModel):
    on: bool
    agent: str = "ops"


class ActionIn(BaseModel):
    action: str
    payload: dict = {}
    agent: str = "ops"


class DemoIn(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Demo Customer"


class BrandIn(BaseModel):
    tone: str = "friendly"
    allowed_actions: list[str] = ["reattempt", "address", "prepaid", "rto"]
    languages: list[str] = ["en", "hinglish", "hi", "ta"]
    ops_contact: str | None = None


def create_app(settings: Settings | None = None, service: Service | None = None, start_worker: bool | None = None) -> FastAPI:
    settings = settings or default_settings
    if service is None:
        service = Service(settings, Database(settings.database_url))
    app = FastAPI(title="NDR Rescue")
    app.state.svc = service
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    svc = service

    def console_auth(x_console_token: str | None = Header(default=None), token: str | None = Query(default=None)):
        if settings.console_token and settings.console_token not in (x_console_token, token):
            raise HTTPException(401, "console token required")

    def default_tenant() -> Tenant | None:
        with svc.db.Session() as s:
            return s.scalar(select(Tenant).where(Tenant.is_default.is_(True)))

    @app.exception_handler(NotFound)
    def _nf(_, exc):
        return JSONResponse({"error": "not_found", "detail": str(exc)}, status_code=404)

    @app.exception_handler(TMSError)
    def _tms(_, exc: TMSError):
        code = 404 if exc.status == 404 else 502
        return JSONResponse({"error": "tms_error", "code": exc.code, "detail": exc.message}, status_code=code)

    @app.api_route("/healthz", methods=["GET", "HEAD"])
    def healthz():
        # No database call here: the keep-alive ping must not wake the database.
        return {"ok": True, "version": (os.getenv("RENDER_GIT_COMMIT") or "dev")[:7], "eval_hooks": settings.eval_hooks_enabled,
                "llm": svc.llm.enabled, "voice": svc.voice.enabled}

    # ------------------------------------------------------------ eval hooks
    def eval_guard():
        if not settings.eval_hooks_enabled:
            raise HTTPException(404, "eval hooks disabled")

    @app.post("/api/eval/conversations", dependencies=[Depends(eval_guard)])
    def eval_start(body: StartIn):
        conv, msgs = svc.start(body.tms_api_key, body.awb, channel="eval")
        return {"conversation_id": conv.id, "messages": [{"text": t} for t in msgs]}

    @app.post("/api/eval/conversations/{conv_id}/messages", dependencies=[Depends(eval_guard)])
    def eval_message(conv_id: str, body: TextIn):
        replies = svc.customer_message(conv_id, body.text)
        return {"messages": [{"text": t} for t in replies]}

    # ------------------------------------------------------------ customer chat
    def _reply_ui(conv: Conversation, msgs: list) -> dict:
        """What the customer can do next: tap one of the numbered options in the last bot
        message ("choice"), type an address or pincode ("text"), or nothing ("none").
        The buttons are read from the message itself, so text and buttons always match."""
        st = conv.state or {}
        if conv.human_takeover:
            return {"input": "text", "options": [], "quick": []}
        last = msgs[-1] if msgs else None
        nums = [int(n) for n in re.findall(r"^\s*([1-9])\.\s+", last.text, re.M)] if last is not None and last.direction == "out" else []
        # Options must run 1, 2, 3...; an older message with option 1 glued to the text doesn't count.
        last_has_options = bool(nums) and nums == list(range(1, len(nums) + 1))
        revivable = conv.status == "handed_off" and (conv.outcome or st.get("outcome")) == "no_reply"
        if last is not None and (revivable or (conv.status == "active" and not last_has_options)):
            # No reply before hand-off, or a chat from before numbered options: offer the
            # buttons for the current question so the customer can tap instead of type.
            with svc.db.Session() as s2:
                eng = Engine(conv.ndr, copy.deepcopy(st), svc._ports(s2, conv, s2.get(Tenant, conv.tenant_id)), svc.brand_config(conv.brand))
                q, mode = eng.preview_question()
            options = [{"n": int(m.group(1)), "label": m.group(2).strip()} for m in re.finditer(r"^\s*([1-9])\.\s+(.+)$", q, re.M)]
            if mode == "choice" and options:
                return {"input": "choice", "options": options, "quick": [], "prompt": q}
            if revivable:
                return {"input": "text", "options": [], "quick": []}
        if last is None or last.direction != "out":
            return {"input": st.get("input") or "text", "options": [], "quick": []}
        options = [{"n": int(m.group(1)), "label": m.group(2).strip()}
                   for m in re.finditer(r"^\s*([1-9])\.\s+(.+)$", last.text, re.M)]
        mode = st.get("input") or ("choice" if options else "text")
        if mode == "choice" and not options:
            mode = "text"  # never leave the customer with no way to answer
        return {"input": mode, "options": options if mode == "choice" else [], "quick": st.get("quick") or []}

    def _chat_view(conv_id: str):
        with svc.db.Session() as s:
            conv = s.get(Conversation, conv_id)
            if conv is None:
                raise NotFound(conv_id)
            msgs = s.scalars(select(Message).where(Message.conversation_id == conv_id).order_by(Message.id)).all()
            items = (conv.ndr.get("items") or [{}])
            return {
                "conversation_id": conv.id, "brand": conv.brand, "item": items[0].get("name"), "awb": conv.awb,
                "status": conv.status, "language": conv.language, **_reply_ui(conv, msgs),
                "messages": [{"id": m.id, "author": m.author, "direction": m.direction, "text": m.text,
                              "at": m.created_at.isoformat()} for m in msgs],
            }

    @app.get("/api/chat/{conv_id}")
    def chat_get(conv_id: str):
        return _chat_view(conv_id)

    @app.post("/api/chat/{conv_id}/messages")
    def chat_post(conv_id: str, body: TextIn):
        svc.customer_message(conv_id, body.text)
        return _chat_view(conv_id)

    # ------------------------------------------------------------ demo helpers
    @app.post("/api/demo/new", dependencies=[Depends(console_auth)])
    def demo_new(body: DemoIn):
        t = default_tenant()
        if t is None:
            raise HTTPException(400, "no default TMS tenant configured")
        ndr = svc.client(t.api_key).create_sandbox_ndr(body.reason_code, body.language, body.customer_name)
        conv, msgs = svc.start(t.api_key, ndr["awb"], ndr=ndr)
        return {"conversation_id": conv.id, "awb": conv.awb, "chat_path": f"/chat/{conv.id}", "messages": msgs}

    # ------------------------------------------------------------ console
    def conv_row(c: Conversation) -> dict:
        cust = c.ndr.get("customer") or {}
        return {
            "id": c.id, "awb": c.awb, "brand": c.brand, "reason_code": c.reason_code, "city": c.city, "language": c.language,
            "status": c.status, "stage": c.stage, "outcome": c.outcome, "channel": c.channel, "human_takeover": c.human_takeover,
            "needs_attention": c.needs_attention, "customer": (cust.get("name") or "").split(" ")[0],
            "phone": mask_phone_for_display(cust.get("phone")), "cod_amount": c.ndr.get("cod_amount"),
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            "last_inbound_at": c.last_inbound_at.isoformat() if c.last_inbound_at else None,
            "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
        }

    @app.get("/api/console/conversations", dependencies=[Depends(console_auth)])
    def list_convs(status: str | None = None, reason: str | None = None, language: str | None = None, brand: str | None = None,
                   outcome: str | None = None, attention: bool | None = None, channel: str | None = None, q: str | None = None,
                   limit: int = 50, offset: int = 0):
        with svc.db.Session() as s:
            qry = select(Conversation)
            for col, val in ((Conversation.status, status), (Conversation.reason_code, reason), (Conversation.language, language),
                             (Conversation.brand, brand), (Conversation.outcome, outcome), (Conversation.channel, channel)):
                if val:
                    qry = qry.where(col == val)
            if attention is not None:
                qry = qry.where(Conversation.needs_attention.is_(attention))
            if q:
                qry = qry.where(or_(Conversation.awb.ilike(f"%{q}%"), Conversation.city.ilike(f"%{q}%")))
            total = s.scalar(select(func.count()).select_from(qry.subquery()))
            rows = s.scalars(qry.order_by(Conversation.needs_attention.desc(), Conversation.updated_at.desc()).limit(min(limit, 200)).offset(offset)).all()
            facets = {
                "brands": sorted(b for b in s.scalars(select(Conversation.brand).distinct()) if b),
                "reasons": sorted(r for r in s.scalars(select(Conversation.reason_code).distinct()) if r),
            }
            return {"total": total, "items": [conv_row(c) for c in rows], "facets": facets}

    @app.get("/api/console/conversations/{conv_id}", dependencies=[Depends(console_auth)])
    def get_conv(conv_id: str):
        with svc.db.Session() as s:
            c = s.get(Conversation, conv_id)
            if c is None:
                raise NotFound(conv_id)
            msgs = s.scalars(select(Message).where(Message.conversation_id == conv_id).order_by(Message.id)).all()
            tl = s.scalars(select(TimelineEvent).where(TimelineEvent.tenant_id == c.tenant_id, TimelineEvent.awb == c.awb).order_by(TimelineEvent.id)).all()
            writes = s.scalars(select(TmsWrite).where(TmsWrite.conversation_id == conv_id).order_by(TmsWrite.id)).all()
            ndr = dict(c.ndr)
            ndr["customer"] = {**(ndr.get("customer") or {}), "phone": mask_phone_for_display((ndr.get("customer") or {}).get("phone"))}
            return {
                **conv_row(c), "ndr": ndr, "state": {k: v for k, v in (c.state or {}).items()},
                "messages": [{"id": m.id, "author": m.author, "direction": m.direction, "text": m.text, "language": m.language,
                              "at": m.created_at.isoformat()} for m in msgs],
                "timeline": [{"id": e.id, "type": e.type, "detail": e.detail, "at": e.created_at.isoformat()} for e in tl],
                "writes": [{"action": w.action, "payload": w.payload, "status": w.status, "attempts": w.attempts,
                            "idem_key": w.idem_key, "last_error": w.last_error} for w in writes],
                "llm": {"calls": c.llm_calls, "input_tokens": c.llm_input_tokens, "output_tokens": c.llm_output_tokens},
            }

    @app.get("/api/console/shipments/{awb}/timeline", dependencies=[Depends(console_auth)])
    def shipment_timeline(awb: str, live: bool = False):
        with svc.db.Session() as s:
            c = s.scalar(select(Conversation).where(Conversation.awb == awb))
            if c is None:
                raise NotFound(awb)
            tl = s.scalars(select(TimelineEvent).where(TimelineEvent.awb == awb, TimelineEvent.tenant_id == c.tenant_id).order_by(TimelineEvent.id)).all()
            tenant = s.get(Tenant, c.tenant_id)
        out = {"awb": awb, "events": [{"type": e.type, "detail": e.detail, "at": e.created_at.isoformat()} for e in tl]}
        if live:
            ship = svc.client(tenant.api_key).get_shipment(awb)
            out["tms"] = {"status": ship.get("status"), "next_attempt": ship.get("next_attempt"), "timeline": ship.get("timeline")}
        return out

    @app.post("/api/console/conversations/{conv_id}/takeover", dependencies=[Depends(console_auth)])
    def takeover(conv_id: str, body: TakeoverIn):
        svc.set_takeover(conv_id, body.on, body.agent)
        return {"ok": True}

    @app.post("/api/console/conversations/{conv_id}/messages", dependencies=[Depends(console_auth)])
    def agent_msg(conv_id: str, body: TextIn):
        try:
            svc.agent_message(conv_id, body.text)
        except PermissionError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.post("/api/console/conversations/{conv_id}/actions", dependencies=[Depends(console_auth)])
    def agent_act(conv_id: str, body: ActionIn):
        if body.action not in ("reattempt", "address", "prepaid", "rto", "opt_out"):
            raise HTTPException(400, "unknown action")
        res = svc.agent_action(conv_id, body.action, body.payload, body.agent)
        return {"ok": res.ok, "error": res.error_code, "result": res.result}

    @app.post("/api/console/conversations/{conv_id}/call", dependencies=[Depends(console_auth)])
    def call_now(conv_id: str):
        if not svc.voice.enabled:
            raise HTTPException(400, "voice is off: set BOLNA_API_KEY, BOLNA_AGENT_ID and VOICE_TEST_PHONE")
        ex = svc.call_now(conv_id)
        if ex is None:
            raise HTTPException(409, "call not placed (opted out, finished, daily cap reached, or Bolna refused); see the timeline")
        return {"execution_id": ex}

    @app.get("/api/console/metrics", dependencies=[Depends(console_auth)])
    def get_metrics(scope: str = "all"):
        with svc.db.Session() as s:
            tid = None
            if scope == "default":
                t = default_tenant()
                tid = t.id if t else None
            return M.compute(s, settings, tid)

    @app.post("/api/console/poll", dependencies=[Depends(console_auth)])
    def poll_now(pages: int = 1):
        t = default_tenant()
        if t is None:
            raise HTTPException(400, "no default TMS tenant configured")
        return svc.poll(t, max_pages=pages)

    @app.post("/api/console/tick", dependencies=[Depends(console_auth)])
    def tick_now():
        return svc.tick()

    @app.get("/api/console/brands", dependencies=[Depends(console_auth)])
    def brands():
        with svc.db.Session() as s:
            rows = {b.brand: b for b in s.scalars(select(BrandSetting))}
            names = sorted(set(rows) | {b for b in s.scalars(select(Conversation.brand).distinct()) if b})
            out = []
            for n in names:
                cfg = svc.brand_config(n)
                out.append({"brand": n, "tone": cfg.tone, "allowed_actions": list(cfg.allowed_actions),
                            "languages": list(cfg.languages), "ops_contact": cfg.ops_contact, "custom": n in rows})
            return out

    @app.put("/api/console/brands/{brand}", dependencies=[Depends(console_auth)])
    def put_brand(brand: str, body: BrandIn):
        with svc.db.Session() as s:
            row = s.get(BrandSetting, brand) or BrandSetting(brand=brand)
            row.tone, row.allowed_actions, row.languages, row.ops_contact = body.tone, body.allowed_actions, body.languages or ["en"], body.ops_contact
            s.merge(row)
            s.commit()
        return {"ok": True}

    @app.get("/api/console/stream")
    def stream(token: str | None = None):
        if settings.console_token and token != settings.console_token:
            raise HTTPException(401, "console token required")
        q: queue.Queue = queue.Queue(maxsize=200)

        def listener(ev):
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass

        svc.listeners.append(listener)

        def gen():
            try:
                yield "retry: 3000\n\n"
                last = time.monotonic()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        yield f"data: {json.dumps(ev)}\n\n"
                    except queue.Empty:
                        yield ": ping\n\n"
                    if time.monotonic() - last > 600:
                        break
            finally:
                if listener in svc.listeners:
                    svc.listeners.remove(listener)

        return StreamingResponse(gen(), media_type="text/event-stream")

    # ------------------------------------------------------------ worker
    def worker():
        """Run timers only when something is due, so the database can sleep between them.

        Reminders, hand-offs and write retries run at their due time (or at once when a
        new message or write wakes the worker). The NDR feed is polled every
        POLL_INTERVAL_S, backing off to WORKER_MAX_SLEEP_S while it brings nothing new.
        """
        poll_every = settings.poll_interval_s
        next_poll = 0.0
        next_tick = 0.0
        tenant_id = None
        while True:
            woke = svc.wake.is_set()
            svc.wake.clear()
            now = time.monotonic()
            try:
                if woke or now >= next_tick:
                    svc.tick()
                    due = svc.next_due
                    gap = (due - svc.clock()).total_seconds() if due else settings.worker_max_sleep_s
                    next_tick = time.monotonic() + min(max(gap, 1.0), settings.worker_max_sleep_s)
                if now >= next_poll:
                    started = 0
                    if tenant_id not in svc._full_tenants:  # a full tenant needs no database or TMS call
                        if tenant_id is None:
                            t = default_tenant()
                            tenant_id = t.id if t else None
                        else:
                            with svc.db.Session() as s:
                                t = s.get(Tenant, tenant_id)
                        if t is not None:
                            started = svc.poll(t).get("started", 0)
                    poll_every = settings.poll_interval_s if started else min(poll_every * 2, settings.worker_max_sleep_s)
                    next_poll = time.monotonic() + poll_every
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
                next_tick = time.monotonic() + 5
            wait = min(next_tick, next_poll) - time.monotonic()
            svc.wake.wait(max(wait, 1.0))

    @app.on_event("startup")
    def _startup():
        if settings.tms_api_key:
            svc.tenant_for_key(settings.tms_api_key, name="dellivery-pilot", default=True)
        elif os.getenv("AUTO_CREATE_TENANT", "true").lower() == "true" and default_tenant() is None:
            try:
                info = TMSClient.create_tenant(settings.tms_base_url, "ndr-rescue-console")
                svc.tenant_for_key(info["api_key"], name="ndr-rescue-console", default=True)
                log.info("created sandbox tenant %s", info.get("tenant_id"))
            except Exception as e:  # noqa: BLE001
                log.warning("could not create sandbox tenant: %s", e)
        run = settings.worker_enabled if start_worker is None else start_worker
        if run:
            threading.Thread(target=worker, daemon=True, name="worker").start()
        if run and settings.public_base_url and settings.self_ping_interval_s > 0:
            threading.Thread(target=self_ping, daemon=True, name="self-ping").start()

    def self_ping():
        """Render's free plan sleeps after 15 minutes without inbound traffic, and GitHub's
        scheduled keep-alive runs are often hours late. Going through the public URL counts
        as inbound traffic, so this keeps the app awake once it is up. /healthz does not
        touch the database, so Neon can still scale to zero."""
        url = settings.public_base_url.rstrip("/") + "/healthz"
        while True:
            time.sleep(settings.self_ping_interval_s)
            try:
                httpx.get(url, timeout=30)
            except Exception as e:  # noqa: BLE001
                log.warning("self-ping failed: %s", type(e).__name__)

    # ------------------------------------------------------------ frontend
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
        def spa(path: str):
            f = dist / path
            if path and f.is_file():
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
