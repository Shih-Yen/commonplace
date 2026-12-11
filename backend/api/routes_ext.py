"""Local browser-extension endpoints (/api/ext/v1) for direct page resolution and import."""
from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from backend.db.schema import get_conn
from backend.ingest import sources as ingest_sources
from backend.ingest.external_search import _annotate_library_and_rank, _norm_arxiv, _norm_doi
from backend.ingest.import_prep import load_tracked_researchers, prepare_import_item
from backend.ingest.page_meta import (
    is_boilerplate_title,
    normalize_identifiers,
    sanitize_source_url,
    title_key,
)
from backend.ingest.pdf_identify import identify_pdf
from backend.ingest.provenance import assess_paper_confidence, format_authors_preserving_last
from backend.ingest.writer import upsert_papers_batch

router = APIRouter(prefix="/api/ext/v1", tags=["extension"])

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_LOOKUP_TIMEOUT_S = 10.0


def _max_pdf_bytes() -> int:
    try:
        mb = int(os.environ.get("RF_MAX_PDF_MB", "200"))
    except ValueError:
        mb = 200
    return max(1, mb) * 1024 * 1024


def _coerce_authors(raw: Any) -> str:
    if isinstance(raw, list):
        names = [str(x).strip() for x in raw if str(x).strip()]
        return format_authors_preserving_last(names) if names else ""
    return str(raw or "").strip()


def _coerce_str(raw: Any) -> str:
    if isinstance(raw, list):
        return str(raw[0]).strip() if raw else ""
    return str(raw or "").strip()


def _clean_pdf_candidates(*groups: list[str] | str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for g in groups:
        vals = [g] if isinstance(g, str) else list(g or [])
        for raw in vals:
            u = (raw or "").strip()
            if not u or not re.match(r"^https?://", u, re.I):
                continue
            if re.match(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/", u, re.I):
                continue
            if u not in seen:
                seen.add(u)
                out.append(u)
            if len(out) >= 4:
                return out
    return out


def _pdf_count_for(conn: Any, row: Any) -> tuple[bool, int]:
    cnt = conn.execute("SELECT COUNT(*) FROM paper_pdfs WHERE paper_id = ?", (row["id"],)).fetchone()[0]
    has_pdf = bool(cnt > 0 or (row["pdf_path"] or "").strip())
    return has_pdf, int(cnt or (1 if has_pdf else 0))


def _find_existing_paper(
    conn: Any,
    *,
    doi: str = "",
    arxiv_id: str = "",
    pmid: str = "",
    pmcid: str = "",
    title: str = "",
) -> tuple[Any, str] | tuple[None, str]:
    ndoi = _norm_doi(doi)
    narx = _norm_arxiv(arxiv_id)
    npmid = (pmid or "").strip()
    npmcid = (pmcid or "").strip().upper()
    ntk = title_key(title)

    if ndoi:
        rows = conn.execute("SELECT * FROM papers WHERE doi != ''").fetchall()
        for r in rows:
            if _norm_doi(r["doi"] or "") == ndoi:
                return r, "doi"

    if narx:
        rows = conn.execute("SELECT * FROM papers WHERE arxiv_id != ''").fetchall()
        for r in rows:
            if _norm_arxiv(r["arxiv_id"] or "") == narx:
                return r, "arxiv"

    if npmid:
        r = conn.execute("SELECT * FROM papers WHERE pmid = ? AND pmid != '' LIMIT 1", (npmid,)).fetchone()
        if r:
            return r, "pmid"

    if npmcid:
        r = conn.execute("SELECT * FROM papers WHERE upper(pmcid) = ? AND pmcid != '' LIMIT 1", (npmcid,)).fetchone()
        if r:
            return r, "pmcid"

    if len(ntk) >= 12 and not is_boilerplate_title(title):
        for r in conn.execute("SELECT * FROM papers WHERE title != ''").fetchall():
            if title_key(r["title"] or "") == ntk:
                return r, "title"

    return None, ""


async def _lookup_any_identifier(ids: dict[str, str], page_url: str) -> dict[str, Any] | None:
    probes: list[str] = []
    if ids.get("doi"):
        probes.append(ids["doi"])
    if ids.get("arxiv_id"):
        probes.append(f"arXiv:{ids['arxiv_id']}")
    if ids.get("pmid"):
        probes.append(f"pmid:{ids['pmid']}")
    if ids.get("pmcid"):
        probes.append(f"pmcid:{ids['pmcid']}")
    if ids.get("biorxiv_id"):
        probes.append(ids["biorxiv_id"])
    if not probes and page_url and ("arxiv.org/" in page_url.lower() or "doi.org/" in page_url.lower()):
        probes.append(page_url)

    for probe in probes:
        try:
            res = await asyncio.wait_for(
                run_in_threadpool(ingest_sources.lookup_metadata, probe),
                timeout=_LOOKUP_TIMEOUT_S,
            )
            if res and res.get("title"):
                return res
        except (asyncio.TimeoutError, Exception):
            continue
    return None


async def _resolve_payload(
    *,
    page: dict[str, Any],
    raw_ids: dict[str, Any],
    pdf_candidates: list[str],
) -> dict[str, Any]:
    page_url = str(page.get("url") or "").strip()
    meta = page.get("meta") if isinstance(page.get("meta"), dict) else {}
    raw_page_title = _coerce_str(meta.get("citation_title") or meta.get("dc_title") or meta.get("og_title") or page.get("title") or "")
    page_title = "" if is_boilerplate_title(raw_page_title) else raw_page_title

    ids = normalize_identifiers(raw_ids, fallback_url=page_url)
    # Also allow meta-provided identifiers to fill blanks
    meta_ids = normalize_identifiers(
        {
            "doi": meta.get("citation_doi") or meta.get("doi") or "",
            "arxiv_id": meta.get("citation_arxiv_id") or meta.get("arxiv_id") or "",
            "pmid": meta.get("citation_pmid") or meta.get("pmid") or "",
            "pmcid": meta.get("pmcid") or "",
            "biorxiv_id": meta.get("biorxiv_id") or "",
        }
    )
    for k, v in meta_ids.items():
        if not ids.get(k) and v:
            ids[k] = v

    meta_pdf = _coerce_str(meta.get("citation_pdf_url"))
    candidates_in = _clean_pdf_candidates(pdf_candidates, meta_pdf)

    # 1. Early exact dedup check from page identifiers/title
    conn = get_conn()
    try:
        existing, matched_on = _find_existing_paper(
            conn,
            doi=ids["doi"],
            arxiv_id=ids["arxiv_id"],
            pmid=ids["pmid"],
            pmcid=ids["pmcid"],
            title=page_title,
        )
        if existing:
            has_pdf, pdf_count = _pdf_count_for(conn, existing)
            return {
                "status": "exists",
                "match": {
                    "slug": existing["slug"],
                    "title": existing["title"],
                    "has_pdf": has_pdf,
                    "pdf_count": pdf_count,
                    "matched_on": matched_on,
                },
                "near_duplicates": [],
                "metadata": {
                    "title": existing["title"],
                    "authors": existing["authors"] or "",
                    "senior_author": existing["senior_author"] or "",
                    "venue": existing["venue"] or "",
                    "pub_date": existing["pub_date"] or "",
                    "doi": existing["doi"] or "",
                    "arxiv_id": existing["arxiv_id"] or "",
                    "pmid": existing["pmid"] or "",
                    "pmcid": existing["pmcid"] or "",
                    "abstract": existing["abstract"] or "",
                    "url": existing["url"] or sanitize_source_url(page_url),
                    "oa_pdf_url": "",
                    "resolved_via": f"library-{matched_on}",
                },
                "confidence": {
                    "level": existing["confidence"] or "medium",
                    "reason": existing["confidence_reason"] or "Already in library",
                },
                "suggested_topics": [],
                "pdf_candidates": candidates_in,
            }
    finally:
        conn.close()

    # 2. Authoritative metadata lookup (OpenAlex / arXiv) with 10s timeout
    looked = await _lookup_any_identifier(ids, page_url)

    page_authors = _coerce_authors(meta.get("citation_author") or meta.get("authors") or "")
    page_date = _coerce_str(meta.get("citation_publication_date") or meta.get("citation_date") or meta.get("pub_date") or "").replace("/", "-")
    page_venue = _coerce_str(meta.get("citation_journal_title") or meta.get("citation_conference_title") or meta.get("venue") or "")

    if looked and looked.get("title") and not is_boilerplate_title(str(looked["title"])):
        cand: dict[str, Any] = {
            "title": str(looked["title"]).strip(),
            "authors": looked.get("authors") or page_authors,
            "senior_author": looked.get("senior_author") or "",
            "senior_author_role": looked.get("senior_author_role") or "",
            "affiliation": looked.get("affiliation") or "",
            "venue": looked.get("venue") or page_venue,
            "pub_date": looked.get("pub_date") or page_date,
            "doi": looked.get("doi") or ids["doi"],
            "arxiv_id": looked.get("arxiv_id") or ids["arxiv_id"],
            "biorxiv_id": looked.get("biorxiv_id") or ids["biorxiv_id"],
            "pmid": looked.get("pmid") or ids["pmid"],
            "pmcid": looked.get("pmcid") or ids["pmcid"],
            "abstract": looked.get("abstract") or "",
            "url": looked.get("url") or sanitize_source_url(page_url),
            "oa_pdf_url": looked.get("oa_pdf_url") or "",
            "cited_by_count": int(looked.get("cited_by_count") or 0),
            "resolved_via": looked.get("route") or "lookup",
        }
    elif page_title:
        cand = {
            "title": page_title,
            "authors": page_authors,
            "senior_author": "",
            "senior_author_role": "",
            "affiliation": "",
            "venue": page_venue,
            "pub_date": page_date,
            "doi": ids["doi"],
            "arxiv_id": ids["arxiv_id"],
            "biorxiv_id": ids["biorxiv_id"],
            "pmid": ids["pmid"],
            "pmcid": ids["pmcid"],
            "abstract": _coerce_str(meta.get("description") or meta.get("citation_abstract") or ""),
            "url": (f"https://doi.org/{ids['doi']}" if ids["doi"] else sanitize_source_url(page_url)),
            "oa_pdf_url": "",
            "cited_by_count": 0,
            "resolved_via": "page-meta",
        }
    else:
        return {
            "status": "unresolved",
            "match": None,
            "near_duplicates": [],
            "metadata": {
                "title": "",
                "authors": "",
                "senior_author": "",
                "venue": "",
                "pub_date": "",
                "doi": ids["doi"],
                "arxiv_id": ids["arxiv_id"],
                "pmid": ids["pmid"],
                "pmcid": ids["pmcid"],
                "abstract": "",
                "url": sanitize_source_url(page_url),
                "oa_pdf_url": "",
                "resolved_via": "unresolved",
            },
            "confidence": {"level": "low", "reason": "Insufficient page metadata"},
            "suggested_topics": [],
            "pdf_candidates": candidates_in,
        }

    merged_pdfs = _clean_pdf_candidates(candidates_in, cand.get("oa_pdf_url") or "")

    # 3. Re-check exact dedup on resolved identifiers/title + compute topic suggestions / near-duplicates
    conn = get_conn()
    try:
        existing, matched_on = _find_existing_paper(
            conn,
            doi=cand["doi"],
            arxiv_id=cand["arxiv_id"],
            pmid=cand["pmid"],
            pmcid=cand["pmcid"],
            title=cand["title"],
        )
        if existing:
            has_pdf, pdf_count = _pdf_count_for(conn, existing)
            return {
                "status": "exists",
                "match": {
                    "slug": existing["slug"],
                    "title": existing["title"],
                    "has_pdf": has_pdf,
                    "pdf_count": pdf_count,
                    "matched_on": matched_on,
                },
                "near_duplicates": [],
                "metadata": cand,
                "confidence": {
                    "level": existing["confidence"] or "medium",
                    "reason": existing["confidence_reason"] or "Already in library",
                },
                "suggested_topics": [],
                "pdf_candidates": merged_pdfs,
            }

        tracked = load_tracked_researchers(conn)
        assessed = assess_paper_confidence(
            venue=cand["venue"],
            authors=cand["authors"],
            abstract=cand["abstract"],
            doi=cand["doi"],
            arxiv_id=cand["arxiv_id"],
            biorxiv_id=cand["biorxiv_id"],
            cited_by_count=int(cand.get("cited_by_count") or 0),
            tracked_researchers=tracked,
        )
        if not cand["senior_author"] and assessed.get("senior_author"):
            cand["senior_author"] = assessed["senior_author"]
        if assessed.get("authors_full"):
            cand["authors"] = assessed["authors_full"]
        if not cand.get("affiliation") and assessed.get("affiliation"):
            cand["affiliation"] = assessed["affiliation"]

        ranked = _annotate_library_and_rank(conn, query=cand["title"], items=[cand], sort="relevance", limit=1)
        ranked_item = ranked[0] if ranked else cand
        possible_dup = ranked_item.get("possible_duplicate")
        near_duplicates = [possible_dup] if possible_dup else []
        suggested_topics = ranked_item.get("suggested_topics") or []
        status = "possible_duplicate" if near_duplicates else "new"

        return {
            "status": status,
            "match": None,
            "near_duplicates": near_duplicates,
            "metadata": {
                "title": cand["title"],
                "authors": cand["authors"],
                "senior_author": cand["senior_author"],
                "senior_author_role": assessed.get("senior_author_role") or cand.get("senior_author_role") or "",
                "affiliation": cand.get("affiliation") or "",
                "venue": cand["venue"],
                "pub_date": cand["pub_date"],
                "doi": cand["doi"],
                "arxiv_id": cand["arxiv_id"],
                "biorxiv_id": cand["biorxiv_id"],
                "pmid": cand["pmid"],
                "pmcid": cand["pmcid"],
                "abstract": cand["abstract"],
                "url": cand["url"],
                "oa_pdf_url": cand.get("oa_pdf_url") or "",
                "cited_by_count": int(cand.get("cited_by_count") or 0),
                "resolved_via": cand["resolved_via"],
            },
            "confidence": {
                "level": assessed["confidence"],
                "reason": assessed["confidence_reason"],
            },
            "suggested_topics": suggested_topics,
            "pdf_candidates": merged_pdfs,
        }
    finally:
        conn.close()


class ExtResolveReq(BaseModel):
    page: dict[str, Any] = {}
    ids: dict[str, Any] = {}
    pdf_candidates: list[str] = []


class ExtImportReq(BaseModel):
    request_id: str
    metadata: dict[str, Any]
    topic_slugs: list[str] = []
    queue_deep_read: bool = False
    # Deliberate saves are starred like Quick Inbox items (starred papers go first in the
    # deep-read queue). Defaults to true so extensions that predate the flag behave the same.
    star: bool = True
    source_url: str = ""
    source_channel: str = "browser-import"


@router.post("/resolve")
async def resolve_page(req: ExtResolveReq) -> dict[str, Any]:
    return await _resolve_payload(
        page=req.page,
        raw_ids=req.ids,
        pdf_candidates=req.pdf_candidates,
    )


@router.post("/resolve-pdf")
async def resolve_pdf_tab(
    file: UploadFile = File(...),
    page: str = Form(default="{}"),
) -> dict[str, Any]:
    content = await file.read()
    if len(content) > _max_pdf_bytes():
        raise HTTPException(413, f"PDF exceeds size limit ({_max_pdf_bytes() // (1024 * 1024)} MB)")
    if not content.startswith(b"%PDF"):
        raise HTTPException(400, "Uploaded file is not a valid PDF")

    try:
        page_obj = json.loads(page) if page else {}
    except ValueError:
        page_obj = {}
    if not isinstance(page_obj, dict):
        page_obj = {}

    source_url = str(page_obj.get("url") or "").strip()
    ident = identify_pdf(content, source_url=source_url)

    meta = dict(page_obj.get("meta") or {}) if isinstance(page_obj.get("meta"), dict) else {}
    if not meta.get("citation_title") and ident.get("title_probe"):
        meta["citation_title"] = ident["title_probe"]
    merged_page = {**page_obj, "meta": meta, "tab_is_pdf": True}

    return await _resolve_payload(
        page=merged_page,
        raw_ids={
            "doi": ident.get("doi") or "",
            "arxiv_id": ident.get("arxiv_id") or "",
        },
        pdf_candidates=[source_url] if re.match(r"^https?://", source_url, re.I) else [],
    )


@router.post("/import")
def import_from_extension(req: ExtImportReq) -> dict[str, Any]:
    request_id = (req.request_id or "").strip()
    if not _REQUEST_ID_RE.match(request_id):
        raise HTTPException(400, "Invalid request_id (expected 8-128 characters [A-Za-z0-9._:-])")

    conn = get_conn()
    try:
        # 1. Idempotent replay check
        prior = conn.execute(
            "SELECT request_id, paper_id, slug, status FROM ext_import_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if prior:
            prow = conn.execute("SELECT id, slug, title, pdf_path FROM papers WHERE slug = ?", (prior["slug"],)).fetchone()
            has_pdf, _ = _pdf_count_for(conn, prow) if prow else (False, 0)
            return {
                "status": "replayed",
                "slug": prior["slug"],
                "title": prow["title"] if prow else "",
                "has_pdf": has_pdf,
                "pdf_upload": f"/api/papers/{prior['slug']}/pdf",
            }

        raw_meta = dict(req.metadata or {})
        clean_src = sanitize_source_url(req.source_url or str(raw_meta.get("url") or ""))
        ids = normalize_identifiers(
            {
                "doi": raw_meta.get("doi") or "",
                "arxiv_id": raw_meta.get("arxiv_id") or "",
                "pmid": raw_meta.get("pmid") or "",
                "pmcid": raw_meta.get("pmcid") or "",
                "biorxiv_id": raw_meta.get("biorxiv_id") or "",
            },
            fallback_url=clean_src,
        )
        title = " ".join(str(raw_meta.get("title") or "").split()).strip()
        if is_boilerplate_title(title):
            raise HTTPException(400, "Title is missing or rejected as boilerplate.")

        # 2. Dedup re-check before writing; never re-upsert existing papers
        existing, _ = _find_existing_paper(
            conn,
            doi=ids["doi"],
            arxiv_id=ids["arxiv_id"],
            pmid=ids["pmid"],
            pmcid=ids["pmcid"],
            title=title,
        )
        if existing:
            has_pdf, _ = _pdf_count_for(conn, existing)
            conn.execute(
                "INSERT OR IGNORE INTO ext_import_requests (request_id, paper_id, slug, status) VALUES (?, ?, ?, 'existing')",
                (request_id, existing["id"], existing["slug"]),
            )
            conn.commit()
            return {
                "status": "existing",
                "slug": existing["slug"],
                "title": existing["title"],
                "has_pdf": has_pdf,
                "pdf_upload": f"/api/papers/{existing['slug']}/pdf",
            }

        raw_meta.update(
            {
                "title": title,
                "doi": ids["doi"],
                "arxiv_id": ids["arxiv_id"],
                "pmid": ids["pmid"],
                "pmcid": ids["pmcid"],
                "biorxiv_id": ids["biorxiv_id"],
                "url": sanitize_source_url(str(raw_meta.get("url") or "")) or clean_src,
            }
        )
        tracked = load_tracked_researchers(conn)
        chosen_channel = req.source_channel if req.source_channel in {"browser-import", "reader-citation"} else "browser-import"
        item = prepare_import_item(
            raw_meta,
            topics=[str(t).strip() for t in req.topic_slugs if str(t).strip()],
            queue_deep_read=bool(req.queue_deep_read),
            source_channel=chosen_channel,
            tracked_researchers=tracked,
        )
        if not item:
            raise HTTPException(400, "Could not prepare paper payload for import.")
        item["is_starred"] = 1 if req.star else 0

        res = upsert_papers_batch(conn, [item])
        slugs = res.get("slugs") or []
        if not slugs:
            raise HTTPException(500, "Paper import failed to produce a library entry")
        slug = slugs[0]
        created = conn.execute("SELECT id, slug, title, pdf_path FROM papers WHERE slug = ?", (slug,)).fetchone()
        has_pdf, _ = _pdf_count_for(conn, created) if created else (False, 0)

        conn.execute(
            "INSERT OR IGNORE INTO ext_import_requests (request_id, paper_id, slug, status) VALUES (?, ?, ?, 'created')",
            (request_id, created["id"] if created else None, slug),
        )
        conn.commit()
        return {
            "status": "created",
            "slug": slug,
            "title": created["title"] if created else title,
            "has_pdf": has_pdf,
            "pdf_upload": f"/api/papers/{slug}/pdf",
        }
    finally:
        conn.close()
