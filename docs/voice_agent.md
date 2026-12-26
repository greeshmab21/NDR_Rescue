# Voice call (Bolna)

Ops can call a customer from the console (**Call now**) when the chat doesn't settle it, for example after the one reminder goes unanswered. The call agent offers the same choices as the chat, and a clear answer is written to the TMS exactly like a chat answer. Anything the call can't settle goes to the desk.

**Proven live:** an English call on 23 Dec (AWB DLVSB0C53C88) and a Hindi call on 24 Dec (AWB DLVS0AB7D852) each booked a Friday evening slot and wrote it to the TMS.

## How calls are placed
- **Manual by default.** Ops press **Call now** on a conversation in the console. Reminders, new shipments and eval runs never place a call on their own. `VOICE_AUTO_CALL=true` turns on the automatic call after the reminder.
- **Test phone only.** Every call rings `VOICE_TEST_PHONE`, never the customer's number. The sandbox's phone numbers are made up (many NDRs share one), and a Bolna trial account can only call verified numbers. `VOICE_ALLOW_REAL_NUMBERS=true` is for a real pilot.
- **Credit caps.** At most `VOICE_MAX_CALLS_PER_DAY` (default 2) and `VOICE_MAX_CALLS_TOTAL` (default 20) calls. Set a 90-second maximum call length on the Bolna agent. At Bolna's pay-as-you-go rate of about ₹4 to ₹6 a minute, 20 calls of up to 90 seconds cost at most about ₹180, well inside the $5 (about ₹420) signup credit.
- **Result.** The worker polls Bolna until the call is `completed`. It uses the agent's `extracted_data` if present, otherwise it reads the customer's lines in the transcript with the same rules as chat (no LLM). A clear answer is written to the TMS through the same idempotent path and confirmed in the chat; anything else goes to the desk.

## Setup
1. In Bolna's Agent Studio, create an agent with the prompt below. Variables like `{brand}` are filled from the call's `user_data`. The prompt accepts `{x}` and `{{x}}`; the welcome message field only documents `{{x}}`, so use double braces there. Set the maximum call duration to 90 seconds in the agent's Engine tab. The extractions below are optional but make results more reliable.
   Set the agent's **Agent Welcome Message** to:
   `Hello {{customer_first_name}}, I'm calling from Dellivery about your {{brand}} order. We couldn't deliver it. Is this a good time to talk?`
   For Hindi, open the field's **Translations** button and set the Hindi welcome to:
   `नमस्ते {{customer_first_name}} जी, Dellivery से आपके {{brand}} ऑर्डर के बारे में कॉल है। हम इसे डिलीवर नहीं कर पाए। क्या अभी बात कर सकते हैं?`
   If a language's box is left empty, the default message plays. Without a welcome message the call can open with Bolna's default greeting, which names Bolna; also keep the prompt's first line ("Never mention Bolna") in every language tab. A "yes" to this question books nothing: only a "yes" to a full read-back with a day and a slot does.
2. Verify your own phone number in Bolna (trial accounts can only call verified numbers).
3. Set on the deployment: `BOLNA_API_KEY`, `BOLNA_AGENT_ID`, `VOICE_TEST_PHONE` (your verified number). Without all three, voice stays off.

## Agent prompt (paste into Bolna)
```
You are Dellivery's delivery assistant. Never mention Bolna or any other company or tool. You are calling on behalf of Dellivery about a cash-on-delivery {brand} order ({item}, Rs {cod_amount}) for {customer_first_name}.
The last delivery attempt failed (reason: {reason}). Today is {today} (IST). Speak {language}. If the customer answers in another language, switch to it.
Goal: get ONE of these and read it back before ending:
- a re-delivery day (today to 3 days ahead, never Sunday) and a slot: morning, afternoon or evening;
- switch to online payment (a payment link will be sent by SMS);
- the customer does not want the parcel (it will be returned);
- the customer asks not to be contacted again.
Never offer or promise a discount, refund, cashback or free delivery. If the customer is abusive, apologise and end the call politely.
If you cannot reach a clear answer in two tries, say a team member will call back.
```

## Call language
The call starts in the chat's language: the app sends `agent_data.language` (`en`, `hi`, `ta`; Hinglish uses `hi`). Add English, Hindi and Tamil under the agent's languages in Bolna to use this. If the agent doesn't have that language, Bolna refuses the request without placing a call, and the app retries once in the agent's default language.

## Extractions (optional)
Create a category named `Delivery` with three extractions, all with pre-defined answers:
- `outcome`: reattempt, prepaid, rto, opt_out, unclear ("What did the customer choose?")
- `day_offset`: 0, 1, 2, 3 ("How many days from today should the parcel come?")
- `slot`: morning, afternoon, evening ("Which time of day did the customer choose?")

Bolna returns these nested by category, each as an object with `objective` and `confidence`. The app reads that shape (and the older flat keys), ignores answers with confidence under 0.5, and falls back to reading the transcript when there are no extractions.

## Safety
- Opted-out customers are never called; STOP is honoured on voice as `opt_out`.
- The phone number goes only to the telephony provider, never to an LLM prompt or our logs.
- The voice result goes through the same validation (window, Sunday, slot) and the same idempotent TMS write as chat. An unclear result is handed to the desk.
