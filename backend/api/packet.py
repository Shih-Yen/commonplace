"""Synthesis packet: one Markdown block for drafting a manuscript or grant from a set of papers.

For each paper: its citekey (the same one the BibTeX export gives for the same selection), takeaway,
lemma, key claims, limitations, plan implication, your notes and your PDF highlights. Built from
whatever Search & Library shows (a collection, research plan, topic, search or advanced search),
a survey, or one paper (`GET /api/export/packet`).
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from typing import Any

from backend.api.helpers import _make_cite_key, _parse_author_list, export_bibtex

MAX_PACKET_PAPERS = 300
_NOTE_CHARS = 1500
_QUOTE_CHARS = 320
_HIGHLIGHTS_PER_PAPER = 15


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_WIKI = re.compile(r"\[\[([^\]|\\]+)(?:\\?\|([^\]]*))?\]\]")


def _prose(text: str | None) -> str:
    """Field text for the packet: no embedded figures (older summaries start with one), and
    `[[slug|label]]` links as plain text, since they mean nothing outside the app."""
    t = _IMAGE.sub(" ", text or "")
    t = _WIKI.sub(lambda m: (m.group(2) or m.group(1)).strip(), t)
    return _clean(t)


def _trim(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _short_authors(authors: str) -> str:
    names = [f"{giv} {fam}".strip() if giv else fam for giv, fam in _parse_author_list(authors or "")]
    if not names:
        return ""
    if len(names) <= 3:
        return ", ".join(names)
    return f"{', '.join(names[:3])} et al."


def _link(p: sqlite3.Row) -> str:
    if p["doi"]:
        return f"https://doi.org/{p['doi']}"
    if p["arxiv_id"]:
        return f"https://arxiv.org/abs/{p['arxiv_id']}"
    return p["url"] or ""


def _highlights(conn: sqlite3.Connection, paper_id: int) -> list[str]:
    out: list[str] = []
    rows = conn.execute(
        "SELECT label, annotations_json FROM paper_pdfs WHERE paper_id = ? AND annotations_json NOT IN ('', '[]') "
        "ORDER BY is_primary DESC, id ASC",
        (paper_id,),
    ).fetchall()
    for r in rows:
        try:
            anns = json.loads(r["annotations_json"] or "[]")
        except (TypeError, ValueError):
            continue
        for a in anns if isinstance(anns, list) else []:
            if not isinstance(a, dict):
                continue
            quote = _clean(a.get("quote"))
            note = _clean(a.get("note"))
            if not quote and not note:
                continue
            if len(quote) > _QUOTE_CHARS:
                quote = quote[: _QUOTE_CHARS - 1].rstrip() + "…"
            where = f"p. {a['page']}" if a.get("page") else ""
            if len(rows) > 1 and r["label"]:
                where = f"{r['label']}, {where}" if where else r["label"]
            line = f"“{quote}”" if quote else ""
            if note:
                line = f"{line} — {note}" if line else f"Note: {note}"
            out.append(f"{where}: {line}" if where else line)
            if len(out) >= _HIGHLIGHTS_PER_PAPER:
                return out
    return out


def build_packet(
    conn: sqlite3.Connection,
    papers: list[sqlite3.Row],
    *,
    scope_label: str,
    total_matching: int | None = None,
    include_bibtex: bool = False,
) -> str:
    """Markdown for these papers, in the order given (the BibTeX export's order, so citekeys match)."""
    used: set[str] = set()
    keyed = [(p, _make_cite_key(p, used)) for p in papers]
    n = len(papers)
    head = [f"# Synthesis packet — {scope_label}", ""]
    count = f"{n} paper{'' if n == 1 else 's'}"
    if total_matching and total_matching > n:
        count = f"First {n} of {total_matching} papers (oldest first)"
    head.append(
        f"{count} · {date.today().isoformat()} · from Commonplace. Citekeys match the BibTeX export of the same "
        "selection: write `[@key]` for Pandoc / Quarto or `\\cite{key}` for LaTeX."
    )
    head.append("")
    if not papers:
        return "\n".join(head + ["_No papers match this selection._", ""])

    head += ["## At a glance", ""]
    for p, key in keyed:
        year = (p["pub_date"] or "")[:4]
        venue = ", ".join(x for x in (_clean(p["venue"]), year) if x)
        gist = _prose(p["key_takeaway"]) or _trim(_prose(p["summary"]) or _prose(p["abstract"]), 220)
        line = f"- [@{key}] **{_clean(p['title'])}**" + (f" ({venue})" if venue else "")
        head.append(f"{line} — {gist}" if gist else line)
    head += ["", "## Papers", ""]

    body: list[str] = []
    for i, (p, key) in enumerate(keyed, start=1):
        body.append(f"### {i}. {_clean(p['title'])} [@{key}]")
        meta = [x for x in (_short_authors(p["authors"]), _clean(p["venue"]), (p["pub_date"] or "")[:4]) if x]
        link = _link(p)
        if meta or link:
            body.append(" · ".join(meta + ([link] if link else [])))
        body.append("")
        deep = p["deep_read_status"] == "complete"
        fields = [
            ("Takeaway", p["key_takeaway"]),
            ("Lemma", p["lemma"]),
        ]
        for label, value in fields:
            if _prose(value):
                body.append(f"- **{label}:** {_prose(value)}")
        try:
            claims = [c for c in json.loads(p["key_claims_json"] or "[]") if isinstance(c, str) and c.strip()]
        except (TypeError, ValueError):
            claims = []
        if claims:
            body.append("- **Key claims:**")
            body.extend(f"  - {_prose(c)}" for c in claims[:6])
        for label, value in (("Limitations", p["limitations"]), ("Plan implication", p["plan_implication"])):
            if _prose(value):
                body.append(f"- **{label}:** {_prose(value)}")
        if not deep and not _prose(p["key_takeaway"]):
            abstract = _trim(_prose(p["summary"]) or _prose(p["abstract"]), 700)
            if abstract:
                body.append(f"- **Abstract (no deep read yet):** {abstract}")
        notes = (p["user_notes"] or "").strip()
        if notes:
            if len(notes) > _NOTE_CHARS:
                notes = notes[: _NOTE_CHARS - 1].rstrip() + "…"
            body.append("- **Your notes:**")
            body.extend(f"  > {ln}" if ln.strip() else "  >" for ln in notes.splitlines())
        hl = _highlights(conn, int(p["id"]))
        if hl:
            body.append("- **PDF highlights:**")
            body.extend(f"  - {h}" for h in hl)
        body.append("")

    out = head + body
    if include_bibtex:
        out += ["## BibTeX", "", "```bibtex", export_bibtex(papers).rstrip(), "```", ""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip() + "\n"
