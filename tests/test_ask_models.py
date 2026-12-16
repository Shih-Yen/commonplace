"""The reader's Ask: each provider's default (fast) model and its stronger model (`<provider>:strong`)."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from backend.api import helpers
from backend.api.helpers import STRONG_ASK_MODELS, get_ask_provider_status, synthesize_answer_optional


class _Recorder:
    """Stands in for httpx.AsyncClient: records each request and answers with the next canned reply."""

    def __init__(self, replies: list[dict[str, Any]]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []
        self.timeouts: list[Any] = []

    def factory(self) -> Any:
        rec = self

        class _Client:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                rec.timeouts.append(kwargs.get("timeout"))

            async def __aenter__(self) -> "_Client":
                return self

            async def __aexit__(self, *args: Any) -> None:
                return None

            async def post(self, url: str, **kwargs: Any) -> httpx.Response:
                rec.calls.append({"url": url, "headers": kwargs.get("headers") or {}, "json": kwargs.get("json") or {}})
                reply = rec.replies.pop(0)
                return httpx.Response(reply.get("status", 200), json=reply["json"], request=httpx.Request("POST", url))

        return _Client


@pytest.fixture
def keys(monkeypatch: Any) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")


def _ask(provider: str) -> dict[str, Any]:
    return asyncio.run(synthesize_answer_optional("What is the coverage?", "Context [p. 1]", provider=provider))


def test_status_lists_a_stronger_model_per_provider(keys: Any, monkeypatch: Any) -> None:
    st = get_ask_provider_status()
    by_id = {p["id"]: p for p in st["providers"]}
    for name, model in STRONG_ASK_MODELS.items():
        assert by_id[f"{name}:strong"] == {
            "id": f"{name}:strong", "provider": name, "model": model, "configured": True, "strong": True,
        }
        assert by_id[name]["strong"] is False
    assert "ollama:strong" not in by_id  # a local model has no stronger cloud tier
    assert by_id["ollama"]["configured"] is False
    # Auto never picks a stronger model.
    assert st["strong"] is False and st["model"] != STRONG_ASK_MODELS[st["provider"]]

    strong = get_ask_provider_status("anthropic:strong")
    assert (strong["provider"], strong["model"], strong["strong"]) == ("anthropic", "claude-opus-5-5", True)

    monkeypatch.setenv("RF_ANTHROPIC_STRONG_MODEL", "claude-fable-5-2")
    assert get_ask_provider_status("anthropic:strong")["model"] == "claude-fable-5-2"


def test_stronger_choice_needs_its_providers_key(monkeypatch: Any) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert get_ask_provider_status("openai:strong")["has_provider"] is False
    assert get_ask_provider_status("ollama:strong")["has_provider"] is False
    res = _ask("openai:strong")
    assert res["mode"] == "handoff" and "openai" in (res.get("error") or "")


def test_anthropic_strong_request_and_thinking_blocks(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "stop_reason": "end_turn",
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Coverage is **94.8%** [p. 1]."}],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic:strong")
    assert res["mode"] == "synthesized"
    assert res["answer"] == "Coverage is **94.8%** [p. 1]."
    assert res["provider"] == "anthropic (claude-opus-5-5)"
    body, headers = rec.calls[0]["json"], rec.calls[0]["headers"]
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == helpers.STRONG_MAX_TOKENS
    assert body["output_config"] == {"effort": "high"}
    assert body["fallbacks"] == "default"
    assert headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert "thinking" not in body  # these models think on their own; an explicit setting can be refused
    assert rec.timeouts == [helpers.STRONG_ASK_TIMEOUT_S]


def test_anthropic_default_model_request_is_unchanged(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Answer."}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    assert _ask("anthropic")["answer"] == "Answer."
    body, headers = rec.calls[0]["json"], rec.calls[0]["headers"]
    assert body["model"] == "claude-sonnet-5-5" and body["max_tokens"] == 1400
    assert "output_config" not in body and "fallbacks" not in body and "anthropic-beta" not in headers
    assert rec.timeouts == [helpers.ASK_TIMEOUT_S]


def test_anthropic_refusal_or_empty_answer_is_an_error(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"stop_reason": "refusal", "content": []}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic:strong")
    assert res["mode"] == "handoff" and res["answer"] is None
    assert "refusal" in res["error"]


def test_openai_strong_uses_the_responses_api(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": "Coverage is 94.8% [p. 1]."}]},
        ],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("openai:strong")
    assert res["answer"] == "Coverage is 94.8% [p. 1]."
    assert res["provider"] == "openai (gpt-6.3-astra)"
    call = rec.calls[0]
    assert call["url"].endswith("/v1/responses")
    assert call["json"]["model"] == "gpt-6.3-astra"
    assert call["json"]["max_output_tokens"] == helpers.STRONG_MAX_TOKENS
    assert call["json"]["instructions"] and "Question: What is the coverage?" in call["json"]["input"]


def test_openai_strong_out_of_tokens_is_an_error(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
        "output": [{"type": "reasoning", "summary": []}],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("openai:strong")
    assert res["answer"] is None and "max_output_tokens" in res["error"]


def test_openai_default_model_still_uses_chat_completions(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"choices": [{"message": {"content": "Answer."}, "finish_reason": "stop"}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    assert _ask("openai")["answer"] == "Answer."
    assert rec.calls[0]["url"].endswith("/v1/chat/completions")
    assert rec.calls[0]["json"]["model"] == "gpt-6-luna"


def test_gemini_strong_skips_thoughts_and_never_falls_back_to_flash(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"candidates": [{"content": {"parts": [
        {"text": "thinking out loud", "thought": True}, {"text": "Coverage is 94.8% [p. 1]."},
    ]}, "finishReason": "STOP"}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("gemini:strong")
    assert res["answer"] == "Coverage is 94.8% [p. 1]."
    assert rec.calls[0]["url"].endswith("/models/gemini-4-carbon:generateContent")
    assert rec.calls[0]["json"]["generationConfig"]["maxOutputTokens"] == helpers.STRONG_MAX_TOKENS

    busy = _Recorder([{"status": 429, "json": {"error": {"message": "Resource exhausted"}}}])
    monkeypatch.setattr(httpx, "AsyncClient", busy.factory())
    res = _ask("gemini:strong")
    assert res["mode"] == "handoff" and "gemini-4-carbon" in res["error"]
    assert len(busy.calls) == 1  # no quiet switch to a Flash model


def test_gemini_default_model_still_falls_back_to_flash(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([
        {"status": 429, "json": {"error": {"message": "Resource exhausted"}}},
        {"json": {"candidates": [{"content": {"parts": [{"text": "Answer."}]}}]}},
    ])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("gemini")
    assert res["answer"] == "Answer." and res["provider"] == "gemini (gemini-3.8-flash)"


def test_paper_ask_endpoint_passes_the_stronger_choice(client: Any, make_paper: Any, keys: Any, monkeypatch: Any) -> None:
    slug = make_paper(title="Strong Ask Study", summary="A short summary.")["slug"]
    rec = _Recorder([{"json": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "From the notes."}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    r = client.post(f"/api/papers/{slug}/ask", json={"question": "Summary?", "notes_only": True, "provider": "anthropic:strong"})
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "synthesized"
    assert rec.calls[0]["json"]["model"] == "claude-opus-5-5"
