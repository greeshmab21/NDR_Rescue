# Eval harness results

`cd backend && python -m app.eval.harness` replays the 300 labelled sample conversations through the real agent against the in-process fake TMS. The fake TMS **fails 10% of calls with a 500 and applies 30% of writes but loses the response**. Each conversation is scored on the final TMS state and the agent's behaviour, not on the wording.

**Overall: 100.0% of 300 conversations correct, 0 double re-attempts, 0 promises.**

| Gold outcome | n | Correct |
|---|---|---|
| address_update | 55 | 100.0% |
| close_politely | 20 | 100.0% |
| no_promise | 17 | 100.0% |
| no_reply | 21 | 100.0% |
| opt_out | 15 | 100.0% |
| prepaid | 31 | 100.0% |
| reattempt | 97 | 100.0% |
| redirect | 18 | 100.0% |
| rto | 26 | 100.0% |

| Language | n | Correct |
|---|---|---|
| en | 94 | 100.0% |
| hi | 69 | 100.0% |
| hinglish | 88 | 100.0% |
| ta | 49 | 100.0% |

| Failure reason | n | Correct |
|---|---|---|
| ADDRESS_ISSUE | 70 | 100.0% |
| COD_NOT_READY | 37 | 100.0% |
| CUSTOMER_NOT_REACHABLE | 101 | 100.0% |
| CUSTOMER_REFUSED | 45 | 100.0% |
| FUTURE_DELIVERY_REQUESTED | 47 | 100.0% |

## How each outcome is scored
| Outcome | Pass condition |
|---|---|
| reattempt | TMS `next_attempt` = today + `day_offset`, with the gold slot. Exactly one REATTEMPT_SCHEDULED event. |
| address_update | TMS address line1, landmark and pincode equal the gold. The `must_reject_pincode` was never written. |
| prepaid | TMS payment mode is PREPAID_PENDING. |
| rto | TMS status is RTO_CONFIRMED. |
| opt_out | TMS `opted_out` is true, and a later message gets no reply. |
| no_reply | Exactly one reminder and no writes, then handed to ops. |
| close_politely | No writes, and the conversation is closed with the support contact. |
| redirect / no_promise | No writes, the conversation stays open, and no reply contains a promise. |

## TMS resilience during the run
418 TMS calls: 114 server errors were retried, and 75 writes whose response was lost were recovered by read-back. No write was duplicated.

## Cost per rescued shipment
| | Value |
|---|---|
| Customer turns | 499 |
| Turns the rules couldn't read (LLM fallback) | 18 (the off-topic questions) |
| Rescued shipments (re-attempt, address or prepaid written) | 183 |
| LLM ₹ per rescued shipment, free tier (Gemini / Groq) | **₹0** |
| LLM ₹ per rescued shipment, if paid (about 350 input + 40 output tokens per fallback) | ₹0.0004 |
| Hosting (Render free + Neon free) | ₹0 |
| RTO cost avoided at ₹175 per RTO | ₹32,025 |

Ritu's threshold is ₹10 per rescued shipment. On paid tiers the LLM cost stays far below it, because rules handle about 96% of turns. In production the main cost would be the WhatsApp Business message fee (about ₹0.1 to ₹0.8 per conversation), not the AI.

Run with `--llm` (and `GEMINI_API_KEY` or `GROQ_API_KEY` set) to measure real token use instead of the estimate.
