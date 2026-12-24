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


def test_gemini_thinking_parts_and_cutoff(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    bodies, answer = [], {}

    def handler(req: httpx.Request):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=answer)

    r = LLMRouter(transport=httpx.MockTransport(handler))
    answer.update({"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True},
                                                         {"text": json.dumps({"intent": "refuse"})}]}}],
                   "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 30}})
    assert r.understand("nope", "en", {}).refuse
    cfg = bodies[0]["generationConfig"]
    assert cfg["thinkingConfig"] == {"thinkingLevel": "minimal"} and cfg["maxOutputTokens"] >= 256
    assert r.usage.output_tokens == 35
    answer.clear()
    answer.update({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]})
    assert r.understand("hmm", "en", {}) is None   # cut off: the rules' answer stands


def test_slow_or_failing_gemini_never_breaks_a_reply(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    calls = []

    def handler(req: httpx.Request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    r = LLMRouter(transport=httpx.MockTransport(handler))
    for _ in range(5):
        assert r.understand("hmm", "en", {}) is None
    assert len(calls) == 3   # after 3 failures in a row Gemini is rested for 5 minutes
    assert r._http.timeout.read <= 4
