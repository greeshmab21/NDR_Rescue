import json

import httpx

from app.agent.llm import LLMRouter


def test_gemini_masked_and_parsed(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        out = {"intent": "reschedule", "day_offset": 1, "weekday": None, "slot": "evening"}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}],
                                         "usageMetadata": {"promptTokenCount": 200, "candidatesTokenCount": 20}})

    r = LLMRouter(transport=httpx.MockTransport(handler))
    p = r.understand("Asha here, 9876543210, come tmrw after office", "en", {"goal": "reattempt"}, name="Asha Rao")
    sent = seen["body"]["contents"][0]["parts"][0]["text"]
    assert "9876543210" not in sent and "Asha" not in sent
    assert p.day_offset == 1 and p.slot == "evening" and p.source == "llm"
    assert r.usage.calls == 1 and r.usage.input_tokens == 200


def test_falls_back_to_groq_then_none(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("GROQ_API_KEY", "y")

    def handler(req: httpx.Request):
        if "googleapis" in str(req.url):
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"intent": "offtopic"})}}], "usage": {}})

    r = LLMRouter(transport=httpx.MockTransport(handler))
    p = r.understand("who won the match", "en", {})
    assert p.unknown and "offtopic" in p.notes


def test_disabled_without_keys(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert LLMRouter().understand("hmm", "en", {}) is None
