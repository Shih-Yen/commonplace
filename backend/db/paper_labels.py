"""A paper's topics and plans, as changed from the paper page.

The same rule as concepts (backend/db/paper_concepts.py): a topic or plan the user removed from a
paper is remembered, and agent writes (saves, the vault import, automatic topic matching) do not
link it to that paper again. The user adding it back clears that.
"""

from __future__ import annotations

import sqlite3
from typing import Any


def link_paper_topic(
    conn: sqlite3.Connection,
    paper_id: int,
    topic_id: int,
    *,
    primary: bool = False,
    score: float = 1.0,
    source: str = "agent",
) -> bool:
    """Link a topic to a paper. An agent link is refused (False) when the user removed that topic."""
    if source == "user":
        conn.execute("DELETE FROM paper_topic_removals WHERE paper_id = ? AND topic_id = ?", (paper_id, topic_id))
    elif conn.execute(
        "SELECT 1 FROM paper_topic_removals WHERE paper_id = ? AND topic_id = ?", (paper_id, topic_id)
    ).fetchone():
        return False
    conn.execute(
        "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, ?, ?)",
        (paper_id, topic_id, 1 if primary else 0, score),
    )
    return True


def unlink_paper_topic(conn: sqlite3.Connection, paper_id: int, topic_id: int) -> bool:
    """Remove a topic from a paper and remember it. A removed primary topic passes to the next best."""
    row = conn.execute(
        "SELECT is_primary FROM paper_topics WHERE paper_id = ? AND topic_id = ?", (paper_id, topic_id)
    ).fetchone()
    conn.execute("DELETE FROM paper_topics WHERE paper_id = ? AND topic_id = ?", (paper_id, topic_id))
    conn.execute(
        "INSERT OR REPLACE INTO paper_topic_removals (paper_id, topic_id) VALUES (?, ?)", (paper_id, topic_id)
    )
    if row and row[0]:
        conn.execute(
            """
            UPDATE paper_topics SET is_primary = 1
            WHERE paper_id = ? AND topic_id = (
                SELECT topic_id FROM paper_topics WHERE paper_id = ? ORDER BY score DESC, rowid ASC LIMIT 1
            )
            """,
            (paper_id, paper_id),
        )
    return row is not None


def link_paper_plan(
    conn: sqlite3.Connection, paper_id: int, plan_id: int, note: str = "", *, source: str = "agent"
) -> bool:
    """Link a plan to a paper. An agent link is refused (False) when the user removed that plan."""
    if source == "user":
        conn.execute("DELETE FROM paper_plan_removals WHERE paper_id = ? AND plan_id = ?", (paper_id, plan_id))
    elif conn.execute(
        "SELECT 1 FROM paper_plan_removals WHERE paper_id = ? AND plan_id = ?", (paper_id, plan_id)
    ).fetchone():
        return False
    conn.execute(
        "INSERT OR IGNORE INTO paper_plans (paper_id, plan_id, relevance_note) VALUES (?, ?, ?)",
        (paper_id, plan_id, note or ""),
    )
    return True


def unlink_paper_plan(conn: sqlite3.Connection, paper_id: int, plan_id: int) -> bool:
    cur = conn.execute("DELETE FROM paper_plans WHERE paper_id = ? AND plan_id = ?", (paper_id, plan_id))
    conn.execute("INSERT OR REPLACE INTO paper_plan_removals (paper_id, plan_id) VALUES (?, ?)", (paper_id, plan_id))
    return cur.rowcount > 0


def paper_topics(conn: sqlite3.Connection, paper_id: int) -> list[dict[str, Any]]:
    """The paper's topics, primary first."""
    return [
        dict(r)
        for r in conn.execute(
            """
            SELECT t.slug, t.name, t.color, COALESCE(t.description, '') AS description, pt.is_primary
            FROM paper_topics pt JOIN topics t ON t.id = pt.topic_id
            WHERE pt.paper_id = ? ORDER BY pt.is_primary DESC, t.sort_order ASC, t.id ASC
            """,
            (paper_id,),
        )
    ]


def paper_plans(conn: sqlite3.Connection, paper_id: int) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            """
            SELECT rp.slug, rp.name, rp.color, COALESCE(rp.description, '') AS description, pp.relevance_note
            FROM paper_plans pp JOIN research_plans rp ON rp.id = pp.plan_id
            WHERE pp.paper_id = ? ORDER BY rp.id ASC
            """,
            (paper_id,),
        )
    ]


def add_topic_to_paper(conn: sqlite3.Connection, paper_id: int, topic_slug: str) -> None:
    """The user's add. The paper's first topic becomes its primary one. LookupError: unknown topic."""
    row = conn.execute("SELECT id FROM topics WHERE slug = ?", (topic_slug,)).fetchone()
    if not row:
        raise LookupError("Topic not found")
    has_topics = conn.execute("SELECT 1 FROM paper_topics WHERE paper_id = ?", (paper_id,)).fetchone()
    link_paper_topic(conn, paper_id, row[0], primary=not has_topics, source="user")
    conn.commit()


def remove_topic_from_paper(conn: sqlite3.Connection, paper_id: int, topic_slug: str) -> bool:
    row = conn.execute("SELECT id FROM topics WHERE slug = ?", (topic_slug,)).fetchone()
    if not row:
        raise LookupError("Topic not found")
    removed = unlink_paper_topic(conn, paper_id, row[0])
    conn.commit()
    return removed


def add_plan_to_paper(conn: sqlite3.Connection, paper_id: int, plan_slug: str) -> None:
    row = conn.execute("SELECT id FROM research_plans WHERE slug = ?", (plan_slug,)).fetchone()
    if not row:
        raise LookupError("Plan not found")
    link_paper_plan(conn, paper_id, row[0], source="user")
    conn.commit()


def remove_plan_from_paper(conn: sqlite3.Connection, paper_id: int, plan_slug: str) -> bool:
    row = conn.execute("SELECT id FROM research_plans WHERE slug = ?", (plan_slug,)).fetchone()
    if not row:
        raise LookupError("Plan not found")
    removed = unlink_paper_plan(conn, paper_id, row[0])
    conn.commit()
    return removed
