"""Standalone caption-anchored composite figure detector & renderer.

IMPORTANT: Keep this module strictly limited to Python standard library + PyMuPDF
(`fitz`). Never import `backend.db.*`, `fastembed`, `fastapi`, or `backend.api.*`,
so macOS `spawn` ProcessPoolExecutor workers stay lightweight (~no ONNX load).
"""
from __future__ import annotations

import hashlib
import os
import re
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF

RULES_VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]

_CAPTION_RE = re.compile(
    r"^(Supplementary\s+Fig(?:ure)?\.?|Extended\s+Data\s+Fig(?:ure)?\.?|Fig(?:ure)?\.?|Table)\s*(S?\d+[a-z]?)(?=[\s.:–—-]|$)",
    re.I,
)


def _normalize_label(prefix: str, num: str) -> tuple[str, str]:
    p = " ".join(prefix.lower().split())
    n = num.upper() if num.lower().startswith("s") else num
    if p.startswith("table"):
        return f"Table {n}", "table"
    if p.startswith("supp"):
        return f"Supplementary Fig. {n}", "figure"
    if p.startswith("ext"):
        return f"Extended Data Fig. {n}", "figure"
    return f"Figure {n}", "figure"


def _block_text_and_meta(block: dict[str, Any]) -> tuple[str, float, int]:
    lines = block.get("lines") or []
    parts: list[str] = []
    sizes: list[float] = []
    for ln in lines:
        ln_txt = "".join(sp.get("text", "") for sp in (ln.get("spans") or [])).strip()
        if ln_txt:
            parts.append(ln_txt)
        for sp in ln.get("spans") or []:
            sz = sp.get("size")
            if isinstance(sz, (int, float)) and 4.0 <= sz <= 36.0 and (sp.get("text") or "").strip():
                sizes.append(float(sz))
    text = " ".join(parts).strip()
    avg_size = statistics.median(sizes) if sizes else 10.0
    return text, avg_size, len(parts)


def _norm_header_key(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.lower().split()))[:80]


def _rects_close(a: fitz.Rect, b: fitz.Rect, gap: float) -> bool:
    return (
        a.x0 - gap <= b.x1
        and b.x0 - gap <= a.x1
        and a.y0 - gap <= b.y1
        and b.y0 - gap <= a.y1
    )


def _pdf_space_rect(rect: fitz.Rect, page: fitz.Page) -> list[float]:
    try:
        r = rect * ~page.transformation_matrix
        r.normalize()
        return [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]
    except Exception:
        return [round(rect.x0, 1), round(rect.y0, 1), round(rect.x1, 1), round(rect.y1, 1)]


def _extract_graphics_rects(page: fitz.Page, include_rules: bool = False) -> list[fitz.Rect]:
    pw = page.rect.width
    ph = page.rect.height
    rects: list[fitz.Rect] = []

    try:
        for info in page.get_image_info(xrefs=False):
            bbox = info.get("bbox")
            if not bbox:
                continue
            r = fitz.Rect(bbox)
            if r.width >= 8.0 and r.height >= 8.0 and not (r.width > 0.98 * pw and r.height > 0.98 * ph):
                rects.append(r)
    except Exception:
        pass

    try:
        clusters = page.cluster_drawings(x_tolerance=4.0, y_tolerance=4.0)
        for c in clusters:
            r = fitz.Rect(c)
            if r.width > 0.92 * pw and r.height < 6.0 and not include_rules:
                continue
            if r.width >= 6.0 and r.height >= (1.5 if include_rules else 3.0):
                rects.append(r)
    except Exception:
        try:
            for d in page.get_drawings():
                r = fitz.Rect(d.get("rect"))
                if r.width >= 6.0 and r.height >= (1.5 if include_rules else 3.0):
                    if not (r.width > 0.92 * pw and r.height < 6.0):
                        rects.append(r)
        except Exception:
            pass

    return rects


def detect_and_render_figures(
    pdf_path: str,
    out_dir: str,
    *,
    max_pages: int = 80,
    dpi: int = 144,
    max_dim: int = 2400,
) -> list[dict[str, Any]]:
    """Detect composite figures/tables anchored by captions and render PNGs into `out_dir`."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    try:
        n_pages = min(len(doc), max_pages)
        if n_pages == 0:
            return []

        # 1. Document layout pass
        page_dicts: list[dict[str, Any]] = []
        span_sizes: list[float] = []
        edge_counts: dict[str, int] = {}

        for pidx in range(n_pages):
            page = doc[pidx]
            ph = float(page.rect.height)
            d = page.get_text("dict", sort=True)
            page_dicts.append(d)
            seen_on_page: set[str] = set()
            for blk in d.get("blocks") or []:
                if blk.get("type") != 0:
                    continue
                bbox = blk.get("bbox") or [0, 0, 0, 0]
                text, avg_sz, _nlines = _block_text_and_meta(blk)
                if not text:
                    continue
                if 5.5 <= avg_sz <= 16.0:
                    span_sizes.append(avg_sz)
                if len(text) <= 120 and (bbox[1] < 0.12 * ph or bbox[3] > 0.88 * ph):
                    k = _norm_header_key(text)
                    if k and k not in seen_on_page:
                        seen_on_page.add(k)
                        edge_counts[k] = edge_counts.get(k, 0) + 1

        body_size = statistics.median(span_sizes) if span_sizes else 10.0
        hf_threshold = max(2, int(n_pages * 0.25 + 0.999)) if n_pages >= 3 else 999
        running_hf = {k for k, cnt in edge_counts.items() if cnt >= hf_threshold}

        results: list[dict[str, Any]] = []

        for pidx in range(n_pages):
            page = doc[pidx]
            pw = float(page.rect.width)
            ph = float(page.rect.height)
            mid_x = pw * 0.5
            d = page_dicts[pidx]

            captions: list[dict[str, Any]] = []
            non_captions: list[tuple[fitz.Rect, str, float]] = []

            for blk in d.get("blocks") or []:
                if blk.get("type") != 0:
                    continue
                rect = fitz.Rect(blk["bbox"])
                text, avg_sz, _nlines = _block_text_and_meta(blk)
                if not text:
                    continue
                if (rect.y0 < 0.12 * ph or rect.y1 > 0.88 * ph) and _norm_header_key(text) in running_hf:
                    continue

                m = _CAPTION_RE.match(text)
                if m:
                    label, kind = _normalize_label(m.group(1), m.group(2))
                    captions.append(
                        {
                            "label": label,
                            "kind": kind,
                            "caption": text[:600],
                            "rect": rect,
                        }
                    )
                else:
                    non_captions.append((rect, text, avg_sz))

            if not captions:
                continue

            table_graphics = _extract_graphics_rects(page, include_rules=True)
            fig_graphics = [
                r for r in table_graphics
                if not (r.width > 0.92 * pw and r.height < 6.0) and r.height >= 3.0
            ]

            prose_blocks: list[fitz.Rect] = []
            short_blocks: list[tuple[fitz.Rect, str]] = []
            left_body = 0
            right_body = 0

            for rect, text, avg_sz in non_captions:
                cx = (rect.x0 + rect.x1) * 0.5
                cy = (rect.y0 + rect.y1) * 0.5
                center = fitz.Point(cx, cy)
                in_graphic = any(gr.contains(center) for gr in fig_graphics)
                is_prose = (
                    not in_graphic
                    and len(text) >= 120
                    and rect.width >= 0.30 * pw
                    and abs(avg_sz - body_size) <= 1.8
                )
                if is_prose:
                    prose_blocks.append(rect)
                    if rect.x1 <= 0.52 * pw:
                        left_body += 1
                    elif rect.x0 >= 0.48 * pw:
                        right_body += 1
                else:
                    short_blocks.append((rect, text))

            is_two_col = left_body >= 1 and right_body >= 1
            all_caption_rects = [c["rect"] for c in captions]

            for cap in captions:
                cap_rect: fitz.Rect = cap["rect"]
                kind: str = cap["kind"]
                if is_two_col and cap_rect.width <= 0.55 * pw:
                    if cap_rect.x0 + cap_rect.width * 0.5 <= mid_x:
                        col_x0, col_x1 = 0.0, mid_x + 12.0
                    else:
                        col_x0, col_x1 = mid_x - 12.0, pw
                else:
                    col_x0, col_x1 = 0.0, pw

                def _in_col(r: fitz.Rect) -> bool:
                    cx = (r.x0 + r.x1) * 0.5
                    return col_x0 <= cx <= col_x1

                col_blockers = [r for r in (prose_blocks + all_caption_rects) if r != cap_rect and _in_col(r)]
                graphics_pool = table_graphics if kind == "table" else fig_graphics
                col_graphics = [
                    r for r in graphics_pool
                    if _in_col(r) and r.y1 > 12.0 and r.y0 < ph - 12.0 and not r.intersects(cap_rect)
                ]

                def _grow(direction: str) -> fitz.Rect | None:
                    # direction: "up" (above caption) or "down" (below caption)
                    if direction == "up":
                        stop_y = 14.0
                        for b in col_blockers:
                            if b.y1 <= cap_rect.y0 + 4.0 and b.y1 > stop_y:
                                stop_y = b.y1
                        band = [
                            g for g in col_graphics
                            if g.y1 <= cap_rect.y0 + 6.0 and g.y0 >= stop_y - 4.0
                        ]
                        anchor = cap_rect.y0
                        seeds = [g for g in band if anchor - g.y1 <= 85.0]
                    else:
                        stop_y = ph - 14.0
                        for b in col_blockers:
                            if b.y0 >= cap_rect.y1 - 4.0 and b.y0 < stop_y:
                                stop_y = b.y0
                        band = [
                            g for g in col_graphics
                            if g.y0 >= cap_rect.y1 - 6.0 and g.y1 <= stop_y + 4.0
                        ]
                        anchor = cap_rect.y1
                        seeds = [g for g in band if g.y0 - anchor <= 85.0]

                    if not seeds:
                        if kind == "table":
                            # Tables may consist primarily of short text cell spans
                            cell_band = [
                                sr for sr, _t in short_blocks
                                if _in_col(sr)
                                and (
                                    (direction == "down" and cap_rect.y1 - 4.0 <= sr.y0 and sr.y1 <= stop_y + 4.0)
                                    or (direction == "up" and cap_rect.y0 + 4.0 >= sr.y1 and sr.y0 >= stop_y - 4.0)
                                )
                            ]
                            if not cell_band:
                                return None
                            u = fitz.Rect(cell_band[0])
                            for sr in cell_band[1:]:
                                u |= sr
                            return u
                        return None

                    region = fitz.Rect(seeds[0])
                    for s in seeds[1:]:
                        region |= s

                    # Iteratively chain nearby graphics within 45 pt gap (inside blocker bounds)
                    changed = True
                    while changed:
                        changed = False
                        for g in band:
                            if g in region:
                                continue
                            if _rects_close(region, g, 45.0):
                                region |= g
                                changed = True

                    # Absorb adjacent panel letters / axis labels (< 120 chars)
                    for sr, _t in short_blocks:
                        if not _in_col(sr):
                            continue
                        if direction == "up" and (sr.y1 > cap_rect.y0 + 4.0 or sr.y0 < stop_y - 4.0):
                            continue
                        if direction == "down" and (sr.y0 < cap_rect.y1 - 4.0 or sr.y1 > stop_y + 4.0):
                            continue
                        if _rects_close(region, sr, 24.0):
                            region |= sr

                    return region

                primary_dir = "down" if kind == "table" else "up"
                fallback_dir = "up" if primary_dir == "down" else "down"
                region = _grow(primary_dir) or _grow(fallback_dir)
                if region is None:
                    continue

                clip = fitz.Rect(
                    max(0.0, region.x0 - 6.0),
                    max(0.0, region.y0 - 6.0),
                    min(pw, region.x1 + 6.0),
                    min(ph, region.y1 + 6.0),
                )
                if clip.width < 40.0 or clip.height < 30.0:
                    continue

                max_edge_pts = max(clip.width, clip.height)
                scale = min(dpi / 72.0, max_dim / max_edge_pts)
                pix = page.get_pixmap(clip=clip, matrix=fitz.Matrix(scale, scale), alpha=False)

                safe_lbl = re.sub(r"[^a-z0-9]+", "_", cap["label"].lower()).strip("_")
                fname = f"fig_p{pidx + 1}_{safe_lbl}.png"
                (out / fname).write_bytes(pix.tobytes("png"))

                results.append(
                    {
                        "page": pidx + 1,
                        "label": cap["label"],
                        "kind": kind,
                        "caption": cap["caption"],
                        "bbox": _pdf_space_rect(clip, page),
                        "image_filename": fname,
                        "rules_version": RULES_VERSION,
                    }
                )

        return results
    finally:
        doc.close()


def detect_figures_isolated(
    pdf_path: str,
    out_dir: str,
    *,
    timeout_s: float = 30.0,
) -> list[dict[str, Any]]:
    """Run figure detection in a dedicated single-worker process so heavy PDFs never block the API."""
    if os.environ.get("RF_FIGURES_IN_PROCESS") == "1":
        return detect_and_render_figures(pdf_path, out_dir)
    try:
        with ProcessPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(detect_and_render_figures, str(pdf_path), str(out_dir))
            return fut.result(timeout=timeout_s)
    except Exception:
        return detect_and_render_figures(pdf_path, out_dir)
