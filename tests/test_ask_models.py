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


def _ask(provider: str, web: bool = False) -> dict[str, Any]:
    return asyncio.run(synthesize_answer_optional("What is the coverage?", "Context [p. 1]", provider=provider, web=web))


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
    assert "tools" not in call["json"]  # no web search unless asked for
    assert rec.timeouts == [helpers.ASK_TIMEOUT_S]
    assert res["sources"] == []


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


# --- Web search (the reader's Web toggle) ---


def test_openai_web_sends_the_search_tool_and_returns_cited_pages(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"output": [
        {"type": "web_search_call", "status": "completed"},
        {"type": "message", "content": [{"type": "output_text", "text": "Later work reports 96% (web: Example).", "annotations": [
            {"type": "url_citation", "url": "https://example.org/a", "title": "Follow-up A"},
            {"type": "url_citation", "url": "https://example.org/a", "title": "Follow-up A"},
            {"type": "url_citation", "url": "javascript:alert(1)", "title": "Bad"},
        ]}]},
    ]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("openai", web=True)
    assert res["answer"].startswith("Later work")
    assert rec.calls[0]["json"]["tools"] == [{"type": "web_search"}]
    assert res["sources"] == [{"url": "https://example.org/a", "title": "Follow-up A"}]  # deduped, http(s) only
    assert rec.timeouts == [helpers.WEB_ASK_TIMEOUT_S]


def test_anthropic_web_resumes_a_paused_turn_and_returns_cited_pages(keys: Any, monkeypatch: Any) -> None:
    paused = [
        {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "method XYZ"}},
    ]
    rec = _Recorder([
        {"json": {"stop_reason": "pause_turn", "content": paused, "container": {"id": "container_1"}}},
        {"json": {"stop_reason": "end_turn", "content": [
            {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [
                {"type": "web_search_result", "url": "https://example.org/xyz", "title": "XYZ paper"},
                {"type": "web_search_result", "url": "https://example.org/other", "title": "Other"},
            ]},
            {"type": "text", "text": "The paper reports 94.8% [p. 1]. "},
            {"type": "text", "text": "XYZ reports 91%.", "citations": [
                {"type": "web_search_result_location", "url": "https://example.org/xyz", "title": "XYZ paper", "cited_text": "91%"},
            ]},
        ]}},
    ])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic", web=True)
    assert res["answer"] == "The paper reports 94.8% [p. 1]. XYZ reports 91%."
    assert res["sources"] == [{"url": "https://example.org/xyz", "title": "XYZ paper"}]  # cited pages only
    first, second = rec.calls[0]["json"], rec.calls[1]["json"]
    assert first["tools"] == [{"type": "web_search_20260318", "name": "web_search", "max_uses": helpers.WEB_MAX_SEARCHES}]
    # The paused turn goes back unchanged, as an assistant message, with its container.
    assert second["messages"][-1] == {"role": "assistant", "content": paused}
    assert second["container"] == "container_1"
    assert second["tools"] == first["tools"]


def test_anthropic_web_without_citations_lists_the_pages_searched(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"stop_reason": "end_turn", "content": [
        {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
            {"type": "web_search_result", "url": "https://example.org/one", "title": "One"},
        ]},
        {"type": "text", "text": "Answer."},
    ]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    assert _ask("anthropic", web=True)["sources"] == [{"url": "https://example.org/one", "title": "One"}]


def test_anthropic_web_that_stays_paused_is_an_error(keys: Any, monkeypatch: Any) -> None:
    paused = {"json": {"stop_reason": "pause_turn", "content": [{"type": "server_tool_use", "id": "s", "name": "web_search", "input": {}}]}}
    rec = _Recorder([paused] * (helpers.MAX_PAUSE_RESUMES + 1))
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("anthropic", web=True)
    assert res["mode"] == "handoff" and "pause_turn" in res["error"]
    assert len(rec.calls) == helpers.MAX_PAUSE_RESUMES + 1


def test_gemini_web_uses_google_search_and_returns_grounding_pages(keys: Any, monkeypatch: Any) -> None:
    rec = _Recorder([{"json": {"candidates": [{
        "content": {"parts": [{"text": "XYZ reports 91%."}]},
        "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://example.org/xyz", "title": "example.org"}}]},
    }]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    res = _ask("gemini:gemini-4-neon", web=True)
    assert rec.calls[0]["json"]["tools"] == [{"google_search": {}}]
    assert res["sources"] == [{"url": "https://example.org/xyz", "title": "example.org"}]


def test_paper_ask_with_web_changes_the_instructions_and_returns_sources(
    client: Any, make_paper: Any, keys: Any, monkeypatch: Any
) -> None:
    slug = make_paper(title="Web Ask Study", summary="A short summary.")["slug"]
    reply = {"json": {"candidates": [{
        "content": {"parts": [{"text": "From the notes [p. 1]; XYZ is newer (web: example.org)."}]},
        "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://example.org/xyz", "title": "XYZ"}}]},
    }]}}
    rec = _Recorder([reply, {"json": {"candidates": [{"content": {"parts": [{"text": "From the notes."}]}}]}}])
    monkeypatch.setattr(httpx, "AsyncClient", rec.factory())
    body = {"question": "How does it compare to XYZ?", "notes_only": True, "provider": "gemini"}
    r = client.post(f"/api/papers/{slug}/ask", json={**body, "web": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["web"] is True and data["sources"] == [{"url": "https://example.org/xyz", "title": "XYZ"}]
    sys_text = rec.calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "Search the web only" in sys_text and "strictly" not in sys_text
    assert rec.calls[0]["json"]["tools"] == [{"google_search": {}}]

    r = client.post(f"/api/papers/{slug}/ask", json=body)  # Web off: paper only, as before
    data = r.json()
    assert data["web"] is False and data["sources"] == []
    assert "tools" not in rec.calls[1]["json"]
    assert "strictly" in rec.calls[1]["json"]["systemInstruction"]["parts"][0]["text"]
