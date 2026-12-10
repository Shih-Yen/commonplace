"""Retraction check for the papers you rely on: starred, linked to a research plan, or in a
collection (e.g. "Cite in Grant"). Uses OpenAlex `is_retracted` (sourced from Retraction Watch /
Crossref), looked up in batches by DOI. Only papers with a DOI can be checked.

papers.retraction_status: '' (never checked, or OpenAlex has no record), 'ok', 'retracted';
papers.retraction_checked_at: when it was last looked up.
"""
from __future__ import annotations

import sqlite3
import urllib.parse
from typing import Any, Callable

OPENALEX_WORKS = "https://api.openalex.org/works"
BATCH = 40

KEY_SCOPE_SQL = """
    (p.is_starred = 1
     OR EXISTS (SELECT 1 FROM paper_plans pp WHERE pp.paper_id = p.id)
     OR EXISTS (SELECT 1 FROM paper_collections pc WHERE pc.paper_id = p.id))
"""


def _norm_doi(doi: str) -> str:
    d = (doi or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d


def papers_in_scope(conn: sqlite3.Connection, scope: str = "key", limit: int | None = None) -> list[sqlite3.Row]:
    """Papers to check, never-checked first, then the longest since their last check."""
    where = "p.doi != '' AND COALESCE(p.is_archived, 0) = 0"
    if scope != "all":
        where += f" AND {KEY_SCOPE_SQL}"
    sql = f"""
        SELECT p.id, p.slug, p.title, p.doi, p.retraction_status
        FROM papers p WHERE {where}
        ORDER BY (p.retraction_checked_at != '') ASC, p.retraction_checked_at ASC, p.id ASC
    """
    if limit:
        sql += f" LIMIT {int(limit)}"
    return conn.execute(sql).fetchall()


def check_retractions(
    conn: sqlite3.Connection,
    scope: str = "key",
    limit: int | None = None,
    fetch: Callable[[str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Look up papers in OpenAlex and record their retraction status. Returns counts and the
    papers found retracted (newly_retracted = not marked retracted before this run)."""
    mailto = ""
    if fetch is None:
        from backend.ingest.sources import OA_MAILTO, _http_get_json

        fetch, mailto = _http_get_json, OA_MAILTO

    rows = papers_in_scope(conn, scope, limit)
    by_doi: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        d = _norm_doi(r["doi"])
        # OpenAlex's filter syntax uses '|' and ',' as separators; such DOIs can't be batched.
        if d and "|" not in d and "," not in d:
            by_doi.setdefault(d, []).append(r)

    dois = list(by_doi)
    checked = not_found = failed_batches = 0
    retracted: list[dict[str, Any]] = []
    newly: list[dict[str, Any]] = []
    for i in range(0, len(dois), BATCH):
        chunk = dois[i : i + BATCH]
        params = {"filter": "doi:" + "|".join(chunk), "select": "doi,is_retracted", "per-page": "50"}
        if mailto:
            params["mailto"] = mailto
        data = fetch(f"{OPENALEX_WORKS}?{urllib.parse.urlencode(params)}")
        if data is None:
            failed_batches += 1
            continue
        found = {_norm_doi(w.get("doi") or ""): bool(w.get("is_retracted")) for w in data.get("results") or []}
        for d in chunk:
            for r in by_doi[d]:
                if d in found:
                    status = "retracted" if found[d] else "ok"
                    conn.execute(
                        "UPDATE papers SET retraction_status = ?, retraction_checked_at = datetime('now') WHERE id = ?",
                        (status, r["id"]),
                    )
                    checked += 1
                    if status == "retracted":
                        item = {"slug": r["slug"], "title": r["title"], "doi": r["doi"]}
                        retracted.append(item)
                        if r["retraction_status"] != "retracted":
                            newly.append(item)
                else:
                    conn.execute(
                        "UPDATE papers SET retraction_checked_at = datetime('now') WHERE id = ?", (r["id"],)
                    )
                    not_found += 1
        conn.commit()
    return {
        "ok": failed_batches == 0,
        "scope": scope,
        "in_scope": len(rows),
        "checked": checked,
        "not_found": not_found,
        "failed_batches": failed_batches,
        "retracted": retracted,
        "newly_retracted": newly,
    }
