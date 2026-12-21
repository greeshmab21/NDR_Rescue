# Discovery note: NDR rescue pilot

**Client:** Dellivery (last-mile logistics for ~2,000 D2C brands) · **Sponsor:** Ritu Malhotra, Head of Last-Mile Ops · **Placement:** 5 days

## Problem
About 18% of cash-on-delivery (COD) shipments fail on the first attempt and raise an NDR (non-delivery report). If nobody fixes the cause before the courier's next run, the parcel goes back to the brand (RTO), costing the brand ₹150–200 in two-way freight. Pilot brands run a **31% RTO rate** and brands are leaving over it.

## Users
| User | Need |
|---|---|
| COD customer | A short chat in their language (Hinglish in the north, Tamil in TN, Hindi script among older UP/Bihar buyers, English) to pick a slot, fix the address or pay online. STOP must work. |
| NDR desk (Fatima + 40 agents, Gurugram) | One screen with every conversation, take over any of them, receive no-reply and angry cases. |
| Ops head (Ritu) | Rescued %, RTO rate, time to resolve, ₹ cost per rescued shipment (above ₹10 needs a story for finance). |
| TMS team (Karan) | Don't overload the sandbox (30 req/min/key), never double-book a re-attempt. |
| Legal | No phone numbers or addresses in third-party AI logs; STOP = never message again. |

## Today's process
1. Courier fails delivery and logs a reason code in the TMS.
2. NDRs land in a spreadsheet; desk agents phone customers. They reach ~35%, often after the courier has already marked the parcel for return.
3. Agents update the TMS by hand. Errors happen (a vendor once retried a reschedule and the courier got the shipment twice; an agent once offered 10% off and the brand billed Dellivery).

## Target process (pilot)
NDR feed (polled every minute; the webhook drops events) → playbook per reason code → chat opener in the customer's language within 30 min → collect and validate an outcome → read it back → on "yes", one idempotent TMS write → one reminder after 30 min of silence, hand to desk after 30 more → every step on a per-shipment timeline and the ops console.

| Reason code (share of 2,000 events) | Playbook | TMS write |
|---|---|---|
| CUSTOMER_NOT_REACHABLE (38%) | Confirm they want it, get day + slot | `reattempt` |
| ADDRESS_ISSUE (23%) | House no, landmark, pincode (checked for serviceability), then offer a slot | `address` (+ `reattempt`) |
| FUTURE_DELIVERY_REQUESTED (14%) | Day + slot within today..+3, no Sunday | `reattempt` |
| CUSTOMER_REFUSED (13%) | Ask once; if they insist ("never ordered") confirm and mark return | `rto` |
| COD_NOT_READY (12%) | Offer pay-online (TMS sends link) or a later slot | `payment-mode` |

## Success metrics
| Metric | Baseline | 4-week target | How we measure |
|---|---|---|---|
| RTO rate, pilot brands | 31% | < 24% | RTO_CONFIRMED / NDRs, vs. a holdout of non-pilot NDRs |
| Re-attempt success | n/a | > 70% | Delivered on re-attempt / re-attempts booked by the agent |
| Median time to resolve | hours–days | < 2 h | First failed attempt → confirmed outcome written |
| Contact rate within 30 min | ~35% reached | 100% contacted | Opener sent ≤ 30 min after `attempted_at` |
| Duplicate writes | happens | 0 | Count of repeated REATTEMPT_SCHEDULED per NDR |
| Cost per rescued shipment | n/a | < ₹10 | LLM + infra cost / rescued shipments |

## Scope
**In:** our own WhatsApp-style web chat; five reason-code playbooks in English, Hinglish, Hindi and Tamil (native scripts); TMS client with rate limiting, retries, pagination and idempotent writes; per-shipment timeline; ops console (live list, filters, conversation view, takeover, metrics); PII masking; STOP opt-out; eval harness on 300 labelled conversations; per-brand config (tone, allowed actions, languages); pincode serviceability check; outbound voice (Bolna) for non-responders as a stretch.

**Out (and why):** real WhatsApp Business (template approval takes weeks); collecting payments ourselves (TMS sends the link); refunds, discounts or compensation (brands forbid it); history across multiple NDR attempts; courier-side app changes.

## Risks and mitigations
| Risk | Mitigation |
|---|---|
| Lost write responses cause double re-attempts (courier penalised) | Stable Idempotency-Key per outcome, read-back after any ambiguous failure, our own guard against writes after RTO/opt-out |
| TMS rate limit / 500s slow the agent | Per-key limiter under 30/min, backoff with jitter, time budget per request |
| Wrong date understanding ("parso" on a Friday = Sunday) | IST date resolver, window and Sunday rule enforced before confirming; always read the outcome back |
| Customer PII leaking to LLM providers (free tiers may train on prompts) | Mask names, phones, addresses and digit runs before any LLM call; parse addresses with deterministic code |
| Bot promises refunds or discounts | Templated replies for commitments + outbound filter blocking refund/discount/free wording |
| Messaging someone who said STOP | Opt-out written to TMS and our DB first; send path refuses opted-out shipments, reminders included |
| Free LLM quota exhausted | Rules handle the common cases; LLM only for unclear messages; Groq as fallback |
