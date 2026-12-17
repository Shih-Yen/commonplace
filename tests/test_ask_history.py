"""The reader's Ask history: answers kept with the paper, Pin, Discard, New chat and Undo."""
from __future__ import annotations

from typing import Any

import pytest

from backend.api import main
from backend.db.embeddings import paper_embed_text


@pytest.fixture
def fake_model(monkeypatch: Any) -> dict[str, Any]:
    """Answers each question with the next canned reply, and records what was sent."""
    calls: list[dict[str, Any]] = []
    replies: list[dict[str, Any]] = []

    async def _synth(question: str, context: str, **kwargs: Any) -> dict[str, Any]:
        calls.append({"question": question, **kwargs})
        reply = replies.pop(0) if replies else {}
        return {
            "mode": "synthesized",
            "provider": "openai (gpt-6.1-terra)",
            "answer": reply.get("answer", f"Answer to {question} [p. 1]"),
            "compaction": reply.get("compaction"),
            "compacted": bool(reply.get("compaction")),
            "history_used": len(kwargs.get("history") or []),
            "history_dropped": 0,
            "sources": [],
        }

    monkeypatch.setattr(main, "synthesize_answer_optional", _synth)
    return {"calls": calls, "replies": replies}


def _ask(client: Any, slug: str, question: str) -> dict[str, Any]:
    r = client.post(f"/api/papers/{slug}/ask", json={"question": question, "notes_only": True})
    assert r.status_code == 200, r.text
    return r.json()


def _history(client: Any, slug: str) -> dict[str, Any]:
    r = client.get(f"/api/papers/{slug}/ask/history")
    assert r.status_code == 200, r.text
    return r.json()


def _patch(client: Any, slug: str, ex_id: int, **body: Any) -> dict[str, Any]:
    r = client.patch(f"/api/papers/{slug}/ask/history/{ex_id}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _fts_hits(db: Any, word: str) -> list[str]:
    return [r[0] for r in db.execute("SELECT slug FROM papers_fts WHERE papers_fts MATCH ?", (word,)).fetchall()]


def test_each_answer_is_kept_with_the_paper_and_comes_back(client: Any, make_paper: Any, fake_model: Any) -> None:
    slug = make_paper(title="Kept Conversation Study")["slug"]
    fake_model["replies"].extend([{}, {"compaction": {"provider": "openai", "model": "m", "item": {}, "covered": 1}}])
    first = _ask(client, slug, "What is the method?")
    assert first["exchange"]["question"] == "What is the method?" and first["exchange"]["id"]
    _ask(client, slug, "And the results?")

    h = _history(client, slug)
    assert [e["question"] for e in h["chat"]] == ["What is the method?", "And the results?"]
    assert h["chat"][0]["included_pages"] == [] and h["chat"][0]["provider"].startswith("openai")
    assert h["compaction"] == {"provider": "openai", "model": "m", "item": {}, "covered": 1}
    assert h["pinned"] == []


def test_handoff_is_not_kept(client: Any, make_paper: Any, fake_model: Any) -> None:
    slug = make_paper(title="Handoff Not Kept Study")["slug"]
    r = client.post(f"/api/papers/{slug}/ask", json={"question": "Q?", "notes_only": True, "mode": "handoff"})
    assert r.status_code == 200 and r.json().get("exchange") is None
    assert _history(client, slug)["chat"] == []


def test_discard_drops_a_compaction_that_covered_it_and_undo_brings_the_qa_back(
    client: Any, make_paper: Any, fake_model: Any
) -> None:
    slug = make_paper(title="Discard Compaction Study")["slug"]
    state = lambda n: {"provider": "openai", "model": "m", "item": {"type": "compaction"}, "covered": n}  # noqa: E731
    fake_model["replies"].extend([{}, {"compaction": state(1)}, {"compaction": state(2)}])
    ids = [_ask(client, slug, q)["exchange"]["id"] for q in ("One?", "Two?", "Three?")]

    # The latest Q&A was not inside any summary: the one before it still holds a valid state.
    h = _patch(client, slug, ids[2], discarded=True)
    assert [e["id"] for e in h["chat"]] == ids[:2] and h["compaction"]["covered"] == 1
    h = _patch(client, slug, ids[2], discarded=False)
    assert [e["id"] for e in h["chat"]] == ids and h["compaction"]["covered"] == 2

    # The first Q&A was compacted into both summaries: both go, so it cannot come back through them.
    h = _patch(client, slug, ids[0], discarded=True)
    assert [e["id"] for e in h["chat"]] == ids[1:] and h["compaction"] is None


def test_a_pinned_qa_outlives_new_chat_shows_on_the_paper_and_is_searchable(
    client: Any, make_paper: Any, fake_model: Any, db: Any
) -> None:
    slug = make_paper(title="Pinned Answer Study")["slug"]
    fake_model["replies"].extend([{"answer": "The zorblatt estimator [p. 2]."}, {"answer": "Unpinned quuxly answer."}])
    keep = _ask(client, slug, "Which estimator?")["exchange"]["id"]
    _ask(client, slug, "Anything else?")
    assert _fts_hits(db, "zorblatt") == []

    h = _patch(client, slug, keep, pinned=True)
    assert h["chat"][0]["is_pinned"] is True
    assert _fts_hits(db, "zorblatt") == [slug]  # pinned Q&As are searched with the notes
    assert _fts_hits(db, "quuxly") == []  # unpinned ones are not

    r = client.post(f"/api/papers/{slug}/ask/new-chat")
    assert r.status_code == 200
    h = r.json()
    assert h["chat"] == [] and [e["id"] for e in h["pinned"]] == [keep]
    assert len(h["undo"]["cleared"]) == 1 and h["undo"]["kept"] == [keep]

    paper = client.get(f"/api/papers/{slug}").json()
    assert [q["question"] for q in paper["pinned_qa"]] == ["Which estimator?"]

    # The next question starts a new conversation; the pinned Q&A stays out of it.
    _ask(client, slug, "Fresh question?")
    h = _history(client, slug)
    assert [e["question"] for e in h["chat"]] == ["Fresh question?"] and len(h["pinned"]) == 1


def test_unpinning_outside_the_chat_discards_it_until_undo(client: Any, make_paper: Any, fake_model: Any, db: Any) -> None:
    slug = make_paper(title="Unpin Outside Chat Study")["slug"]
    fake_model["replies"].append({"answer": "The flimwidget result."})
    ex = _ask(client, slug, "Result?")["exchange"]["id"]
    _patch(client, slug, ex, pinned=True)
    client.post(f"/api/papers/{slug}/ask/new-chat")

    h = _patch(client, slug, ex, pinned=False)
    assert h["pinned"] == [] and h["chat"] == []
    assert _fts_hits(db, "flimwidget") == []
    h = _patch(client, slug, ex, pinned=True, discarded=False)  # Undo
    assert [e["id"] for e in h["pinned"]] == [ex]
    assert _fts_hits(db, "flimwidget") == [slug]


def test_new_chat_undo_and_purge(client: Any, make_paper: Any, fake_model: Any, db: Any) -> None:
    slug = make_paper(title="New Chat Undo Study")["slug"]
    ids = [_ask(client, slug, q)["exchange"]["id"] for q in ("A?", "B?")]
    undo = client.post(f"/api/papers/{slug}/ask/new-chat").json()["undo"]
    h = client.post(f"/api/papers/{slug}/ask/new-chat/undo", json=undo).json()
    assert [e["id"] for e in h["chat"]] == ids

    client.post(f"/api/papers/{slug}/ask/new-chat")
    pid = db.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()[0]
    count = lambda: db.execute("SELECT COUNT(*) FROM paper_ask_exchanges WHERE paper_id = ?", (pid,)).fetchone()[0]  # noqa: E731
    _history(client, slug)  # still within Undo: kept (another window may still offer it)
    assert count() == 2
    db.execute("UPDATE paper_ask_exchanges SET discarded_at = datetime('now', '-1 hour') WHERE paper_id = ?", (pid,))
    db.commit()
    _history(client, slug)  # past its Undo: deleted
    assert count() == 0


def test_undo_new_chat_does_nothing_after_a_new_question(client: Any, make_paper: Any, fake_model: Any) -> None:
    slug = make_paper(title="Late Undo Study")["slug"]
    _ask(client, slug, "Old?")
    undo = client.post(f"/api/papers/{slug}/ask/new-chat").json()["undo"]
    _ask(client, slug, "New?")
    h = client.post(f"/api/papers/{slug}/ask/new-chat/undo", json=undo).json()
    assert [e["question"] for e in h["chat"]] == ["New?"]


def test_other_papers_qas_cannot_be_changed(client: Any, make_paper: Any, fake_model: Any) -> None:
    a = make_paper(title="Paper A Ask")["slug"]
    b = make_paper(title="Paper B Ask")["slug"]
    ex = _ask(client, a, "Q?")["exchange"]["id"]
    r = client.patch(f"/api/papers/{b}/ask/history/{ex}", json={"discarded": True})
    assert r.status_code == 404
    assert len(_history(client, a)["chat"]) == 1


def test_deleting_a_paper_deletes_its_qas(client: Any, make_paper: Any, fake_model: Any, db: Any) -> None:
    slug = make_paper(title="Deleted Paper Ask")["slug"]
    pid = db.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()[0]
    _ask(client, slug, "Q?")
    assert client.delete(f"/api/papers/{slug}", params={"confirm": slug}).status_code == 200
    assert db.execute("SELECT COUNT(*) FROM paper_ask_exchanges WHERE paper_id = ?", (pid,)).fetchone()[0] == 0


def test_embedding_text_gains_pinned_questions_only_when_there_are_some(make_paper: Any, db: Any) -> None:
    slug = make_paper(title="Embedding Text Study")["slug"]
    row = db.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone()
    plain = paper_embed_text(row)
    assert paper_embed_text(row, []) == plain == paper_embed_text(row, None)  # no re-embedding without pins
    assert "Pinned questions: Which estimator?" in paper_embed_text(row, ["Which estimator?"])
