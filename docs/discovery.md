# Discovery note: NDR rescue pilot

**Client:** Dellivery (last-mile logistics for ~2,000 D2C brands) · **Sponsor:** Ritu Malhotra, Head of Last-Mile Ops

## Problem
About 18% of cash-on-delivery shipments fail on the first attempt and raise an NDR. If the cause isn't fixed before the next run, the parcel returns to the brand (RTO) at ₹150–200 in two-way freight. Pilot brands run a **31% RTO rate**.

## Users
- **COD customer:** a short chat in their language (Hinglish, Tamil, Hindi script, English) to pick a slot, fix the address or pay online; STOP must work.
- **NDR desk (Fatima + 40 agents):** one screen of all conversations, takeover, no-reply and angry cases.
- **Ops head (Ritu):** rescued %, RTO rate, time to resolve, ₹ per rescue (above ₹10 needs a story).
- **TMS team (Karan):** stay under 30 req/min/key; never double-book a re-attempt.
- **Legal:** no phones or addresses in third-party AI logs; STOP = never message again.

## Today's process
Couriers log a reason code; NDRs go to a spreadsheet; agents phone customers and reach ~35%, often after the parcel is marked for return. TMS updates are manual and error-prone (a retried reschedule sent the courier twice; an agent offered 10% off and the brand billed Dellivery).

## Target process
Poll the NDR feed every minute (the webhook drops events) → playbook per reason code → opener in the customer's language within 30 min → collect, validate and read back the outcome → on "yes", one idempotent TMS write → one reminder after 30 min, desk after 30 more → every step on a per-shipment timeline and the ops console.

| Reason (share of events) | Playbook → TMS write |
|---|---|
| CUSTOMER_NOT_REACHABLE (38%) | Confirm, get day + slot → `reattempt` |
| ADDRESS_ISSUE (23%) | House no, landmark, serviceable pincode, then a slot → `address` (+ `reattempt`) |
| FUTURE_DELIVERY_REQUESTED (14%) | Day + slot, today to +3, no Sunday → `reattempt` |
| CUSTOMER_REFUSED (13%) | Ask once; if they insist, confirm → `rto` |
| COD_NOT_READY (12%) | Pay online (TMS sends link) or a later slot → `payment-mode` |

## Success metrics
| Metric | Baseline | 4-week target | Measured as |
|---|---|---|---|
| RTO rate, pilot brands | 31% | < 24% | RTO_CONFIRMED / NDRs, vs. a non-pilot holdout |
| Re-attempt success | n/a | > 70% | Delivered on re-attempt / re-attempts booked |
| Median time to resolve | hours–days | < 2 h | First failed attempt → outcome written |
| Contacted within 30 min | ~35% reached | 100% | Opener ≤ 30 min after `attempted_at` |
| Duplicate writes | happens | 0 | Repeated REATTEMPT_SCHEDULED per NDR |
| Cost per rescued shipment | n/a | < ₹10 | LLM + infra cost / rescued shipments |

## Scope
**In:** WhatsApp-style web chat; five playbooks in English, Hinglish, Hindi and Tamil; resilient TMS client (rate limit, retries, pagination, idempotent writes); timeline; ops console with takeover and metrics; PII masking; STOP; eval on 300 labelled chats; per-brand config; pincode check; voice (Bolna) as a stretch.

**Out:** real WhatsApp Business (template approval takes weeks); collecting payments (TMS sends the link); refunds or discounts (forbidden); history across NDR attempts; courier app changes.

## Risks and mitigations
- **Lost write responses → double re-attempts:** stable Idempotency-Key per outcome; read back after ambiguous failures; no writes after RTO/opt-out.
- **TMS 429s and 500s:** per-key limiter under 30/min, backoff with jitter, time budget per request.
- **Wrong dates ("parso" on Friday = Sunday):** IST resolver, window and Sunday rule before confirming; always read back.
- **PII reaching LLM providers:** mask names, phones, addresses and digits before any LLM call; parse addresses in code.
- **Bot promises refunds or discounts:** templated commitments plus an outbound filter.
- **Messaging after STOP:** opt-out written first; the send path refuses opted-out shipments, reminders included.
- **Free LLM quota runs out:** rules first, LLM only for unclear messages, Groq as backup.
