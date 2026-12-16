"""The reader's Ask: each provider's menu of models, its default, and how each provider is called."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from backend.api import helpers
from backend.api.helpers import get_ask_provider_status, synthesize_answer_optional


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


def _menu(st: dict[str, Any], provider: str) -> list[tuple[str, str, bool]]:
    return [(p["id"], p["model"], p["default"]) for p in st["providers"] if p["provider"] == provider]


def test_menu_lists_light_and_mid_tier_models_with_terra_as_openais_default(keys: Any) -> None:
    st = get_ask_provider_status()
    assert _menu(st, "openai") == [
        ("openai:gpt-6-luna", "gpt-6-luna", False),
        ("openai", "gpt-6.1-terra", True),
        ("openai:gpt-6.2-sol", "gpt-6.2-sol", False),
    ]
    assert _menu(st, "anthropic") == [("anthropic", "claude-sonnet-5-5", True)]
    assert _menu(st, "gemini") == [("gemini", "gemini-4-hydrogen", True), ("gemini:gemini-4-neon", "gemini-4-neon", False)]
    assert all(p["configured"] for p in st["providers"] if p["provider"] != "ollama")
    # No flagship is offered unless you add it.
    assert not {"gpt-6.3-astra", "claude-opus-5-5", "gemini-4-carbon"} & {p["model"] for p in st["providers"]}

    picked = get_ask_provider_status("gemini:gemini-4-neon")
    assert (picked["provider"], picked["model"]) == ("gemini", "gemini-4-neon")


def test_env_default_and_more_models(keys: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("RF_OPENAI_MODEL", "gpt-6-luna")  # an older .env keeps its default
    monkeypatch.setenv("RF_ANTHROPIC_MORE_MODELS", "claude-opus-5-5, claude-haiku-5-5")
    st = get_ask_provider_status()
    assert _menu(st, "openai") == [
        ("openai", "gpt-6-luna", True),
        ("openai:gpt-6.1-terra", "gpt-6.1-terra", False),
        ("openai:gpt-6.2-sol", "gpt-6.2-sol", False),
    ]
    assert [m for _, m, _ in _menu(st, "anthropic")] == ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]


def test_auto_uses_each_providers_default(keys: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("RF_ASK_PROVIDER", "openai")
    st = get_ask_provider_status()
    assert (st["provider"], st["model"]) == ("openai", "gpt-6.1-terra")
    rec = _Recorder([{"json": {"output": [{"type": "message", "content": [{"type": "output_text", "text": "Answer."}]}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("auto")
    assert res["provider"] == "openai (gpt-6.1-terra)"


def test_a_model_off_the_menu_or_without_a_key_runs_nothing(monkeypatch: Any) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert get_ask_provider_status("anthropic:claude-opus-5-5")["has_provider"] is False
    res = _ask("anthropic:claude-opus-5-5")
    assert res["mode"] == "handoff" and "RF_ANTHROPIC_MORE_MODELS" in res["error"]
    res = _ask("openai:gpt-6.2-sol")
    assert res["mode"] == "handoff" and "openai" in res["error"]


def test_openai_uses_the_responses_api_with_room_to_reason(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": "Coverage is 94.8% [p. 1]."}]},
        ],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("openai:gpt-6.2-sol")
    assert res["answer"] == "Coverage is 94.8% [p. 1]."
    assert res["provider"] == "openai (gpt-6.2-sol)"
    call = rec.calls[0]
    assert call["url"].endswith("/v1/responses")
    assert call["json"]["model"] == "gpt-6.2-sol"
    assert call["json"]["max_output_tokens"] == helpers.ASK_MAX_OUTPUT_TOKENS
    assert call["json"]["instructions"] and "Question: What is the coverage?" in call["json"]["input"]
    assert rec.timeouts == [helpers.ASK_TIMEOUT_S]


def test_openai_out_of_tokens_is_an_error(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
        "output": [{"type": "reasoning", "summary": []}],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("openai")
    assert res["answer"] is None and "max_output_tokens" in res["error"]


def test_anthropic_reads_text_blocks_after_thinking(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {
        "stop_reason": "end_turn",
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Coverage is **94.8%** [p. 1]."}],
    }}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic")
    assert res["answer"] == "Coverage is **94.8%** [p. 1]."
    assert res["provider"] == "anthropic (claude-sonnet-5-5)"
    body, headers = rec.calls[0]["json"], rec.calls[0]["headers"]
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == helpers.ASK_MAX_OUTPUT_TOKENS
    assert body["fallbacks"] == "default"
    assert headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert "thinking" not in body and "output_config" not in body


def test_anthropic_refusal_or_empty_answer_is_an_error(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"stop_reason": "refusal", "content": []}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic")
    assert res["mode"] == "handoff" and res["answer"] is None
    assert "refusal" in res["error"]


def test_gemini_picked_model_skips_thoughts_and_never_falls_back_to_flash(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"candidates": [{"content": {"parts": [
        {"text": "thinking out loud", "thought": True}, {"text": "Coverage is 94.8% [p. 1]."},
    ]}, "finishReason": "STOP"}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("gemini:gemini-4-neon")
    assert res["answer"] == "Coverage is 94.8% [p. 1]."
    assert rec.calls[0]["url"].endswith("/models/gemini-4-neon:generateContent")
    assert rec.calls[0]["json"]["generationConfig"]["maxOutputTokens"] == helpers.ASK_MAX_OUTPUT_TOKENS

    busy = _Recorder([{"status": 429, "json": {"error": {"message": "Resource exhausted"}}}])
    monkeypatch.setattr(httpx, "AsyncClient", busy.factory())
    res = _ask("gemini:gemini-4-neon")
    assert res["mode"] == "handoff" and "gemini-4-neon" in res["error"]
    assert len(busy.calls) == 1  # no quiet switch to a Flash model


def test_gemini_default_model_still_falls_back_to_flash(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([
        {"status": 429, "json": {"error": {"message": "Resource exhausted"}}},
        {"json": {"candidates": [{"content": {"parts": [{"text": "Answer."}]}}]}},
    ])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("gemini")
    assert res["answer"] == "Answer." and res["provider"] == "gemini (gemini-3.8-flash)"


def test_paper_ask_endpoint_passes_the_picked_model(client: Any, make_paper: Any, keys: Any, monkeypatch: Any) -> None:
    slug = make_paper(title="Picked Model Ask Study", summary="A short summary.")["slug"]
    rec = _Recorder([{"json": {"candidates": [{"content": {"parts": [{"text": "From the notes."}]}}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    r = client.post(f"/api/papers/{slug}/ask", json={"question": "Summary?", "notes_only": True, "provider": "gemini:gemini-4-neon"})
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "synthesized"
    assert rec.calls[0]["url"].endswith("/models/gemini-4-neon:generateContent")
