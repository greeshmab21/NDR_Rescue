# NDR Rescue

An AI agent that rescues failed cash-on-delivery shipments for Dellivery. For every NDR (non-delivery report) it chats with the customer in their language (English, Hinglish, Hindi, Tamil), collects a fix (new slot, corrected address, pay online) or confirms a return, writes the outcome back to the TMS exactly once, and shows everything on an ops console.

- `docs/discovery.md`: users, process, metrics, scope, risks
- `backend/`: FastAPI service, TMS client, conversation agent
- `frontend/`: customer chat and ops console (React)

Status: Day 2 (conversation agent). Eval harness: 100% on the 300 sample conversations under injected TMS failures (`cd backend && python -m app.eval.harness`).

## Run tests
```
cd backend
pip install -r requirements.txt
python -m pytest -q
```
