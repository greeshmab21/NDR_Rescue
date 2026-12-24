"""The worker must let the database sleep: timers say exactly when work is next due."""
from datetime import timedelta

from sqlalchemy import event

from tests.test_api import env, say, start  # noqa: F401  (fixture and helpers)


def test_next_due_follows_reminder_then_handoff(env):
    c, fake, clock, svc = env
    svc.wake.clear()
    cid = start(c)
    assert svc.wake.is_set()  # a new conversation wakes the worker
    c.post("/api/console/tick")
    assert svc.next_due == clock.now + timedelta(minutes=30)  # reminder time
    clock.now += timedelta(minutes=31)
    assert c.post("/api/console/tick").json()["reminders"] == 1
    assert svc.next_due == clock.now + timedelta(minutes=30)  # hand-off time
    clock.now += timedelta(minutes=31)
    assert c.post("/api/console/tick").json()["handoffs"] == 1
    assert svc.next_due is None  # nothing waiting: the worker can sleep and the database can scale to zero


def test_customer_reply_clears_the_timer(env):
    c, fake, clock, svc = env
    cid = start(c)
    c.post("/api/console/tick")
    assert svc.next_due == clock.now + timedelta(minutes=30)
    svc.wake.clear()
    say(c, cid, "STOP")
    assert svc.wake.is_set()
    c.post("/api/console/tick")
    assert svc.next_due is None


def test_healthz_does_not_touch_the_database(env):
    c, fake, clock, svc = env
    queries = []
    event.listen(svc.db.engine, "before_cursor_execute", lambda *a, **k: queries.append(1))
    assert c.get("/healthz").json()["ok"] is True
    assert queries == []


def test_poll_stops_once_the_autostart_limit_is_reached(env):
    c, fake, clock, svc = env
    from app.db import Tenant
    svc.settings.autostart_limit = 1
    t = svc.tenant_for_key("grader-key", name="g", default=True)
    start(c)
    assert svc.poll(t).get("full") is True
    queries = []
    event.listen(svc.db.engine, "before_cursor_execute", lambda *a, **k: queries.append(1))
    assert svc.poll(t).get("full") is True
    assert queries == []


def test_uptime_monitors_can_use_head(env):
    c, fake, clock, svc = env
    queries = []
    event.listen(svc.db.engine, "before_cursor_execute", lambda *a, **k: queries.append(1))
    assert c.head("/healthz").status_code == 200
    assert c.head("/").status_code == 200
    assert c.head("/console").status_code == 200
    assert queries == []


def test_access_log_masking_keeps_uvicorn_formatter_working():
    import logging
    from uvicorn.logging import AccessFormatter
    from app.main import PIIFilter
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("10.0.0.1:5000", "POST", "/api/chat/aac1b1bf767847ed/messages?phone=9876543210", "1.1", 200), None)
    assert PIIFilter().filter(rec)
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s').format(rec)
    assert "aac1b1bf767847ed" in line and "9876543210" not in line and "200" in line
    rec2 = logging.LogRecord("api", logging.INFO, __file__, 1, "customer %s pin %s", ("9876543210", "400013"), None)
    PIIFilter().filter(rec2)
    assert "9876543210" not in rec2.getMessage() and "400013" not in rec2.getMessage()
