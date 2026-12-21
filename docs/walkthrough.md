# Walkthrough notes

## Role-play: explaining a wrong reschedule to Ritu (Dellivery ops head)

> "Ritu, yesterday the agent booked AWB DLV…123 for Sunday morning when the customer meant Monday. The courier went, nobody was home, and the shipment is now on its second NDR. That's on us.
>
> What happened: the customer wrote 'parso subah' on a Friday. 'Parso' is the day after tomorrow, which was Sunday. Our date rule should have caught Sunday and offered Monday. It did, but the customer replied 'theek hai' to an earlier message, and we treated it as a yes to the new date. [Adapt to the real cause from the timeline.]
>
> Impact: one wasted courier trip and a one-day delay for this customer. I checked every booking made since the last release: 0 other Sunday or out-of-window bookings, 0 duplicate re-attempts (the timeline shows one REATTEMPT_SCHEDULED per shipment).
>
> What we've done: the shipment is rebooked for Tuesday morning with the customer's confirmation. The fix is live: a yes only counts if it comes after the read-back that names the exact date. We added this exact conversation to the regression tests.
>
> What I'd like from you: for the next two weeks, your desk spot-checks 20 agent bookings a day from the console's 'Resolved' filter. We'll publish the wrong-booking rate in the weekly report, and it should stay under 0.5%."

Principles: own it, give the number, show the timeline as evidence, say what changed and how you'll know it's fixed. No blame on the customer or the TMS.

## Scoping trade-offs
| Decision | Why | Cost |
|---|---|---|
| Our own web chat instead of WhatsApp | WhatsApp Business templates take weeks to approve; the brief allows a WhatsApp-style chat | Pilot customers need a link; real rollout needs WhatsApp |
| Rules first, LLM only as fallback | Free, fast, predictable, keeps PII away from LLMs; the 300 samples are 100% on rules alone | Rules need upkeep for new phrasings; LLM catches the tail |
| Templates for every committing message | Brands forbid promises; templates can be reviewed once per language | Less conversational; tone set per brand instead |
| Write only after the customer confirms a read-back | A wrong booking costs a courier trip and trust | One extra turn per conversation |
| Polling instead of webhook | Karan said the webhook drops events | Up to a minute of extra latency; rate-limit budget spent on reads |
| Address saved first, slot offered after | A customer who only confirms the address still gets it saved | A second write when they also pick a slot |
| One reminder, then the desk (or one voice call) | Ritu: "We don't spam" | Some silent customers wait for a human |
| Out: payments, refunds, multi-attempt history, courier app | Not ours to change in 5 days | Listed as next steps |

## What I'd measure in week 1 of a real rollout
1. **Contact within 30 min of the failed attempt** (target 100%), from `attempted_at` to first message.
2. **Reply rate** by language and reason, to tune openers.
3. **Resolution and rescue rate** (re-attempt, address or prepaid written) vs. a holdout group handled the old way.
4. **Re-attempt success**: delivered on the booked slot (target > 70%).
5. **Wrong-write rate** from a daily audited sample of 20 bookings (target < 0.5%) and **duplicate writes** (target 0).
6. **Opt-out and abuse rates**, as a sign the tone is wrong.
7. **Hand-off rate and desk time per hand-off**, to check the desk's load actually drops.
8. **₹ per rescued shipment** (LLM + infra) vs. ₹150–200 per RTO avoided.
9. **TMS health**: 5xx rate, 429s, write retries, lost responses recovered.
