# NDR Rescue

An AI agent that rescues failed cash-on-delivery shipments for **Dellivery**. For every NDR (non-delivery report) it chats with the customer in their language, fixes what went wrong, writes the outcome back to the TMS exactly once, and shows everything on an ops console.

- **Languages:** English, Hinglish, Hindi (Devanagari) and Tamil (Tamil script)
- **Outcomes:** new delivery slot, corrected address (pincode checked for serviceability), landmark, switch to prepaid, confirmed return, opt-out
- **Eval:** 100% on the 300 labelled sample conversations, with the fake TMS failing 10% of calls and losing 30% of write responses, and 0 double bookings (`python -m app.eval.harness`)
- **Cost:** ₹0 per rescued shipment on free tiers. Rules handle the common cases and the LLM is only a fallback.

![console](docs/img/console.png)

## Architecture
```
 TMS sandbox ──poll /v1/ndr (paged, 25 req/min/key)──► Worker ──► Orchestrator (service.py)
     ▲                                                        │
     │ idempotent writes (Idempotency-Key + read-back)        ▼
     └────────────── TMS client ◄──── Conversation engine (rules → optional LLM on masked text)
                                         │            │
                         WhatsApp-style web chat   Timeline + outbox (Postgres)
                                                       │
                                                 Ops console (React)
```
| Part | File |
|---|---|
| TMS client: per-key rate limit, retries with jitter, pagination, idempotent writes, read-back after ambiguous failures | `backend/app/tms/client.py` |
| Fake TMS with 500s, 429s and lost write responses (tests, harness) | `backend/app/tms/fake.py` |
| Understanding: dates (kal/parso/naalai, weekdays, Sunday rule), slots, addresses, pincodes, intents | `backend/app/agent/nlu.py`, `dates.py`, `lang.py` |
| Conversation flow: opener → collect → validate → read back → write → close | `backend/app/agent/engine.py` |
| Replies in 4 languages (all committing messages are templates) | `backend/app/agent/templates.py` |
| PII masking, no-promise guard | `backend/app/agent/safety.py` |
| Free LLM fallback (Gemini, then Groq) | `backend/app/agent/llm.py` |
| Orchestrator: timeline, write outbox, reminders, hand-off, polling | `backend/app/service.py` |
| API: eval hooks, customer chat, console | `backend/app/main.py` |
| Voice fallback (Bolna, bonus) | `backend/app/voice.py`, `docs/voice_agent.md` |
| Console and chat UI | `frontend/src` |

## How the hard parts work
- **No double reschedules.** Each outcome gets a stable key: `sha256(awb, ndr_id, action, payload)`. It is stored in an outbox row before the first send and reused on every retry. The TMS dedupes on it. If a write fails ambiguously (5xx or timeout), the client reads the shipment back first and treats the write as done if it already landed. This holds even if the TMS ignored the key. A local guard blocks writes after a return or opt-out, because the TMS itself accepts them.
- **Rate limit.** One sliding-window limiter per API key, at 25 requests a minute (the TMS allows 30). It honours Retry-After on 429 and caps the time budget per request so the eval hooks always answer.
- **Confirm before write.** Every outcome is read back ("Wednesday, 23 Dec, evening. Is that correct?"), and the write happens only on yes. A change of mind before the yes replaces the draft, so only the final outcome is written.
- **Dates.** Dates are in IST and allowed from today to 3 days ahead, never on Sunday. "Parso" on a Friday becomes an offer for Monday that the customer must accept.
- **Address.** The address is parsed by code (house number, landmark from "near / ke paas / के पास / அருகில்", pincode). A 5-digit or unserviceable pincode is rejected before any write. The address is saved first, then a delivery slot is offered.
- **Safety.** PII is masked before any LLM call and in timeline previews, and phones are masked in the console. Templates never promise anything, and an outbound filter blocks refund or discount wording. STOP calls the TMS opt-out, and nothing is sent after it, reminders included. Abuse gets a polite close with the support contact and no write.
- **No reply.** One reminder goes out after 30 minutes. If there's still no reply 30 minutes later, the voice call goes out (if configured), or the chat goes to the desk queue.

## Eval hooks (enable with `EVAL_HOOKS_ENABLED=true`)
```
POST /api/eval/conversations              {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages {"text"}               -> {"messages": [{"text"}]}   (after any TMS write)
```

## Run locally
```
cd frontend && npm ci && npx vite build && cd ..
cd backend && pip install -r requirements.txt
EVAL_HOOKS_ENABLED=true uvicorn app.main:app --reload     # console at http://localhost:8000/console
python -m pytest -q                                       # 62 tests
python -m app.eval.harness -v                             # replay the 300 sample conversations
```
On start, if `TMS_API_KEY` is empty, the app creates its own sandbox tenant and starts polling the NDR feed. Use **New test NDR** in the console to create a fresh NDR and open its customer chat.

## Configuration
| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./ndr.db` | Postgres in production (Neon) |
| `TMS_BASE_URL` | sandbox URL | TMS host |
| `TMS_API_KEY` | auto-created | Console's own tenant |
| `EVAL_HOOKS_ENABLED` | `false` | Turn on the test hooks |
| `REMINDER_AFTER_MIN` / `HANDOFF_AFTER_MIN` | `30` / `30` | No-reply timers |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | empty | Optional free-tier LLM fallback |
| `BOLNA_API_KEY`, `BOLNA_AGENT_ID` | empty | Optional voice fallback |
| `CONSOLE_TOKEN` | empty | Protect the console |
| `TMS_RPM`, `AUTOSTART_LIMIT`, `POLL_PAGES_PER_TICK` | `25`, `300`, `5` | Load controls |

## Deploy (free)
A Render web service (Docker, `render.yaml`) with a Neon Postgres database. The `keepalive` workflow pings `/healthz` every 10 minutes (set the repository variable `APP_URL`) so the free service doesn't sleep.

## Docs
- [Discovery note](docs/discovery.md)
- [Walkthrough notes: wrong-reschedule role-play, trade-offs, week-1 metrics](docs/walkthrough.md)
- [Eval results and cost per rescue](docs/eval.md)
- [Voice fallback](docs/voice_agent.md)
