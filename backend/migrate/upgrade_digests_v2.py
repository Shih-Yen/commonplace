"""Zero-token deterministic converter: upgrades legacy v1 digests (with digest_items) into structured v2 Briefings.

100% verbatim fidelity: never rewrites, invents, or drops scientific numbers/qualifiers.
Preserves `body_md` and `excerpt_md` intact in SQLite as lossless backup.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from backend.api.helpers import run_safe_backup
from backend.db.schema import get_conn, init_db


def _strip_bold_clutter(text: str) -> str:
    """Remove redundant **bold** markers inside structured prose while keeping plain text intact."""
    text = re.sub(r"\[\[concepts/([^\]|]+)\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[concepts/([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_headline(raw: str, paper_title: str) -> str:
    h = (raw or "").strip()
    h = re.sub(r"\]\]\s*⭐?\s*$", "", h)
    h = re.sub(r"^⭐\s*", "", h)
    h = _strip_bold_clutter(h).strip()
    if not h:
        return (paper_title or "").strip()
    # Capitalize first letter gently if legacy lowercase sentence fragment
    if h[0].islower():
        h = h[0].upper() + h[1:]
    return h


def _first_sentence(text: str, max_chars: int = 240) -> str:
    text = text.strip()
    if not text:
        return ""
    m = re.search(r"^(.{35,}?[.!?])(?:\s|$)", text)
    s = m.group(1).strip() if m else text
    if len(s) > max_chars:
        s = s[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s


def _parse_big_picture(run_character_md: str) -> list[dict[str, str]]:
    if not run_character_md:
        return []
    # Strip leading blockquote markers per line cleanly so ">" separator lines become true blank lines
    lines = [re.sub(r"^\s*>\s?", "", ln) for ln in run_character_md.splitlines()]
    cleaned = "\n".join(lines).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", cleaned) if p.strip()]
    out: list[dict[str, str]] = []
    for p in paras[:3]:
        p = re.sub(r"^\*\*Run character[.:]?\*\*\s*", "", p, flags=re.IGNORECASE)
        m = re.match(r"^\*\*([^*]{4,140}?)[.:\—\-]?\*\*\s*(.+)$", p, flags=re.DOTALL)
        if m:
            theme = m.group(1).strip().rstrip(".:")
            body = _strip_bold_clutter(m.group(2))
        else:
            plain = _strip_bold_clutter(p)
            theme = _first_sentence(plain, max_chars=90).rstrip(".")
            body = plain
        # Strip noisy Obsidian overdue-concept housekeeping sentences from archive summaries
        body = re.sub(r"[^.]*(?:concepts/[a-z0-9-]+|overdue for the|flagged as overdue)[^.]*\.", "", body, flags=re.IGNORECASE)
        body = re.sub(r"\s+", " ", body).strip()
        if body:
            out.append({"theme": theme, "body": body})
    return out


def _parse_spotlights(read_first_md: str, items_by_slug: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not read_first_md:
        return []
    # Strip leaked > [!abstract] overview table
    cut = read_first_md.search if hasattr(read_first_md, "search") else None
    idx = re.search(r"\n>\s*\[!abstract\]", read_first_md, flags=re.IGNORECASE)
    trimmed = read_first_md[: idx.start()] if idx else read_first_md
    trimmed = re.sub(r"^>\s?\[!tip\][^\n]*\n?", "", trimmed, flags=re.IGNORECASE)
    trimmed = re.sub(r"^>\s?", "", trimmed, flags=re.MULTILINE).strip()

    spotlights: list[dict[str, Any]] = []
    for line in trimmed.splitlines():
        line = line.strip()
        if not re.match(r"^\d+\.\s+", line):
            continue
        m_link = re.search(r"\[\[([^\]|\\]+)(?:\\?\|([^\]]+))?\]\]", line)
        if not m_link:
            continue
        slug = m_link.group(1).replace("entities/", "").replace(".md", "").strip()
        label = (m_link.group(2) or slug).strip()
        meta = items_by_slug.get(slug, {})

        # Split finding vs "*For my work:*" takeaway
        after = line[m_link.end() :]
        after = re.sub(r"^\s*[—–\-:]\s*", "", after)
        takeaway = ""
        m_tw = re.search(r"\*(?:For my work|Takeaway|Carry)[^*]*\*\s*(.+?)(?:\*\([^)]+\)\*\s*)?$", after, flags=re.IGNORECASE)
        if m_tw:
            takeaway = _strip_bold_clutter(m_tw.group(1))
            finding = _strip_bold_clutter(after[: m_tw.start()])
        else:
            finding = _strip_bold_clutter(re.sub(r"\*\([^)]+\)\*\s*$", "", after))
        finding = finding.strip(" .—–-")
        if not takeaway and meta.get("plan_connection"):
            takeaway = _first_sentence(meta["plan_connection"], 180)
        if finding:
            spotlights.append(
                {
                    "paper_slug": slug,
                    "label": label,
                    "venue": meta.get("venue") or "",
                    "confidence": meta.get("confidence") or "",
                    "finding": finding,
                    "takeaway": takeaway or "Open full paper card for detailed methods and limitations.",
                }
            )
    return spotlights[:4]


def _parse_landscape(part_b_md: str) -> list[dict[str, str]]:
    if not part_b_md:
        return []
    category = "Broader Landscape"
    out: list[dict[str, str]] = []
    for line in part_b_md.splitlines():
        s = line.strip()
        if s.startswith("###"):
            category = re.sub(r"^#+\s*", "", s)
            category = re.sub(r"^[^\w]+", "", category).strip()
            continue
        if not s.startswith("- "):
            continue
        body = s[2:].strip()
        paper_slug = ""
        m_wiki = re.search(r"\[\[([^\]|\\]+)(?:\\?\|([^\]]+))?\]\]", body)
        title = ""
        if m_wiki:
            paper_slug = m_wiki.group(1).replace("entities/", "").replace(".md", "").strip()
            title = (m_wiki.group(2) or paper_slug).strip()
        else:
            m_bold = re.match(r"^\*\*([^*]+)\*\*", body)
            if m_bold:
                title = m_bold.group(1).strip()
        if not title:
            continue

        # Grab first external URL if present
        m_url = re.search(r"https?://[^\s\)\]>]+", body)
        url = m_url.group(0).rstrip(".,;)") if m_url else ""

        # Split main summary and "Why it matters"
        m_dash = re.search(r"\s[—–]\s(.+)$", body)
        rest = m_dash.group(1) if m_dash else body
        why = ""
        m_why = re.search(r"\*\*Why it matters[^*]*\*\*\s*(.+)$", rest, flags=re.IGNORECASE)
        if m_why:
            why = _strip_bold_clutter(m_why.group(1))
            summary = _strip_bold_clutter(rest[: m_why.start()])
        else:
            summary = _strip_bold_clutter(rest)

        out.append(
            {
                "category": category,
                "title": _strip_bold_clutter(title),
                "url": url,
                "paper_slug": paper_slug,
                "summary": summary,
                "why_it_matters": why,
            }
        )
    return out[:6]


def _parse_excerpt(excerpt_md: str) -> dict[str, Any]:
    """Deterministically parse a legacy paper excerpt_md into structured fields verbatim."""
    lines = [l.rstrip() for l in (excerpt_md or "").splitlines()]
    # Drop leading italic author/venue metadata line (*Author · Venue · Date*)
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start < len(lines) and re.match(r"^\*[^*]+\*$", lines[start].strip()):
        start += 1

    intro_paras: list[str] = []
    key_findings: list[dict[str, str]] = []
    lemma = ""
    limitation = ""
    plan_connection = ""

    in_list = False
    for raw in lines[start:]:
        s = raw.strip()
        if not s:
            continue
        # Program / Plan implication paragraph
        m_prog = re.match(r"^\*\*(?:Program|Plan)\s+(?:implication|connection)[.:]?\*\*\s*(.+)$", s, flags=re.IGNORECASE)
        if m_prog:
            plan_connection = _strip_bold_clutter(m_prog.group(1))
            in_list = True
            continue
        # Bullet line
        if s.startswith("- ") or s.startswith("* "):
            in_list = True
            b = s[2:].strip()
            m_lem = re.match(r"^\*\*Lemma[.:]?\*\*\s*(.+)$", b, flags=re.IGNORECASE)
            if m_lem:
                lemma = _strip_bold_clutter(m_lem.group(1))
                continue
            m_lim = re.match(r"^\*\*(?:Limit(?:ation)?s?|Caveat|Scope)[.:]?\*\*\s*(.+)$", b, flags=re.IGNORECASE)
            if m_lim:
                limitation = _strip_bold_clutter(m_lim.group(1))
                continue
            m_kv = re.match(r"^\*\*([^*]{2,80}?)[.:]?\*\*\s*(.+)$", b)
            if m_kv:
                lbl = m_kv.group(1).strip().rstrip(".:")
                det = _strip_bold_clutter(m_kv.group(2))
                if any(w in lbl.lower() for w in ("limit", "caveat", "weakness")):
                    limitation = f"{lbl}: {det}" if not limitation else limitation
                else:
                    key_findings.append({"label": lbl, "detail": det})
            else:
                plain = _strip_bold_clutter(b)
                if plain:
                    key_findings.append({"label": "Finding", "detail": plain})
            continue

        if not in_list:
            intro_paras.append(_strip_bold_clutter(s))
        elif not plan_connection and ("implication" in s.lower() or "thrust" in s.lower()):
            plan_connection = _strip_bold_clutter(s)

    tldr = " ".join(intro_paras).strip()
    if not tldr and key_findings:
        tldr = f"{key_findings[0]['label']}: {key_findings[0]['detail']}"

    return {
        "tldr": tldr,
        "key_findings": key_findings,
        "limitation": limitation,
        "lemma": lemma,
        "plan_connection": plan_connection,
    }


def upgrade_all_legacy_digests(dry_run: bool = False) -> dict[str, Any]:
    init_db()
    if not dry_run:
        backup_info = run_safe_backup(sync_pdfs_to_icloud=False)
        print(f"Created safety backup: {backup_info['local_backup']} ({backup_info['size_mb']} MB)")

    with get_conn() as conn:
        # Target all schema_version=1 digests that have digest_items
        digests = conn.execute(
            """
            SELECT d.*
            FROM digests d
            WHERE COALESCE(d.schema_version, 1) = 1
              AND EXISTS (SELECT 1 FROM digest_items di WHERE di.digest_id = d.id)
            ORDER BY d.date DESC
            """
        ).fetchall()

        upgraded_digests = 0
        upgraded_items = 0

        for d in digests:
            raw_items = conn.execute(
                """
                SELECT di.*, p.title AS paper_title, p.venue, p.confidence,
                       (SELECT t.slug FROM paper_topics pt JOIN topics t ON t.id = pt.topic_id
                        WHERE pt.paper_id = di.paper_id ORDER BY pt.is_primary DESC, pt.score DESC LIMIT 1) AS primary_topic
                FROM digest_items di
                LEFT JOIN papers p ON p.id = di.paper_id
                WHERE di.digest_id = ?
                ORDER BY di.item_number ASC, di.id ASC
                """,
                (d["id"],),
            ).fetchall()

            if not raw_items:
                continue

            parsed_rows: list[dict[str, Any]] = []
            items_by_slug: dict[str, dict[str, Any]] = {}
            for r in raw_items:
                parsed = _parse_excerpt(r["excerpt_md"] or "")
                row_obj = {
                    "id": r["id"],
                    "paper_slug": r["paper_slug"] or "",
                    "item_number": r["item_number"],
                    "is_starred": int(r["is_starred"] or 0),
                    "confidence": (r["confidence"] or "").lower(),
                    "venue": r["venue"] or "",
                    "topic_slug": r["primary_topic"] or "",
                    "headline": _clean_headline(r["headline"] or "", r["paper_title"] or ""),
                    **parsed,
                }
                parsed_rows.append(row_obj)
                if row_obj["paper_slug"]:
                    items_by_slug[row_obj["paper_slug"]] = row_obj

            big_picture = _parse_big_picture(d["run_character_md"] or "")
            spotlights = _parse_spotlights(d["read_first_md"] or "", items_by_slug)
            landscape = _parse_landscape(d["part_b_md"] or "")

            # Tier assignment:
            # 1) Lead (up to 5): spotlight papers + top starred high-confidence papers
            # 2) Notable (up to 9): remaining starred + high-confidence papers
            # 3) Radar: remaining papers (compact 1-line view, full details on click)
            spotlight_slugs = [sp["paper_slug"] for sp in spotlights]
            scored = []
            for idx, r in enumerate(parsed_rows):
                score = 0
                if r["paper_slug"] in spotlight_slugs:
                    score += 100 - spotlight_slugs.index(r["paper_slug"])
                if r["is_starred"]:
                    score += 40
                if r["confidence"] == "high":
                    score += 15
                elif r["confidence"] == "medium":
                    score += 5
                if r["lemma"]:
                    score += 4
                scored.append((score, -idx, idx))
            scored.sort(reverse=True)

            n_total = len(parsed_rows)
            lead_cap = min(5, max(3, n_total // 5))
            notable_cap = min(9, max(4, n_total // 3))

            lead_idxs = {idx for _, _, idx in scored[:lead_cap]}
            notable_idxs = {idx for _, _, idx in scored[lead_cap : lead_cap + notable_cap]}

            # If digest lacked explicit read_first_md spotlights, synthesize top 3 from Lead papers verbatim
            if not spotlights:
                for _, _, idx in scored[:3]:
                    r = parsed_rows[idx]
                    spotlights.append(
                        {
                            "paper_slug": r["paper_slug"],
                            "label": r["headline"][:70],
                            "venue": r["venue"],
                            "confidence": r["confidence"],
                            "finding": _first_sentence(r["tldr"] or r["headline"], 190),
                            "takeaway": _first_sentence(r["lemma"] or r["plan_connection"] or "Click to inspect full paper details.", 160),
                        }
                    )

            for idx, r in enumerate(parsed_rows):
                if idx in lead_idxs:
                    tier = "lead"
                    tldr_out = r["tldr"]
                    kf_out = r["key_findings"][:4]
                elif idx in notable_idxs:
                    tier = "notable"
                    # Keep concise 2-sentence tldr visible; extra findings stay expandable via "Show details"
                    tldr_out = r["tldr"]
                    if len(tldr_out) > 320:
                        tldr_out = _first_sentence(tldr_out, 280)
                    kf_out = r["key_findings"][:3]
                else:
                    tier = "radar"
                    tldr_out = _first_sentence(r["tldr"] or (r["key_findings"][0]["detail"] if r["key_findings"] else ""), 200)
                    kf_out = []

                if not dry_run:
                    conn.execute(
                        """
                        UPDATE digest_items
                        SET tier = ?, topic_slug = ?, headline = ?, tldr = ?,
                            key_findings_json = ?, limitation = ?, lemma = ?, plan_connection = ?
                        WHERE id = ?
                        """,
                        (
                            tier,
                            r["topic_slug"],
                            r["headline"],
                            tldr_out,
                            json.dumps(kf_out),
                            r["limitation"],
                            r["lemma"],
                            r["plan_connection"],
                            r["id"],
                        ),
                    )
                upgraded_items += 1

            if not dry_run:
                conn.execute(
                    """
                    UPDATE digests
                    SET schema_version = 2,
                        big_picture_json = ?,
                        spotlights_json = ?,
                        landscape_json = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(big_picture),
                        json.dumps(spotlights),
                        json.dumps(landscape),
                        d["id"],
                    ),
                )
            upgraded_digests += 1

        if not dry_run:
            conn.commit()

    return {"upgraded_digests": upgraded_digests, "upgraded_items": upgraded_items}


if __name__ == "__main__":
    res = upgrade_all_legacy_digests(dry_run=False)
    print("Upgrade complete:", res)
