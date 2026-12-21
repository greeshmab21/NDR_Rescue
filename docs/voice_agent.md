# Voice fallback (Bolna)

Customers who don't answer the chat get one reminder after 30 minutes. If they still haven't replied 30 minutes later, and voice is configured, the worker places **one** outbound call through Bolna instead of handing straight to the desk. Anything the call can't settle goes to the desk.

## Setup
1. Create an agent in the Bolna dashboard using the prompt below. Enable **extraction** with the JSON schema below.
2. Set `BOLNA_API_KEY` and `BOLNA_AGENT_ID` on the deployment. Without them voice stays off.

## Agent prompt (paste into Bolna)
```
You are calling on behalf of Dellivery about a cash-on-delivery {brand} order ({item}, Rs {cod_amount}) for {customer_first_name}.
The last delivery attempt failed (reason: {reason}). Today is {today} (IST). Speak {language} (Hindi, Tamil or English as the customer prefers).
Goal: get ONE of these and read it back before ending:
- a re-delivery day (today to 3 days ahead, never Sunday) and a slot: morning, afternoon or evening;
- switch to online payment (a payment link will be sent by SMS);
- the customer does not want the parcel (it will be returned);
- the customer asks not to be contacted again.
Never offer or promise a discount, refund, cashback or free delivery. If the customer is abusive, apologise and end the call politely.
If you cannot reach a clear answer in two tries, say a team member will call back.
```

## Extraction schema
```json
{"outcome": "reattempt | prepaid | rto | opt_out | unclear", "day_offset": 0, "slot": "morning | afternoon | evening"}
```

## Safety
- Opted-out customers are never called; STOP is honoured on voice as `opt_out`.
- The phone number goes only to the telephony provider, never to an LLM prompt or our logs.
- The voice result goes through the same validation (window, Sunday, slot) and the same idempotent TMS write as chat. An unclear result is handed to the desk.
