"""Key figures picked from the caption-anchored catalog (backend/pdf/key_figures.py)."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

import pymupdf

from backend.pdf.key_figures import looks_automatic, rank_key_figures, refresh_key_figures


def _fig(label: str, page: int, kind: str = "figure", w: float = 400, h: float = 250) -> dict[str, Any]:
    return {"pdf_id": 1, "label": label, "page": page, "kind": kind, "bbox": [72, 100, 72 + w, 100 + h],
            "image_path": f"pdfs/images/x/catalog_1/{label}.png"}


def test_rank_prefers_numbered_figures_over_tables_and_first_occurrence() -> None:
    figs = [
        _fig("Table 1", 1, "table"),
        _fig("Figure 2", 2),
        _fig("Figure 1", 3),
        _fig("Extended Data Fig. 1", 9),
        _fig("Figure 1", 20, w=300, h=90),  # appendix restarts numbering: first occurrence wins
    ]
    assert [f["label"] for f in rank_key_figures(figs)] == ["Figure 1", "Figure 2"]
    assert rank_key_figures(figs)[0]["page"] == 3
    assert [f["label"] for f in rank_key_figures(figs, 4)] == ["Figure 1", "Figure 2", "Extended Data Fig. 1", "Table 1"]


def test_rank_skips_thin_partial_crops_and_falls_back_to_tables() -> None:
    figs = [_fig("Figure 1", 1, w=400, h=40), _fig("Figure 2", 2, w=90, h=300), _fig("Table 1", 3, "table")]
    assert [f["label"] for f in rank_key_figures(figs)] == ["Table 1"]
    assert rank_key_figures([]) == []


def test_looks_automatic_separates_legacy_capture_from_curated_sets() -> None:
    s = "some-paper"
    assert looks_automatic([], s)
    assert looks_automatic([f"pdfs/images/{s}/fig1.jpg", f"pdfs/images/{s}/fig2.png"], s)
    assert looks_automatic([f"pdfs/images/{s}/key1_figure_1.png"], s)
    assert not looks_automatic([f"pdfs/images/{s}/framework.png"], s)
    assert not looks_automatic([f"pdfs/images/{s}/fig{i}.png" for i in (1, 2, 3)], s)
    assert not looks_automatic([f"pdfs/images/other/fig1.png"], s)


def test_clear_key_images_only_removes_files_it_wrote() -> None:
    from backend.config import IMAGES_DIR
    from backend.pdf.key_figures import clear_key_images

    slug = f"clear-{uuid.uuid4().hex[:8]}"
    d = IMAGES_DIR / slug
    d.mkdir(parents=True)
    for name in ("key1_figure_1.png", "key2_extended_data_fig_1.png", "fig1.png", "fig2.jpg", "framework.png"):
        (d / name).write_bytes(b"x")
    clear_key_images(slug)
    # Legacy figN files stay: deep-read notes embed them inline.
    assert sorted(p.name for p in d.iterdir()) == ["fig1.png", "fig2.jpg", "framework.png"]


def _table_then_figures_pdf() -> bytes:
    """Table 1 on p.1 (ahead of the figures in page order), Figure 1 on p.2, Figure 2 on p.3."""
    doc = pymupdf.open()
    p = doc.new_page(width=612, height=792)
    p.insert_textbox(pymupdf.Rect(72, 90, 540, 120), "Table 1: Benchmark accuracy across five external cohorts.", fontsize=9.5)
    for k in range(6):
        p.draw_line((72, 130 + k * 30), (540, 130 + k * 30), color=(0, 0, 0), width=0.8)
        p.insert_text((80, 150 + k * 30), f"Cohort {k}    0.{80 + k}    0.{70 + k}", fontsize=9)
    p.insert_textbox(pymupdf.Rect(72, 360, 540, 560), "Body text. " * 40, fontsize=10.5)
    for n in (1, 2):
        p = doc.new_page(width=612, height=792)
        p.draw_rect(pymupdf.Rect(72, 120, 300, 300), color=(0.1, 0.2, 0.8), fill=(0.94, 0.96, 1.0), width=1.5)
        p.draw_rect(pymupdf.Rect(320, 120, 540, 300), color=(0.8, 0.2, 0.1), fill=(1.0, 0.95, 0.94), width=1.5)
        p.insert_textbox(pymupdf.Rect(72, 310, 540, 350), f"Figure {n}: Panel overview number {n} of the method.", fontsize=9.5)
        p.insert_textbox(pymupdf.Rect(72, 380, 540, 560), "Body text. " * 40, fontsize=10.5)
    data = doc.tobytes()
    doc.close()
    return data


def _key_files(root: Path, figures: list[str]) -> bool:
    return all((root / f).is_file() for f in figures)


def test_attach_picks_figures_shares_catalog_and_reader_choice_sticks(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any
) -> None:
    from backend.config import ROOT_DIR

    monkeypatch.setenv("RF_FIGURES_IN_PROCESS", "1")
    paper = make_paper(title=f"Key Figures {uuid.uuid4().hex[:8]}")
    slug = paper["slug"]
    up = client.post(f"/api/papers/{slug}/pdf", files={"file": ("main.pdf", _table_then_figures_pdf(), "application/pdf")})
    assert up.status_code == 200, up.text
    pdf_id = up.json()["id"]
    assert up.json()["figures"] == [f"pdfs/images/{slug}/key1_figure_1.png", f"pdfs/images/{slug}/key2_figure_2.png"]
    assert _key_files(ROOT_DIR, up.json()["figures"])
    # The reader's catalog was filled by the same detection (no second pass needed).
    labels = {r[0] for r in db.execute("SELECT label FROM pdf_figures WHERE pdf_id = ?", (pdf_id,))}
    assert {"Table 1", "Figure 1", "Figure 2"} <= labels

    figs = client.get(f"/api/papers/{slug}/pdfs/{pdf_id}/figures").json()
    assert figs["key_figures"]["source"] == "auto"
    assert [i["label"] for i in figs["key_figures"]["items"]] == ["Figure 1", "Figure 2"]

    # Choose in the reader: Table 1 then Figure 2.
    table = next(f for f in figs["figures"] if f["label"] == "Table 1")
    fig2 = next(f for f in figs["figures"] if f["label"] == "Figure 2")
    pick = [{k: f[k] for k in ("pdf_id", "page", "label")} for f in (table, fig2)]
    res = client.put(f"/api/papers/{slug}/key-figures", json={"items": pick})
    assert res.status_code == 200, res.text
    assert res.json()["figures"] == [f"pdfs/images/{slug}/key1_table_1.png", f"pdfs/images/{slug}/key2_figure_2.png"]
    assert res.json()["key_figures"]["source"] == "user"
    assert not (ROOT_DIR / f"pdfs/images/{slug}/key1_figure_1.png").exists()  # old key file removed
    assert client.get(f"/api/papers/{slug}").json()["figures"] == res.json()["figures"]

    # Automatic refresh (refigure) keeps the reader's choice.
    target = ROOT_DIR / up.json()["pdf_path"]
    kept = refresh_key_figures(db, paper_id=paper["id"], slug=slug, pdf_id=pdf_id, pdf_path=target)
    assert kept["status"] == "kept_user"

    # Validation: unknown figure, too many figures.
    bad = client.put(f"/api/papers/{slug}/key-figures", json={"items": [{"pdf_id": pdf_id, "page": 9, "label": "Figure 9"}]})
    assert bad.status_code == 400
    many = client.put(f"/api/papers/{slug}/key-figures", json={"items": [pick[0]] * 5})
    assert many.status_code == 400

    # Reset to automatic.
    auto = client.put(f"/api/papers/{slug}/key-figures", json={"auto": True})
    assert auto.status_code == 200, auto.text
    assert auto.json()["key_figures"]["source"] == "auto"
    assert auto.json()["figures"] == [f"pdfs/images/{slug}/key1_figure_1.png", f"pdfs/images/{slug}/key2_figure_2.png"]

    # In-place annotation saves (skip_figures=1) never touch key figures.
    save = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": str(pdf_id), "skip_figures": "1"},
        files={"file": ("main.pdf", _table_then_figures_pdf(), "application/pdf")},
    )
    assert save.status_code == 200
    assert client.get(f"/api/papers/{slug}").json()["figures"] == auto.json()["figures"]


def test_curated_sets_survive_refresh_and_attach(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], monkeypatch: Any
) -> None:
    monkeypatch.setenv("RF_FIGURES_IN_PROCESS", "1")
    paper = make_paper(title=f"Curated Figures {uuid.uuid4().hex[:8]}")
    slug = paper["slug"]
    curated = [f"pdfs/images/{slug}/framework.png", f"pdfs/images/{slug}/results.png", f"pdfs/images/{slug}/page_3.png"]
    db.execute("UPDATE papers SET figures_json = ?, key_figures_json = '' WHERE id = ?", (json.dumps(curated), paper["id"]))
    db.commit()

    up = client.post(f"/api/papers/{slug}/pdf", files={"file": ("main.pdf", _table_then_figures_pdf(), "application/pdf")})
    assert up.status_code == 200, up.text
    assert client.get(f"/api/papers/{slug}").json()["figures"] == curated
    figs = client.get(f"/api/papers/{slug}/pdfs/{up.json()['id']}/figures").json()
    assert figs["key_figures"]["source"] == "curated"
    assert len(figs["figures"]) >= 3  # the reader still gets the full catalog


def test_deep_read_figures_reset_recorded_source(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]]
) -> None:
    from backend.ingest.writer import save_deep_read

    paper = make_paper(title=f"Deep Read Figures {uuid.uuid4().hex[:8]}")
    slug = paper["slug"]
    db.execute(
        "UPDATE papers SET figures_json = ?, key_figures_json = ? WHERE id = ?",
        (json.dumps([f"pdfs/images/{slug}/key1_figure_1.png"]), json.dumps({"source": "user", "items": []}), paper["id"]),
    )
    db.commit()
    # Same set passed back: provenance kept.
    save_deep_read(db, slug, {"summary": "s", "figures": [f"pdfs/images/{slug}/key1_figure_1.png"]})
    assert json.loads(db.execute("SELECT key_figures_json FROM papers WHERE id = ?", (paper["id"],)).fetchone()[0])["source"] == "user"
    # A different set from the deep read: provenance cleared (classified as curated/legacy again).
    save_deep_read(db, slug, {"summary": "s", "figures": [f"pdfs/images/{slug}/overview.png"]})
    assert db.execute("SELECT key_figures_json FROM papers WHERE id = ?", (paper["id"],)).fetchone()[0] == ""
