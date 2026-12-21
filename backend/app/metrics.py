"""Ops metrics: contacted, resolved, rescued %, time to resolve, cost per rescue."""
from __future__ import annotations

from collections import Counter
from datetime import timezone
from statistics import median

from sqlalchemy import select

from .db import Conversation, TmsWrite

RESCUED = {"reattempt", "address_update", "prepaid"}
RESOLVED_STATUSES = {"resolved", "rto", "opted_out", "closed_abuse"}


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def compute(session, settings, tenant_id: str | None = None) -> dict:
    q = select(Conversation)
    if tenant_id:
        q = q.where(Conversation.tenant_id == tenant_id)
    convs = session.scalars(q).all()
    contacted = [c for c in convs if c.first_contact_at]
    replied = [c for c in contacted if c.last_inbound_at]
    resolved = [c for c in contacted if c.status in RESOLVED_STATUSES or c.outcome in RESCUED]
    rescued = [c for c in contacted if c.outcome in RESCUED or (c.state or {}).get("done") and set((c.state or {}).get("done", [])) & {"reattempt", "address", "prepaid"}]
    rto = [c for c in contacted if c.outcome == "rto"]
    ttr = [(_aware(c.resolved_at) - _aware(c.first_contact_at)).total_seconds() / 60 for c in resolved if c.resolved_at and c.first_contact_at]
    ttc = [(_aware(c.first_contact_at) - _aware(c.attempted_at)).total_seconds() / 60 for c in contacted if c.attempted_at]
    tin = sum(c.llm_input_tokens for c in convs)
    tout = sum(c.llm_output_tokens for c in convs)
    llm_inr = tin / 1e6 * settings.llm_inr_per_m_input + tout / 1e6 * settings.llm_inr_per_m_output
    wq = select(TmsWrite)
    if tenant_id:
        wq = wq.where(TmsWrite.tenant_id == tenant_id)
    writes = session.scalars(wq).all()
    n = len(contacted) or 1
    return {
        "ndrs": len(convs),
        "contacted": len(contacted),
        "replied": len(replied),
        "reply_rate": round(len(replied) / n, 3),
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": round(len(rescued) / n, 3),
        "rto_confirmed": len(rto),
        "opted_out": sum(1 for c in contacted if c.status == "opted_out"),
        "handed_off": sum(1 for c in contacted if c.status == "handed_off"),
        "needs_attention": sum(1 for c in convs if c.needs_attention),
        "in_progress": sum(1 for c in contacted if c.status == "active"),
        "median_minutes_to_resolve": round(median(ttr), 1) if ttr else None,
        "median_minutes_attempt_to_contact": round(median(ttc), 1) if ttc else None,
        "by_outcome": dict(Counter(c.outcome or "open" for c in contacted)),
        "by_reason": dict(Counter(c.reason_code for c in convs)),
        "by_language": dict(Counter(c.language for c in contacted)),
        "tms_writes": {"done": sum(w.status == "done" for w in writes), "pending": sum(w.status == "pending" for w in writes),
                       "failed": sum(w.status == "failed" for w in writes)},
        "llm": {"calls": sum(c.llm_calls for c in convs), "input_tokens": tin, "output_tokens": tout,
                "inr_at_paid_prices": round(llm_inr, 2), "inr_actual_free_tier": 0.0},
        "inr_per_rescued_shipment": round(llm_inr / len(rescued), 3) if rescued else None,
        "rto_cost_avoided_inr": len(rescued) * 175,
    }
