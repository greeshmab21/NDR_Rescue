# NDR Rescue

An AI agent that rescues failed cash-on-delivery shipments for **Dellivery**. For every NDR (non-delivery report) it chats with the customer in their language, fixes what went wrong, writes the outcome back to the TMS exactly once, and shows everything on an ops console.

- **Languages:** English, Hinglish, Hindi (Devanagari) and Tamil (Tamil script)
- **Outcomes:** new delivery slot, corrected address (pincode checked for serviceability), landmark, switch to prepaid, confirmed return, opt-out
- **Eval:** 100% on the 300 labelled sample conversations, with the fake TMS failing 10% of calls and losing 30% of write responses, and 0 double bookings (`python -m app.eval.harness`)
- **Cost:** ₹0 per rescued shipment on free tiers. Rules handle the common cases and the LLM is only a fallback.

![console](docs/img/console.png)

![customer chat](docs/img/chat.png)

## Live demo and test logins
- **Live app:** https://ndr-rescue-ugdx.onrender.com (ops console at `/console`). Works in an incognito window. The first load can take up to a minute if the free server was asleep.
- **Logins:** none needed. The console is open for the demo (`CONSOLE_TOKEN` is not set on the live app). If you set `CONSOLE_TOKEN`, the console asks for that token once and keeps it in the browser.
- **Try it:** in the console, press **New test NDR**, pick a reason and language, then reply in the customer chat that opens (for example `1`, then a date number, then a slot number, then `yes`).
- **TMS key:** the app creates its own sandbox tenant on start. Graders pass their own key to the eval hooks.

## Architecture
Full diagram, data model and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md).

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
| Voice call (Bolna, bonus) | `backend/app/voice.py`, `docs/voice_agent.md` |
| Console and chat UI | `frontend/src` |

## How the hard parts work
- **No double reschedules.** Each outcome gets a stable key: `sha256(awb, ndr_id, action, payload)`. It is stored in an outbox row before the first send and reused on every retry. The TMS dedupes on it. If a write fails ambiguously (5xx or timeout), the client reads the shipment back first and treats the write as done if it already landed. This holds even if the TMS ignored the key. A local guard blocks writes after a return or opt-out, because the TMS itself accepts them.
- **Rate limit.** One sliding-window limiter per API key, at 25 requests a minute (the TMS allows 30). It honours Retry-After on 429 and caps the time budget per request so the eval hooks always answer.
- **Confirm before write.** Every outcome is read back ("Wednesday, 23 Dec, evening. Is that correct?"), and the write happens only on yes. A change of mind before the yes replaces the draft, so only the final outcome is written.
- **Dates.** Dates are in IST and allowed from today to 3 days ahead, never on Sunday. "Parso" on a Friday becomes an offer for Monday that the customer must accept.
- **Address.** The address is read by code, with the parts in any order and with or without commas: house number and street, landmark ("near / ke paas / के पास / அருகில்", or the answer to the landmark question), pincode and city. The TMS pincode check has no city field, so the city is what the customer typed, else the pincode's area for the big cities, else the old city only if the new pincode is in the same area, else the bot asks. A 5-digit or unserviceable pincode is rejected before any write. After a "no" the customer picks the one part to change. The address is saved first, then a delivery slot is offered.
- **Slots today.** A slot today is offered only while at least an hour of it is left (morning until 11:00, afternoon until 15:00, evening until 19:00 IST), and today drops off the day list once nothing is left.
- **Safety.** PII is masked before any LLM call and in timeline previews, and phones are masked in the console. Templates never promise anything, and an outbound filter blocks refund or discount wording. STOP calls the TMS opt-out, and nothing is sent after it, reminders included. Abuse gets a polite close with the support contact and no write.
- **No reply.** One reminder goes out after 30 minutes. If there's still no reply 30 minutes later, the chat goes to the desk queue, where ops can press **Call now** for a voice call. A late reply brings the bot back.

## Eval hooks (enable with `EVAL_HOOKS_ENABLED=true`)
```
POST /api/eval/conversations              {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
POST /api/eval/conversations/{id}/messages {"text"}               -> {"messages": [{"text"}]}   (after any TMS write)
```

## Setup (run locally)
Needs Python 3.11+ and Node 20+.
```
cp .env.example .env                                      # all values optional; edit as needed
cd frontend && npm ci && npx vite build && cd ..
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload                             # console at http://localhost:8000/console
python -m pytest -q                                       # 201 tests
python -m app.eval.harness -v                             # replay the 300 sample conversations
```
On start, if `TMS_API_KEY` is empty, the app creates its own sandbox tenant and starts polling the NDR feed. Use **New test NDR** in the console to create a fresh NDR and open its customer chat.

## Configuration
All settings come from environment variables (or a local `.env`, see [.env.example](.env.example)).

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./ndr.db` | Postgres in production (Neon) |
| `TMS_BASE_URL` | sandbox URL | TMS host |
| `TMS_API_KEY` | auto-created | Console's own tenant |
| `EVAL_HOOKS_ENABLED` | `false` | Turn on the test hooks |
| `REMINDER_AFTER_MIN` / `HANDOFF_AFTER_MIN` | `30` / `30` | No-reply timers |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | empty | Optional free-tier LLM fallback |
| `BOLNA_API_KEY`, `BOLNA_AGENT_ID`, `VOICE_TEST_PHONE` | empty | Optional voice call; off unless all three are set, and it only ever rings the test phone |
| `VOICE_AUTO_CALL`, `VOICE_MAX_CALLS_PER_DAY`, `VOICE_MAX_CALLS_TOTAL` | `false`, `2`, `20` | Calls are manual (console **Call now**) unless auto is on; caps protect the call credit |
| `CONSOLE_TOKEN` | empty | Protect the console |
| `TMS_RPM`, `AUTOSTART_LIMIT`, `POLL_PAGES_PER_TICK` | `25`, `300`, `5` | Load controls |
| `SELF_PING_INTERVAL_S` | `600` | Ping our own public URL to stay awake on free hosting (0 turns it off) |
| `POLL_INTERVAL_S`, `WORKER_MAX_SLEEP_S` | `60`, `1800` | NDR feed poll interval, and the longest the worker sleeps when nothing is due |

## Deploy (free)
A Render web service (Docker, `render.yaml`) with a Neon Postgres database. The `keepalive` workflow pings `/healthz` every 10 minutes so the free service doesn't sleep. It uses the live URL by default; the repository variable `APP_URL` overrides it.

### Hosting risks (live link must stay up until 31 Jan)
- **Render free** sleeps after 15 idle minutes and has a monthly cap on free instance hours. One always-on service fits, but a second free service in the same workspace would not.
- **Keep-alive.** GitHub ran the 10-minute keep-alive only 3 times in 14 hours on 21-22 Dec (scheduled runs on new repos are often delayed or dropped), and the app fell asleep. So the app now also pings its own public URL (`RENDER_EXTERNAL_URL`) every 10 minutes, which keeps it awake once it is up. For a third layer that can also wake it after a restart, add a free external monitor (UptimeRobot or cron-job.org) on `/healthz` every 5 minutes.
- **Neon free** has a monthly compute-hours quota and only counts time the database is awake. The worker now sleeps until a reminder, hand-off or write retry is actually due, the `/healthz` keep-alive never touches the database, polling stops once the auto-start limit is reached (and backs off to every 30 minutes while it finds nothing new), and the app holds no idle connections. So the database can scale to zero whenever nobody is using the app.
- **GitHub Actions** turns off scheduled workflows after 60 days without repository activity. That is after 31 Jan.

## Feature status
| Item | Status | Where |
|---|---|---|
| M1 Discovery note (2 pages) | Done | [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries with backoff, rate limit, pagination, idempotent writes | Done; grader-style tests run every action through the eval hooks with lost write responses (500 and timeout), a TMS that ignores the idempotency key, and 5xx plus 429s, and check each lands exactly once | `backend/app/tms/client.py`, `backend/tests/test_grader_hooks.py` |
| M3 Conversation agent: per-reason opener, customer's language, slot / address with pincode check / prepaid, read-back, one reminder, polite close | Done | `backend/app/agent/` |
| New date or cancel menu with numbered dates and slots, cancel confirmed twice | Done | `engine.py`, `templates.py` |
| M4 Write-back and per-shipment timeline | Done | `backend/app/service.py` |
| M5 Ops console: filters, conversation view, takeover, metrics | Done | `frontend/src/Console.jsx` |
| M6 PII masked in LLM prompts and logs, no promises, STOP opt-out | Done | `backend/app/agent/safety.py` |
| G1 Eval on 300 conversations and ₹ per rescue | Done (300/300, ₹0 free tier) | [docs/eval.md](docs/eval.md) |
| G2 Per-brand tone, allowed actions, languages | Done | console Brands tab, `brand_settings` |
| Bonus: pincode serviceability check | Done | `TMSClient.check_pincode` |
| Bonus: Hindi and Tamil script replies | Done | `templates.py` |
| Bonus: voice call (Bolna) | Done and proven live on real calls: in English (23 Dec, AWB DLVSB0C53C88) and in Hindi (24 Dec, AWB DLVS0AB7D852), each booked a Friday evening slot and wrote it to the TMS. Manual **Call now** in the console, starts in the chat's language, rings only a verified test phone, capped at 2 a day and 20 in total | [docs/voice_agent.md](docs/voice_agent.md) |
| LLM fallback (Gemini, Groq) | Done, on in the live app (Gemini 3.5 Flash-Lite, free tier). Only asked when the rules can't read a message; 4-second timeout, falls back to the rules on any error | `backend/app/agent/llm.py` |
| Real WhatsApp channel | Not built; web chat stands in | |

## AI usage log
| Where | Tool | What it did | What I did |
|---|---|---|---|
| Understanding the brief | Claude (Claude Code, Opus) | Summarised the pack, probed the TMS sandbox (rate limit, lost writes, idempotency), drafted the plan | Chose the stack, hosting, voice provider, reminder timing and the address-then-slot flow |
| Discovery note | Claude | Drafted `docs/discovery.md` from the probe results | Reviewed and edited |
| Code | Claude Code | Wrote the backend, frontend, tests, eval harness and deploy files, commit by commit | Reviewed each part, asked for changes (for example the new-date / cancel menu), deployed on Render and Neon |
| Testing | Claude Code | Ran pytest, the 300-sample eval, harder multilingual chats and live tests on the deployed app | Tested chats, the address flow and two real voice calls on the live link, and reported what broke |
| At runtime | Gemini Flash-Lite, then Groq (free tiers) | Optional fallback to read a customer message the rules can't parse. Gets masked text only, never phone numbers or addresses | Decided rules-first to keep cost at ₹0 |

## Docs
- [Architecture](ARCHITECTURE.md)
- [Discovery note](docs/discovery.md)
- [Walkthrough notes: wrong-reschedule role-play, trade-offs, week-1 metrics](docs/walkthrough.md)
- [Eval results and cost per rescue](docs/eval.md)
- [Voice call setup](docs/voice_agent.md)
