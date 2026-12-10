"""Reader v2 backend (Phase 1): content hash, save conflicts, resume position, Reveal, Save As."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any, Callable

import pytest

import backend.config as rf_config


@pytest.fixture()
def paper_with_pdf(
    client: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]
) -> dict[str, Any]:
    paper = make_paper(authors="Zoë Müller, Alan Turing", pub_date="2025-06-01")
    pdf = make_pdf("Reader v2 body")
    r = client.post(f"/api/papers/{paper['slug']}/pdf", files={"file": ("main.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    return {"paper": paper, "slug": paper["slug"], "pdf_id": r.json()["id"], "bytes": pdf, "upload": r.json()}


def _pdf_entry(client: Any, slug: str, pdf_id: int) -> dict[str, Any]:
    return next(p for p in client.get(f"/api/papers/{slug}").json()["pdfs"] if p["id"] == pdf_id)


def test_upload_stores_and_returns_content_sha(client: Any, paper_with_pdf: dict[str, Any]) -> None:
    want = hashlib.sha256(paper_with_pdf["bytes"]).hexdigest()
    assert paper_with_pdf["upload"]["content_sha256"] == want
    entry = _pdf_entry(client, paper_with_pdf["slug"], paper_with_pdf["pdf_id"])
    assert entry["content_sha256"] == want
    assert entry["last_page"] == 0 and entry["last_position"] == {} and entry["last_opened_at"] == ""


def test_get_paper_lazily_backfills_missing_sha(client: Any, db: Any, paper_with_pdf: dict[str, Any]) -> None:
    db.execute("UPDATE paper_pdfs SET content_sha256 = '' WHERE id = ?", (paper_with_pdf["pdf_id"],))
    db.commit()
    entry = _pdf_entry(client, paper_with_pdf["slug"], paper_with_pdf["pdf_id"])
    want = hashlib.sha256(paper_with_pdf["bytes"]).hexdigest()
    assert entry["content_sha256"] == want
    stored = db.execute("SELECT content_sha256 FROM paper_pdfs WHERE id = ?", (paper_with_pdf["pdf_id"],)).fetchone()[0]
    assert stored == want


def _save(client: Any, slug: str, pdf_id: int, data: bytes, expected: str | None) -> Any:
    form = {"replace_pdf_id": str(pdf_id), "skip_figures": "1"}
    if expected is not None:
        form["expected_sha256"] = expected
    return client.post(f"/api/papers/{slug}/pdf", data=form, files={"file": ("main.pdf", data, "application/pdf")})


def test_save_with_matching_sha_succeeds_and_returns_new_sha(
    client: Any, paper_with_pdf: dict[str, Any], make_pdf: Callable[..., bytes]
) -> None:
    opened = hashlib.sha256(paper_with_pdf["bytes"]).hexdigest()
    edited = make_pdf("Reader v2 body", highlight="saved highlight")
    r = _save(client, paper_with_pdf["slug"], paper_with_pdf["pdf_id"], edited, opened)
    assert r.status_code == 200, r.text
    assert r.json()["content_sha256"] == hashlib.sha256(edited).hexdigest()
    # A second save chained on the returned hash also succeeds.
    again = make_pdf("Reader v2 body", highlight="saved highlight", note="second")
    r2 = _save(client, paper_with_pdf["slug"], paper_with_pdf["pdf_id"], again, r.json()["content_sha256"])
    assert r2.status_code == 200, r2.text


def test_save_conflicts_when_file_changed_on_disk(
    client: Any, paper_with_pdf: dict[str, Any], make_pdf: Callable[..., bytes]
) -> None:
    slug, pdf_id = paper_with_pdf["slug"], paper_with_pdf["pdf_id"]
    opened = hashlib.sha256(paper_with_pdf["bytes"]).hexdigest()
    on_disk = Path(rf_config.ROOT_DIR) / paper_with_pdf["upload"]["pdf_path"]
    preview_edit = make_pdf("Edited in Preview", highlight="preview highlight")
    on_disk.write_bytes(preview_edit)  # simulates Native App (Preview) saving in place

    r = _save(client, slug, pdf_id, make_pdf("reader copy", highlight="reader highlight"), opened)
    assert r.status_code == 409
    body = r.json()
    assert body["conflict"] == "modified_on_disk"
    assert body["current_sha256"] == hashlib.sha256(preview_edit).hexdigest()
    assert on_disk.read_bytes() == preview_edit  # nothing was overwritten

    # "Overwrite" = save without the expected hash (Classic behavior).
    forced = make_pdf("reader copy", highlight="reader highlight")
    assert _save(client, slug, pdf_id, forced, None).status_code == 200
    assert on_disk.read_bytes() == forced


def test_annotations_carry_pdf_space_rects(client: Any, paper_with_pdf: dict[str, Any], make_pdf: Callable[..., bytes]) -> None:
    r = _save(client, paper_with_pdf["slug"], paper_with_pdf["pdf_id"], make_pdf("x", highlight="rect check"), None)
    (ann,) = r.json()["annotations"]
    x0, y0, x1, y1 = ann["rect"]
    assert x0 < x1 and y0 < y1
    # The highlighted line's baseline is 140pt below the top of an A4 page (842pt tall),
    # i.e. y = 702 in PDF space (origin bottom-left). The rect must straddle it.
    assert y0 < 702 < y1 < 730


def test_position_roundtrip_touches_only_last_columns(client: Any, db: Any, paper_with_pdf: dict[str, Any]) -> None:
    slug, pdf_id = paper_with_pdf["slug"], paper_with_pdf["pdf_id"]
    before = dict(db.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone())
    r = client.put(f"/api/papers/{slug}/pdfs/{pdf_id}/position", json={"page": 7, "top": 512.5, "sha256": "abc"})
    assert r.status_code == 200, r.text
    entry = _pdf_entry(client, slug, pdf_id)
    assert entry["last_page"] == 7
    assert entry["last_position"] == {"page": 7, "top": 512.5, "sha256": "abc"}
    assert entry["last_opened_at"]
    after = dict(db.execute("SELECT * FROM papers WHERE slug = ?", (slug,)).fetchone())
    assert before == after  # the papers row (incl. is_read, updated_at) is untouched


@pytest.mark.parametrize("payload", [{"page": 0}, {"page": -3}, {"top": 10}, {"page": "x"}])
def test_position_validation(client: Any, paper_with_pdf: dict[str, Any], payload: dict[str, Any]) -> None:
    r = client.put(f"/api/papers/{paper_with_pdf['slug']}/pdfs/{paper_with_pdf['pdf_id']}/position", json=payload)
    assert r.status_code == 422


def test_position_rejects_pdf_of_another_paper(
    client: Any, paper_with_pdf: dict[str, Any], make_paper: Callable[..., dict[str, Any]]
) -> None:
    other = make_paper()["slug"]
    r = client.put(f"/api/papers/{other}/pdfs/{paper_with_pdf['pdf_id']}/position", json={"page": 2})
    assert r.status_code == 404


def test_download_uses_clean_filename(client: Any, paper_with_pdf: dict[str, Any]) -> None:
    slug, pdf_id = paper_with_pdf["slug"], paper_with_pdf["pdf_id"]
    r = client.get(f"/api/papers/{slug}/pdfs/{pdf_id}/download")
    assert r.status_code == 200
    assert r.content == paper_with_pdf["bytes"]
    assert r.headers["content-type"] == "application/pdf"
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert f'filename="Muller_2025_{slug}.pdf"' in disposition


@pytest.mark.parametrize(
    "authors, expected",
    [
        ("Jingyun Chen et al. (Lequan Yu, HKU; Yongbing Zhang, HIT Shenzhen)", "Chen"),
        ("Zoë Müller, Alan Turing", "Muller"),
        ("", "Paper"),
    ],
)
def test_download_filename_first_author(authors: str, expected: str) -> None:
    from backend.api.helpers import pdf_download_filename

    name = pdf_download_filename({"authors": authors, "pub_date": "2026-08-09", "slug": "some-paper"})
    assert name == f"{expected}_2026_some-paper.pdf"


def test_download_names_supplements(client: Any, paper_with_pdf: dict[str, Any], make_pdf: Callable[..., bytes]) -> None:
    slug = paper_with_pdf["slug"]
    supp = client.post(
        f"/api/papers/{slug}/pdf",
        data={"label": "Supp. Methods"},
        files={"file": ("s.pdf", make_pdf("supp"), "application/pdf")},
    ).json()
    r = client.get(f"/api/papers/{slug}/pdfs/{supp['id']}/download")
    assert f'_{slug}_Supp-Methods.pdf"' in r.headers["content-disposition"]


def test_reveal_calls_finder_without_side_effects(
    client: Any, paper_with_pdf: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    class FakePopen:
        def __init__(self, args: list[str], *a: Any, **k: Any) -> None:
            calls.append(list(args))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    r = client.post(f"/api/papers/{paper_with_pdf['slug']}/pdfs/{paper_with_pdf['pdf_id']}/reveal")
    assert r.status_code == 200, r.text
    target = str((Path(rf_config.ROOT_DIR) / paper_with_pdf["upload"]["pdf_path"]).resolve())
    assert calls == [["open", "-R", target]]


def test_reveal_and_download_refuse_paths_outside_pdfs(client: Any, db: Any, paper_with_pdf: dict[str, Any]) -> None:
    db.execute("UPDATE paper_pdfs SET file_path = '../outside.pdf' WHERE id = ?", (paper_with_pdf["pdf_id"],))
    db.commit()
    (Path(rf_config.ROOT_DIR).parent / "outside.pdf").write_bytes(b"%PDF-1.4 secret")
    slug, pdf_id = paper_with_pdf["slug"], paper_with_pdf["pdf_id"]
    assert client.get(f"/api/papers/{slug}/pdfs/{pdf_id}/download").status_code == 404
    assert client.post(f"/api/papers/{slug}/pdfs/{pdf_id}/reveal").status_code == 404
