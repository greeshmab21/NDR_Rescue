# Architecture

NDR Rescue turns each failed cash-on-delivery attempt (an NDR) into a short chat with the customer, writes the agreed outcome back to the TMS exactly once, and shows every step to the ops team.

## Diagram

```mermaid
flowchart LR
    TMS[(Dellivery TMS sandbox)]
    subgraph App["FastAPI app (one Docker service on Render)"]
        W[Worker<br/>poll NDR feed, reminders,<br/>hand-off, write retries]
        S[Orchestrator<br/>service.py]
        E[Conversation engine<br/>rules first, pure state machine]
        L[LLM fallback<br/>Gemini, then Groq<br/>masked text only]
        C[TMS client<br/>rate limit, retries,<br/>idempotent writes, read-back]
        API[HTTP API<br/>eval hooks, chat, console]
    end
    DB[(Postgres on Neon<br/>conversations, messages,<br/>timeline, write outbox)]
    UI[React ops console<br/>and customer chat]
    V[Bolna voice call<br/>optional]

    TMS -- "GET /v1/ndr (paged)" --> C
    C -- "reattempt, address, prepaid,<br/>rto, opt-out (Idempotency-Key)" --> TMS
    W --> S
    API --> S
    S --> E
    E -. "only when rules can't tell" .-> L
    S --> C
    S <--> DB
    UI <--> API
    S -. "no reply after reminder" .-> V
```

A plain-text version for terminals:

```
 TMS ──poll /v1/ndr──► Worker ──► Orchestrator ──► Engine (rules → LLM on masked text)
  ▲                                    │
  └── idempotent writes ◄── TMS client ┘──► Postgres (timeline + outbox) ◄── API ◄── React console / chat
```

## Request path for one customer message

1. The chat (or the eval hook) posts the text to `/api/chat/{id}/messages`.
2. The orchestrator loads the conversation state from Postgres and passes the text to the engine.
3. The engine parses it with rules (dates, slots, pincode, intent, language). Only when the rules can't tell does it call the LLM, and then only with names, phones, addresses and digits masked.
4. If the customer confirmed an outcome, the engine asks for a write. The orchestrator stores it in the outbox with a stable idempotency key, then the TMS client sends it.
5. The reply goes back only after the write has finished, so the eval hook sees the final TMS state.

## Data model

| Table | What it holds | Key columns |
|---|---|---|
| `tenants` | One row per TMS sandbox key (the console's own, plus one per eval key) | `api_key`, `is_default`, `poll_page` |
| `conversations` | One chat per NDR | `awb`, `ndr_id`, `brand`, `reason_code`, `language`, `status` (active, resolved, closed, opted_out, handed_off), `human_takeover`, `needs_attention`, `stage`, `state` (JSON engine state), `outcome`, timestamps for contact, reply and resolve |
| `messages` | Every message in or out | `conversation_id`, `direction`, `author` (customer, bot, agent), `text`, `language` |
| `timeline_events` | Per-shipment audit trail shown in the console | `awb`, `type` (NDR_RECEIVED, MESSAGE_IN, MESSAGE_OUT, PINCODE_CHECKED, WRITE_ATTEMPT, WRITE_CONFIRMED, WRITE_DEDUPED, WRITE_FAILED, WRITE_BLOCKED, REMINDER_SENT, HANDED_TO_OPS, TAKEOVER_ON, OPTED_OUT, VOICE_CALL_PLACED and so on), `detail` (masked) |
| `tms_writes` | Outbox of TMS writes | `action`, `payload`, `idem_key` (unique), `status` (pending, done, failed), `attempts`, `last_error` |
| `brand_settings` | Per-brand config | `tone`, `allowed_actions`, `languages`, `ops_contact` |

The `idem_key` is `sha256(awb, ndr_id, action, payload)`. Because it is unique in the table and is sent as the TMS `Idempotency-Key`, a retry can never become a second booking.

## Trade-offs

| Decision | Why | What it costs |
|---|---|---|
| Rules first, LLM only as fallback | Free, fast and predictable. All committing messages are templates, so the bot can't promise refunds. Scores 300/300 on the samples. | New phrasings need lexicon updates; 18 of 499 turns still need the LLM. |
| Read back and wait for "yes" before any write | Wrong reschedules are worse than one extra message. | One more turn per conversation. |
| Outbox plus read-back after an ambiguous failure | The TMS sometimes loses the response to a write that succeeded. Reading the shipment back tells us whether it landed. | An extra GET on failures. |
| Own guard after RTO or opt-out | The TMS accepts writes after a return, so we block them ourselves. | Logic to keep in sync with TMS states. |
| Poll the NDR feed instead of webhooks | The brief says webhooks drop events. | Up to a minute of delay; uses some of the 30 requests a minute. |
| Per-key limiter at 25 a minute | Stays under the TMS limit of 30 and honours Retry-After. | Bulk catch-up is slow. |
| Engine as a pure state machine with ports | Easy to unit test and replay in the eval harness against a fake TMS that drops responses. | State lives in a JSON column, not normalised tables. |
| One Docker service with a background thread | Fits the free tier, one URL for API and UI. | Worker and web share one small instance; not horizontally scalable as-is. |
| Render free plus Neon free | No cost. | Cold starts and monthly free quotas (see README, "Hosting risks"). |
| Web chat instead of real WhatsApp | No WhatsApp Business account in a 5-day build. | The channel is simulated; swapping in a WhatsApp provider only changes the send and receive edges. |
