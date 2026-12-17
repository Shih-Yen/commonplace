"""The reader's Ask history: each answered question is kept with its paper until discarded.

* The current conversation (`in_chat = 1`) is what follow-ups send; it comes back when the reader
  is opened again.
* **Pin** keeps a Q&A through New chat. Pinned Q&As show on the paper page and are indexed with
  the paper's notes (`sync_paper_fts`, `embed_single_paper`).
* **Discard** marks a row (`is_discarded = 1`) so Undo can bring it back; a discarded row is
  deleted when a history is loaded after its Undo has passed (`PURGE_AFTER_S`).
* OpenAI's compaction state is stored on the exchange whose answer returned it; the latest
  exchange of the conversation holds the state the next question sends back.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

# Undo is offered for a few seconds; discarded rows are deleted once well past that.
PURGE_AFTER_S = 120

# Answer details kept with each exchange, as the Ask panel shows them.
META_KEYS = (
    "provider",
    "web",
    "sources",
    "included_pages",
    "unverifiable_pages",
    "compacted",
    "history_dropped",
    "pdf_id",
    "scope",
)


def _row(r: sqlite3.Row) -> dict[str, Any]:
    meta = json.loads(r["meta_json"] or "{}")
    out = {k: meta.get(k) for k in META_KEYS}
    out.update(
        {
            "id": r["id"],
            "question": r["question"],
            "answer": r["answer"],
            "is_pinned": bool(r["is_pinned"]),
            "in_chat": bool(r["in_chat"]),
            "created_at": r["created_at"],
        }
    )
    out["sources"] = out.get("sources") or []
    out["included_pages"] = out.get("included_pages") or []
    out["unverifiable_pages"] = out.get("unverifiable_pages") or []
    return out


def save_exchange(
    conn: sqlite3.Connection,
    paper_id: int,
    question: str,
    answer: str,
    meta: dict[str, Any],
    compaction: dict[str, Any] | None,
) -> dict[str, Any]:
    cur = conn.execute(
        """
        INSERT INTO paper_ask_exchanges (paper_id, question, answer, meta_json, compaction_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            paper_id,
            question,
            answer,
            json.dumps({k: meta.get(k) for k in META_KEYS}),
            json.dumps(compaction) if compaction else "",
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM paper_ask_exchanges WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(row)


def _chat_rows(conn: sqlite3.Connection, paper_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM paper_ask_exchanges WHERE paper_id = ? AND in_chat = 1 AND is_discarded = 0 ORDER BY id",
        (paper_id,),
    ).fetchall()


def history(conn: sqlite3.Connection, paper_id: int) -> dict[str, Any]:
    """The current conversation (oldest first), pinned Q&As from earlier chats (newest first), and
    the compaction state the next question sends back."""
    chat = _chat_rows(conn, paper_id)
    pinned = conn.execute(
        """
        SELECT * FROM paper_ask_exchanges
        WHERE paper_id = ? AND in_chat = 0 AND is_pinned = 1 AND is_discarded = 0
        ORDER BY id DESC
        """,
        (paper_id,),
    ).fetchall()
    compaction = None
    if chat and chat[-1]["compaction_json"]:
        try:
            compaction = json.loads(chat[-1]["compaction_json"])
        except ValueError:
            compaction = None
    return {"chat": [_row(r) for r in chat], "pinned": [_row(r) for r in pinned], "compaction": compaction}


def purge_discarded(conn: sqlite3.Connection, older_than_s: int = PURGE_AFTER_S) -> int:
    n = conn.execute(
        "DELETE FROM paper_ask_exchanges WHERE is_discarded = 1 AND (discarded_at IS NULL OR discarded_at <= datetime('now', ?))",
        (f"-{int(older_than_s)} seconds",),
    ).rowcount
    conn.commit()
    return n


def get_exchange(conn: sqlite3.Connection, paper_id: int, exchange_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM paper_ask_exchanges WHERE id = ? AND paper_id = ?", (exchange_id, paper_id)
    ).fetchone()


def _drop_compaction_covering(conn: sqlite3.Connection, paper_id: int, position: int) -> None:
    """A discarded exchange at `position` in the conversation must not come back inside a
    compacted summary: clear every saved state that covered it."""
    for r in _chat_rows(conn, paper_id):
        if not r["compaction_json"]:
            continue
        try:
            covered = int(json.loads(r["compaction_json"]).get("covered") or 0)
        except (ValueError, AttributeError, TypeError):
            covered = 1 << 30
        if covered > position:
            conn.execute("UPDATE paper_ask_exchanges SET compaction_json = '' WHERE id = ?", (r["id"],))


def update_exchange(
    conn: sqlite3.Connection,
    paper_id: int,
    exchange_id: int,
    *,
    pinned: bool | None = None,
    discarded: bool | None = None,
) -> bool:
    """Pin, unpin, discard or restore one exchange. Returns False when it does not exist."""
    row = get_exchange(conn, paper_id, exchange_id)
    if not row:
        return False
    is_pinned = bool(row["is_pinned"]) if pinned is None else pinned
    is_discarded = bool(row["is_discarded"]) if discarded is None else discarded
    # Outside the conversation a Q&A is kept only while pinned: unpinning it there discards it.
    if not row["in_chat"] and not is_pinned:
        is_discarded = True
    if is_discarded and not row["is_discarded"] and row["in_chat"]:
        ids = [r["id"] for r in _chat_rows(conn, paper_id)]
        if exchange_id in ids:
            _drop_compaction_covering(conn, paper_id, ids.index(exchange_id))
    conn.execute(
        """
        UPDATE paper_ask_exchanges
        SET is_pinned = ?, is_discarded = ?,
            discarded_at = CASE WHEN ? THEN COALESCE(discarded_at, datetime('now')) ELSE NULL END
        WHERE id = ?
        """,
        (int(is_pinned), int(is_discarded), int(is_discarded), exchange_id),
    )
    conn.commit()
    return True


def new_chat(conn: sqlite3.Connection, paper_id: int) -> dict[str, list[int]]:
    """Start over: unpinned exchanges are discarded, pinned ones leave the conversation.
    Returns both lists of ids for Undo."""
    rows = _chat_rows(conn, paper_id)
    cleared = [r["id"] for r in rows if not r["is_pinned"]]
    kept = [r["id"] for r in rows if r["is_pinned"]]
    if cleared:
        conn.execute(
            f"UPDATE paper_ask_exchanges SET is_discarded = 1, discarded_at = datetime('now') WHERE id IN ({','.join('?' * len(cleared))})",
            cleared,
        )
    if kept:
        conn.execute(f"UPDATE paper_ask_exchanges SET in_chat = 0 WHERE id IN ({','.join('?' * len(kept))})", kept)
    conn.commit()
    return {"cleared": cleared, "kept": kept}


def undo_new_chat(conn: sqlite3.Connection, paper_id: int, cleared: list[int], kept: list[int]) -> None:
    """Bring a conversation back after New chat, as long as no new question was asked since."""
    if _chat_rows(conn, paper_id):
        return
    if cleared:
        conn.execute(
            f"UPDATE paper_ask_exchanges SET is_discarded = 0, discarded_at = NULL WHERE paper_id = ? AND id IN ({','.join('?' * len(cleared))})",
            (paper_id, *cleared),
        )
    if kept:
        conn.execute(
            f"UPDATE paper_ask_exchanges SET in_chat = 1 WHERE paper_id = ? AND is_pinned = 1 AND id IN ({','.join('?' * len(kept))})",
            (paper_id, *kept),
        )
    conn.commit()


def pinned_qa(conn: sqlite3.Connection, paper_id: int) -> list[dict[str, Any]]:
    """Every pinned Q&A of a paper, newest first (for the paper page)."""
    try:
        rows = conn.execute(
            "SELECT * FROM paper_ask_exchanges WHERE paper_id = ? AND is_pinned = 1 AND is_discarded = 0 ORDER BY id DESC",
            (paper_id,),
        ).fetchall()
    except sqlite3.OperationalError:  # a database that predates Ask history
        return []
    return [_row(r) for r in rows]
