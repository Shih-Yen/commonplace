"""FastAPI backend for Commonplace."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

# Ensure Mozilla PDF.js ES modules (.mjs), Fluent locales (.ftl), and WASM serve with strict MIME types across Edge/Chrome/Safari
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("text/plain", ".ftl")

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.api.helpers import (
    export_bibtex,
    export_csl_json,
    export_ris,
    extract_pdf_annotations,
    file_sha256,
    format_bibtex,
    get_ask_provider_status,
    pdf_download_filename,
    run_safe_backup,
    synthesize_answer_optional,
)
from backend.api.security import LocalOnlyMiddleware
from backend.api.routes_ext import router as ext_router
from backend.config import DB_PATH, IMAGES_DIR, PDF_DIR, ROOT_DIR
from backend.db.advanced_search import FIELD_LABELS as ADV_FIELD_LABELS
from backend.db.advanced_search import MAX_ROWS as ADV_MAX_ROWS
from backend.db.advanced_search import AdvancedQueryError
from backend.db.advanced_search import describe_advanced, parse_advanced
from backend.api.packet import MAX_PACKET_PAPERS, build_packet
from backend.ingest.primers import (
    PrimerConfigError,
    PrimerError,
    cancel_primer_queue,
    get_primer,
    primer_prompt,
    primer_status,
    queue_primer,
    seed_primer_from_signal,
    synthesize_primer,
)
from backend.db.concepts import (
    merge_concepts,
    refresh_concept_counts_and_tiers,
    resolve_concept,
    write_overview,
)
from backend.ingest.concept_upkeep import overview_status, run_hygiene, upkeep_status
from backend.db.embeddings import embed_single_concept, embed_single_paper, embed_single_survey, embed_single_topic
from backend.db.schema import get_conn, init_db, sync_concept_fts, sync_paper_fts, sync_survey_fts
from backend.db import ask_history
from backend.db.search import search_concepts, search_papers
from backend.db.paper_concepts import add_concept_to_paper, concept_options, paper_concepts, unlink_paper_concept
from backend.db.paper_labels import (
    add_plan_to_paper,
    add_topic_to_paper,
    link_paper_topic,
    paper_plans,
    paper_topics,
    remove_plan_from_paper,
    remove_topic_from_paper,
)
from backend.ingest.external_search import search_external_literature
from backend.ingest.import_prep import load_tracked_researchers, prepare_import_item
from backend.ingest.lab_discovery import (
    add_researcher_by_name,
    detect_lab_pivots,
    discover_and_store_topic_labs,
    fetch_researcher_recent_works,
)
from backend.ingest.page_meta import sanitize_source_url
from backend.ingest.pdf_identify import identify_pdf
from backend.ingest.provenance import classify_venue_tier
from backend.ingest.writer import _extract_cited_paper_slugs, save_survey, upsert_papers_batch
from backend.migrate.import_vault import export_yaml_configs
from backend.pdf.catalog import list_paper_figures, sync_pdf_figures
from backend.pdf.key_figures import public_state as key_figures_state
from backend.pdf.key_figures import refresh_key_figures, set_user_key_figures
from backend.pdf.page_text import ensure_pdf_page_text, estimate_tokens, find_unverifiable_pages
from backend.pdf.references import sync_pdf_references

load_dotenv(ROOT_DIR / ".env")

app = FastAPI(title="Commonplace", version="1.2.0")
# Order matters: Starlette wraps each added middleware around the previous ones, so
# LocalOnlyMiddleware (Host/Origin guard, backend/api/security.py) is added first and
# CORSMiddleware stays outermost; 403s from the guard still carry CORS headers.
app.add_middleware(LocalOnlyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8765", "http://127.0.0.1:8765"],
    allow_origin_regex=r"^(chrome-extension|safari-web-extension|moz-extension)://.*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PDF_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/pdfs", StaticFiles(directory=str(PDF_DIR)), name="pdfs")


@app.on_event("startup")
def _startup() -> None:
    conn = init_db()
    conn.close()


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Identify which checkout and database this server instance is using."""
    return {
        "app": app.title,
        "version": app.version,
        "db_path": str(Path(DB_PATH).resolve()),
        "root_dir": str(Path(ROOT_DIR).resolve()),
        "pid": os.getpid(),
    }


# ---- Request Schemas ----
class PaperUpdate(BaseModel):
    is_read: bool | None = None
    is_starred: bool | None = None
    user_feedback: int | None = None
    deep_read_status: str | None = None
    deferred_reason: str | None = None
    user_notes: str | None = None
    confidence: str | None = None
    confidence_reason: str | None = None
    topic_slugs: list[str] | None = None
    plan_slugs: list[str] | None = None
    collection_slugs: list[str] | None = None
    is_archived: bool | None = None


class DigestUpdate(BaseModel):
    is_read: bool


class ConceptUpdate(BaseModel):
    canonical_name: str | None = None
    aliases: list[str] | None = None
    tier: str | None = None
    overview: str | None = None
    open_questions: str | None = None
    user_notes: str | None = None
    is_hidden: bool | None = None  # hide everywhere, keep the links (backend/db/paper_concepts.py)


class PaperConceptAdd(BaseModel):
    concept_slug: str = ""  # an existing concept
    name: str = ""  # or a name: an exact name/alias reuses that concept, otherwise a new one is made


class PaperTopicAdd(BaseModel):
    topic_slug: str


class PaperPlanAdd(BaseModel):
    plan_slug: str


class ConceptResolveReq(BaseModel):
    name: str
    description: str = ""
    top_k: int = 5


class MergeReq(BaseModel):
    source_id: int
    target_id: int


class DismissReq(BaseModel):
    suggestion_id: int


class TopicCreate(BaseModel):
    slug: str | None = None
    name: str
    tier: str = "active"
    description: str = ""
    scope_guards: str = ""
    seed_queries: list[str] = []
    color: str = "#2563eb"


class TopicUpdate(BaseModel):
    name: str | None = None
    tier: str | None = None
    description: str | None = None
    scope_guards: str | None = None
    seed_queries: list[str] | None = None
    color: str | None = None
    is_active: bool | None = None
    is_archived: bool | None = None


class TopicBackfillReq(BaseModel):
    paper_ids: list[int] | None = None
    min_similarity: float = 0.74
    max_papers: int = 100


class PlanCreate(BaseModel):
    slug: str | None = None
    name: str
    description: str = ""
    color: str = "#6366f1"


class PlanUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    color: str | None = None
    is_active: bool | None = None


class CollectionCreate(BaseModel):
    slug: str | None = None
    name: str
    description: str = ""
    color: str = "#10b981"


class CollectionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    color: str | None = None
    is_hidden: bool | None = None  # hidden from the paper page's Collections row


_COLLECTION_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_collection_name(name: str) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise HTTPException(400, "A collection needs a name.")
    if len(cleaned) > 80:
        raise HTTPException(400, "Collection names are limited to 80 characters.")
    return cleaned


def _check_collection_color(color: str) -> str:
    if not _COLLECTION_COLOR_RE.match(color or ""):
        raise HTTPException(400, "Color must look like #3b82f6.")
    return color.lower()


def _collection_name_taken(conn: sqlite3.Connection, name: str, except_id: int | None = None) -> bool:
    row = conn.execute(
        "SELECT id FROM collections WHERE lower(name) = lower(?) AND id IS NOT ?", (name, except_id)
    ).fetchone()
    return row is not None


class SourceCreate(BaseModel):
    name: str
    kind: str = "journal"
    category: str = ""
    url: str = ""
    openalex_id: str = ""
    notes: str = ""
    is_active: bool = True


class SourceUpdate(BaseModel):
    name: str | None = None
    category: str | None = None
    url: str | None = None
    openalex_id: str | None = None
    notes: str | None = None
    is_active: bool | None = None


class ProposalUpdate(BaseModel):
    status: str  # pending | watch | approved | rejected
    notes: str | None = None
    create_topic: bool = False
    topic_tier: str = "active"


class SurveyCreate(BaseModel):
    slug: str | None = None
    title: str
    date: str = ""
    question: str = ""
    category: str = "Synthesis"
    survey_method: str = "manual"
    body_md: str = ""
    user_notes: str = ""
    is_pinned: bool = False
    status: str = "living"
    paper_slugs: list[str] = []


class SurveyUpdate(BaseModel):
    title: str | None = None
    category: str | None = None
    question: str | None = None
    status: str | None = None
    is_pinned: bool | None = None
    user_notes: str | None = None
    body_md: str | None = None
    paper_slugs: list[str] | None = None


class InboxCreate(BaseModel):
    url: str = ""
    title: str = ""
    notes: str = ""
    source: str = "manual"


class AskReq(BaseModel):
    question: str
    filters: dict[str, Any] = {}
    top_k: int = 12
    provider: str = "auto"


class ExternalSearchReq(BaseModel):
    query: str
    sources: list[str] = ["openalex", "arxiv", "pubmed"]
    sort: str = "relevance"  # relevance | cited | newest
    window: str = "any"      # any | 3y | 1y | 90d
    limit: int = 25


class ExternalImportReq(BaseModel):
    items: list[dict[str, Any]]
    topic_slug: str | None = None
    queue_deep_read: bool = False
    star: bool = False


def _slugify(text: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-"))[:70]


# ---- Stats & Facets ----
@app.get("/api/stats")
def get_stats() -> dict[str, Any]:
    conn = get_conn()
    try:
        papers_total = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
        papers_unread = conn.execute("SELECT COUNT(*) FROM papers WHERE is_read = 0").fetchone()[0]
        papers_starred = conn.execute("SELECT COUNT(*) FROM papers WHERE is_starred = 1").fetchone()[0]
        deep_complete = conn.execute("SELECT COUNT(*) FROM papers WHERE deep_read_status = 'complete'").fetchone()[0]
        deep_pending = conn.execute(
            "SELECT COUNT(*) FROM papers WHERE deep_read_status = 'pending' AND COALESCE(is_archived, 0) = 0"
        ).fetchone()[0]
        deep_deferred = conn.execute(
            "SELECT COUNT(*) FROM papers WHERE deep_read_status = 'deferred' AND COALESCE(is_archived, 0) = 0"
        ).fetchone()[0]
        pdfs_count = conn.execute("SELECT COUNT(*) FROM papers WHERE pdf_path != ''").fetchone()[0]
        concept_tiers = dict(conn.execute("SELECT tier, COUNT(*) FROM concepts GROUP BY tier").fetchall())
        merge_pending = conn.execute("SELECT COUNT(*) FROM concept_merge_suggestions WHERE status = 'pending'").fetchone()[0]
        digests_total = conn.execute("SELECT COUNT(*) FROM digests").fetchone()[0]
        digests_unread = conn.execute("SELECT COUNT(*) FROM digests WHERE is_read = 0").fetchone()[0]
        surveys_total = conn.execute("SELECT COUNT(*) FROM surveys").fetchone()[0]
        proposals_pending = conn.execute("SELECT COUNT(*) FROM topic_proposals WHERE status IN ('pending', 'watch')").fetchone()[0]
        inbox_pending = conn.execute("SELECT COUNT(*) FROM inbox_items WHERE status = 'pending'").fetchone()[0]
        last_run = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "papers_total": papers_total,
            "papers_unread": papers_unread,
            "papers_starred": papers_starred,
            "deep_complete": deep_complete,
            "deep_pending": deep_pending,
            "deep_deferred": deep_deferred,
            "pdfs_count": pdfs_count,
            "concepts_hub": concept_tiers.get("hub", 0),
            "concepts_minor": concept_tiers.get("minor", 0),
            "concepts_archive": concept_tiers.get("archive", 0),
            "merge_suggestions_pending": merge_pending,
            "digests_total": digests_total,
            "digests_unread": digests_unread,
            "surveys_total": surveys_total,
            "proposals_pending": proposals_pending,
            "inbox_pending": inbox_pending,
            "last_run": dict(last_run) if last_run else None,
        }
    finally:
        conn.close()


@app.get("/api/facets")
def get_facets() -> dict[str, Any]:
    conn = get_conn()
    try:
        topics = [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.slug, t.name, t.tier, t.color, t.is_active, COUNT(pt.paper_id) AS paper_count
                FROM topics t LEFT JOIN paper_topics pt ON pt.topic_id = t.id
                WHERE COALESCE(t.is_archived, 0) = 0
                GROUP BY t.id ORDER BY t.sort_order ASC, t.id ASC
                """
            ).fetchall()
        ]
        plans = [
            dict(r)
            for r in conn.execute(
                """
                SELECT rp.slug, rp.name, rp.color, rp.is_active, COUNT(pp.paper_id) AS paper_count
                FROM research_plans rp LEFT JOIN paper_plans pp ON pp.plan_id = rp.id
                GROUP BY rp.id ORDER BY rp.id ASC
                """
            ).fetchall()
        ]
        collections = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.slug, c.name, c.color, COALESCE(c.is_hidden, 0) AS is_hidden, COUNT(pc.paper_id) AS paper_count
                FROM collections c LEFT JOIN paper_collections pc ON pc.collection_id = c.id
                GROUP BY c.id ORDER BY c.id ASC
                """
            ).fetchall()
        ]
        modalities: dict[str, int] = {}
        datasets: dict[str, int] = {}
        for r in conn.execute("SELECT modality, datasets_json FROM papers").fetchall():
            for m in [x.strip() for x in (r["modality"] or "").split(",") if x.strip()]:
                modalities[m] = modalities.get(m, 0) + 1
            for d in json.loads(r["datasets_json"] or "[]"):
                datasets[d] = datasets.get(d, 0) + 1

        venues = [
            {"name": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT venue, COUNT(*) AS c FROM papers WHERE venue != '' GROUP BY venue ORDER BY c DESC LIMIT 35"
            ).fetchall()
        ]
        sources = [
            {"name": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT source_channel, COUNT(*) AS c FROM papers GROUP BY source_channel ORDER BY c DESC"
            ).fetchall()
        ]
        years = [
            {"year": r[0], "count": r[1]}
            for r in conn.execute(
                "SELECT substr(pub_date, 1, 4) AS y, COUNT(*) AS c FROM papers WHERE length(pub_date) >= 4 GROUP BY y ORDER BY y DESC LIMIT 12"
            ).fetchall()
        ]
        return {
            "topics": topics,
            "plans": plans,
            "collections": collections,
            "modalities": [{"name": k, "count": v} for k, v in sorted(modalities.items(), key=lambda x: -x[1])],
            "datasets": [{"name": k, "count": v} for k, v in sorted(datasets.items(), key=lambda x: -x[1])[:25]],
            "venues": venues,
            "sources": sources,
            "years": years,
        }
    finally:
        conn.close()


# ---- Digests ----
@app.get("/api/digests")
def list_digests(limit: int = 200, offset: int = 0) -> dict[str, Any]:
    conn = get_conn()
    try:
        total = conn.execute("SELECT COUNT(*) FROM digests").fetchone()[0]
        rows = conn.execute(
            "SELECT id, slug, date, title, covers, is_read, schema_version, counts_line, paper_count FROM digests ORDER BY date DESC, schema_version DESC, slug DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return {"total": total, "items": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/digests/{slug}")
def get_digest(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM digests WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Digest not found")
        d = dict(row)
        d["is_read"] = bool(d["is_read"])
        d["schema_version"] = int(d.get("schema_version") or 1)
        d["big_picture"] = json.loads(d.pop("big_picture_json", None) or "[]")
        d["spotlights"] = json.loads(d.pop("spotlights_json", None) or "[]")
        d["landscape"] = json.loads(d.pop("landscape_json", None) or "[]")
        raw_emerging = json.loads(d.pop("emerging_links_json", None) or "[]")

        # Hydrate proposal IDs for emerging links if they match topic_proposals
        emerging_links = []
        for el in raw_emerging:
            entry = dict(el) if isinstance(el, dict) else {"title": str(el)}
            if entry.get("proposal_slug"):
                pr = conn.execute(
                    "SELECT id, title, track, status FROM topic_proposals WHERE slug = ?",
                    (entry["proposal_slug"],),
                ).fetchone()
                if pr:
                    entry["proposal_id"] = pr["id"]
                    entry.setdefault("title", pr["title"])
                    entry.setdefault("track", pr["track"])
                    entry["status"] = pr["status"]
            emerging_links.append(entry)
        d["emerging_links"] = emerging_links

        # Topic & Plan lookup maps for native pills
        topic_map = {
            r["slug"]: {"slug": r["slug"], "name": r["name"], "color": r["color"]}
            for r in conn.execute("SELECT slug, name, color FROM topics").fetchall()
        }
        plan_map = {
            r["slug"]: {"slug": r["slug"], "name": r["name"], "color": r["color"]}
            for r in conn.execute("SELECT slug, name, color FROM research_plans").fetchall()
        }

        tracked_researchers_lower = {
            r[0].strip().lower()
            for r in conn.execute(
                """
                SELECT name FROM sources WHERE is_active = 1 AND kind = 'researcher'
                UNION
                SELECT r.name FROM researchers r
                JOIN topic_researchers tr ON tr.researcher_id = r.id
                WHERE tr.status = 'pinned' AND r.is_active = 1
                """
            ).fetchall()
            if r[0] and r[0].strip()
        }

        items = conn.execute(
            """
            SELECT di.*, p.title AS paper_title, p.authors, p.senior_author, p.senior_author_role, p.affiliation,
                   p.venue, p.pub_date, p.confidence,
                   p.confidence_reason, p.doi, p.arxiv_id, p.biorxiv_id, p.is_non_paper,
                   p.is_read AS paper_read, p.is_starred AS paper_starred, p.user_feedback,
                   p.deep_read_status, p.pdf_path, p.has_code, p.code_url, p.url, p.user_notes
            FROM digest_items di
            LEFT JOIN papers p ON p.id = di.paper_id
            WHERE di.digest_id = ?
            ORDER BY di.item_number ASC, di.id ASC
            """,
            (row["id"],),
        ).fetchall()
        hydrated_items = []
        by_slug_meta: dict[str, dict[str, Any]] = {}
        for r in items:
            it = dict(r)
            it["key_findings"] = json.loads(it.pop("key_findings_json", None) or "[]")
            tslug = it.get("topic_slug") or ""
            pslug = it.get("plan_slug") or ""
            it["topic_info"] = topic_map.get(tslug)
            it["plan_info"] = plan_map.get(pslug)
            senior = (it.get("senior_author") or "").strip()
            auth_blob = f"{senior} {it.get('authors') or ''}".lower()
            it["is_tracked_pi"] = bool(
                tracked_researchers_lower and any(tr in auth_blob for tr in tracked_researchers_lower)
            )
            vt = classify_venue_tier(
                venue=it.get("venue") or "",
                doi=it.get("doi") or "",
                arxiv_id=it.get("arxiv_id") or "",
                biorxiv_id=it.get("biorxiv_id") or "",
                is_non_paper=bool(it.get("is_non_paper")),
            )
            it["source_type"] = vt["source_type"]
            it["venue_tier"] = vt["venue_tier"]
            hydrated_items.append(it)
            if it.get("paper_slug"):
                by_slug_meta[it["paper_slug"]] = it
        d["items"] = hydrated_items

        # Hydrate spotlights with live confidence, confidence_reason, PI/Lab, and source_type/track
        hydrated_spotlights = []
        for sp in d["spotlights"]:
            entry = dict(sp)
            meta = by_slug_meta.get(entry.get("paper_slug") or "")
            if meta:
                entry["confidence"] = meta.get("confidence") or entry.get("confidence")
                entry["confidence_reason"] = meta.get("confidence_reason") or ""
                entry["source_type"] = meta.get("source_type")
                entry["venue_tier"] = meta.get("venue_tier")
                entry["paper_read"] = bool(meta.get("paper_read"))
                entry["authors"] = meta.get("authors") or ""
                entry["senior_author"] = meta.get("senior_author") or ""
                entry["senior_author_role"] = meta.get("senior_author_role") or ""
                entry["affiliation"] = meta.get("affiliation") or ""
                entry["is_tracked_pi"] = bool(meta.get("is_tracked_pi"))
                if not entry.get("venue"):
                    entry["venue"] = meta.get("venue") or ""
            else:
                vt = classify_venue_tier(venue=entry.get("venue") or "")
                entry["source_type"] = vt["source_type"]
                entry["venue_tier"] = vt["venue_tier"]
            if not entry.get("track"):
                entry["track"] = "peer_reviewed" if entry.get("source_type") == "peer_reviewed" else "preprint"
            hydrated_spotlights.append(entry)
        d["spotlights"] = hydrated_spotlights
        return d
    finally:
        conn.close()


@app.patch("/api/digests/{slug}")
def update_digest(slug: str, body: DigestUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        cur = conn.execute("UPDATE digests SET is_read = ? WHERE slug = ?", (1 if body.is_read else 0, slug))
        if cur.rowcount == 0:
            raise HTTPException(404, "Digest not found")
        conn.commit()
        return {"slug": slug, "is_read": body.is_read}
    finally:
        conn.close()


# ---- Papers & Search ----
def library_filters(
    topic: str | None = None,
    plan: str | None = None,
    concept: str | None = None,
    collection: str | None = None,
    confidence: str | None = None,
    modality: str | None = None,
    dataset: str | None = None,
    venue: str | None = None,
    source_channel: str | None = None,
    deep_read_status: str | None = None,
    is_read: bool | None = None,
    is_starred: bool | None = None,
    has_code: bool | None = None,
    has_pdf: bool | None = None,
    year_min: str | None = None,
    year_max: str | None = None,
    hide_downvoted: bool = True,
    archived: str = "hide",
    stale: str | None = None,
    retracted: bool | None = None,
    adv: str | None = None,
) -> dict[str, Any]:
    """The Search & Library filters, shared by the list, citation export and the synthesis packet,
    so an export always covers exactly what the Library shows. `adv` = advanced search rows (JSON)."""
    return {
        "topic": topic,
        "plan": plan,
        "concept": concept,
        "collection": collection,
        "confidence": confidence,
        "modality": modality,
        "dataset": dataset,
        "venue": venue,
        "source_channel": source_channel,
        "deep_read_status": deep_read_status,
        "is_read": is_read,
        "is_starred": is_starred,
        "has_code": has_code,
        "has_pdf": has_pdf,
        "year_min": year_min,
        "year_max": year_max,
        "hide_downvoted": hide_downvoted,
        "archived": archived,
        "stale": stale,
        "retracted": retracted,
        "adv": adv,
    }


@app.get("/api/papers")
def list_or_search_papers(
    q: str = "",
    mode: str = "hybrid",
    sort: str = "relevance",
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    filters: dict[str, Any] = Depends(library_filters),
) -> dict[str, Any]:
    conn = get_conn()
    try:
        return search_papers(conn, query=q, filters=filters, mode=mode, sort=sort, limit=limit, offset=offset)
    except AdvancedQueryError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@app.get("/api/advanced-search/fields")
def advanced_search_fields() -> dict[str, Any]:
    """Fields for the fielded (EndNote-style) advanced search."""
    return {
        "fields": [{"id": k, "label": v} for k, v in ADV_FIELD_LABELS.items()],
        "ops": ["and", "or", "not"],
        "max_rows": ADV_MAX_ROWS,
    }


@app.get("/api/papers/{slug}/deep-read-prompt")
def deep_read_prompt(slug: str) -> dict[str, Any]:
    """A `$0` prompt asking a desktop agent (Antigravity, Claude) to deep-read this paper now,
    with the same skill as the scheduled deep-read sweep, instead of waiting for the sweep."""
    conn = get_conn()
    try:
        p = conn.execute(
            "SELECT slug, title, doi, arxiv_id, url, pdf_path FROM papers WHERE slug = ?", (slug,)
        ).fetchone()
    finally:
        conn.close()
    if not p:
        raise HTTPException(404, "Paper not found")
    root = str(ROOT_DIR)
    ids = [f"- {name}: {p[col]}" for name, col in (("DOI", "doi"), ("arXiv", "arxiv_id"), ("URL", "url")) if p[col]]
    pdf_line = (
        f"- Local PDF: {root}/{p['pdf_path']}"
        if p["pdf_path"] and (ROOT_DIR / p["pdf_path"]).is_file()
        else "- No local PDF yet: use Step A to find the full text, and defer the paper if there is none."
    )
    lines = [
        "Deep-read one paper in my Commonplace library now.",
        "",
        f"Follow {root}/skills/deep-read-sweep/SKILL.md, Phase 2 (Steps A-D), for this paper only instead of the queue:",
        f"- slug: {p['slug']}",
        f"- title: {p['title']}",
        *ids,
        pdf_line,
        "",
        "Save it with:",
        f"{root}/rf save-deep-read --slug {p['slug']} --file /tmp/rf_dr/dr_{p['slug']}.json",
        "",
        "Never set is_read, and never write a deep read from the abstract alone.",
    ]
    return {"slug": p["slug"], "prompt": "\n".join(lines)}


@app.get("/api/papers/{slug}")
def get_paper(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Paper not found")
        pid = r["id"]
        topics = paper_topics(conn, pid)
        plans = paper_plans(conn, pid)
        collections = [
            dict(x)
            for x in conn.execute(
                "SELECT c.slug, c.name, c.color FROM paper_collections pc JOIN collections c ON c.id = pc.collection_id WHERE pc.paper_id = ?",
                (pid,),
            ).fetchall()
        ]
        concepts = paper_concepts(conn, pid)
        digests = [
            dict(x)
            for x in conn.execute(
                "SELECT d.slug, d.date, d.title, di.item_number, di.headline FROM digest_items di JOIN digests d ON d.id = di.digest_id WHERE di.paper_id = ? ORDER BY d.date DESC",
                (pid,),
            ).fetchall()
        ]
        # Ensure primary pdf_path is reflected in paper_pdfs
        if r["pdf_path"]:
            conn.execute(
                "INSERT OR IGNORE INTO paper_pdfs (paper_id, label, file_path, orig_filename, is_primary) VALUES (?, 'Main Paper', ?, ?, 1)",
                (pid, r["pdf_path"], Path(r["pdf_path"]).name),
            )
            conn.commit()
        pdf_rows = conn.execute(
            """
            SELECT id, label, file_path, orig_filename, size_bytes, is_primary, annotations_json, created_at,
                   content_sha256, last_page, last_position_json, last_opened_at
            FROM paper_pdfs
            WHERE paper_id = ?
            ORDER BY is_primary DESC, id ASC
            """,
            (pid,),
        ).fetchall()
        pdfs = []
        for pr in pdf_rows:
            pabs = ROOT_DIR / pr["file_path"]
            sz = pr["size_bytes"] or (pabs.stat().st_size if pabs.exists() else 0)
            anns = json.loads(pr["annotations_json"] or "[]")
            sha = pr["content_sha256"] or ""
            if not sha and pabs.is_file():
                # Lazy backfill for rows that predate the column, so the reader's
                # save-conflict check (409) works from the very first edit.
                sha = file_sha256(pabs)
                conn.execute("UPDATE paper_pdfs SET content_sha256 = ? WHERE id = ?", (sha, pr["id"]))
                conn.commit()
            try:
                last_position = json.loads(pr["last_position_json"] or "{}")
            except ValueError:
                last_position = {}
            pdfs.append(
                {
                    "id": pr["id"],
                    "label": pr["label"],
                    "file_path": pr["file_path"],
                    "orig_filename": pr["orig_filename"] or Path(pr["file_path"]).name,
                    "size_bytes": sz,
                    "is_primary": bool(pr["is_primary"]),
                    "annotations": anns,
                    "annotations_count": len(anns),
                    "exists": pabs.exists(),
                    "created_at": pr["created_at"],
                    "content_sha256": sha,
                    "last_page": pr["last_page"] or 0,
                    "last_position": last_position,
                    "last_opened_at": pr["last_opened_at"] or "",
                }
            )
        # Check whether this paper's senior/corresponding PI(s) are already pinned in any Topic's Key Labs
        pinned_pi_topics: list[dict[str, str]] = []
        sa_raw = (r["senior_author"] if "senior_author" in r.keys() else "") or ""
        sa_names = [x.strip().lower() for x in sa_raw.split(",") if x.strip()]
        if sa_names:
            ph = ",".join("?" for _ in sa_names)
            pinned_pi_topics = [
                {"slug": x["slug"], "name": x["name"], "researcher_id": x["researcher_id"], "researcher_name": x["researcher_name"]}
                for x in conn.execute(
                    f"""
                    SELECT DISTINCT t.slug, t.name, tr.researcher_id, res.name AS researcher_name
                    FROM topic_researchers tr
                    JOIN researchers res ON res.id = tr.researcher_id
                    JOIN topics t ON t.id = tr.topic_id
                    WHERE tr.status = 'pinned' AND lower(res.name) IN ({ph})
                    ORDER BY t.sort_order ASC, t.name ASC
                    """,
                    sa_names,
                ).fetchall()
            ]
        return {
            "id": r["id"],
            "slug": r["slug"],
            "title": r["title"],
            "authors": r["authors"],
            "senior_author": r["senior_author"] if "senior_author" in r.keys() else "",
            "senior_author_role": r["senior_author_role"] if "senior_author_role" in r.keys() else "",
            "affiliation": r["affiliation"] if "affiliation" in r.keys() else "",
            "pinned_pi_topics": pinned_pi_topics,
            "venue": r["venue"],
            "pub_date": r["pub_date"],
            "date_added": r["date_added"],
            "doi": r["doi"],
            "arxiv_id": r["arxiv_id"],
            "biorxiv_id": r["biorxiv_id"],
            "pmid": r["pmid"],
            "url": r["url"],
            "code_url": r["code_url"],
            "has_code": bool(r["has_code"]),
            "pdf_path": r["pdf_path"],
            "is_archived": bool(r["is_archived"]),
            "retraction_status": r["retraction_status"],
            "retraction_checked_at": r["retraction_checked_at"],
            "pdfs": pdfs,
            "pinned_qa": ask_history.pinned_qa(conn, pid),
            "figures": json.loads(r["figures_json"] or "[]"),
            "confidence": r["confidence"],
            "confidence_reason": r["confidence_reason"],
            **classify_venue_tier(
                venue=r["venue"] or "",
                doi=r["doi"] or "",
                arxiv_id=r["arxiv_id"] or "",
                biorxiv_id=r["biorxiv_id"] or "",
                is_non_paper=bool(r["is_non_paper"]),
            ),
            "abstract": r["abstract"],
            "summary": r["summary"],
            "key_claims": json.loads(r["key_claims_json"] or "[]"),
            "methods": r["methods"],
            "results": r["results"],
            "limitations": r["limitations"],
            "key_takeaway": r["key_takeaway"],
            "lemma": r["lemma"],
            "plan_implication": r["plan_implication"],
            "body_md": r["body_md"],
            "user_notes": r["user_notes"],
            "modality": r["modality"],
            "datasets": json.loads(r["datasets_json"] or "[]"),
            "tags": json.loads(r["tags_json"] or "[]"),
            "is_read": bool(r["is_read"]),
            "is_starred": bool(r["is_starred"]),
            "user_feedback": r["user_feedback"],
            "deep_read_status": r["deep_read_status"],
            "deep_read_date": r["deep_read_date"],
            "deferred_reason": r["deferred_reason"],
            "source_channel": r["source_channel"],
            "topics": topics,
            "plans": plans,
            "collections": collections,
            "concepts": concepts,
            "digests": digests,
            "bibtex": format_bibtex(r),
        }
    finally:
        conn.close()


@app.get("/api/papers/{slug}/bibtex", response_class=PlainTextResponse)
def get_paper_bibtex(slug: str) -> str:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Paper not found")
        return format_bibtex(r)
    finally:
        conn.close()


def _export_scope(
    conn: Any,
    *,
    slug: str | None,
    survey: str | None,
    q: str,
    mode: str,
    filters: dict[str, Any],
    limit: int,
) -> tuple[list[int], list[str]]:
    """Paper ids (oldest first, then slug) and file-name parts for an export: one paper, a survey,
    or whatever Search & Library shows for these filters (collection, plan, topic, advanced search …)."""
    fname_parts: list[str] = ["commonplace"]
    if slug:
        r = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Paper not found")
        return [int(r[0])], [slug]
    if survey:
        rows = conn.execute(
            """
            SELECT p.id FROM survey_papers sp
            JOIN surveys s ON s.id = sp.survey_id
            JOIN papers p ON p.id = sp.paper_id
            WHERE s.slug = ?
            ORDER BY p.pub_date ASC, p.slug ASC
            LIMIT ?
            """,
            (survey, limit),
        ).fetchall()
        return [int(r[0]) for r in rows], fname_parts + [f"survey-{survey}"]
    try:
        res = search_papers(conn, query=q, mode=mode, filters=filters, sort="newest", limit=limit, offset=0)
    except AdvancedQueryError as e:
        raise HTTPException(400, str(e))
    ids = [int(it["id"]) for it in res.get("items", []) if it.get("id")]
    if ids:
        ph = ",".join("?" for _ in ids)
        ids = [
            int(r[0])
            for r in conn.execute(
                f"SELECT p.id FROM papers p WHERE p.id IN ({ph}) ORDER BY p.pub_date ASC, p.slug ASC", ids
            ).fetchall()
        ]
    for key in ("collection", "plan", "topic", "concept"):
        if filters.get(key):
            fname_parts.append(str(filters[key]))
            break
    else:
        if filters.get("is_starred"):
            fname_parts.append("starred")
        elif q.strip() or filters.get("adv"):
            fname_parts.append("search")
        else:
            fname_parts.append("library")
    return ids, fname_parts


def _rows_by_ids(conn: Any, cols: str, ids: list[int]) -> list[Any]:
    if not ids:
        return []
    ph = ",".join("?" for _ in ids)
    by_id = {int(r["id"]): r for r in conn.execute(f"SELECT {cols} FROM papers p WHERE p.id IN ({ph})", ids)}
    return [by_id[i] for i in ids if i in by_id]


@app.get("/api/export/citations")
def export_citations(
    fmt: str = Query("bib", pattern="^(bib|ris|csljson)$"),
    slug: str | None = None,
    survey: str | None = None,
    q: str = "",
    mode: str = "hybrid",
    limit: int = Query(1000, ge=1, le=5000),
    filters: dict[str, Any] = Depends(library_filters),
) -> Response:
    """Export a scoped slice (single paper, collection, plan, topic, survey, or filtered library) as BibTeX, RIS, or CSL-JSON."""
    cols = "p.id, p.slug, p.title, p.authors, p.venue, p.pub_date, p.date_added, p.doi, p.arxiv_id, p.pmid, p.url, p.summary"
    conn = get_conn()
    try:
        ids, fname_parts = _export_scope(conn, slug=slug, survey=survey, q=q, mode=mode, filters=filters, limit=limit)
        rows = _rows_by_ids(conn, cols, ids)
    finally:
        conn.close()

    if fmt == "ris":
        body = export_ris(rows)
        media_type = "application/x-research-info-systems; charset=utf-8"
        ext = "ris"
    elif fmt == "csljson":
        body = export_csl_json(rows)
        media_type = "application/vnd.citationstyles.csl+json; charset=utf-8"
        ext = "json"
    else:
        body = export_bibtex(rows)
        media_type = "application/x-bibtex; charset=utf-8"
        ext = "bib"

    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", "-".join(fname_parts)).strip("-")[:80] or "commonplace-citations"
    return Response(
        content=body.encode("utf-8"),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_stem}.{ext}"',
            "X-Export-Count": str(len(rows)),
        },
    )


def _packet_scope_label(conn: Any, *, slug: str | None, survey: str | None, q: str, filters: dict[str, Any]) -> str:
    if slug:
        r = conn.execute("SELECT title FROM papers WHERE slug = ?", (slug,)).fetchone()
        return f"Paper: {r['title']}" if r else slug
    if survey:
        r = conn.execute("SELECT title FROM surveys WHERE slug = ?", (survey,)).fetchone()
        return f"Survey: {r['title']}" if r else f"Survey: {survey}"
    parts: list[str] = []
    for key, table, col, label in (
        ("collection", "collections", "name", "Collection"),
        ("plan", "research_plans", "name", "Research plan"),
        ("topic", "topics", "name", "Topic"),
        ("concept", "concepts", "canonical_name", "Concept"),
    ):
        if filters.get(key):
            r = conn.execute(f"SELECT {col} FROM {table} WHERE slug = ?", (filters[key],)).fetchone()
            parts.append(f"{label}: {r[0] if r else filters[key]}")
    if filters.get("adv"):
        try:
            parts.append(f"Advanced search: {describe_advanced(parse_advanced(filters['adv']))}")
        except AdvancedQueryError:
            pass
    if q.strip():
        parts.append(f'Search: "{q.strip()}"')
    if filters.get("is_starred"):
        parts.append("Starred")
    if filters.get("stale"):
        parts.append("Stale gems")
    if filters.get("retracted"):
        parts.append("Retracted")
    return " · ".join(parts) or "Library"


@app.get("/api/export/packet")
def export_packet(
    slug: str | None = None,
    survey: str | None = None,
    q: str = "",
    mode: str = "hybrid",
    limit: int = Query(MAX_PACKET_PAPERS, ge=1, le=5000),
    bibtex: bool = False,
    download: bool = False,
    filters: dict[str, Any] = Depends(library_filters),
) -> Response:
    """Synthesis packet (Markdown): citekeys, takeaways, lemmas, claims, limitations, your notes and
    PDF highlights for the same selection as the citation export. At most 300 papers."""
    conn = get_conn()
    try:
        ids, fname_parts = _export_scope(conn, slug=slug, survey=survey, q=q, mode=mode, filters=filters, limit=limit)
        total = len(ids)
        rows = _rows_by_ids(conn, "p.*", ids[:MAX_PACKET_PAPERS])
        label = _packet_scope_label(conn, slug=slug, survey=survey, q=q, filters=filters)
        text = build_packet(conn, rows, scope_label=label, total_matching=total, include_bibtex=bibtex)
    finally:
        conn.close()
    headers = {"X-Export-Count": str(len(rows))}
    if download:
        safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", "-".join(fname_parts + ["packet"])).strip("-")[:80]
        headers["Content-Disposition"] = f'attachment; filename="{safe_stem or "commonplace-packet"}.md"'
    return Response(content=text.encode("utf-8"), media_type="text/markdown; charset=utf-8", headers=headers)


@app.patch("/api/papers/{slug}")
def update_paper(slug: str, body: PaperUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]

        updates = []
        vals: list[Any] = []
        if body.is_read is not None:
            updates.append("is_read = ?")
            vals.append(1 if body.is_read else 0)
        if body.is_starred is not None:
            updates.append("is_starred = ?")
            vals.append(1 if body.is_starred else 0)
            # Keep the original star time when re-starring an already-starred paper.
            updates.append("starred_at = CASE WHEN ? = 1 THEN (CASE WHEN is_starred = 1 AND starred_at != '' THEN starred_at ELSE datetime('now') END) ELSE '' END")
            vals.append(1 if body.is_starred else 0)
        if body.user_feedback is not None:
            updates.append("user_feedback = ?")
            vals.append(max(-1, min(1, body.user_feedback)))
        if body.deep_read_status is not None:
            updates.append("deep_read_status = ?")
            vals.append(body.deep_read_status)
            if body.deep_read_status in ("pending", "none", "complete"):
                updates.append("deferred_reason = ''")
        if body.deferred_reason is not None:
            updates.append("deferred_reason = ?")
            vals.append(body.deferred_reason.strip()[:260])
        if body.user_notes is not None:
            updates.append("user_notes = ?")
            vals.append(body.user_notes)
        if body.is_archived is not None:
            updates.append("is_archived = ?")
            vals.append(1 if body.is_archived else 0)
        if body.confidence is not None:
            cval = body.confidence.strip().lower()
            if cval not in {"high", "medium", "low", ""}:
                raise HTTPException(400, "confidence must be high, medium, low, or empty")
            updates.append("confidence = ?")
            vals.append(cval)
        if body.confidence_reason is not None:
            updates.append("confidence_reason = ?")
            vals.append(body.confidence_reason.strip()[:300])

        if updates:
            updates.append("updated_at = datetime('now')")
            conn.execute(f"UPDATE papers SET {', '.join(updates)} WHERE id = ?", [*vals, pid])

        if body.topic_slugs is not None:
            conn.execute("DELETE FROM paper_topics WHERE paper_id = ?", (pid,))
            for i, ts in enumerate(body.topic_slugs):
                tr = conn.execute("SELECT id FROM topics WHERE slug = ?", (ts,)).fetchone()
                if tr:
                    conn.execute(
                        "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary) VALUES (?, ?, ?)",
                        (pid, tr[0], 1 if i == 0 else 0),
                    )

        if body.plan_slugs is not None:
            conn.execute("DELETE FROM paper_plans WHERE paper_id = ?", (pid,))
            for ps in body.plan_slugs:
                pr = conn.execute("SELECT id FROM research_plans WHERE slug = ?", (ps,)).fetchone()
                if pr:
                    conn.execute("INSERT OR IGNORE INTO paper_plans (paper_id, plan_id) VALUES (?, ?)", (pid, pr[0]))

        if body.collection_slugs is not None:
            conn.execute("DELETE FROM paper_collections WHERE paper_id = ?", (pid,))
            for cs in body.collection_slugs:
                cr = conn.execute("SELECT id FROM collections WHERE slug = ?", (cs,)).fetchone()
                if cr:
                    conn.execute("INSERT OR IGNORE INTO paper_collections (paper_id, collection_id) VALUES (?, ?)", (pid, cr[0]))

        conn.commit()
        if body.user_notes is not None:
            sync_paper_fts(conn, pid)
            embed_single_paper(conn, pid)
            conn.commit()
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


def _safe_pdf_filename(name: str, fallback: str = "attachment.pdf") -> str:
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(name or fallback).stem).strip("-.")[:60] or "attachment"
    return f"{stem}.pdf"


def _sync_primary_pdf_to_paper(conn: Any, paper_id: int) -> None:
    """Keep papers.pdf_path synchronized with the primary paper_pdfs row."""
    prim = conn.execute(
        "SELECT id, file_path FROM paper_pdfs WHERE paper_id = ? ORDER BY is_primary DESC, id ASC LIMIT 1",
        (paper_id,),
    ).fetchone()
    if prim:
        conn.execute(
            "UPDATE paper_pdfs SET is_primary = CASE WHEN id = ? THEN 1 ELSE 0 END WHERE paper_id = ?",
            (prim["id"], paper_id),
        )
        conn.execute(
            "UPDATE papers SET pdf_path = ?, updated_at = datetime('now') WHERE id = ?",
            (prim["file_path"], paper_id),
        )
    else:
        conn.execute(
            "UPDATE papers SET pdf_path = '', figures_json = '[]', key_figures_json = '', updated_at = datetime('now') WHERE id = ?",
            (paper_id,),
        )


@app.post("/api/papers/{slug}/pdf")
async def upload_paper_pdf(
    slug: str,
    file: UploadFile = File(...),
    label: str = Form(default=""),
    replace_pdf_id: int | None = Form(default=None),
    skip_figures: bool = Form(default=False),
    expected_sha256: str = Form(default=""),
    source_url: str = Form(default=""),
) -> Any:
    """Upload or replace a PDF for a paper (primary stays at pdfs/<slug>.pdf; supplements under pdfs/attachments/<slug>/)."""
    try:
        max_mb = max(1, int(os.environ.get("RF_MAX_PDF_MB", "200")))
    except ValueError:
        max_mb = 200
    max_bytes = max_mb * 1024 * 1024

    conn = get_conn()
    try:
        row = conn.execute("SELECT id, pdf_path, deep_read_status FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]
        content = await file.read()
        if len(content) > max_bytes:
            raise HTTPException(413, f"Uploaded PDF exceeds RF_MAX_PDF_MB ({max_mb} MB)")
        if not content.startswith(b"%PDF"):
            raise HTTPException(400, "Uploaded file is not a valid PDF")

        clean_source_url = sanitize_source_url(source_url)
        PDF_DIR.mkdir(parents=True, exist_ok=True)
        orig_name = file.filename or f"{slug}.pdf"

        # Case 1: Replacing an existing PDF row by ID (also used by in-app PDF.js Save to Library)
        if replace_pdf_id is not None:
            erow = conn.execute(
                "SELECT id, file_path, is_primary, label, source_url FROM paper_pdfs WHERE id = ? AND paper_id = ?",
                (replace_pdf_id, pid),
            ).fetchone()
            if not erow:
                raise HTTPException(404, "Target PDF not found")
            rel_path = erow["file_path"]
            dest = ROOT_DIR / rel_path
            if expected_sha256.strip():
                # Reader v2 sends the hash of the bytes it opened. If the file changed on disk
                # since then (e.g. edited in Preview via "Native App"), refuse to overwrite.
                current_sha = file_sha256(dest)
                if current_sha and current_sha != expected_sha256.strip().lower():
                    return JSONResponse(
                        status_code=409,
                        content={
                            "conflict": "modified_on_disk",
                            "current_sha256": current_sha,
                            "detail": "This PDF changed on disk after it was opened in the reader.",
                        },
                    )
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            new_sha = hashlib.sha256(content).hexdigest()
            anns = extract_pdf_annotations(dest)
            ann_text = "\n".join(f"{a['quote']} {a['note']}".strip() for a in anns)
            new_label = label.strip() or erow["label"]
            kept_source_url = clean_source_url or (erow["source_url"] or "")
            conn.execute(
                """
                UPDATE paper_pdfs
                SET label = ?, orig_filename = ?, size_bytes = ?, annotations_json = ?, annotations_text = ?,
                    content_sha256 = ?, source_url = ?
                WHERE id = ?
                """,
                (new_label, orig_name, len(content), json.dumps(anns), ann_text, new_sha, kept_source_url, replace_pdf_id),
            )
            figs: list[str] = []
            if not skip_figures:
                conn.execute("DELETE FROM pdf_figures WHERE pdf_id = ?", (replace_pdf_id,))
                conn.execute("DELETE FROM pdf_references WHERE pdf_id = ?", (replace_pdf_id,))
            sync_paper_fts(conn, pid)
            conn.commit()
            if not skip_figures and erow["is_primary"]:
                # New content: re-detect (shared with the reader's Figures tab) and re-pick
                # key figures, replacing earlier picks, which described the old file.
                figs = refresh_key_figures(
                    conn, paper_id=pid, slug=slug, pdf_id=replace_pdf_id, pdf_path=dest,
                    refresh_catalog=True, force=True,
                )["figures"]
            return {
                "ok": True,
                "id": replace_pdf_id,
                "pdf_path": rel_path,
                "figures": figs,
                "annotations_count": len(anns),
                "annotations": anns,
                "replaced": True,
                "content_sha256": new_sha,
            }

        # Case 2: Check whether a primary PDF already exists
        has_primary = bool(
            conn.execute("SELECT 1 FROM paper_pdfs WHERE paper_id = ? AND is_primary = 1", (pid,)).fetchone()
        )
        if not has_primary and row["pdf_path"]:
            conn.execute(
                "INSERT OR IGNORE INTO paper_pdfs (paper_id, label, file_path, orig_filename, is_primary) VALUES (?, 'Main Paper', ?, ?, 1)",
                (pid, row["pdf_path"], Path(row["pdf_path"]).name),
            )
            has_primary = True

        if not has_primary:
            rel_path = f"pdfs/{slug}.pdf"
            dest = ROOT_DIR / rel_path
            dest.write_bytes(content)
            is_primary = 1
            chosen_label = label.strip() or "Main Paper"
        else:
            att_dir = PDF_DIR / "attachments" / slug
            att_dir.mkdir(parents=True, exist_ok=True)
            ts = int(time.time() * 1000) % 1000000
            safe_name = _safe_pdf_filename(orig_name, fallback="supplement.pdf")
            rel_path = f"pdfs/attachments/{slug}/{ts}-{safe_name}"
            dest = ROOT_DIR / rel_path
            dest.write_bytes(content)
            is_primary = 0
            chosen_label = label.strip() or (
                "Supplement" if ("supp" in orig_name.lower() or "appendix" in orig_name.lower()) else Path(orig_name).stem[:32]
            )

        anns = extract_pdf_annotations(dest)
        ann_text = "\n".join(f"{a['quote']} {a['note']}".strip() for a in anns)
        new_sha = hashlib.sha256(content).hexdigest()
        cur = conn.execute(
            """
            INSERT INTO paper_pdfs (paper_id, label, file_path, orig_filename, size_bytes, is_primary, annotations_json,
                                    annotations_text, content_sha256, source_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                chosen_label,
                rel_path,
                orig_name,
                len(content),
                is_primary,
                json.dumps(anns),
                ann_text,
                new_sha,
                clean_source_url,
            ),
        )
        new_id = cur.lastrowid

        figs = []
        new_status = row["deep_read_status"]
        if is_primary:
            new_status = "pending" if row["deep_read_status"] in ("deferred", "none") else row["deep_read_status"]
            conn.execute(
                """
                UPDATE papers
                SET pdf_path = ?, deferred_reason = '', deep_read_status = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (rel_path, new_status, pid),
            )
        sync_paper_fts(conn, pid)
        conn.commit()
        if is_primary:
            # Caption-anchored detection, shared with the reader's Figures tab. Keeps key
            # figures chosen in the reader or hand-curated, and the current set if nothing is found.
            figs = refresh_key_figures(
                conn, paper_id=pid, slug=slug, pdf_id=new_id, pdf_path=dest, refresh_catalog=True
            )["figures"]
        return {
            "ok": True,
            "id": new_id,
            "label": chosen_label,
            "is_primary": bool(is_primary),
            "pdf_path": rel_path,
            "figures": figs,
            "deep_read_status": new_status,
            "content_sha256": new_sha,
        }
    finally:
        conn.close()


@app.patch("/api/papers/{slug}/pdfs/{pdf_id}")
def update_paper_pdf(slug: str, pdf_id: int, body: dict[str, Any]) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]
        prow = conn.execute("SELECT * FROM paper_pdfs WHERE id = ? AND paper_id = ?", (pdf_id, pid)).fetchone()
        if not prow:
            raise HTTPException(404, "PDF not found")
        if body.get("label") is not None:
            conn.execute("UPDATE paper_pdfs SET label = ? WHERE id = ?", (str(body["label"]).strip() or "PDF", pdf_id))
        if body.get("set_primary"):
            conn.execute(
                "UPDATE paper_pdfs SET is_primary = CASE WHEN id = ? THEN 1 ELSE 0 END WHERE paper_id = ?",
                (pdf_id, pid),
            )
            conn.execute(
                "UPDATE papers SET pdf_path = ?, updated_at = datetime('now') WHERE id = ?",
                (prow["file_path"], pid),
            )
        conn.commit()
        return {"ok": True, "id": pdf_id}
    finally:
        conn.close()


def _paper_id(conn: Any, slug: str) -> int:
    row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise HTTPException(404, "Paper not found")
    return int(row["id"])


@app.get("/api/papers/{slug}/concept-options")
def get_paper_concept_options(slug: str, q: str = Query("", max_length=200)) -> dict[str, Any]:
    """The paper page's add box: suggestions from similar papers when `q` is empty, else matches
    from the concept bank (with why each matched) and whether a new concept can be created."""
    conn = get_conn()
    try:
        return concept_options(conn, _paper_id(conn, slug), q)
    finally:
        conn.close()


@app.post("/api/papers/{slug}/concepts")
def add_paper_concept(slug: str, body: PaperConceptAdd) -> dict[str, Any]:
    """Link a concept to the paper as the user (this clears an earlier removal), creating it from
    `name` when no concept has that exact name or alias."""
    if not (body.concept_slug.strip() or body.name.strip()):
        raise HTTPException(400, "Pass concept_slug or name")
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        try:
            res = add_concept_to_paper(conn, pid, concept_slug=body.concept_slug.strip(), name=body.name)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, **res, "concepts": paper_concepts(conn, pid)}
    finally:
        conn.close()


@app.delete("/api/papers/{slug}/concepts/{concept_slug}")
def remove_paper_concept(slug: str, concept_slug: str) -> dict[str, Any]:
    """Remove a concept from the paper. Agents will not link it to this paper again; adding it
    back on the paper page undoes that."""
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        row = conn.execute("SELECT id FROM concepts WHERE slug = ?", (concept_slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Concept not found")
        if not conn.execute(
            "SELECT 1 FROM paper_concepts WHERE paper_id = ? AND concept_id = ?", (pid, row["id"])
        ).fetchone():
            raise HTTPException(404, "This paper is not linked to that concept")
        unlink_paper_concept(conn, pid, int(row["id"]))
        return {"ok": True, "concepts": paper_concepts(conn, pid)}
    finally:
        conn.close()


def _labels(conn: Any, pid: int) -> dict[str, Any]:
    return {"ok": True, "topics": paper_topics(conn, pid), "plans": paper_plans(conn, pid)}


@app.post("/api/papers/{slug}/topics")
def add_paper_topic(slug: str, body: PaperTopicAdd) -> dict[str, Any]:
    """Add a topic to the paper (the paper page's Topics row). Clears an earlier removal."""
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        try:
            add_topic_to_paper(conn, pid, body.topic_slug)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        return _labels(conn, pid)
    finally:
        conn.close()


@app.delete("/api/papers/{slug}/topics/{topic_slug}")
def remove_paper_topic(slug: str, topic_slug: str) -> dict[str, Any]:
    """Remove a topic from the paper; agents will not add it back to this paper."""
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        try:
            if not remove_topic_from_paper(conn, pid, topic_slug):
                raise HTTPException(404, "This paper does not have that topic")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        return _labels(conn, pid)
    finally:
        conn.close()


@app.post("/api/papers/{slug}/plans")
def add_paper_plan(slug: str, body: PaperPlanAdd) -> dict[str, Any]:
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        try:
            add_plan_to_paper(conn, pid, body.plan_slug)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        return _labels(conn, pid)
    finally:
        conn.close()


@app.delete("/api/papers/{slug}/plans/{plan_slug}")
def remove_paper_plan(slug: str, plan_slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        pid = _paper_id(conn, slug)
        try:
            if not remove_plan_from_paper(conn, pid, plan_slug):
                raise HTTPException(404, "This paper is not linked to that plan")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        return _labels(conn, pid)
    finally:
        conn.close()


@app.delete("/api/papers/{slug}")
def delete_paper(slug: str, confirm: str = "") -> dict[str, Any]:
    """Permanently delete a paper: its row (topic, plan, concept, collection, survey and PDF links
    cascade), search index entries, embeddings, PDF files and extracted images. Digest items keep
    their text but lose the link. `confirm` must repeat the slug, so a stray call deletes nothing."""
    if confirm != slug:
        raise HTTPException(400, "Pass confirm=<slug> to delete this paper permanently")
    conn = get_conn()
    try:
        row = conn.execute("SELECT id, pdf_path FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]
        files = {r["file_path"] for r in conn.execute("SELECT file_path FROM paper_pdfs WHERE paper_id = ?", (pid,))}
        if row["pdf_path"]:
            files.add(row["pdf_path"])
        concept_ids = [r[0] for r in conn.execute("SELECT concept_id FROM paper_concepts WHERE paper_id = ?", (pid,))]
        conn.execute("DELETE FROM papers_fts WHERE paper_id = ?", (pid,))
        conn.execute("DELETE FROM embeddings WHERE entity_type = 'paper' AND entity_id = ?", (pid,))
        conn.execute("DELETE FROM papers WHERE id = ?", (pid,))
        if concept_ids:
            refresh_concept_counts_and_tiers(conn, concept_ids)
        conn.commit()
    finally:
        conn.close()

    # Files go only after the database commit, and only from inside pdfs/.
    pdf_root = PDF_DIR.resolve()
    removed = 0
    for rel in files:
        target = (ROOT_DIR / rel).resolve()
        if target.is_relative_to(pdf_root) and target.is_file():
            target.unlink()
            removed += 1
    if slug and "/" not in slug and slug not in (".", ".."):
        for folder in (PDF_DIR / "attachments" / slug, IMAGES_DIR / slug):
            folder = folder.resolve()
            if folder.is_relative_to(pdf_root) and folder != pdf_root and folder.is_dir():
                shutil.rmtree(folder)
    return {"ok": True, "slug": slug, "files_removed": removed}


@app.delete("/api/topics/{slug}")
def delete_topic(slug: str, confirm: str = "") -> dict[str, Any]:
    """Permanently delete a topic. Its papers stay in the library (they only lose this topic);
    Key Labs pins for the topic go with it. `confirm` must repeat the slug."""
    if confirm != slug:
        raise HTTPException(400, "Pass confirm=<slug> to delete this topic permanently")
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Topic not found")
        tid = row["id"]
        untagged = conn.execute(
            """
            SELECT COUNT(*) FROM paper_topics pt
            WHERE pt.topic_id = ? AND NOT EXISTS (
                SELECT 1 FROM paper_topics o WHERE o.paper_id = pt.paper_id AND o.topic_id != pt.topic_id
            )
            """,
            (tid,),
        ).fetchone()[0]
        conn.execute("DELETE FROM embeddings WHERE entity_type = 'topic' AND entity_id = ?", (tid,))
        conn.execute("DELETE FROM topics WHERE id = ?", (tid,))
        conn.commit()
        export_yaml_configs(conn)
        return {"ok": True, "slug": slug, "papers_left_without_topic": untagged}
    finally:
        conn.close()


@app.delete("/api/papers/{slug}/pdfs/{pdf_id}")
def delete_paper_pdf(slug: str, pdf_id: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]
        prow = conn.execute("SELECT * FROM paper_pdfs WHERE id = ? AND paper_id = ?", (pdf_id, pid)).fetchone()
        if not prow:
            raise HTTPException(404, "PDF not found")

        target = (ROOT_DIR / prow["file_path"]).resolve()
        if str(target).startswith(str(PDF_DIR.resolve())) and target.exists():
            target.unlink(missing_ok=True)
        if prow["is_primary"]:
            img_dir = IMAGES_DIR / slug
            if img_dir.exists():
                for old_f in img_dir.glob("*"):
                    old_f.unlink(missing_ok=True)

        conn.execute("DELETE FROM paper_pdfs WHERE id = ?", (pdf_id,))
        _sync_primary_pdf_to_paper(conn, pid)
        sync_paper_fts(conn, pid)
        conn.commit()
        return {"ok": True, "deleted_id": pdf_id}
    finally:
        conn.close()


@app.post("/api/papers/{slug}/pdfs/{pdf_id}/open-native")
def open_paper_pdf_native(slug: str, pdf_id: int) -> dict[str, Any]:
    """Open the actual local PDF file in the OS default PDF app (e.g., Apple Preview) so Cmd+S saves in-place."""
    import platform
    import subprocess

    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        prow = conn.execute(
            "SELECT file_path FROM paper_pdfs WHERE id = ? AND paper_id = ?",
            (pdf_id, row["id"]),
        ).fetchone()
        if not prow:
            raise HTTPException(404, "PDF not found")
        target = (ROOT_DIR / prow["file_path"]).resolve()
        if not str(target).startswith(str(PDF_DIR.resolve())) or not target.exists():
            raise HTTPException(404, "PDF file not found on disk")

        sys_name = platform.system()
        if sys_name == "Darwin":
            subprocess.Popen(["open", str(target)])
        elif sys_name == "Linux":
            subprocess.Popen(["xdg-open", str(target)])
        else:
            raise HTTPException(400, f"Native open unsupported on {sys_name}")
        return {"ok": True, "opened": str(target)}
    finally:
        conn.close()


def _paper_pdf_target(conn: Any, slug: str, pdf_id: int) -> tuple[Any, Any, Path]:
    """(paper row, paper_pdfs row, resolved file path inside pdfs/) or 404."""
    paper = conn.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone()
    if not paper:
        raise HTTPException(404, "Paper not found")
    prow = conn.execute(
        "SELECT * FROM paper_pdfs WHERE id = ? AND paper_id = ?",
        (pdf_id, paper["id"]),
    ).fetchone()
    if not prow:
        raise HTTPException(404, "PDF not found")
    target = (ROOT_DIR / prow["file_path"]).resolve()
    if not target.is_relative_to(PDF_DIR.resolve()):
        raise HTTPException(404, "PDF file not found on disk")
    return paper, prow, target


class PdfPosition(BaseModel):
    page: int = Field(ge=1, le=100000)
    top: float | None = None
    sha256: str = ""


@app.put("/api/papers/{slug}/pdfs/{pdf_id}/position")
def save_pdf_position(slug: str, pdf_id: int, body: PdfPosition) -> dict[str, Any]:
    """Remember where the reader left off. Writes only paper_pdfs.last_* (never papers.is_read)."""
    conn = get_conn()
    try:
        _paper, prow, _target = _paper_pdf_target(conn, slug, pdf_id)
        position = {"page": body.page, "top": body.top, "sha256": body.sha256[:64]}
        conn.execute(
            "UPDATE paper_pdfs SET last_page = ?, last_position_json = ?, last_opened_at = datetime('now') WHERE id = ?",
            (body.page, json.dumps(position), prow["id"]),
        )
        conn.commit()
        return {"ok": True, "last_page": body.page}
    finally:
        conn.close()


@app.post("/api/papers/{slug}/pdfs/{pdf_id}/reveal")
def reveal_paper_pdf(slug: str, pdf_id: int) -> dict[str, Any]:
    """Show the PDF file in Finder (macOS) or open its folder (Linux)."""
    import platform
    import subprocess

    conn = get_conn()
    try:
        _paper, _prow, target = _paper_pdf_target(conn, slug, pdf_id)
    finally:
        conn.close()
    if not target.is_file():
        raise HTTPException(404, "PDF file not found on disk")
    sys_name = platform.system()
    if sys_name == "Darwin":
        subprocess.Popen(["open", "-R", str(target)])
    elif sys_name == "Linux":
        subprocess.Popen(["xdg-open", str(target.parent)])
    else:
        raise HTTPException(400, f"Reveal unsupported on {sys_name}")
    return {"ok": True, "revealed": str(target)}


@app.get("/api/papers/{slug}/pdfs/{pdf_id}/download")
def download_paper_pdf(slug: str, pdf_id: int) -> FileResponse:
    """The saved PDF as an attachment with a clean `FirstAuthor_Year_slug.pdf` name (Save As)."""
    conn = get_conn()
    try:
        paper, prow, target = _paper_pdf_target(conn, slug, pdf_id)
    finally:
        conn.close()
    if not target.is_file():
        raise HTTPException(404, "PDF file not found on disk")
    filename = pdf_download_filename(paper, prow["label"] or "", bool(prow["is_primary"]))
    return FileResponse(str(target), media_type="application/pdf", filename=filename)


@app.post("/api/papers/{slug}/pdfs/{pdf_id}/sync-annotations")
def sync_paper_pdf_annotations(slug: str, pdf_id: int) -> dict[str, Any]:
    """Extract highlights & sticky notes saved inside the PDF (e.g., from Apple Preview) and index into FTS5."""
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Paper not found")
        pid = row["id"]
        prow = conn.execute(
            "SELECT file_path FROM paper_pdfs WHERE id = ? AND paper_id = ?",
            (pdf_id, pid),
        ).fetchone()
        if not prow:
            raise HTTPException(404, "PDF not found")
        target = (ROOT_DIR / prow["file_path"]).resolve()
        if not target.exists():
            raise HTTPException(404, "PDF file not found on disk")

        anns = extract_pdf_annotations(target)
        ann_text = "\n".join(f"{a['quote']} {a['note']}".strip() for a in anns)
        conn.execute(
            "UPDATE paper_pdfs SET annotations_json = ?, annotations_text = ?, size_bytes = ?, content_sha256 = ? WHERE id = ?",
            (json.dumps(anns), ann_text, target.stat().st_size, file_sha256(target), pdf_id),
        )
        sync_paper_fts(conn, pid)
        conn.commit()
        return {"ok": True, "count": len(anns), "annotations": anns}
    finally:
        conn.close()


@app.post("/api/pdfs/auto-attach")
async def auto_attach_pdf(
    file: UploadFile = File(...),
    source_url: str = Form(default=""),
    label: str = Form(default=""),
) -> dict[str, Any]:
    """Identify a paper from Page 1 DOI / arXiv ID / title (or source_url) and attach the PDF automatically."""
    import difflib
    import io

    content = await file.read()
    if not content.startswith(b"%PDF"):
        raise HTTPException(400, "Uploaded file is not a valid PDF")

    ident = identify_pdf(content, source_url=source_url)
    conn = get_conn()
    try:
        matched_row = None
        match_method = ""

        # 1. Exact DOI match
        for doi in ident["dois"]:
            r = conn.execute(
                "SELECT id, slug, title FROM papers WHERE lower(doi) = lower(?) AND doi != '' LIMIT 1",
                (doi,),
            ).fetchone()
            if r:
                matched_row = r
                match_method = f"doi:{doi}"
                break

        # 2. Exact arXiv ID match
        if not matched_row:
            for aid in ident["arxiv_ids"]:
                r = conn.execute(
                    "SELECT id, slug, title FROM papers WHERE lower(arxiv_id) LIKE ? AND arxiv_id != '' LIMIT 1",
                    (f"{aid.lower()}%",),
                ).fetchone()
                if r:
                    matched_row = r
                    match_method = f"arxiv:{aid}"
                    break

        # 3. Title fuzzy match from PDF metadata or Page 1 opening lines
        candidates: list[dict[str, Any]] = []
        if not matched_row:
            probe = ident["title_probe"]
            if probe:
                res = search_papers(conn, query=probe[:160], mode="hybrid", limit=5)
                candidates = [
                    {"slug": x["slug"], "title": x["title"], "venue": x.get("venue", "")}
                    for x in res.get("items", [])
                ]
                norm_p = re.sub(r"[^a-z0-9]+", " ", probe.lower()).strip()
                for c in candidates:
                    norm_c = re.sub(r"[^a-z0-9]+", " ", (c["title"] or "").lower()).strip()
                    if norm_c and (norm_c in norm_p or difflib.SequenceMatcher(None, norm_c, norm_p[: len(norm_c) + 25]).ratio() >= 0.82):
                        matched_row = conn.execute(
                            "SELECT id, slug, title FROM papers WHERE slug = ?",
                            (c["slug"],),
                        ).fetchone()
                        match_method = "title"
                        break

        if not matched_row:
            return {
                "ok": False,
                "matched": False,
                "reason": "Could not uniquely match PDF to an existing library paper.",
                "candidates": candidates,
            }

        slug = matched_row["slug"]
        title = matched_row["title"]
    finally:
        conn.close()

    # Delegate save cleanly to upload_paper_pdf using an in-memory UploadFile
    re_file = UploadFile(filename=file.filename or f"{slug}.pdf", file=io.BytesIO(content))
    saved = await upload_paper_pdf(
        slug=slug,
        file=re_file,
        label=label,
        replace_pdf_id=None,
        skip_figures=False,
        source_url=source_url,
    )
    return {
        "ok": True,
        "matched": True,
        "slug": slug,
        "title": title,
        "match_method": match_method,
        **saved,
    }


# ---- Ask My Library ----
@app.get("/api/papers/{slug}/pdfs/{pdf_id}/figures")
def get_paper_pdf_figures(slug: str, pdf_id: int, refresh: bool = False) -> dict[str, Any]:
    """Detect/return caption-anchored figures & tables for this PDF plus all PDFs on the paper."""
    conn = get_conn()
    try:
        paper, prow, target = _paper_pdf_target(conn, slug, pdf_id)
        if not target.is_file():
            raise HTTPException(404, "PDF file not found on disk")
        figs = sync_pdf_figures(conn, pdf_id=prow["id"], slug=slug, pdf_path=target, refresh=refresh)
        all_figs = list_paper_figures(conn, paper["id"])
        return {
            "pdf_id": prow["id"],
            "figures": figs,
            "all_paper_figures": all_figs,
            "key_figures": key_figures_state(conn, paper["id"], slug),
        }
    finally:
        conn.close()


class KeyFigureRef(BaseModel):
    pdf_id: int
    page: int
    label: str


class KeyFiguresUpdate(BaseModel):
    # Either the figures to show on the paper page (in order), or auto=true to re-pick automatically.
    items: list[KeyFigureRef] = []
    auto: bool = False


@app.put("/api/papers/{slug}/key-figures")
def put_key_figures(slug: str, body: KeyFiguresUpdate) -> dict[str, Any]:
    """Choose the paper's key figures from its detected figures, or reset to automatic picks."""
    conn = get_conn()
    try:
        paper = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not paper:
            raise HTTPException(404, "Paper not found")
        pid = paper["id"]
        if body.auto:
            prow = conn.execute(
                "SELECT id FROM paper_pdfs WHERE paper_id = ? ORDER BY is_primary DESC, id ASC LIMIT 1", (pid,)
            ).fetchone()
            if not prow:
                raise HTTPException(400, "This paper has no PDF to pick figures from")
            _, _, target = _paper_pdf_target(conn, slug, prow["id"])
            if not target.is_file():
                raise HTTPException(404, "PDF file not found on disk")
            figures = refresh_key_figures(
                conn, paper_id=pid, slug=slug, pdf_id=prow["id"], pdf_path=target, force=True
            )["figures"]
        else:
            try:
                figures = set_user_key_figures(
                    conn, paper_id=pid, slug=slug, items=[i.model_dump() for i in body.items]
                )
            except ValueError as e:
                raise HTTPException(400, str(e))
        return {"ok": True, "figures": figures, "key_figures": key_figures_state(conn, pid, slug)}
    finally:
        conn.close()


@app.get("/api/papers/{slug}/pdfs/{pdf_id}/references")
def get_paper_pdf_references(slug: str, pdf_id: int, refresh: bool = False) -> dict[str, Any]:
    """Parse/return bibliography entries for this PDF with matches to library papers."""
    conn = get_conn()
    try:
        _paper, prow, target = _paper_pdf_target(conn, slug, pdf_id)
        if not target.is_file():
            raise HTTPException(404, "PDF file not found on disk")
        refs = sync_pdf_references(conn, pdf_id=prow["id"], pdf_path=target, refresh=refresh)
        return {"pdf_id": prow["id"], "references": refs}
    finally:
        conn.close()


# ---- Ask My Library & Ask This Paper ----
class PaperAskReq(BaseModel):
    question: str
    pdf_id: int | None = None
    pages: list[int] | None = None
    selection: dict[str, Any] | None = None
    figure: dict[str, Any] | None = None
    notes_only: bool = False
    provider: str = "auto"
    mode: str = "auto"
    web: bool = False  # let the model search the web for what the paper does not cover
    # Earlier exchanges in this Ask conversation ({question, answer}, oldest first), and the
    # compaction state the last answer returned (OpenAI), sent back unchanged.
    history: list[dict[str, Any]] | None = None
    compaction: dict[str, Any] | None = None


@app.get("/api/ask/status")
def ask_provider_status(provider: str = "auto") -> dict[str, Any]:
    return get_ask_provider_status(provider)


@app.post("/api/papers/{slug}/ask")
async def ask_paper(slug: str, req: PaperAskReq) -> dict[str, Any]:
    """Answer a question grounded in a paper's notes + page-tagged PDF full text (`$0` handoff when no key)."""
    question = (req.question or "").strip()
    if not question:
        raise HTTPException(400, "Question is required")

    conn = get_conn()
    try:
        paper = conn.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone()
        if not paper:
            raise HTTPException(404, "Paper not found")

        prow = None
        if req.pdf_id is not None:
            prow = conn.execute(
                "SELECT * FROM paper_pdfs WHERE id = ? AND paper_id = ?",
                (req.pdf_id, paper["id"]),
            ).fetchone()
            if not prow:
                raise HTTPException(404, "PDF not found")
        else:
            prow = conn.execute(
                "SELECT * FROM paper_pdfs WHERE paper_id = ? ORDER BY is_primary DESC, id ASC LIMIT 1",
                (paper["id"],),
            ).fetchone()

        notes_lines = [
            f"### Paper Metadata & Notes: {paper['title']}",
            f"- Slug: `{paper['slug']}`",
            f"- Authors: {paper['authors'] or 'Unknown'} | Venue: {paper['venue'] or 'Unknown'} | Date: {paper['pub_date'] or ''}",
        ]
        if paper["summary"]:
            notes_lines.append(f"- Summary: {paper['summary']}")
        claims = json.loads(paper["key_claims_json"] or "[]")
        if claims:
            notes_lines.append("- Key claims:\n  - " + "\n  - ".join(str(c) for c in claims))
        for fld, lbl in [
            ("methods", "Methods"),
            ("results", "Results"),
            ("limitations", "Limitations"),
            ("key_takeaway", "Key Takeaway"),
            ("lemma", "Lemma"),
            ("user_notes", "Personal Notes"),
        ]:
            if paper[fld]:
                notes_lines.append(f"- {lbl}: {paper[fld]}")

        if prow and prow["annotations_json"]:
            anns = json.loads(prow["annotations_json"] or "[]")
            if anns:
                ann_str = "; ".join(
                    f"[p. {a.get('page', '?')}] \"{a.get('quote', '')}\" {a.get('note', '')}".strip()
                    for a in anns[:30]
                )
                notes_lines.append(f"- PDF Highlights: {ann_str}")

        if req.selection and req.selection.get("text"):
            sel_pg = req.selection.get("page") or "?"
            notes_lines.append(f"\n### Highlighted Passage ([p. {sel_pg}])\n\"{req.selection['text']}\"")
        if req.figure and req.figure.get("label"):
            fig_pg = req.figure.get("page") or "?"
            notes_lines.append(
                f"\n### Focused Figure ({req.figure['label']}, [p. {fig_pg}])\nCaption: {req.figure.get('caption') or ''}"
            )

        included_pages: list[int] = []
        total_pages = 0
        page_blocks: list[str] = []

        if prow and not req.notes_only:
            target = (ROOT_DIR / prow["file_path"]).resolve()
            if target.is_file() and target.is_relative_to(PDF_DIR.resolve()):
                sha = prow["content_sha256"] or file_sha256(target)
                all_pages = ensure_pdf_page_text(conn, pdf_id=prow["id"], pdf_path=target, content_sha256=sha)
                total_pages = len(all_pages)
                if req.pages and len(req.pages) == 2:
                    p_start = max(1, int(req.pages[0]))
                    p_end = max(p_start, int(req.pages[1]))
                    selected = [(pno, txt) for pno, txt in all_pages if p_start <= pno <= p_end]
                else:
                    selected = all_pages
                for pno, txt in selected:
                    included_pages.append(pno)
                    if txt:
                        page_blocks.append(f"[p. {pno}] {txt}")

        context_md = "\n".join(notes_lines)
        if page_blocks:
            context_md += "\n\n### Full PDF Text (page-tagged)\n" + "\n\n".join(page_blocks)

        history = [
            {"question": str(h.get("question") or "").strip(), "answer": str(h.get("answer") or "").strip()}
            for h in (req.history or [])
            if isinstance(h, dict) and h.get("question") and h.get("answer")
        ]
        earlier = ""
        if history:
            earlier = "Earlier in this conversation:\n\n" + "\n\n".join(
                f"Q: {h['question']}\nA: {h['answer']}" for h in history
            ) + "\n\n"
        handoff_prompt = (
            f"Answer this question strictly using the paper context below. Cite specific pages as `[p. N]` when "
            f"referencing PDF text, bold decisive numbers, and note any missing evidence.\n\n"
            f"{earlier}Question: {question}\n\n{context_md}"
        )

        # Offline budget check (never truncate silently)
        status_info = get_ask_provider_status(req.provider)
        prov_name = status_info.get("provider")
        default_ctx = 100_000
        if prov_name == "ollama":
            try:
                default_ctx = int(os.environ.get("RF_OLLAMA_NUM_CTX", "32768"))
            except ValueError:
                default_ctx = 32768
        try:
            ctx_tokens = max(20, int(os.environ.get("RF_ASK_CONTEXT_TOKENS", str(default_ctx))))
        except ValueError:
            ctx_tokens = default_ctx

        max_ans_tokens = 1400  # room kept for the answer; the request's output cap also covers reasoning
        effective_limit = max(10, int(ctx_tokens * 0.9) - (max_ans_tokens if ctx_tokens >= 4000 else 0))
        est = estimate_tokens(context_md)

        if req.mode != "handoff" and est > effective_limit:
            return {
                "question": question,
                "mode": "too_long",
                "provider": prov_name,
                "estimate": est,
                "limit": effective_limit,
                "total_pages": total_pages,
                "included_pages": included_pages,
                "answer": None,
                "unverifiable_pages": [],
                "suggestions": ["notes_only", "page_range", "handoff"],
                "handoff_prompt": handoff_prompt,
            }

        if req.mode == "handoff":
            return {
                "question": question,
                "mode": "handoff",
                "provider": None,
                "answer": None,
                "error": None,
                "included_pages": included_pages,
                "total_pages": total_pages,
                "unverifiable_pages": [],
                "handoff_prompt": handoff_prompt,
            }

        if req.web:
            paper_sys = (
                "You are a technical research reading assistant. Answer from the provided paper notes and page-tagged "
                "PDF text first, citing page numbers in `[p. N]` format (never invent page numbers outside the "
                "context). Search the web only for what the paper does not cover, such as other methods, later "
                "results or follow-up work, and mark every statement that comes from the web with its source, e.g. "
                "`(web: <site or title>)`, so it is never mistaken for the paper's claims. Bold key quantitative "
                "metrics and state gaps honestly."
            )
        else:
            paper_sys = (
                "You are a technical research reading assistant. Answer the user's question strictly from the provided "
                "paper notes and page-tagged PDF text. Always cite page numbers using `[p. N]` format (never invent page "
                "numbers outside the context), bold key quantitative metrics, and state gaps honestly."
            )
        synth = await synthesize_answer_optional(
            question,
            context_md,
            provider=req.provider,
            system_prompt=paper_sys,
            cacheable_context=True,
            web=req.web,
            history=history,
            # What is left of the budget after the paper and the question; OpenAI compacts at the budget.
            history_budget=max(0, effective_limit - est - estimate_tokens(question)),
            compaction=req.compaction,
            compact_threshold=effective_limit,
        )
        ans = synth.get("answer")
        allowed = set(included_pages)
        if req.selection and isinstance(req.selection.get("page"), int):
            allowed.add(req.selection["page"])
        if req.figure and isinstance(req.figure.get("page"), int):
            allowed.add(req.figure["page"])
        # Only `[p. N]` cites are checked against the pages sent; web statements cite their sources.
        unverifiable = find_unverifiable_pages(ans or "", allowed) if ans else []

        # Keep the answered question with the paper, so the conversation outlives the reader.
        exchange = None
        if synth["mode"] == "synthesized" and ans:
            exchange = ask_history.save_exchange(
                conn,
                paper["id"],
                question,
                ans,
                {
                    "provider": synth.get("provider"),
                    "web": req.web,
                    "sources": synth.get("sources") or [],
                    "included_pages": included_pages,
                    "unverifiable_pages": unverifiable,
                    "compacted": bool(synth.get("compacted")),
                    "history_dropped": synth.get("history_dropped") or 0,
                    "pdf_id": prow["id"] if prow else None,
                    "scope": "notes" if req.notes_only else ("range" if req.pages else "all"),
                },
                synth.get("compaction"),
            )

        return {
            "exchange": exchange,
            "question": question,
            "mode": synth["mode"],
            "provider": synth.get("provider"),
            "answer": ans,
            "error": synth.get("error"),
            "web": req.web,
            "sources": synth.get("sources") or [],
            "history_used": synth.get("history_used") or 0,
            "history_dropped": synth.get("history_dropped") or 0,
            "compaction": synth.get("compaction"),
            "compacted": bool(synth.get("compacted")),
            "included_pages": included_pages,
            "total_pages": total_pages,
            "unverifiable_pages": unverifiable,
            "handoff_prompt": handoff_prompt,
        }
    finally:
        conn.close()


def _paper_id_or_404(conn: Any, slug: str) -> int:
    row = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()
    if not row:
        raise HTTPException(404, "Paper not found")
    return row["id"]


def _reindex_paper(conn: Any, pid: int) -> None:
    """Pinned Q&As are searched with the paper's notes."""
    sync_paper_fts(conn, pid)
    embed_single_paper(conn, pid)
    conn.commit()


@app.get("/api/papers/{slug}/ask/history")
def get_ask_history(slug: str) -> dict[str, Any]:
    """The paper's Ask conversation, its pinned Q&As from earlier chats, and the compaction state."""
    conn = get_conn()
    try:
        pid = _paper_id_or_404(conn, slug)
        ask_history.purge_discarded(conn)  # past their Undo
        return ask_history.history(conn, pid)
    finally:
        conn.close()


class AskExchangeUpdate(BaseModel):
    pinned: bool | None = None
    discarded: bool | None = None


@app.patch("/api/papers/{slug}/ask/history/{exchange_id}")
def update_ask_exchange(slug: str, exchange_id: int, body: AskExchangeUpdate) -> dict[str, Any]:
    """Pin, unpin, discard or restore (Undo) one Q&A. Returns the history as it now stands."""
    conn = get_conn()
    try:
        pid = _paper_id_or_404(conn, slug)
        if not ask_history.update_exchange(conn, pid, exchange_id, pinned=body.pinned, discarded=body.discarded):
            raise HTTPException(404, "Q&A not found")
        _reindex_paper(conn, pid)
        return ask_history.history(conn, pid)
    finally:
        conn.close()


@app.post("/api/papers/{slug}/ask/new-chat")
def new_ask_chat(slug: str) -> dict[str, Any]:
    """Start over: unpinned Q&As are cleared, pinned ones stay. Returns the ids for Undo."""
    conn = get_conn()
    try:
        pid = _paper_id_or_404(conn, slug)
        undo = ask_history.new_chat(conn, pid)
        return {**ask_history.history(conn, pid), "undo": undo}
    finally:
        conn.close()


class AskNewChatUndo(BaseModel):
    cleared: list[int] = []
    kept: list[int] = []


@app.post("/api/papers/{slug}/ask/new-chat/undo")
def undo_new_ask_chat(slug: str, body: AskNewChatUndo) -> dict[str, Any]:
    conn = get_conn()
    try:
        pid = _paper_id_or_404(conn, slug)
        ask_history.undo_new_chat(conn, pid, body.cleared, body.kept)
        return ask_history.history(conn, pid)
    finally:
        conn.close()


@app.post("/api/ask")
async def ask_library(req: AskReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        try:
            p_res = search_papers(conn, query=req.question, filters=req.filters, mode="hybrid", limit=req.top_k)
        except AdvancedQueryError as e:
            raise HTTPException(400, str(e))
        c_res = search_concepts(conn, query=req.question, tier="hub", limit=5)

        ctx_lines = ["### Top Matching Papers"]
        for i, p in enumerate(p_res["items"], start=1):
            ctx_lines.append(
                f"{i}. [{p['slug']}] **{p['title']}** ({p['venue']}, {(p['pub_date'] or '')[:4]}, conf={p['confidence']}, code={p['has_code']})\n"
                f"   - Takeaway: {p.get('key_takeaway') or (p.get('summary') or '')[:350]}\n"
                + (f"   - Lemma: {p['lemma']}\n" if p.get("lemma") else "")
                + (f"   - Plan implication: {p['plan_implication'][:350]}\n" if p.get("plan_implication") else "")
            )
        if c_res["items"]:
            ctx_lines.append("\n### Relevant Concept Hubs")
            for c in c_res["items"]:
                ctx_lines.append(f"- [concept:{c['slug']}] **{c['canonical_name']}** ({c['paper_count']} papers): {(c['overview'] or '')[:300]}")

        context_md = "\n".join(ctx_lines)
        synth = await synthesize_answer_optional(req.question, context_md, provider=req.provider)
        handoff_prompt = (
            f"Answer this question using the retrieved papers from my Commonplace library "
            f"({DB_PATH}). Cite by [slug], bold key numbers, and note contradictions or gaps.\n\n"
            f"Question: {req.question}\n\n{context_md}"
        )
        return {
            "question": req.question,
            "mode": synth["mode"],
            "provider": synth.get("provider"),
            "answer": synth.get("answer"),
            "error": synth.get("error"),
            "papers": p_res["items"],
            "concepts": c_res["items"],
            "handoff_prompt": handoff_prompt,
        }
    finally:
        conn.close()


# ---- External Literature Search & Import ----
@app.post("/api/external/search")
async def external_search(req: ExternalSearchReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        return await search_external_literature(
            conn,
            query=req.query,
            sources=req.sources,
            sort=req.sort,
            window=req.window,
            limit=max(5, min(40, req.limit)),
        )
    finally:
        conn.close()


@app.post("/api/external/import")
def external_import(req: ExternalImportReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        tracked_researchers = load_tracked_researchers(conn)
        prepared: list[dict[str, Any]] = []
        for raw in req.items:
            topics: list[str] = []
            if req.topic_slug:
                topics.append(req.topic_slug)
            for st in raw.get("suggested_topics") or []:
                tslug = st["slug"] if isinstance(st, dict) else str(st)
                if tslug and tslug not in topics:
                    topics.append(tslug)
            item = prepare_import_item(
                raw,
                topics=topics,
                queue_deep_read=req.queue_deep_read,
                source_channel="external-search",
                tracked_researchers=tracked_researchers,
            )
            if item:
                if req.star:
                    item["is_starred"] = 1
                prepared.append(item)
        if not prepared:
            return {"ok": True, "added": 0, "updated": 0, "slugs": []}
        res = upsert_papers_batch(conn, prepared)
        return {"ok": True, **res}
    finally:
        conn.close()


# ---- Concepts & Hygiene ----
@app.get("/api/concepts")
def list_concepts(
    q: str = "",
    tier: str = "hub",
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    conn = get_conn()
    try:
        return search_concepts(conn, query=q, tier=tier, limit=limit, offset=offset)
    finally:
        conn.close()


@app.post("/api/concepts/resolve")
def api_resolve_concept(req: ConceptResolveReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        return resolve_concept(conn, req.name, req.description, top_k=req.top_k)
    finally:
        conn.close()


@app.get("/api/concepts/hygiene/suggestions")
def list_merge_suggestions(limit: int = 80) -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.similarity, s.reason, s.status,
                   src.id AS source_id, src.slug AS source_slug, src.canonical_name AS source_name,
                   src.paper_count AS source_count, substr(src.overview, 1, 220) AS source_overview,
                   tgt.id AS target_id, tgt.slug AS target_slug, tgt.canonical_name AS target_name,
                   tgt.paper_count AS target_count, substr(tgt.overview, 1, 220) AS target_overview
            FROM concept_merge_suggestions s
            JOIN concepts src ON src.id = s.source_concept_id
            JOIN concepts tgt ON tgt.id = s.target_concept_id
            WHERE s.status = 'pending'
            ORDER BY s.similarity DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM concept_merge_suggestions WHERE status = 'pending'").fetchone()[0]
        return {"total": total, "items": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/concepts/hygiene/merge")
def api_merge_concepts(req: MergeReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        merged = merge_concepts(conn, req.source_id, req.target_id)
        return {"ok": True, "target": merged}
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@app.post("/api/concepts/hygiene/dismiss")
def api_dismiss_suggestion(req: DismissReq) -> dict[str, Any]:
    conn = get_conn()
    try:
        conn.execute("UPDATE concept_merge_suggestions SET status = 'dismissed' WHERE id = ?", (req.suggestion_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/concepts/hygiene/recompute")
def api_recompute_hygiene() -> dict[str, Any]:
    conn = get_conn()
    try:
        res = run_hygiene(conn)
        return {"ok": True, "suggestions": res["merge_suggestions"], **res}
    finally:
        conn.close()


@app.get("/api/concepts/upkeep")
def api_concept_upkeep() -> dict[str, Any]:
    """Last hygiene run, descriptions due for a rewrite, pending merges, concepts without papers."""
    conn = get_conn()
    try:
        return upkeep_status(conn)
    finally:
        conn.close()


@app.get("/api/concepts/bridges")
def list_bridge_concepts(q: str = "", limit: int = Query(80, ge=1, le=200)) -> dict[str, Any]:
    """Return concepts whose linked papers bridge >=2 distinct active core/active topics."""
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT c.id, c.slug, c.canonical_name, c.aliases_json, c.tier, c.overview, c.paper_count,
                   COUNT(DISTINCT t.id) AS topic_count
            FROM concepts c
            JOIN paper_concepts pc ON pc.concept_id = c.id
            JOIN paper_topics pt ON pt.paper_id = pc.paper_id
            JOIN topics t ON t.id = pt.topic_id AND t.is_active = 1 AND t.tier IN ('core', 'active')
            WHERE c.tier != 'archive' AND c.paper_count >= 2 AND COALESCE(c.is_hidden, 0) = 0
            GROUP BY c.id
            HAVING COUNT(DISTINCT t.id) >= 2
            ORDER BY topic_count DESC, c.paper_count DESC, c.canonical_name ASC
            """
        ).fetchall()

        qlow = q.strip().lower()
        filtered = []
        for r in rows:
            aliases = json.loads(r["aliases_json"] or "[]")
            if qlow:
                hay = f"{r['canonical_name']} {r['overview']} {' '.join(aliases)}".lower()
                if qlow not in hay:
                    continue
            filtered.append((r, aliases))

        total = len(filtered)
        page = filtered[:limit]
        cids = [int(r["id"]) for r, _ in page]
        topic_map: dict[int, list[dict[str, Any]]] = {cid: [] for cid in cids}
        if cids:
            ph = ",".join("?" for _ in cids)
            trows = conn.execute(
                f"""
                SELECT pc.concept_id, t.slug, t.name, t.color, COUNT(DISTINCT pc.paper_id) AS cnt
                FROM paper_concepts pc
                JOIN paper_topics pt ON pt.paper_id = pc.paper_id
                JOIN topics t ON t.id = pt.topic_id AND t.is_active = 1 AND t.tier IN ('core', 'active')
                WHERE pc.concept_id IN ({ph})
                GROUP BY pc.concept_id, t.id
                ORDER BY cnt DESC, t.name ASC
                """,
                cids,
            ).fetchall()
            for tr in trows:
                topic_map[int(tr["concept_id"])].append(
                    {"slug": tr["slug"], "name": tr["name"], "color": tr["color"], "count": int(tr["cnt"])}
                )

        items = [
            {
                "id": int(r["id"]),
                "slug": r["slug"],
                "canonical_name": r["canonical_name"],
                "aliases": aliases,
                "tier": r["tier"],
                "overview": r["overview"],
                "paper_count": int(r["paper_count"]),
                "topic_count": int(r["topic_count"]),
                "topics": topic_map.get(int(r["id"]), []),
            }
            for r, aliases in page
        ]
        return {"total": total, "items": items}
    finally:
        conn.close()


@app.get("/api/concepts/{slug}")
def get_concept(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM concepts WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Concept not found")
        cid = int(r["id"])
        papers = [
            dict(p)
            for p in conn.execute(
                """
                SELECT p.id, p.slug, p.title, p.authors, p.venue, p.pub_date, p.confidence,
                       p.is_read, p.is_starred, p.deep_read_status, pc.contribution_note
                FROM paper_concepts pc JOIN papers p ON p.id = pc.paper_id
                WHERE pc.concept_id = ?
                ORDER BY p.pub_date DESC, p.id DESC
                """,
                (cid,),
            ).fetchall()
        ]

        # Active topics spanned by this concept's papers
        concept_topics = [
            {"slug": tr["slug"], "name": tr["name"], "color": tr["color"], "count": int(tr["cnt"])}
            for tr in conn.execute(
                """
                SELECT t.slug, t.name, t.color, COUNT(DISTINCT pc.paper_id) AS cnt
                FROM paper_concepts pc
                JOIN paper_topics pt ON pt.paper_id = pc.paper_id
                JOIN topics t ON t.id = pt.topic_id AND t.is_active = 1
                WHERE pc.concept_id = ?
                GROUP BY t.id
                ORDER BY cnt DESC, t.name ASC
                """,
                (cid,),
            ).fetchall()
        ]

        # Top 14 co-occurring concepts ranked by shared papers (zero-CPU local ego neighborhood)
        rel_rows = conn.execute(
            """
            SELECT c2.id, c2.slug, c2.canonical_name, c2.tier, c2.paper_count,
                   COUNT(DISTINCT pc2.paper_id) AS shared_papers
            FROM paper_concepts pc1
            JOIN paper_concepts pc2 ON pc2.paper_id = pc1.paper_id AND pc2.concept_id != pc1.concept_id
            JOIN concepts c2 ON c2.id = pc2.concept_id AND c2.tier != 'archive' AND COALESCE(c2.is_hidden, 0) = 0
            WHERE pc1.concept_id = ?
            GROUP BY c2.id
            ORDER BY shared_papers DESC, c2.paper_count DESC, c2.canonical_name ASC
            LIMIT 14
            """,
            (cid,),
        ).fetchall()

        rel_ids = [int(x["id"]) for x in rel_rows]
        rel_primary_topic: dict[int, tuple[str, str]] = {}
        neighbor_edges: list[dict[str, Any]] = []
        if rel_ids:
            ph = ",".join("?" for _ in rel_ids)
            pt_rows = conn.execute(
                f"""
                SELECT pc.concept_id, t.name, t.color, COUNT(DISTINCT pc.paper_id) AS cnt
                FROM paper_concepts pc
                JOIN paper_topics pt ON pt.paper_id = pc.paper_id
                JOIN topics t ON t.id = pt.topic_id AND t.is_active = 1 AND t.tier IN ('core', 'active')
                WHERE pc.concept_id IN ({ph})
                GROUP BY pc.concept_id, t.id
                ORDER BY pc.concept_id, cnt DESC
                """,
                rel_ids,
            ).fetchall()
            for ptr in pt_rows:
                rcid = int(ptr["concept_id"])
                if rcid not in rel_primary_topic:
                    rel_primary_topic[rcid] = (ptr["name"], ptr["color"] or "#4f46e5")

            # Inter-neighbor co-occurrence links (weight >= 2 shared papers) for clean cluster edges
            id_to_slug = {int(x["id"]): x["slug"] for x in rel_rows}
            edge_rows = conn.execute(
                f"""
                SELECT pc1.concept_id AS a, pc2.concept_id AS b, COUNT(DISTINCT pc1.paper_id) AS w
                FROM paper_concepts pc1
                JOIN paper_concepts pc2 ON pc2.paper_id = pc1.paper_id AND pc2.concept_id > pc1.concept_id
                WHERE pc1.concept_id IN ({ph}) AND pc2.concept_id IN ({ph})
                GROUP BY pc1.concept_id, pc2.concept_id
                HAVING COUNT(DISTINCT pc1.paper_id) >= 2
                ORDER BY w DESC
                LIMIT 28
                """,
                [*rel_ids, *rel_ids],
            ).fetchall()
            for er in edge_rows:
                neighbor_edges.append(
                    {"source": id_to_slug[int(er["a"])], "target": id_to_slug[int(er["b"])], "weight": int(er["w"])}
                )

        related_concepts = [
            {
                "id": int(x["id"]),
                "slug": x["slug"],
                "canonical_name": x["canonical_name"],
                "tier": x["tier"],
                "paper_count": int(x["paper_count"]),
                "shared_papers": int(x["shared_papers"]),
                "primary_topic_name": rel_primary_topic.get(int(x["id"]), ("", "#6366f1"))[0],
                "primary_topic_color": rel_primary_topic.get(int(x["id"]), ("", "#6366f1"))[1],
            }
            for x in rel_rows
        ]

        return {
            "id": cid,
            "slug": r["slug"],
            "canonical_name": r["canonical_name"],
            "aliases": json.loads(r["aliases_json"] or "[]"),
            "tier": r["tier"],
            "overview": r["overview"],
            "overview_status": overview_status(r),
            "key_papers_md": r["key_papers_md"],
            "open_questions": r["open_questions"],
            "connections_md": r["connections_md"],
            "body_md": r["body_md"],
            "user_notes": r["user_notes"],
            "paper_count": r["paper_count"],
            "is_hidden": bool(r["is_hidden"]),
            "topics": concept_topics,
            "related_concepts": related_concepts,
            "neighbor_edges": neighbor_edges,
            "papers": papers,
        }
    finally:
        conn.close()


@app.patch("/api/concepts/{slug}")
def update_concept(slug: str, body: ConceptUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT id FROM concepts WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Concept not found")
        cid = r["id"]
        updates, vals = [], []
        if body.canonical_name is not None:
            updates.append("canonical_name = ?")
            vals.append(body.canonical_name)
        if body.aliases is not None:
            updates.append("aliases_json = ?")
            vals.append(json.dumps(body.aliases))
        if body.tier is not None:
            updates.append("tier = ?")
            vals.append(body.tier)
        if body.overview is not None:
            # Same path as the agent's rewrites: keeps the old text and the page's Overview section.
            write_overview(conn, cid, body.overview)
            conn.commit()
        if body.open_questions is not None:
            updates.append("open_questions = ?")
            vals.append(body.open_questions)
        if body.user_notes is not None:
            updates.append("user_notes = ?")
            vals.append(body.user_notes)
        if body.is_hidden is not None:
            conn.execute("UPDATE concepts SET is_hidden = ? WHERE id = ?", (1 if body.is_hidden else 0, cid))
            conn.commit()
        if updates:
            updates.append("updated_at = datetime('now')")
            conn.execute(f"UPDATE concepts SET {', '.join(updates)} WHERE id = ?", [*vals, cid])
            conn.commit()
            sync_concept_fts(conn, cid)
            embed_single_concept(conn, cid)
            conn.commit()
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


# ---- Topics, Plans, Collections & Proposals ----
# ---- Topic primers (backend/ingest/primers.py) ----
@app.get("/api/primers/status")
def primers_status() -> dict[str, Any]:
    """Whether Synthesize Primer Now can run (an OpenAI or Gemini key), with which model pattern."""
    return primer_status()


@app.get("/api/topics/{slug}/primer")
def topic_primer(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        return get_primer(conn, slug)
    except PrimerError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


@app.post("/api/topics/{slug}/primer/queue")
def queue_topic_primer(slug: str) -> dict[str, Any]:
    """Queue (or re-queue, to refresh) a primer for the daily agent run."""
    conn = get_conn()
    try:
        return queue_primer(conn, slug)
    except PrimerError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


@app.delete("/api/topics/{slug}/primer/queue")
def cancel_topic_primer(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        return cancel_primer_queue(conn, slug)
    except PrimerError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


class PrimerSynthReq(BaseModel):
    provider: str = "auto"


@app.post("/api/topics/{slug}/primer/synthesize")
async def synthesize_topic_primer(slug: str, body: PrimerSynthReq | None = None) -> dict[str, Any]:
    """Synthesize Primer Now: a heavier API model with web search (costs an API call)."""
    conn = get_conn()
    try:
        get_primer(conn, slug)
    except PrimerError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()
    try:
        return await synthesize_primer(get_conn, slug, (body.provider if body else "auto") or "auto")
    except PrimerConfigError as e:
        raise HTTPException(400, str(e))
    except PrimerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/topics/{slug}/primer-prompt")
def topic_primer_prompt(slug: str) -> dict[str, Any]:
    """A `$0` prompt for a desktop agent to write this primer now with skills/topic-primer/SKILL.md."""
    conn = get_conn()
    try:
        return {"slug": slug, "prompt": primer_prompt(conn, slug, str(ROOT_DIR))}
    except PrimerError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


@app.get("/api/topics")
def list_topics() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT t.*,
                   COUNT(DISTINCT pt.paper_id) AS paper_count,
                   COUNT(DISTINCT CASE WHEN tr.status = 'pinned' THEN tr.researcher_id END) AS pinned_pi_count,
                   MAX(tp.status) AS primer_row_status,
                   MAX(LENGTH(COALESCE(tp.primer_md, ''))) AS primer_len,
                   MAX(tp.generated_at) AS primer_generated_at
            FROM topics t
            LEFT JOIN paper_topics pt ON pt.topic_id = t.id
            LEFT JOIN topic_researchers tr ON tr.topic_id = t.id
            LEFT JOIN topic_primers tp ON tp.topic_id = t.id
            GROUP BY t.id ORDER BY t.sort_order ASC, t.id ASC
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            d["is_archived"] = bool(d.get("is_archived"))
            d["seed_queries"] = json.loads(d.pop("seed_queries_json") or "[]")
            row_status, plen = d.pop("primer_row_status", None), d.pop("primer_len", 0) or 0
            d["primer_status"] = "ready" if plen else ("queued" if row_status == "queued" else "none")
            d["primer_queued"] = row_status == "queued"
            d["primer_generated_at"] = d.get("primer_generated_at") or ""
            out.append(d)
        return out
    finally:
        conn.close()


@app.post("/api/topics")
def create_topic(body: TopicCreate) -> dict[str, Any]:
    conn = get_conn()
    try:
        slug = body.slug or _slugify(body.name)
        conn.execute(
            """
            INSERT INTO topics (slug, name, tier, description, scope_guards, seed_queries_json, color, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (slug, body.name, body.tier, body.description, body.scope_guards, json.dumps(body.seed_queries), body.color),
        )
        tid = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()[0]
        conn.commit()
        # New topics get a primer from the next daily agent run (Synthesize Primer Now is optional).
        queue_primer(conn, slug)
        embed_single_topic(conn, tid)
        export_yaml_configs(conn)
        # Auto-backfill high-confidence existing paper matches (sim >= 0.78)
        auto_added = 0
        try:
            import numpy as np
            from backend.db.embeddings import load_embedding_matrix

            emb_row = conn.execute(
                "SELECT vector FROM embeddings WHERE entity_type = 'topic' AND entity_id = ? AND field = 'main'",
                (tid,),
            ).fetchone()
            if emb_row:
                tvec = np.frombuffer(emb_row["vector"], dtype=np.float32)
                pids, mat = load_embedding_matrix(conn, "paper", "main")
                if pids:
                    sims = mat @ tvec
                    for idx in sims.argsort()[::-1][:60]:
                        sc = float(sims[int(idx)])
                        if sc < 0.78:
                            break
                        cur = conn.execute(
                            "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, 0, ?)",
                            (pids[int(idx)], tid, sc),
                        )
                        auto_added += cur.rowcount
                    conn.commit()
        except Exception:
            pass
        return {"ok": True, "id": tid, "slug": slug, "auto_backfilled": auto_added}
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"Topic slug '{body.slug or _slugify(body.name)}' already exists")
    finally:
        conn.close()


@app.patch("/api/topics/{slug}")
def update_topic(slug: str, body: TopicUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Topic not found")
        tid = row["id"]
        updates, vals = [], []
        if body.name is not None:
            updates.append("name = ?")
            vals.append(body.name)
        if body.tier is not None:
            updates.append("tier = ?")
            vals.append(body.tier)
        if body.description is not None:
            updates.append("description = ?")
            vals.append(body.description)
        if body.scope_guards is not None:
            updates.append("scope_guards = ?")
            vals.append(body.scope_guards)
        if body.seed_queries is not None:
            updates.append("seed_queries_json = ?")
            vals.append(json.dumps(body.seed_queries))
        if body.color is not None:
            updates.append("color = ?")
            vals.append(body.color)
        if body.is_archived is not None:
            # Archiving also pauses the topic so sweeps and ranking skip it; unarchiving resumes it.
            updates.append("is_archived = ?")
            vals.append(1 if body.is_archived else 0)
            updates.append("is_active = ?")
            vals.append(0 if body.is_archived else 1)
        elif body.is_active is not None:
            updates.append("is_active = ?")
            vals.append(1 if body.is_active else 0)
        if updates:
            updates.append("updated_at = datetime('now')")
            conn.execute(f"UPDATE topics SET {', '.join(updates)} WHERE id = ?", [*vals, tid])
            conn.commit()
            embed_single_topic(conn, tid)
            export_yaml_configs(conn)
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


@app.get("/api/topics/{slug}/researchers")
def list_topic_researchers(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        trow = conn.execute("SELECT id, slug, name FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not trow:
            raise HTTPException(404, "Topic not found")
        rows = conn.execute(
            """
            SELECT r.id, r.openalex_author_id, r.name, r.affiliation, r.h_index, r.works_count,
                   tr.role, tr.status, tr.pi_score, tr.field_works, tr.field_cites,
                   tr.recent_works, tr.local_count, tr.local_starred, tr.signature_papers_json,
                   tr.updated_at
            FROM topic_researchers tr
            JOIN researchers r ON r.id = tr.researcher_id
            WHERE tr.topic_id = ?
            ORDER BY CASE tr.status WHEN 'pinned' THEN 0 WHEN 'suggested' THEN 1 ELSE 2 END,
                     tr.pi_score DESC, r.h_index DESC
            """,
            (trow["id"],),
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["signature_papers"] = json.loads(d.pop("signature_papers_json") or "[]")
            # Hydrate papers/manuscripts by this researcher already in our local SQLite DB
            rname = (d.get("name") or "").strip()
            lib_papers: list[dict[str, Any]] = []
            if rname and len(rname) >= 4:
                like_full = f"%{rname.lower()}%"
                # Also match "Initial Lastname" (e.g. "A Madabhushi" for "Anant Madabhushi")
                parts = rname.split()
                like_init = f"%{parts[0][0].lower()}. {parts[-1].lower()}%" if len(parts) >= 2 else like_full
                like_init2 = f"%{parts[0][0].lower()} {parts[-1].lower()}%" if len(parts) >= 2 else like_full
                prows = conn.execute(
                    """
                    SELECT p.id, p.slug, p.title, p.venue, p.pub_date, p.is_starred, p.confidence,
                           EXISTS(SELECT 1 FROM paper_topics pt WHERE pt.paper_id = p.id AND pt.topic_id = ?) AS in_topic
                    FROM papers p
                    WHERE lower(p.senior_author) LIKE ? OR lower(p.authors) LIKE ?
                       OR lower(p.senior_author) LIKE ? OR lower(p.senior_author) LIKE ?
                    ORDER BY in_topic DESC, p.is_starred DESC, p.pub_date DESC
                    LIMIT 8
                    """,
                    (trow["id"], like_full, like_full, like_init, like_init2),
                ).fetchall()
                lib_papers = [
                    {
                        "id": pr["id"],
                        "slug": pr["slug"],
                        "title": pr["title"],
                        "venue": pr["venue"],
                        "pub_date": pr["pub_date"],
                        "is_starred": bool(pr["is_starred"]),
                        "confidence": pr["confidence"],
                        "in_topic": bool(pr["in_topic"]),
                    }
                    for pr in prows
                ]
            d["library_papers"] = lib_papers
            items.append(d)
        return {
            "topic_slug": slug,
            "pinned": [x for x in items if x["status"] == "pinned"],
            "suggested": [x for x in items if x["status"] == "suggested" and x["role"] == "pi"],
            "rising": [x for x in items if x["status"] == "suggested" and x["role"] == "rising"],
            "muted": [x for x in items if x["status"] == "muted"],
        }
    finally:
        conn.close()


@app.post("/api/topics/{slug}/researchers/discover")
def api_discover_topic_researchers(slug: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    conn = get_conn()
    try:
        custom_q = (body or {}).get("queries")
        if isinstance(custom_q, str):
            custom_q = [x.strip() for x in custom_q.split("\n") if x.strip()]
        summary = discover_and_store_topic_labs(conn, slug, custom_queries=custom_q or None)
        roster = list_topic_researchers(slug)
        return {"ok": True, "summary": summary, **roster}
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


@app.post("/api/topics/{slug}/researchers/add")
def api_add_topic_researcher(slug: str, body: dict[str, Any]) -> dict[str, Any]:
    conn = get_conn()
    try:
        return add_researcher_by_name(conn, slug, str(body.get("query") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@app.patch("/api/topics/{slug}/researchers/{researcher_id}")
def api_update_topic_researcher(slug: str, researcher_id: int, body: dict[str, Any]) -> dict[str, Any]:
    status = str(body.get("status") or "").strip().lower()
    if status not in {"pinned", "suggested", "muted"}:
        raise HTTPException(400, "status must be pinned, suggested, or muted")
    conn = get_conn()
    try:
        trow = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not trow:
            raise HTTPException(404, "Topic not found")
        cur = conn.execute(
            "UPDATE topic_researchers SET status = ?, updated_at = datetime('now') WHERE topic_id = ? AND researcher_id = ?",
            (status, trow["id"], researcher_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "Researcher link not found for topic")
        conn.commit()
        return {"ok": True, "topic_slug": slug, "researcher_id": researcher_id, "status": status}
    finally:
        conn.close()


@app.get("/api/researchers/{researcher_id}/recent")
def api_researcher_recent(researcher_id: int, days: int = 180, senior_only: bool = True) -> dict[str, Any]:
    conn = get_conn()
    try:
        return fetch_researcher_recent_works(conn, researcher_id, days=days, senior_only=senior_only)
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        conn.close()


@app.get("/api/researchers/pivots")
def api_researcher_pivots(days: int = 90) -> dict[str, Any]:
    conn = get_conn()
    try:
        pivots = detect_lab_pivots(conn, recent_days=days)
        return {"days": days, "total": len(pivots), "pivots": pivots}
    finally:
        conn.close()


@app.get("/api/topics/{slug}/matches")
def preview_topic_matches(slug: str, min_similarity: float = 0.72, limit: int = 60) -> dict[str, Any]:
    """Find existing papers in the DB that semantically match a topic."""
    import numpy as np
    from backend.db.embeddings import load_embedding_matrix

    conn = get_conn()
    try:
        topic = conn.execute("SELECT * FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not topic:
            raise HTTPException(404, "Topic not found")
        emb_row = conn.execute(
            "SELECT vector FROM embeddings WHERE entity_type = 'topic' AND entity_id = ? AND field = 'main'",
            (topic["id"],),
        ).fetchone()
        if not emb_row:
            embed_single_topic(conn, topic["id"])
            emb_row = conn.execute(
                "SELECT vector FROM embeddings WHERE entity_type = 'topic' AND entity_id = ? AND field = 'main'",
                (topic["id"],),
            ).fetchone()
        if not emb_row:
            return {"topic": slug, "items": []}

        tvec = np.frombuffer(emb_row["vector"], dtype=np.float32)
        pids, mat = load_embedding_matrix(conn, "paper", "main")
        if not pids:
            return {"topic": slug, "items": []}

        sims = mat @ tvec
        existing_pids = {
            r[0] for r in conn.execute("SELECT paper_id FROM paper_topics WHERE topic_id = ?", (topic["id"],)).fetchall()
        }
        order = sims.argsort()[::-1]
        matched: list[tuple[int, float]] = []
        for idx in order:
            sim = float(sims[int(idx)])
            if sim < min_similarity:
                break
            matched.append((pids[int(idx)], sim))
            if len(matched) >= limit:
                break

        if not matched:
            return {"topic": slug, "items": []}
        ph = ",".join("?" for _ in matched)
        rows = conn.execute(
            f"SELECT id, slug, title, venue, pub_date, confidence, key_takeaway, substr(summary, 1, 220) AS summary FROM papers WHERE id IN ({ph})",
            [pid for pid, _ in matched],
        ).fetchall()
        by_id = {r["id"]: dict(r) for r in rows}
        items = []
        for pid, sim in matched:
            if pid in by_id:
                items.append({**by_id[pid], "similarity": round(sim, 3), "already_assigned": pid in existing_pids})
        return {"topic": slug, "total": len(items), "items": items}
    finally:
        conn.close()


@app.post("/api/topics/{slug}/backfill")
def backfill_topic_papers(slug: str, body: TopicBackfillReq) -> dict[str, Any]:
    """Assign matching existing papers to a topic."""
    conn = get_conn()
    try:
        topic = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
        if not topic:
            raise HTTPException(404, "Topic not found")
        tid = topic["id"]

        if body.paper_ids is not None:
            pairs = [(pid, 1.0) for pid in body.paper_ids]
        else:
            preview = preview_topic_matches(slug, min_similarity=body.min_similarity, limit=body.max_papers)
            pairs = [(it["id"], it["similarity"]) for it in preview["items"]]

        before = conn.execute("SELECT COUNT(*) FROM paper_topics WHERE topic_id = ?", (tid,)).fetchone()[0]
        for pid, sc in pairs:
            # Papers you picked by hand are linked even if you removed the topic from them before;
            # automatic matches skip those papers.
            link_paper_topic(conn, pid, tid, score=sc, source="user" if body.paper_ids is not None else "agent")
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM paper_topics WHERE topic_id = ?", (tid,)).fetchone()[0]
        return {"ok": True, "slug": slug, "added": total - before, "total_papers": total}
    finally:
        conn.close()


@app.get("/api/plans")
def list_plans() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT rp.*, COUNT(pp.paper_id) AS paper_count
            FROM research_plans rp LEFT JOIN paper_plans pp ON pp.plan_id = rp.id
            GROUP BY rp.id ORDER BY rp.id ASC
            """
        ).fetchall()
        return [{**dict(r), "is_active": bool(r["is_active"])} for r in rows]
    finally:
        conn.close()


@app.post("/api/plans")
def create_plan(body: PlanCreate) -> dict[str, Any]:
    conn = get_conn()
    try:
        slug = body.slug or _slugify(body.name)
        conn.execute(
            "INSERT INTO research_plans (slug, name, description, color, is_active) VALUES (?, ?, ?, ?, 1)",
            (slug, body.name, body.description, body.color),
        )
        conn.commit()
        export_yaml_configs(conn)
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


@app.patch("/api/plans/{slug}")
def update_plan(slug: str, body: PlanUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        updates, vals = [], []
        if body.name is not None:
            updates.append("name = ?")
            vals.append(body.name)
        if body.description is not None:
            updates.append("description = ?")
            vals.append(body.description)
        if body.color is not None:
            updates.append("color = ?")
            vals.append(body.color)
        if body.is_active is not None:
            updates.append("is_active = ?")
            vals.append(1 if body.is_active else 0)
        if updates:
            updates.append("updated_at = datetime('now')")
            conn.execute(f"UPDATE research_plans SET {', '.join(updates)} WHERE slug = ?", [*vals, slug])
            conn.commit()
            export_yaml_configs(conn)
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


@app.get("/api/sources")
def list_sources(kind: str | None = None) -> dict[str, Any]:
    conn = get_conn()
    try:
        where = "WHERE kind = ?" if kind else ""
        params = (kind,) if kind else ()
        rows = conn.execute(
            f"SELECT * FROM sources {where} ORDER BY is_active DESC, category ASC, name ASC",
            params,
        ).fetchall()
        items = [{**dict(r), "is_active": bool(r["is_active"])} for r in rows]
        categories = sorted({x["category"] for x in items if x.get("category")})
        return {
            "total": len(items),
            "active": sum(1 for x in items if x["is_active"]),
            "with_openalex_id": sum(1 for x in items if x["is_active"] and x.get("openalex_id")),
            "missing_openalex_id": sum(1 for x in items if x["is_active"] and not x.get("openalex_id")),
            "categories": categories,
            "items": items,
        }
    finally:
        conn.close()


@app.get("/api/sources/search-openalex")
def search_openalex_sources(q: str = Query(..., min_length=2)) -> dict[str, Any]:
    """Search OpenAlex's global Sources index across any discipline to add verified journals."""
    import urllib.parse
    from backend.ingest.sources import OA_API_KEY, OA_MAILTO, _http_get_json

    params = {"search": q.strip(), "filter": "type:journal", "per-page": "12"}
    if OA_MAILTO:
        params["mailto"] = OA_MAILTO
    if OA_API_KEY:
        params["api_key"] = OA_API_KEY
    data = _http_get_json("https://api.openalex.org/sources?" + urllib.parse.urlencode(params)) or {}

    conn = get_conn()
    try:
        existing_ids = {
            r[0].upper()
            for r in conn.execute("SELECT openalex_id FROM sources WHERE openalex_id != ''").fetchall()
        }
        existing_names = {r[0].lower() for r in conn.execute("SELECT name FROM sources").fetchall()}
    finally:
        conn.close()

    results = []
    for s in data.get("results") or []:
        sid = (s.get("id") or "").rsplit("/", 1)[-1]
        dname = (s.get("display_name") or "").strip()
        if not dname:
            continue
        results.append(
            {
                "openalex_id": sid,
                "name": dname,
                "host_organization": s.get("host_organization_name") or "",
                "homepage_url": s.get("homepage_url") or "",
                "works_count": int(s.get("works_count") or 0),
                "cited_by_count": int(s.get("cited_by_count") or 0),
                "is_oa": bool(s.get("is_oa")),
                "already_tracked": (sid.upper() in existing_ids) or (dname.lower() in existing_names),
            }
        )
    return {"query": q, "results": results}


@app.post("/api/sources")
def create_source(body: SourceCreate) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Source name is required")
    oa_id = body.openalex_id.strip().rsplit("/", 1)[-1]
    conn = get_conn()
    try:
        existing = None
        if oa_id:
            existing = conn.execute(
                "SELECT id FROM sources WHERE lower(openalex_id) = lower(?) LIMIT 1", (oa_id,)
            ).fetchone()
        if not existing:
            existing = conn.execute(
                "SELECT id FROM sources WHERE lower(name) = lower(?) LIMIT 1", (name,)
            ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE sources
                SET is_active = 1,
                    openalex_id = CASE WHEN ? != '' THEN ? ELSE openalex_id END,
                    url = CASE WHEN ? != '' THEN ? ELSE url END,
                    category = CASE WHEN ? != '' THEN ? ELSE category END,
                    notes = CASE WHEN ? != '' THEN ? ELSE notes END
                WHERE id = ?
                """,
                (
                    oa_id,
                    oa_id,
                    body.url.strip(),
                    body.url.strip(),
                    body.category.strip(),
                    body.category.strip(),
                    body.notes.strip(),
                    body.notes.strip(),
                    existing["id"],
                ),
            )
            sid = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO sources (name, kind, category, url, openalex_id, notes, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    body.kind.strip() or "journal",
                    body.category.strip() or "General",
                    body.url.strip(),
                    oa_id,
                    body.notes.strip(),
                    1 if body.is_active else 0,
                ),
            )
            sid = cur.lastrowid
        conn.commit()
        export_yaml_configs(conn)
        return {"ok": True, "id": sid}
    finally:
        conn.close()


@app.patch("/api/sources/{source_id}")
def update_source(source_id: int, body: SourceUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Source not found")
        updates, vals = [], []
        if body.name is not None and body.name.strip():
            updates.append("name = ?")
            vals.append(body.name.strip())
        if body.category is not None:
            updates.append("category = ?")
            vals.append(body.category.strip())
        if body.url is not None:
            updates.append("url = ?")
            vals.append(body.url.strip())
        if body.openalex_id is not None:
            updates.append("openalex_id = ?")
            vals.append(body.openalex_id.strip().rsplit("/", 1)[-1])
        if body.notes is not None:
            updates.append("notes = ?")
            vals.append(body.notes.strip())
        if body.is_active is not None:
            updates.append("is_active = ?")
            vals.append(1 if body.is_active else 0)
        if updates:
            conn.execute(f"UPDATE sources SET {', '.join(updates)} WHERE id = ?", [*vals, source_id])
            conn.commit()
            export_yaml_configs(conn)
        return {"ok": True, "id": source_id}
    finally:
        conn.close()


@app.delete("/api/sources/{source_id}")
def delete_source(source_id: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Source not found")
        conn.commit()
        export_yaml_configs(conn)
        return {"ok": True, "id": source_id}
    finally:
        conn.close()


@app.get("/api/collections")
def list_collections() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT c.*, COUNT(pc.paper_id) AS paper_count FROM collections c LEFT JOIN paper_collections pc ON pc.collection_id = c.id GROUP BY c.id ORDER BY c.id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/collections")
def create_collection(body: CollectionCreate) -> dict[str, Any]:
    name = _clean_collection_name(body.name)
    color = _check_collection_color(body.color)
    conn = get_conn()
    try:
        if _collection_name_taken(conn, name):
            raise HTTPException(409, f"There is already a collection called \"{name}\".")
        # The slug is the collection's permanent id (filters and exports use it); renaming keeps it.
        base = _slugify(body.slug or name) or "collection"
        slug, n = base, 2
        while conn.execute("SELECT 1 FROM collections WHERE slug = ?", (slug,)).fetchone():
            slug, n = f"{base}-{n}", n + 1
        conn.execute(
            "INSERT INTO collections (slug, name, description, color) VALUES (?, ?, ?, ?)",
            (slug, name, (body.description or "").strip(), color),
        )
        conn.commit()
        return {"ok": True, "slug": slug, "name": name, "color": color}
    finally:
        conn.close()


@app.patch("/api/collections/{slug}")
def update_collection(slug: str, body: CollectionUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM collections WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Collection not found")
        sets: list[str] = []
        vals: list[Any] = []
        if body.name is not None:
            name = _clean_collection_name(body.name)
            if _collection_name_taken(conn, name, except_id=row[0]):
                raise HTTPException(409, f"There is already a collection called \"{name}\".")
            sets.append("name = ?")
            vals.append(name)
        if body.color is not None:
            sets.append("color = ?")
            vals.append(_check_collection_color(body.color))
        if body.description is not None:
            sets.append("description = ?")
            vals.append(body.description.strip())
        if body.is_hidden is not None:
            sets.append("is_hidden = ?")
            vals.append(1 if body.is_hidden else 0)
        if sets:
            conn.execute(f"UPDATE collections SET {', '.join(sets)} WHERE id = ?", (*vals, row[0]))
            conn.commit()
        out = conn.execute(
            "SELECT slug, name, description, color, is_hidden FROM collections WHERE id = ?", (row[0],)
        ).fetchone()
        return {"ok": True, **dict(out)}
    finally:
        conn.close()


@app.delete("/api/collections/{slug}")
def delete_collection(slug: str, confirm: str = "") -> dict[str, Any]:
    """Delete a collection. Its papers stay in the library; they only leave this collection."""
    if confirm != slug:
        raise HTTPException(400, "Pass ?confirm=<slug> to delete this collection.")
    conn = get_conn()
    try:
        row = conn.execute("SELECT id FROM collections WHERE slug = ?", (slug,)).fetchone()
        if not row:
            raise HTTPException(404, "Collection not found")
        n = conn.execute("SELECT COUNT(*) FROM paper_collections WHERE collection_id = ?", (row[0],)).fetchone()[0]
        conn.execute("DELETE FROM paper_collections WHERE collection_id = ?", (row[0],))
        conn.execute("DELETE FROM collections WHERE id = ?", (row[0],))
        conn.commit()
        return {"ok": True, "papers_unlinked": n}
    finally:
        conn.close()


@app.get("/api/proposals")
def list_proposals() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM topic_proposals ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'watch' THEN 1 WHEN 'approved' THEN 2 ELSE 3 END, proposed_date DESC"
        ).fetchall()
        return [
            {**dict(r), "supporting_paper_slugs": json.loads(r["supporting_paper_slugs_json"] or "[]")}
            for r in rows
        ]
    finally:
        conn.close()


@app.get("/api/proposals/{proposal_id}")
def get_proposal(proposal_id: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM topic_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Proposal not found")
        d = dict(row)
        slugs = json.loads(d.get("supporting_paper_slugs_json") or "[]")
        d["supporting_paper_slugs"] = slugs
        papers = []
        if slugs:
            ph = ",".join("?" for _ in slugs)
            p_rows = conn.execute(
                f"SELECT slug, title, authors, venue, pub_date, confidence, key_takeaway, url FROM papers WHERE slug IN ({ph})",
                slugs,
            ).fetchall()
            by_slug = {r["slug"]: dict(r) for r in p_rows}
            papers = [by_slug[s] for s in slugs if s in by_slug]
        d["supporting_papers"] = papers
        return d
    finally:
        conn.close()


@app.patch("/api/proposals/{proposal_id}")
def update_proposal(proposal_id: int, body: ProposalUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM topic_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Proposal not found")
        conn.execute(
            "UPDATE topic_proposals SET status = ?, notes = COALESCE(?, notes), updated_at = datetime('now') WHERE id = ?",
            (body.status, body.notes, proposal_id),
        )
        created_topic = None
        if body.status == "approved" and body.create_topic:
            tslug = row["slug"]
            conn.execute(
                """
                INSERT OR IGNORE INTO topics (slug, name, tier, description, seed_queries_json, color, is_active)
                VALUES (?, ?, ?, ?, ?, '#0ea5e9', 1)
                """,
                (tslug, row["title"], body.topic_tier, row["summary"][:600], json.dumps([row["title"]])),
            )
            tid = conn.execute("SELECT id FROM topics WHERE slug = ?", (tslug,)).fetchone()[0]
            conn.commit()
            if not conn.execute("SELECT 1 FROM topic_primers WHERE topic_id = ?", (tid,)).fetchone():
                try:
                    seed_primer_from_signal(conn, tslug, row["brief_md"] or "")
                except PrimerError:
                    queue_primer(conn, tslug)
            embed_single_topic(conn, tid)
            export_yaml_configs(conn)
            created_topic = tslug
        conn.commit()
        return {"ok": True, "status": body.status, "created_topic": created_topic}
    finally:
        conn.close()


# ---- Surveys ----
@app.get("/api/surveys")
def list_surveys(q: str = "") -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        if q.strip():
            rows = conn.execute(
                """
                SELECT s.id, s.slug, s.title, s.date, s.question, s.category, s.survey_method,
                       s.is_pinned, s.status, s.updated_at,
                       COUNT(sp.paper_id) AS linked_papers_count
                FROM surveys_fts f
                JOIN surveys s ON s.id = f.survey_id
                LEFT JOIN survey_papers sp ON sp.survey_id = s.id
                WHERE surveys_fts MATCH ?
                GROUP BY s.id
                ORDER BY s.is_pinned DESC,
                         CASE s.status WHEN 'living' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                         s.date DESC, s.title ASC
                """,
                (q.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT s.id, s.slug, s.title, s.date, s.question, s.category, s.survey_method,
                       s.is_pinned, s.status, s.updated_at,
                       COUNT(sp.paper_id) AS linked_papers_count
                FROM surveys s LEFT JOIN survey_papers sp ON sp.survey_id = s.id
                GROUP BY s.id
                ORDER BY s.is_pinned DESC,
                         CASE s.status WHEN 'living' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                         s.date DESC, s.title ASC
                """
            ).fetchall()
        return [{**dict(r), "is_pinned": bool(r["is_pinned"]), "status": r["status"] or "living"} for r in rows]
    finally:
        conn.close()


@app.post("/api/surveys")
def create_survey(body: SurveyCreate) -> dict[str, Any]:
    conn = get_conn()
    try:
        return save_survey(conn, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@app.get("/api/surveys/{slug}")
def get_survey(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM surveys WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Survey not found")
        papers = [
            dict(p)
            for p in conn.execute(
                "SELECT p.slug, p.title, p.venue, p.pub_date, p.confidence, p.is_read FROM survey_papers sp JOIN papers p ON p.id = sp.paper_id WHERE sp.survey_id = ? ORDER BY p.pub_date DESC",
                (r["id"],),
            ).fetchall()
        ]
        return {**dict(r), "is_pinned": bool(r["is_pinned"]), "status": r["status"] or "living", "papers": papers}
    finally:
        conn.close()


@app.get("/api/surveys/{slug}/markdown")
def download_survey_markdown(slug: str) -> Response:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM surveys WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Survey not found")
        fm = [
            "---",
            f'title: "{(r["title"] or "").replace(chr(34), chr(39))}"',
            f'date: "{r["date"] or ""}"',
            f'category: "{r["category"] or ""}"',
            f'status: "{r["status"] or "living"}"',
            "---",
            "",
        ]
        md = "\n".join(fm) + (r["body_md"] or "")
        if (r["user_notes"] or "").strip():
            md += "\n\n## Reader Notes\n\n" + r["user_notes"].strip() + "\n"
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "-", slug).strip("-")[:80] or "survey"
        return Response(
            content=md.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.md"'},
        )
    finally:
        conn.close()


@app.patch("/api/surveys/{slug}")
def update_survey(slug: str, body: SurveyUpdate) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT id, body_md FROM surveys WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Survey not found")
        sid = int(r["id"])
        updates, vals = [], []
        if body.title is not None and body.title.strip():
            updates.append("title = ?")
            vals.append(body.title.strip())
        if body.category is not None:
            updates.append("category = ?")
            vals.append(body.category.strip())
        if body.question is not None:
            updates.append("question = ?")
            vals.append(body.question.strip())
        if body.status is not None:
            st = body.status.strip().lower()
            if st not in {"living", "draft", "archived"}:
                raise HTTPException(400, "status must be living, draft, or archived")
            updates.append("status = ?")
            vals.append(st)
        if body.is_pinned is not None:
            updates.append("is_pinned = ?")
            vals.append(1 if body.is_pinned else 0)
        if body.user_notes is not None:
            updates.append("user_notes = ?")
            vals.append(body.user_notes)
        if body.body_md is not None:
            updates.append("body_md = ?")
            vals.append(body.body_md)
        if updates:
            updates.append("updated_at = datetime('now')")
            conn.execute(f"UPDATE surveys SET {', '.join(updates)} WHERE id = ?", [*vals, sid])
        if body.body_md is not None or body.paper_slugs is not None:
            new_body = body.body_md if body.body_md is not None else (r["body_md"] or "")
            pids = _extract_cited_paper_slugs(conn, new_body, body.paper_slugs)
            for pid in pids:
                conn.execute("INSERT OR IGNORE INTO survey_papers (survey_id, paper_id) VALUES (?, ?)", (sid, pid))
        conn.commit()
        sync_survey_fts(conn, sid)
        conn.commit()
        if body.title is not None or body.question is not None or body.body_md is not None:
            try:
                embed_single_survey(conn, sid)
            except Exception:
                pass
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


@app.delete("/api/surveys/{slug}")
def delete_survey(slug: str) -> dict[str, Any]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT id FROM surveys WHERE slug = ?", (slug,)).fetchone()
        if not r:
            raise HTTPException(404, "Survey not found")
        sid = int(r["id"])
        conn.execute("DELETE FROM surveys_fts WHERE survey_id = ?", (sid,))
        conn.execute("DELETE FROM embeddings WHERE entity_type = 'survey' AND entity_id = ?", (sid,))
        conn.execute("DELETE FROM surveys WHERE id = ?", (sid,))
        conn.commit()
        return {"ok": True, "slug": slug}
    finally:
        conn.close()


# ---- Queue, Inbox, Runs & Backup ----
class MetadataScanReq(BaseModel):
    limit: int = 10
    slug: str | None = None


@app.get("/api/metadata-suggestions")
def list_metadata_suggestions(status: str = "pending", limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT s.*, p.slug, p.title AS paper_title
            FROM metadata_suggestions s JOIN papers p ON p.id = s.paper_id
            WHERE s.status = ? ORDER BY s.paper_id, s.field LIMIT ?
            """,
            (status, limit),
        ).fetchall()
        counts = conn.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN metadata_checked_at != '' THEN 1 ELSE 0 END) AS checked
            FROM papers WHERE COALESCE(is_archived, 0) = 0 AND COALESCE(is_non_paper, 0) = 0
            """
        ).fetchone()
        pending = conn.execute("SELECT COUNT(*) FROM metadata_suggestions WHERE status = 'pending'").fetchone()[0]
        return {
            "items": [dict(r) for r in rows],
            "pending": pending,
            "papers_total": counts["total"] or 0,
            "papers_checked": counts["checked"] or 0,
        }
    finally:
        conn.close()


@app.post("/api/metadata-suggestions/scan")
def scan_metadata(body: MetadataScanReq) -> dict[str, Any]:
    """Look up `limit` unchecked papers (or one slug) in Crossref / arXiv / DBLP and store
    suggestions. Changes nothing on the papers themselves."""
    from backend.ingest.metadata_repair import scan

    conn = get_conn()
    try:
        return scan(conn, limit=max(1, min(body.limit, 50)), slug=body.slug or None)
    finally:
        conn.close()


@app.post("/api/metadata-suggestions/{sid}/apply")
def apply_metadata_suggestion(sid: int) -> dict[str, Any]:
    from backend.ingest.metadata_repair import apply_suggestion

    conn = get_conn()
    try:
        res = apply_suggestion(conn, sid)
        if not res.get("ok"):
            raise HTTPException(404 if res.get("error") == "not_found" else 409, res.get("error"))
        sync_paper_fts(conn, res["paper_id"])
        if res["field"] in ("title", "authors", "venue"):
            embed_single_paper(conn, res["paper_id"])
        conn.commit()
        return res
    finally:
        conn.close()


@app.post("/api/metadata-suggestions/{sid}/dismiss")
def dismiss_metadata_suggestion(sid: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        cur = conn.execute(
            "UPDATE metadata_suggestions SET status = 'dismissed', decided_at = datetime('now') WHERE id = ? AND status = 'pending'",
            (sid,),
        )
        conn.commit()
        if not cur.rowcount:
            raise HTTPException(404, "No pending suggestion with that id")
        return {"ok": True, "id": sid}
    finally:
        conn.close()


class RetractionCheckReq(BaseModel):
    scope: str = "key"  # "key" = starred, plan-linked or in a collection; "all" = every paper with a DOI
    limit: int = 400


@app.get("/api/reading/unfinished")
def unfinished_reading(limit: int = Query(8, ge=1, le=100)) -> dict[str, Any]:
    """Stale gems (deep reads never opened; papers starred 60+ days ago, still unread) and
    retracted papers, for the Queue & Health view. Archived and downvoted papers are left out."""
    conn = get_conn()
    try:
        from backend.db.search import _paper_filter_sql
        from backend.ingest.retractions import KEY_SCOPE_SQL

        def bucket(filters: dict[str, Any], order: str) -> dict[str, Any]:
            where, params = _paper_filter_sql(filters)
            count = conn.execute(f"SELECT COUNT(*) FROM papers p WHERE {where}", params).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT p.slug, p.title, p.venue, p.pub_date, p.date_added, p.is_starred, p.confidence,
                       COALESCE(NULLIF(p.starred_at, ''), p.date_added) AS starred_since
                FROM papers p WHERE {where} ORDER BY {order} LIMIT ?
                """,
                [*params, limit],
            ).fetchall()
            return {"count": count, "items": [dict(r) for r in rows]}

        conf_rank = "CASE p.confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"
        checked = conn.execute(
            f"""
            SELECT COUNT(*) AS in_scope,
                   SUM(CASE WHEN p.retraction_checked_at != '' THEN 1 ELSE 0 END) AS checked,
                   MAX(p.retraction_checked_at) AS last_checked
            FROM papers p
            WHERE p.doi != '' AND COALESCE(p.is_archived, 0) = 0 AND {KEY_SCOPE_SQL}
            """
        ).fetchone()
        return {
            "deep_read_unread": bucket({"stale": "deep"}, f"p.is_starred DESC, {conf_rank}, p.date_added ASC"),
            "starred_unread": bucket({"stale": "starred"}, "starred_since ASC"),
            "retracted": bucket({"retracted": True, "archived": "include"}, "p.title ASC"),
            "retraction_check": {
                "in_scope": checked["in_scope"] or 0,
                "checked": checked["checked"] or 0,
                "last_checked": checked["last_checked"] or "",
            },
        }
    finally:
        conn.close()


@app.post("/api/reading/check-retractions")
def check_retractions_now(body: RetractionCheckReq) -> dict[str, Any]:
    """Look up up to `limit` papers (never-checked first) in OpenAlex for retractions."""
    from backend.ingest.retractions import check_retractions

    conn = get_conn()
    try:
        return check_retractions(conn, scope="all" if body.scope == "all" else "key", limit=max(1, min(body.limit, 2000)))
    finally:
        conn.close()


@app.get("/api/queue")
def get_deep_read_queue() -> dict[str, Any]:
    conn = get_conn()
    try:
        pending = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, slug, title, authors, venue, pub_date, date_added, confidence,
                       is_starred, pdf_path, url, doi, arxiv_id, deep_read_status
                FROM papers
                WHERE deep_read_status = 'pending' AND COALESCE(is_archived, 0) = 0
                ORDER BY is_starred DESC, (pdf_path != '') DESC,
                         CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                         date_added ASC
                """
            ).fetchall()
        ]
        deferred = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, slug, title, authors, venue, pub_date, date_added, confidence,
                       is_starred, pdf_path, url, doi, arxiv_id, deferred_reason, deep_read_status
                FROM papers
                WHERE deep_read_status = 'deferred' AND COALESCE(is_archived, 0) = 0
                ORDER BY is_starred DESC, date_added DESC
                """
            ).fetchall()
        ]
        return {"pending": pending, "deferred": deferred}
    finally:
        conn.close()


@app.get("/api/inbox")
def list_inbox() -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM inbox_items ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/api/inbox")
def add_inbox_item(body: InboxCreate) -> dict[str, Any]:
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO inbox_items (url, title, notes, source, status) VALUES (?, ?, ?, ?, 'pending')",
            (body.url.strip(), body.title.strip(), body.notes.strip(), body.source),
        )
        conn.commit()
        return {"ok": True, "id": cur.lastrowid}
    finally:
        conn.close()


@app.delete("/api/inbox/{item_id}")
def delete_inbox_item(item_id: int) -> dict[str, Any]:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM inbox_items WHERE id = ?", (item_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.get("/api/runs")
def list_runs(limit: int = 50) -> list[dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{**dict(r), "details": json.loads(r["details_json"] or "{}")} for r in rows]
    finally:
        conn.close()


@app.post("/api/backup")
def api_backup() -> dict[str, Any]:
    res = run_safe_backup(sync_pdfs_to_icloud=True)
    conn = get_conn()
    try:
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        conn.execute(
            "INSERT INTO runs (task_name, started_at, finished_at, status, summary, details_json) VALUES ('backup', ?, ?, 'ok', ?, ?)",
            (now, now, f"SQLite snapshot ({res['size_mb']} MB), iCloud={res['icloud_synced']}", json.dumps(res)),
        )
        conn.commit()
    finally:
        conn.close()
    return res


app.include_router(ext_router)

# ---- Serve Built Frontend (production mode) ----
DIST_DIR = ROOT_DIR / "frontend" / "dist"
if DIST_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST_DIR / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        # Checked on every load, so a rebuilt app is picked up without a hard reload (assets are hashed).
        return FileResponse(str(DIST_DIR / "index.html"), headers={"Cache-Control": "no-cache"})
