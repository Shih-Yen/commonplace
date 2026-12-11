"""Metadata repair: suggestions from Crossref / arXiv / DBLP, applied only on request."""
from __future__ import annotations

import urllib.parse
import uuid
from typing import Any, Callable

from backend.ingest import metadata_repair as mr


def _crossref(title: str, doi: str, authors: list[tuple[str, str]], venue: str, year: int) -> dict[str, Any]:
    return {
        "title": [title],
        "DOI": doi.upper(),
        "author": [{"given": g, "family": f} for g, f in authors],
        "container-title": [venue],
        "issued": {"date-parts": [[year, 3, 7]]},
    }


def test_title_similarity_and_proposals() -> None:
    assert mr.title_similarity("Attention Is All You Need.", "attention is all you need") == 1.0
    assert mr.title_similarity("Attention is all you need", "A completely different paper") < 0.6
    rec = {"title": "Attention Is All You Need", "authors": ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar"],
           "venue": "NeurIPS", "pub_date": "2017", "doi": "10.5555/aiayn", "source": "DBLP"}
    paper = {"title": "ATTENTION IS ALL YOU NEED", "authors": "Vaswani et al.", "doi": "", "venue": "arXiv", "pub_date": ""}
    fields = {p["field"]: p["proposed_value"] for p in mr.propose_changes(paper, rec, "title", 1.0)}
    assert fields == {
        "title": "Attention Is All You Need",
        "authors": "Ashish Vaswani, Noam Shazeer, Niki Parmar",
        "doi": "10.5555/aiayn",
        "venue": "NeurIPS",
        "pub_date": "2017",
    }
    # A complete record proposes nothing; differing only in case (not all caps) is not a fix.
    ok = {"title": "Attention is all you need", "authors": "Ashish Vaswani, Noam Shazeer, Niki Parmar",
          "doi": "10.5555/aiayn", "venue": "NeurIPS", "pub_date": "2017-06-12"}
    assert mr.propose_changes(ok, rec, "doi", 1.0) == []


def test_scan_suggests_and_apply_updates(client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tok = uuid.uuid4().hex[:6]
    doi_paper = make_paper(title=f"SPATIAL TRANSCRIPTOMICS ATLAS {tok}", doi=f"10.5555/atlas.{tok}", authors="", venue="")
    title_paper = make_paper(title=f"Graph Neural Networks for Tumour Microenvironments {tok}", doi="", authors="Lee et al.", venue="")
    arxiv_paper = make_paper(title=f"Diffusion Priors for Histology {tok}", doi="", arxiv_id=f"2601.{tok[:5]}", venue="arXiv")
    dupe = make_paper(title=f"Already Has It {tok}", doi=f"10.5555/published.{tok}")
    db.execute("UPDATE papers SET doi = '', arxiv_id = ? WHERE id = ?", (f"2601.{tok[:5]}", arxiv_paper["id"]))
    db.execute("UPDATE papers SET doi = '' WHERE id = ?", (title_paper["id"],))
    db.commit()

    def fake_json(url: str) -> dict[str, Any] | None:
        u = urllib.parse.unquote_plus(url).lower()
        if f"/works/10.5555/atlas.{tok}" in u:
            return {"message": _crossref(f"Spatial Transcriptomics Atlas {tok}", f"10.5555/atlas.{tok}",
                                         [("Ada", "Lovelace"), ("Grace", "Hopper")], "Nature Methods", 2025)}
        if f"/works/10.5555/published.{tok}" in u:
            return {"message": _crossref(f"Diffusion Priors for Histology {tok}", f"10.5555/published.{tok}",
                                         [("Alan", "Turing")], "Medical Image Analysis", 2026)}
        if "api.crossref.org/works?" in u and "graph neural networks" in u:
            return {"message": {"items": [_crossref(f"Graph Neural Networks for Tumour Microenvironments {tok}",
                                                    f"10.5555/gnn.{tok}", [("Min", "Lee"), ("Ana", "Diaz"), ("Bo", "Chen")],
                                                    "Cell Systems", 2024)]}}
        if "dblp.org" in u:
            return {"result": {"hits": {"hit": []}}}
        return None

    def fake_text(url: str) -> str:
        return (
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>'
            f"<title>Diffusion Priors for Histology {tok}</title><published>2026-01-05T00:00:00Z</published>"
            f"<author><name>Alan Turing</name></author><arxiv:doi>10.5555/published.{tok}</arxiv:doi></entry></feed>"
        )

    for p in (doi_paper, title_paper, arxiv_paper):
        res = mr.scan(db, slug=p["slug"], fetch_json=fake_json, fetch_text=fake_text, pause=0)
        assert res["scanned"] == 1
    sugg = {(r["slug"], r["field"]): dict(r) for r in db.execute(
        "SELECT s.*, p.slug FROM metadata_suggestions s JOIN papers p ON p.id = s.paper_id WHERE s.status = 'pending'")}

    assert sugg[(doi_paper["slug"], "title")]["proposed_value"] == f"Spatial Transcriptomics Atlas {tok}"
    assert sugg[(doi_paper["slug"], "authors")]["proposed_value"] == "Ada Lovelace, Grace Hopper"
    assert sugg[(doi_paper["slug"], "venue")]["basis"] == "doi"
    assert sugg[(title_paper["slug"], "doi")]["proposed_value"] == f"10.5555/gnn.{tok}"
    assert sugg[(title_paper["slug"], "doi")]["basis"] == "title"
    arx_doi = sugg[(arxiv_paper["slug"], "doi")]
    assert arx_doi["basis"] == "arxiv-published-doi" and "possibly a duplicate" in arx_doi["note"]
    assert sugg[(arxiv_paper["slug"], "venue")]["proposed_value"] == "Medical Image Analysis"

    # Nothing changed yet.
    assert db.execute("SELECT title FROM papers WHERE id = ?", (doi_paper["id"],)).fetchone()[0] == doi_paper["title"]

    listed = client.get("/api/metadata-suggestions").json()
    assert listed["pending"] >= 6

    r = client.post(f"/api/metadata-suggestions/{sugg[(doi_paper['slug'], 'title')]['id']}/apply")
    assert r.status_code == 200, r.text
    row = db.execute("SELECT title, is_read FROM papers WHERE id = ?", (doi_paper["id"],)).fetchone()
    assert (row["title"], row["is_read"]) == (f"Spatial Transcriptomics Atlas {tok}", 0)
    fts = db.execute("SELECT title FROM papers_fts WHERE paper_id = ?", (doi_paper["id"],)).fetchone()
    assert fts["title"] == f"Spatial Transcriptomics Atlas {tok}"
    assert client.post(f"/api/metadata-suggestions/{sugg[(doi_paper['slug'], 'title')]['id']}/apply").status_code == 409

    # A DOI that belongs to another paper is refused.
    assert client.post(f"/api/metadata-suggestions/{arx_doi['id']}/apply").status_code == 409
    assert db.execute("SELECT doi FROM papers WHERE id = ?", (arxiv_paper["id"],)).fetchone()[0] == ""

    assert client.post(f"/api/metadata-suggestions/{sugg[(title_paper['slug'], 'doi')]['id']}/dismiss").status_code == 200
    assert db.execute("SELECT doi FROM papers WHERE id = ?", (title_paper["id"],)).fetchone()[0] == ""

    # A rescan does not duplicate suggestions.
    before = db.execute("SELECT COUNT(*) FROM metadata_suggestions").fetchone()[0]
    mr.scan(db, slug=doi_paper["slug"], fetch_json=fake_json, fetch_text=fake_text, pause=0)
    assert db.execute("SELECT COUNT(*) FROM metadata_suggestions").fetchone()[0] == before
    assert dupe["slug"]


def test_title_search_below_threshold_is_ignored(db: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    tok = uuid.uuid4().hex[:6]
    p = make_paper(title=f"Uncertainty Calibration of Pathology Foundation Models {tok}", doi="")
    db.execute("UPDATE papers SET doi = '' WHERE id = ?", (p["id"],))
    db.commit()

    def fake_json(url: str) -> dict[str, Any] | None:
        if "crossref" in url:
            return {"message": {"items": [_crossref("Calibration of Radiology Language Models", "10.5555/other", [("X", "Y")], "J", 2020)]}}
        return {"result": {"hits": {"hit": [{"info": {"title": "Something Else Entirely.", "year": "2021", "doi": "10.5555/x"}}]}}}

    res = mr.scan(db, slug=p["slug"], fetch_json=fake_json, fetch_text=lambda u: "", pause=0)
    assert (res["suggested"], res["unmatched"]) == (0, 1)
