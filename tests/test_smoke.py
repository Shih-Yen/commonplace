"""End-to-end smoke tests for flows Phase 0 must not break (all offline, temp root)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import backend.config as rf_config


def test_health_reports_the_isolated_instance(client: Any) -> None:
    h = client.get("/api/health").json()
    assert h["app"] == "Commonplace"
    assert h["version"]
    assert h["db_path"] == str(Path(rf_config.DB_PATH).resolve())
    assert h["root_dir"] == str(Path(rf_config.ROOT_DIR).resolve())
    assert "rf-pytest-" in h["db_path"]
    assert isinstance(h["pid"], int)


def test_pdf_upload_replace_and_annotation_search(
    client: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]
) -> None:
    slug = make_paper()["slug"]
    root = Path(rf_config.ROOT_DIR)

    # Primary upload lands at pdfs/<slug>.pdf
    up = client.post(f"/api/papers/{slug}/pdf", files={"file": ("main.pdf", make_pdf(), "application/pdf")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["is_primary"] is True
    assert body["pdf_path"] == f"pdfs/{slug}.pdf"
    assert (root / body["pdf_path"]).is_file()
    pdf_id = body["id"]

    # Second upload becomes a supplement under pdfs/attachments/<slug>/
    supp = client.post(
        f"/api/papers/{slug}/pdf",
        data={"label": "Supplement"},
        files={"file": ("supp.pdf", make_pdf("Supplementary material"), "application/pdf")},
    )
    assert supp.status_code == 200, supp.text
    assert supp.json()["is_primary"] is False
    assert supp.json()["pdf_path"].startswith(f"pdfs/attachments/{slug}/")

    # In-place annotated save (the PDF.js "Save to Library" path)
    token = "zorblaxquuxhighlight"
    saved = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": str(pdf_id), "skip_figures": "1"},
        files={"file": ("main.pdf", make_pdf(highlight=f"Key finding {token}", note="check this"), "application/pdf")},
    )
    assert saved.status_code == 200, saved.text
    s = saved.json()
    assert s["replaced"] is True and s["id"] == pdf_id and s["pdf_path"] == f"pdfs/{slug}.pdf"
    assert s["annotations_count"] == 1
    assert token in s["annotations"][0]["quote"]
    assert s["annotations"][0]["note"] == "check this"

    # Paper detail reflects both PDFs and the indexed annotation
    detail = client.get(f"/api/papers/{slug}").json()
    by_id = {p["id"]: p for p in detail["pdfs"]}
    assert len(by_id) == 2
    assert by_id[pdf_id]["annotations_count"] == 1

    # FTS5 finds the highlighted text
    hits = client.get("/api/papers", params={"q": token, "mode": "keyword"}).json()
    assert slug in [it["slug"] for it in hits["items"]]

    # Wrong replace target is a 404, not a silent new file
    bad = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": "999999"},
        files={"file": ("x.pdf", make_pdf(), "application/pdf")},
    )
    assert bad.status_code == 404


def test_non_pdf_upload_is_rejected(client: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    slug = make_paper()["slug"]
    r = client.post(f"/api/papers/{slug}/pdf", files={"file": ("x.pdf", b"<html>not a pdf</html>", "application/pdf")})
    assert r.status_code == 400


def test_bibtex_export(client: Any, make_paper: Callable[..., dict[str, Any]]) -> None:
    paper = make_paper(title="A Study of Synthetic Citations")
    bib = client.get(f"/api/papers/{paper['slug']}/bibtex")
    assert bib.status_code == 200
    assert bib.text.lstrip().startswith("@")
    assert "A Study of Synthetic Citations" in bib.text
    assert paper["doi"] in bib.text

    export = client.get("/api/export/citations", params={"fmt": "bib", "slug": paper["slug"]})
    assert export.status_code == 200
    assert export.headers["x-export-count"] == "1"


def test_pdfs_static_mount_serves_from_temp_root(
    client: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes]
) -> None:
    slug = make_paper()["slug"]
    pdf = make_pdf()
    assert client.post(f"/api/papers/{slug}/pdf", files={"file": ("m.pdf", pdf, "application/pdf")}).status_code == 200
    r = client.get(f"/pdfs/{slug}.pdf")
    assert r.status_code == 200
    assert r.content == pdf
    assert r.headers["x-frame-options"] == "SAMEORIGIN"


def test_test_server_script_refuses_the_live_port() -> None:
    import subprocess

    script = Path(__file__).resolve().parents[1] / "scripts" / "test-server.sh"
    r = subprocess.run(["bash", str(script), "--port", "8765"], capture_output=True, text=True, timeout=30)
    assert r.returncode != 0
    assert "refusing port 8765" in r.stderr
