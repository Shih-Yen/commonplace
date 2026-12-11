"""Tests for Phase 2 direct browser import: normalization, Page-1 PDF IDs, /api/ext/v1, and safeguards."""
from __future__ import annotations

import json
import uuid
from typing import Any, Callable

import pymupdf

from backend.ingest import sources as ingest_sources
from backend.ingest.import_prep import load_tracked_researchers, prepare_import_item
from backend.ingest.page_meta import (
    is_boilerplate_title,
    normalize_identifiers,
    sanitize_source_url,
    titles_agree,
)
from backend.ingest.pdf_identify import identify_pdf


def test_normalize_identifiers_and_boilerplate() -> None:
    ids = normalize_identifiers(
        {
            "doi": "https://doi.org/10.1038/s41586-024-07441-w.",
            "arxiv_id": "arXiv:2406.16192v2",
            "pmid": "PMID:38712345",
            "pmcid": "pmc10998877",
            "biorxiv_id": "",
        }
    )
    assert ids["doi"] == "10.1038/s41586-024-07441-w"
    assert ids["arxiv_id"] == "2406.16192"
    assert ids["pmid"] == "38712345"
    assert ids["pmcid"] == "PMC10998877"

    url_ids = normalize_identifiers({}, fallback_url="https://www.biorxiv.org/content/10.1101/2025.02.10.637123v1")
    assert url_ids["doi"] == "10.1101/2025.02.10.637123v1"
    assert url_ids["biorxiv_id"] == "10.1101/2025.02.10.637123"

    assert is_boilerplate_title("Sign in - Nature")
    assert is_boilerplate_title("Author information")
    assert is_boilerplate_title("10.1038/s41586-024-07441-w")
    assert is_boilerplate_title("paper.pdf")
    assert not is_boilerplate_title("Scaling Foundation Models for Histopathology")
    assert titles_agree("UNI: Foundation Model for Pathology", "uni foundation model for pathology")


def test_sanitize_source_url() -> None:
    assert sanitize_source_url("https://www.nature.com/articles/s41586-024-07441-w?token=abc&utm_source=x#sec1") == (
        "https://www.nature.com/articles/s41586-024-07441-w?utm_source=x"
    )
    assert sanitize_source_url("https://s3.amazonaws.com/bucket/a.pdf?X-Amz-Signature=123&X-Amz-Expires=60") == ""
    assert sanitize_source_url("http://127.0.0.1:8765/pdfs/x.pdf") == ""
    assert sanitize_source_url("file:///Users/test/a.pdf") == ""


def test_identify_pdf_reads_only_page_one() -> None:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 80), "Accurate Tumor Microenvironment Modeling via Spatial Pathomics\nDOI: 10.1038/s41591-026-00011-1", fontsize=11)
    p2 = doc.new_page()
    p2.insert_text((72, 80), "References\n[1] Prior work. doi: 10.1126/science.9999999\narXiv:1999.12345", fontsize=10)
    data = doc.tobytes()
    doc.close()

    ident = identify_pdf(data)
    assert ident["doi"] == "10.1038/s41591-026-00011-1"
    assert "10.1126/science.9999999" not in ident["dois"]
    assert ident["arxiv_id"] == ""
    assert "Accurate Tumor Microenvironment Modeling" in ident["title_probe"]


def test_prepare_import_item_and_external_import_parity(client: Any, db: Any) -> None:
    tracked = load_tracked_researchers(db)
    item = prepare_import_item(
        {
            "title": "Sample External Pathology Benchmark",
            "authors": "Alice Smith, Bob Lee",
            "venue": "Nature Medicine",
            "pub_date": "2026-04-01",
            "doi": "10.1038/s41591-026-01111-1",
            "abstract": "Evaluates generalization across 12 centers.",
        },
        topics=["topic-a", "topic-a"],
        queue_deep_read=True,
        source_channel="external-search",
        tracked_researchers=tracked,
    )
    assert item is not None
    assert item["source_channel"] == "external-search"
    assert item["deep_read_status"] == "pending"
    assert item["topics"] == ["topic-a"]
    assert item["confidence"] == "high"

    # End-to-end /api/external/import still works cleanly via prepare_import_item
    resp = client.post(
        "/api/external/import",
        json={
            "items": [
                {
                    "title": f"External Search Endpoint Paper {uuid.uuid4().hex[:6]}",
                    "authors": "Alice Smith, Bob Lee",
                    "venue": "Nature Medicine",
                    "pub_date": "2026-04-02",
                    "doi": f"10.1038/s41591-026-{uuid.uuid4().hex[:6]}",
                    "abstract": "Evaluates generalization across 12 centers.",
                }
            ],
            "topic_slug": "",
            "queue_deep_read": False,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["added"] == 1


def test_resolve_new_exists_unresolved_and_lookup(
    client: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any
) -> None:
    # Unresolved boilerplate tab
    unres = client.post(
        "/api/ext/v1/resolve",
        json={"page": {"url": "https://journal.example/login", "title": "Sign in", "meta": {}, "tab_is_pdf": False}, "ids": {}},
    )
    assert unres.status_code == 200
    assert unres.json()["status"] == "unresolved"

    # Mocked lookup_metadata for new Nature-style article
    token = uuid.uuid4().hex[:8]
    monkeypatch.setattr(
        ingest_sources,
        "lookup_metadata",
        lambda ident: {
            "title": f"Novel Pathology Calibration Framework {token}",
            "authors": "Jane Roe, John Doe",
            "senior_author": "John Doe",
            "venue": "Nature Medicine",
            "pub_date": "2026-07-01",
            "doi": f"10.1038/s41591-026-{token}",
            "url": f"https://www.nature.com/articles/{token}",
            "oa_pdf_url": f"https://www.nature.com/articles/{token}.pdf",
            "abstract": "Calibration across cohorts.",
            "cited_by_count": 12,
            "route": "lookup-doi",
        },
    )
    res_new = client.post(
        "/api/ext/v1/resolve",
        json={
            "page": {"url": f"https://www.nature.com/articles/{token}", "title": "Nature Medicine", "meta": {}},
            "ids": {"doi": f"10.1038/s41591-026-{token}"},
            "pdf_candidates": [],
        },
    )
    assert res_new.status_code == 200
    body = res_new.json()
    assert body["status"] == "new"
    assert body["metadata"]["doi"] == f"10.1038/s41591-026-{token}"
    assert body["confidence"]["level"] == "high"
    assert f"https://www.nature.com/articles/{token}.pdf" in body["pdf_candidates"]

    # Existing paper matched by DOI
    existing = make_paper(title="Existing Calibration Benchmark", doi=f"10.5555/exist.{token}")
    res_ex = client.post(
        "/api/ext/v1/resolve",
        json={
            "page": {"url": "https://publisher.example/p", "title": "Publisher"},
            "ids": {"doi": f"10.5555/exist.{token}"},
        },
    )
    assert res_ex.status_code == 200
    ex_body = res_ex.json()
    assert ex_body["status"] == "exists"
    assert ex_body["match"]["slug"] == existing["slug"]
    assert ex_body["match"]["matched_on"] == "doi"

    # Near-duplicate detection via title similarity
    make_paper(title=f"Deep Pathomics Foundation Benchmark Study {token}", doi=f"10.5555/orig.{token}")
    monkeypatch.setattr(ingest_sources, "lookup_metadata", lambda ident: None)
    res_dup = client.post(
        "/api/ext/v1/resolve",
        json={
            "page": {
                "url": "https://arxiv.org/abs/2609.54321",
                "title": f"Deep Pathomics Foundation Benchmark Studies {token}",
                "meta": {},
            },
            "ids": {},
        },
    )
    assert res_dup.status_code == 200
    dup_body = res_dup.json()
    assert dup_body["status"] == "possible_duplicate"
    assert len(dup_body["near_duplicates"]) == 1


def test_resolve_pdf_raw_tab_page_one_only(client: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tok = uuid.uuid4().hex[:8]
    p1_paper = make_paper(title=f"Page One Target {tok}", doi=f"10.5555/p1.{tok}")
    # Another paper whose DOI appears ONLY on Page 2 references
    make_paper(title=f"Page Two Cited {tok}", doi=f"10.5555/p2.{tok}")

    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 80), f"Header\nDOI: 10.5555/p1.{tok}", fontsize=11)
    p2 = doc.new_page()
    p2.insert_text((72, 80), f"Bibliography\n[1] 10.5555/p2.{tok}", fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    r = client.post(
        "/api/ext/v1/resolve-pdf",
        data={"page": json.dumps({"url": "https://publisher.example/pdf/view"})},
        files={"file": ("raw.pdf", pdf_bytes, "application/pdf")},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "exists"
    assert d["match"]["slug"] == p1_paper["slug"]


def test_import_idempotent_replay_and_existing_no_overwrite(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]
) -> None:
    tok = uuid.uuid4().hex[:8]
    req_id = f"req-browser-{tok}"
    r1 = client.post(
        "/api/ext/v1/import",
        json={
            "request_id": req_id,
            "metadata": {
                "title": f"Browser Imported Study {tok}",
                "authors": "Ada Lovelace, Grace Hopper",
                "venue": "arXiv",
                "pub_date": "2026-08-10",
                "arxiv_id": f"2608.{uuid.uuid4().int % 90000 + 10000}",
            },
            "topic_slugs": [],
            "queue_deep_read": True,
            "source_url": "https://arxiv.org/abs/2608.12345?token=dropme",
        },
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["status"] == "created"
    row = db.execute("SELECT source_channel, deep_read_status, is_read, is_starred FROM papers WHERE slug = ?", (d1["slug"],)).fetchone()
    assert row["source_channel"] == "browser-import"
    assert row["deep_read_status"] == "pending"
    assert row["is_read"] == 0
    # Starred by default, like Quick Inbox saves (an extension that sends no `star` flag included).
    assert row["is_starred"] == 1

    # Replaying same request_id returns replayed and creates no duplicate
    r2 = client.post(
        "/api/ext/v1/import",
        json={"request_id": req_id, "metadata": {"title": f"Browser Imported Study {tok}"}},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "replayed"
    assert r2.json()["slug"] == d1["slug"]

    # Importing an ALREADY existing paper returns 'existing' and NEVER overwrites curated fields
    curated = make_paper(title=f"Curated Existing {tok}", doi=f"10.5555/curated.{tok}", summary="My curated summary")
    db.execute("UPDATE papers SET confidence = 'high', summary = 'Hand-curated summary' WHERE id = ?", (curated["id"],))
    db.commit()

    r3 = client.post(
        "/api/ext/v1/import",
        json={
            "request_id": f"req-exist-{tok}",
            "metadata": {
                "title": "Different raw page title",
                "doi": f"10.5555/curated.{tok}",
                "summary": "Scraped abstract",
            },
        },
    )
    assert r3.status_code == 200
    assert r3.json()["status"] == "existing"
    after = db.execute("SELECT summary, confidence FROM papers WHERE id = ?", (curated["id"],)).fetchone()
    assert after["summary"] == "Hand-curated summary"
    assert after["confidence"] == "high"

    # PDF upload stores sanitized source_url and enforces RF_MAX_PDF_MB
    up = client.post(
        f"/api/papers/{d1['slug']}/pdf",
        data={"source_url": "https://arxiv.org/pdf/2608.12345.pdf?token=secret&v=1"},
        files={"file": ("paper.pdf", make_pdf(), "application/pdf")},
    )
    assert up.status_code == 200, up.text
    surl = db.execute("SELECT source_url FROM paper_pdfs WHERE id = ?", (up.json()["id"],)).fetchone()[0]
    assert surl == "https://arxiv.org/pdf/2608.12345.pdf?v=1"


def test_upload_pdf_size_limit_413(
    client: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any
) -> None:
    monkeypatch.setenv("RF_MAX_PDF_MB", "1")
    slug = make_paper()["slug"]
    oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 32))
    r = client.post(f"/api/papers/{slug}/pdf", files={"file": ("big.pdf", oversized, "application/pdf")})
    assert r.status_code == 413


def test_lookup_metadata_pmid_and_pmcid(monkeypatch: Any) -> None:
    calls: list[str] = []

    def fake_get_json(url: str) -> dict[str, Any] | None:
        calls.append(url)
        return {
            "display_name": "OpenAlex Resolved Paper",
            "publication_date": "2026-03-01",
            "doi": "https://doi.org/10.1001/jama.2026.1",
            "authorships": [{"author": {"display_name": "Alice Smith"}, "is_corresponding": True, "institutions": []}],
            "primary_location": {"source": {"display_name": "JAMA"}},
            "abstract_inverted_index": None,
            "cited_by_count": 5,
            "ids": {},
        }

    monkeypatch.setattr(ingest_sources, "_http_get_json", fake_get_json)
    real_lookup = getattr(ingest_sources.lookup_metadata, "__wrapped__", ingest_sources.lookup_metadata)
    c1 = real_lookup("https://pubmed.ncbi.nlm.nih.gov/39123456/")
    assert c1 is not None and c1["route"] == "lookup-pmid"
    assert any("works/pmid:39123456" in u for u in calls)

    c2 = real_lookup("https://pmc.ncbi.nlm.nih.gov/articles/PMC11223344/")
    assert c2 is not None and c2["route"] == "lookup-pmcid"
    assert any("works/pmcid:PMC11223344" in u for u in calls)
