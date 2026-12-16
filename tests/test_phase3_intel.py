"""Tests for Phase 3 paper intelligence: figures, references, Ask this paper, and worker import hygiene."""
from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx
import pymupdf

from backend.api.helpers import extract_pdf_figures
from backend.pdf.figures import RULES_VERSION, detect_and_render_figures
from backend.pdf.page_text import estimate_tokens, find_unverifiable_pages
from backend.pdf.references import parse_pdf_references


def test_figures_module_import_discipline(monkeypatch: Any) -> None:
    """Fresh interpreter importing backend.pdf.figures must load neither fastembed nor fastapi."""
    repo_root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; "
        "import backend.pdf.figures; "
        "assert 'fastembed' not in sys.modules, 'fastembed loaded!'; "
        "assert 'fastapi' not in sys.modules, 'fastapi loaded!'; "
        "print('CLEAN_IMPORT')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CLEAN_IMPORT" in proc.stdout


def _build_composite_figure_pdf(out_path: Path) -> bytes:
    """Build a synthetic 3-page PDF with running headers, in-prose Fig mention, and a 2-panel vector+text Figure 1."""
    doc = pymupdf.open()
    for pno in range(3):
        page = doc.new_page(width=612, height=792)
        # Running header repeated on all 3 pages (must be ignored by layout pass)
        page.insert_text((72, 32), f"Running Journal Header — Vol. 42   {pno + 1}", fontsize=8)
        if pno == 0:
            # Side-by-side panels A and B forming ONE composite Figure 1 above its caption
            page.draw_rect(fitz_rect(72, 120, 260, 260), color=(0.1, 0.2, 0.8), fill=(0.94, 0.96, 1.0), width=1.5)
            page.draw_rect(fitz_rect(285, 120, 480, 260), color=(0.8, 0.2, 0.1), fill=(1.0, 0.95, 0.94), width=1.5)
            page.insert_text((76, 114), "a  Baseline", fontsize=9)
            page.insert_text((289, 114), "b  Proposed", fontsize=9)
            page.insert_textbox(
                fitz_rect(72, 272, 520, 320),
                "Figure 1: Composite multi-panel architecture comparing (a) baseline MIL and (b) budgeted routing.",
                fontsize=9.5,
            )
            page.insert_textbox(
                fitz_rect(72, 350, 520, 520),
                "In this section we describe our formulation. As shown in Fig. 1 above, our two-stage gating strategy "
                "improves slide throughput substantially across external pathology cohorts without sacrificing calibration "
                "across diverse scanner vendors and staining protocols in retrospective and prospective evaluations.",
                fontsize=10.5,
            )
        else:
            page.insert_textbox(
                fitz_rect(72, 120, 520, 300),
                f"Body paragraph on page {pno + 1}. See Fig. 1 for architectural overview and benchmark calibration curves.",
                fontsize=10.5,
            )
    data = doc.tobytes()
    out_path.write_bytes(data)
    doc.close()
    return data


def fitz_rect(x0: float, y0: float, x1: float, y1: float) -> pymupdf.Rect:
    return pymupdf.Rect(x0, y0, x1, y1)


def test_caption_anchored_figure_detector_and_extract_wrapper(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("RF_FIGURES_IN_PROCESS", "1")
    pdf_file = tmp_path / "composite.pdf"
    _build_composite_figure_pdf(pdf_file)
    out_dir = tmp_path / "figs"

    detected = detect_and_render_figures(str(pdf_file), str(out_dir))
    assert len(detected) == 1
    f1 = detected[0]
    assert f1["page"] == 1
    assert f1["label"] == "Figure 1"
    assert f1["kind"] == "figure"
    assert f1["rules_version"] == RULES_VERSION
    assert len(f1["bbox"]) == 4
    rendered = out_dir / f1["image_filename"]
    assert rendered.is_file()
    pix = pymupdf.Pixmap(str(rendered))
    # Composite width spanning x=72..480 (408pt at 144dpi -> ~816px), NOT a single sub-panel
    assert pix.width >= 600
    assert pix.height >= 200

    # extract_pdf_figures wrapper writes a label-named key figure (pdfs/images/<slug>/key1_figure_1.png)
    slug = f"fig-wrap-{uuid.uuid4().hex[:6]}"
    paths = extract_pdf_figures(pdf_file, slug, max_figs=2)
    assert paths == [f"pdfs/images/{slug}/key1_figure_1.png"]


def test_figures_api_cache_and_invalidation(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("RF_FIGURES_IN_PROCESS", "1")
    tok = uuid.uuid4().hex[:8]
    paper = make_paper(title=f"Figure Catalog API {tok}")
    slug = paper["slug"]
    pdf_bytes = _build_composite_figure_pdf(tmp_path / "api_fig.pdf")

    up = client.post(
        f"/api/papers/{slug}/pdf",
        files={"file": ("main.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 200
    pdf_id = up.json()["id"]

    res = client.get(f"/api/papers/{slug}/pdfs/{pdf_id}/figures")
    assert res.status_code == 200, res.text
    figs = res.json()["figures"]
    assert len(figs) == 1
    assert figs[0]["label"] == "Figure 1"
    assert figs[0]["rules_version"] == RULES_VERSION

    # Annotation-only save (skip_figures=1) preserves pdf_figures
    ann_save = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": str(pdf_id), "skip_figures": "1"},
        files={"file": ("main.pdf", pdf_bytes, "application/pdf")},
    )
    assert ann_save.status_code == 200
    assert db.execute("SELECT COUNT(*) FROM pdf_figures WHERE pdf_id = ?", (pdf_id,)).fetchone()[0] == 1

    # Content replace (skip_figures=0) clears stale pdf_figures
    doc2 = pymupdf.open()
    doc2.new_page().insert_text((72, 80), "Replaced empty text-only PDF", fontsize=11)
    empty_pdf = doc2.tobytes()
    doc2.close()
    rep = client.post(
        f"/api/papers/{slug}/pdf",
        data={"replace_pdf_id": str(pdf_id), "skip_figures": "0"},
        files={"file": ("main.pdf", empty_pdf, "application/pdf")},
    )
    assert rep.status_code == 200
    assert db.execute("SELECT COUNT(*) FROM pdf_figures WHERE pdf_id = ?", (pdf_id,)).fetchone()[0] == 0


def test_bibliography_parser_and_references_api(
    client: Any, make_paper: Callable[..., dict[str, Any]], tmp_path: Path
) -> None:
    tok = uuid.uuid4().hex[:8]
    cited = make_paper(title=f"Cited Landmark Study {tok}", doi=f"10.1038/cited.{tok}")
    host = make_paper(title=f"Host Paper With Refs {tok}")

    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 80), "Introduction\nWe build upon prior work [1].", fontsize=11)
    p2 = doc.new_page()
    p2.insert_text((72, 80), "References", fontsize=13)
    p2.insert_textbox(
        fitz_rect(72, 110, 520, 180),
        f"[1] Smith A, Doe J. Cited Landmark Study {tok}. Nature. 2024. doi: 10.1038/cited.{tok}",
        fontsize=10,
    )
    p2.insert_textbox(
        fitz_rect(72, 190, 520, 260),
        "[2] Turing A. Computing Machinery and Intelligence. arXiv:2501.00123.",
        fontsize=10,
    )
    pdf_path = tmp_path / "refs.pdf"
    pdf_bytes = doc.tobytes()
    pdf_path.write_bytes(pdf_bytes)
    doc.close()

    parsed = parse_pdf_references(pdf_path)
    assert len(parsed) == 2
    assert parsed[0]["label"] == "[1]"
    assert parsed[0]["doi"] == f"10.1038/cited.{tok}"
    assert parsed[1]["arxiv_id"] == "2501.00123"

    up = client.post(
        f"/api/papers/{host['slug']}/pdf",
        data={"skip_figures": "1"},
        files={"file": ("host.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 200
    pdf_id = up.json()["id"]

    r = client.get(f"/api/papers/{host['slug']}/pdfs/{pdf_id}/references")
    assert r.status_code == 200, r.text
    refs = r.json()["references"]
    assert len(refs) == 2
    assert refs[0]["paper_slug"] == cited["slug"]
    assert refs[1]["paper_slug"] is None


def test_ask_paper_handoff_budget_cache_and_page_check(
    client: Any, db: Any, make_paper: Callable[..., dict[str, Any]], make_pdf: Callable[..., bytes], monkeypatch: Any
) -> None:
    tok = uuid.uuid4().hex[:8]
    paper = make_paper(title=f"Ask This Paper Study {tok}", summary="Short structured summary.")
    slug = paper["slug"]
    up = client.post(
        f"/api/papers/{slug}/pdf",
        data={"skip_figures": "1"},
        files={"file": ("ask.pdf", make_pdf("Page one evidence about conformal coverage 94.8%."), "application/pdf")},
    )
    assert up.status_code == 200
    pdf_id = up.json()["id"]

    # 1. Default $0 handoff when no LLM keys exist
    st0 = client.get("/api/ask/status").json()
    assert st0["has_provider"] is False
    assert st0["providers"] and all(p["configured"] is False for p in st0["providers"])
    h = client.post(f"/api/papers/{slug}/ask", json={"question": "What is the coverage?", "pdf_id": pdf_id})
    assert h.status_code == 200
    hd = h.json()
    assert hd["mode"] == "handoff"
    assert hd["included_pages"] == [1]
    assert "94.8%" in hd["handoff_prompt"]

    # 2. Offline token budget refusal (never truncates silently)
    monkeypatch.setenv("RF_ASK_CONTEXT_TOKENS", "50")
    tl = client.post(f"/api/papers/{slug}/ask", json={"question": "What is the coverage?", "pdf_id": pdf_id})
    assert tl.status_code == 200
    assert tl.json()["mode"] == "too_long"
    assert "notes_only" in tl.json()["suggestions"]
    monkeypatch.delenv("RF_ASK_CONTEXT_TOKENS", raising=False)

    # 3. Mocked Anthropic request verifies cache_control block + unverifiable page flagging
    captured_payloads: list[dict[str, Any]] = []

    class _MockAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_MockAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            captured_payloads.append(kwargs.get("json") or {})
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": "Empirical coverage is 94.8% [p. 1], see also [p. 99]."}]},
                request=httpx.Request("POST", url),
            )

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-mock")
    st1 = client.get("/api/ask/status").json()
    assert st1["has_provider"] is True
    assert any(p["id"] == "anthropic" and p["configured"] is True for p in st1["providers"])
    monkeypatch.setattr(httpx, "AsyncClient", _MockAsyncClient)
    synth = client.post(f"/api/papers/{slug}/ask", json={"question": "What is the coverage?", "pdf_id": pdf_id})
    assert synth.status_code == 200, synth.text
    sd = synth.json()
    assert sd["mode"] == "synthesized"
    assert sd["unverifiable_pages"] == [99]
    assert captured_payloads
    content_blocks = captured_payloads[0]["messages"][0]["content"]
    assert content_blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert "Question: What is the coverage?" in content_blocks[1]["text"]

    # Helper sanity checks
    assert estimate_tokens("hello") >= 1
    assert find_unverifiable_pages("Supported [p. 1] and [p. 5]", {1, 2}) == [5]
    # Invariant: ask never modifies is_read
    assert db.execute("SELECT is_read FROM papers WHERE slug = ?", (slug,)).fetchone()[0] == 0


def test_figure_internal_multinline_legend_and_unnumbered_refs(tmp_path: Path, monkeypatch: Any) -> None:
    """Internal 3+ line legends inside graphic clusters must not block composite figure capture;
    unnumbered Firstname-Lastname refs after a false table 'References' row must still parse."""
    monkeypatch.setenv("RF_FIGURES_IN_PROCESS", "1")
    doc = pymupdf.open()

    # Page 1: figure with a tall 3-line internal legend inside the plot rect above the caption
    p1 = doc.new_page(width=612, height=792)
    p1.draw_rect(fitz_rect(72, 90, 510, 310), color=(0.15, 0.25, 0.5), fill=(0.97, 0.98, 1.0), width=1.5)
    p1.insert_textbox(
        fitz_rect(350, 120, 495, 220),
        "Series A: Baseline WSI model\nSeries B: Distilled attention head\nSeries C: Conformal calibrated tier\nSeries D: Multi-site external cohort",
        fontsize=9.5,
    )
    p1.insert_textbox(
        fitz_rect(72, 322, 510, 358),
        "Figure 1: Calibration curves across cohorts with an internal four-line legend box.",
        fontsize=9.5,
    )
    # Multi-cell table containing a bogus 'References' row on page 1
    p1.insert_text((72, 430), "Model", fontsize=10)
    p1.insert_text((250, 430), "AUROC", fontsize=10)
    p1.insert_text((72, 446), "References", fontsize=10)
    p1.insert_text((72, 460), "Baseline CNN", fontsize=10)
    p1.insert_text((250, 460), "0.812", fontsize=10)

    # Page 2: real References heading with unnumbered Firstname Lastname entries + paragraph gaps
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((72, 72), "References", fontsize=13)
    p2.insert_text((72, 102), "Marah Abdin, Sahaj Agarwal, and Ahmed Awadallah. Phi-4-reasoning technical report.", fontsize=9.5)
    p2.insert_text((84, 113), "arXiv preprint arXiv:2504.21318, 2025.", fontsize=9.5)
    p2.insert_text((72, 136), "Thomas A. Buckley, Kian R. Weihrauch, and Arjun K. Manrai. Navigating gigapixel", fontsize=9.5)
    p2.insert_text((84, 147), "pathology images with multimodal models. Nature Medicine, 2025. doi: 10.1038/s41591-025-0001-x", fontsize=9.5)
    p2.insert_text((72, 170), "Stanislaw Antol, Aishwarya Agrawal, and Devi Parikh. Visual question answering.", fontsize=9.5)
    p2.insert_text((84, 181), "In Proceedings of IEEE ICCV, pages 2425-2433, 2015.", fontsize=9.5)

    pdf_path = tmp_path / "legend_and_unnumbered.pdf"
    pdf_path.write_bytes(doc.tobytes())
    doc.close()

    figs = detect_and_render_figures(str(pdf_path), str(tmp_path / "figs_out"))
    assert len(figs) == 1
    assert figs[0]["label"] == "Figure 1"
    pix = pymupdf.Pixmap(str(tmp_path / "figs_out" / figs[0]["image_filename"]))
    # Full plot height y=90..310 (220pt @144dpi -> >400px), not clipped below legend
    assert pix.height >= 360

    refs = parse_pdf_references(pdf_path)
    assert len(refs) == 3
    assert "Phi-4-reasoning" in refs[0]["text"]
    assert refs[0]["arxiv_id"] == "2504.21318"
    assert refs[1]["doi"] == "10.1038/s41591-025-0001-x"
    assert "Visual question answering" in refs[2]["text"]
