"""Build the demo library used for the README and User Guide screenshots.

    .venv/bin/python scripts/demo/seed_demo.py [DEMO_ROOT]

Creates a small computational-pathology library: published papers plus a few made-up ones with
invented authors, digests, concepts, Key Labs, surveys, a topic primer and one generated sample PDF.
Summaries, takeaways and numbers are illustrative, not quotes from the papers. It goes in DEMO_ROOT
(default: <temp dir>/commonplace-demo) and is rebuilt from scratch each time. Nothing from your own
library is read or written: the demo has its own data/, pdfs/ and config/, and its frontend/ is a
link to this checkout's (build it first). Serve it with scripts/demo/serve_demo.sh; the pages to
capture are listed in docs/assets/screenshots/README.md.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_ROOT = Path(
    sys.argv[1] if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "commonplace-demo"
).resolve()
MARKER = ".commonplace-demo"

# Settings are read when backend modules are imported, so point them at the demo first.
os.environ["RF_ROOT_DIR"] = str(DEMO_ROOT)
os.environ["RF_DB_PATH"] = str(DEMO_ROOT / "data" / "research.db")
os.environ["RF_CLOUD_BACKUP_DIR"] = str(DEMO_ROOT / "cloud-backup")

sys.path.insert(0, str(REPO_ROOT))

import yaml
import pymupdf as fitz

from backend.db.schema import init_db, rebuild_all_fts
from backend.db.concepts import refresh_concept_counts_and_tiers
from backend.db.embeddings import sync_all_embeddings


def prepare_dirs() -> None:
    # This folder is deleted and rebuilt: refuse anything that is not a demo folder we made.
    if DEMO_ROOT == REPO_ROOT or DEMO_ROOT in REPO_ROOT.parents or DEMO_ROOT == Path.home():
        sys.exit(f"refusing demo folder {DEMO_ROOT}: it holds this checkout or your home folder")
    if DEMO_ROOT.exists():
        if not (DEMO_ROOT / MARKER).exists():
            sys.exit(f"refusing to replace {DEMO_ROOT}: it exists and was not made by this script")
        shutil.rmtree(DEMO_ROOT)
    DEMO_ROOT.mkdir(parents=True)
    (DEMO_ROOT / MARKER).write_text("Demo library built by scripts/demo/seed_demo.py; safe to delete.\n")
    (DEMO_ROOT / "data").mkdir(parents=True, exist_ok=True)
    (DEMO_ROOT / "pdfs").mkdir(parents=True, exist_ok=True)
    (DEMO_ROOT / "config").mkdir(parents=True, exist_ok=True)

    # Symlink built frontend so uvicorn serves the SPA from DEMO_ROOT
    os.symlink(str(REPO_ROOT / "frontend"), str(DEMO_ROOT / "frontend"))

    # Copy public pathology example configs
    ex = REPO_ROOT / "config" / "examples" / "pathology"
    for name in ("topics.yaml", "plans.yaml", "sources.yaml"):
        shutil.copy2(ex / name, DEMO_ROOT / "config" / name)


def fit_text(page, rect, text: str, fontsize: float, **kw) -> None:
    """insert_textbox writes nothing when the text overflows its box: shrink the font until it fits."""
    size = fontsize
    while page.insert_textbox(rect, text, fontsize=size, **kw) < 0:
        size -= 0.25
        if size < 5:
            raise ValueError(f"text does not fit in {rect}: {text[:40]}...")


def build_sample_pdf(out_path: Path) -> int:
    """Create a crisp 2-page academic preprint PDF for demonstrating the In-App PDF Reader."""
    doc = fitz.open()
    # Page 1: Title, authors, abstract, Figure 1 schematic
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((54, 48), "DEMO PDF  |  Illustrative layout and numbers, not the published article", fontsize=8.5, fontname="helv", color=(0.45, 0.43, 0.40))
    p1.draw_line((54, 56), (558, 56), color=(0.82, 0.80, 0.77), width=0.8)

    fit_text(
        p1,
        fitz.Rect(54, 68, 558, 130),
        "Towards a General-Purpose Foundation Model for Computational Pathology",
        fontsize=17,
        fontname="hebo",
        color=(0.12, 0.11, 0.10),
    )
    fit_text(
        p1,
        fitz.Rect(54, 126, 558, 160),
        "Richard J. Chen, Tong Ding, Ming Y. Lu, Drew F. K. Williamson, Guillaume Jaume, Andrew H. Song, Bowen Chen, Andrew Zhang, Daniel Shao, Muhammad Shaban, Mane Williams, Lukas Oldenburg, Luca L. Weishaupt, Judy J. Wang, Anurag Vaidya, Long Phi Le, Georg Gerber, Sharifa Sahai, Walt Williams & Faisal Mahmood",
        fontsize=9,
        fontname="helv",
        color=(0.32, 0.30, 0.28),
    )
    p1.insert_text((54, 168), "Department of Pathology, Brigham and Women's Hospital, Harvard Medical School, Boston, MA, USA", fontsize=8, fontname="heit", color=(0.45, 0.43, 0.40))

    # Abstract box
    abs_rect = fitz.Rect(54, 184, 558, 305)
    # A rule, not a filled box: figure detection would take a box for part of Figure 1.
    p1.draw_line((abs_rect.x0 + 2, abs_rect.y0 + 4), (abs_rect.x0 + 2, abs_rect.y1 - 4), color=(0.15, 0.38, 0.85), width=1.5)
    p1.insert_text((66, 200), "ABSTRACT", fontsize=8.5, fontname="hebo", color=(0.15, 0.38, 0.85))
    fit_text(
        p1,
        fitz.Rect(66, 208, 546, 298),
        "Diagnostic histopathology relies on visual interpretation of tissue morphology across hundreds of disease subtypes, yet task-specific deep learning models often fail to generalize across institutions, scanners, and rare cancers. Here we introduce UNI, a general-purpose self-supervised vision encoder pretrained on more than 100 million tissue patches sampled from 100,426 diagnostic H&E whole-slide images across 20 major tissue types (Mass-100K). Across 34 representative clinical pathology benchmarks (region-of-interest classification, whole-slide subtyping, rare cancer retrieval and segmentation), UNI consistently outperforms prior pathology encoders, improving macro-F1 on rare cancer classification by +11.4% and reducing labeled data requirements by up to 8x in few-shot adaptation.",
        fontsize=9.3,
        fontname="helv",
        color=(0.16, 0.15, 0.14),
    )

    # Schematic Figure 1
    # The frame stops above the caption, as in a real paper (detection rejects graphics that overlap it).
    fig_rect = fitz.Rect(54, 322, 558, 446)
    p1.draw_rect(fig_rect, color=(0.85, 0.84, 0.82), fill=(0.99, 0.99, 0.99), width=0.6)

    # Simple bar comparison chart inside Figure 1
    bars = [
        ("UNI (ViT-L, Mass-100K)", 86.4, (0.15, 0.39, 0.92)),
        ("CTransPath (TCGA+PAIP)", 77.2, (0.39, 0.45, 0.55)),
        ("RetCCL (TCGA)", 74.1, (0.52, 0.56, 0.62)),
        ("ResNet-50 (ImageNet)", 68.5, (0.68, 0.70, 0.74)),
    ]
    y0 = 336
    for label, val, col in bars:
        p1.insert_text((70, y0 + 13), label, fontsize=8.5, fontname="helv", color=(0.22, 0.21, 0.20))
        bar_w = (val / 100.0) * 260
        p1.draw_rect(fitz.Rect(225, y0, 225 + bar_w, y0 + 17), fill=col, color=col)
        p1.insert_text((232 + bar_w, y0 + 12), f"{val:.1f}%", fontsize=8.5, fontname="hebo", color=(0.15, 0.14, 0.13))
        y0 += 27

    p1.insert_text((68, 462), "Figure 1 | Scaling self-supervised pathology pretraining across 20 tissue types (Mass-100K)", fontsize=9, fontname="hebo", color=(0.15, 0.14, 0.13))
    fit_text(
        p1,
        fitz.Rect(68, 468, 544, 495),
        "Mean balanced accuracy across 34 clinical computational pathology benchmarks (16 slide-level MIL tasks + 18 ROI classification tasks).",
        fontsize=8,
        fontname="heit",
        color=(0.40, 0.39, 0.37),
    )

    # Two-column body text
    col1 = (
        "1. Introduction\n"
        "Computational pathology has progressed rapidly from narrow supervised classifiers toward versatile self-supervised representations learned directly from unannotated gigapixel whole-slide images (WSIs). However, public pretraining corpora such as TCGA remain heavily skewed toward resected primary tumors and lack broad coverage of biopsies, rare morphologies, and multi-scanner staining protocols.\n\n"
        "We hypothesize that scaling DINOv2-style self-distillation to a diverse clinical archive spanning 20 organ systems yields transferable morphological features that resist hospital-specific batch artifacts while retaining fine cellular detail."
    )
    col2 = (
        "2. Multi-Center External Validation\n"
        "To audit shortcut learning and institution-level confounding, we evaluate frozen UNI features using linear probing and attention-based multiple-instance learning (ABMIL) across external medical centers never observed during pretraining.\n\n"
        "Key findings: (i) linear probes on frozen UNI embeddings match or exceed end-to-end fine-tuned baselines; (ii) few-shot performance at 4 shots per class recovers >88% of full-dataset accuracy on OncoTree subtyping; and (iii) cosine-similarity slide retrieval significantly reduces false-positive matches across rare sarcomas."
    )
    fit_text(p1, fitz.Rect(54, 514, 296, 745), col1, fontsize=9, fontname="helv", color=(0.18, 0.17, 0.16))
    fit_text(p1, fitz.Rect(316, 514, 558, 745), col2, fontsize=9, fontname="helv", color=(0.18, 0.17, 0.16))

    # Add a subtle highlight annotation on Page 1 so annotations also shine
    # Highlight a phrase, not the middle of the abstract: figure detection treats highlights as graphics.
    hl = p1.add_highlight_annot(p1.search_for("more than 100 million tissue patches", quads=True))
    hl.set_colors(stroke=(0.99, 0.88, 0.32))
    hl.set_info(content="Pretraining scale: more than 100 million tissue patches from about 100,000 slides.")
    hl.update()

    # Page 2: Methods & Limitations
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((54, 48), "Chen et al.  |  UNI: General-Purpose Foundation Model for Computational Pathology", fontsize=8.5, fontname="helv", color=(0.45, 0.43, 0.40))
    p2.draw_line((54, 56), (558, 56), color=(0.82, 0.80, 0.77), width=0.8)
    fit_text(
        p2,
        fitz.Rect(54, 72, 558, 340),
        "3. Methods & Architecture\n\n"
        "- Backbone: Vision Transformer Large (ViT-L/16, 307M parameters) trained with DINOv2 self-distillation and KoLeo regularization at 224×224 and 512×512 patch resolutions.\n"
        "- Pretraining Corpus (Mass-100K): 100,426 diagnostic H&E slides (>100M patches) from Massachusetts General Hospital, Brigham and Women's Hospital, and GTEx, explicitly excluding all downstream evaluation cohorts.\n"
        "- Slide Aggregation: Frozen patch embeddings are aggregated via gated Attention-Based Multiple Instance Learning (ABMIL) for slide-level diagnosis, mutation prediction, and survival modeling.\n\n"
        "4. Limitations & Open Questions\n\n"
        "- Pretraining slides are exclusively H&E-stained; immunohistochemistry (IHC) and multiplex immunofluorescence require dedicated multimodal or virtual-staining extensions.\n"
        "- Patch-level encoding alone does not capture long-range tissue macro-architecture across centimeter-scale tumor margins without a slide-level aggregator (e.g., LongNet or hierarchical transformers).\n"
        "- External validation on low-resource scanner hardware and pediatric cohorts remains essential before prospective clinical deployment.",
        fontsize=9.5,
        fontname="helv",
        color=(0.18, 0.17, 0.16),
    )

    doc.save(str(out_path))
    doc.close()
    return out_path.stat().st_size


PRIMER_CPATH_FMS = """## In two minutes
Computational pathology turns digitized whole-slide images (gigapixel scans of tissue sections) into
something a model can learn from. A slide is far too large to feed to a network at once, so it is cut
into thousands of small tiles. Foundation models are encoders pretrained with self-supervision on very
large slide collections, so that the same frozen tile or slide embeddings can be reused across many
diagnostic tasks instead of training a new model for each one. Since 2024 several groups have released
such encoders, and the question is shifting from which encoder scores best to how they behave across
hospitals, scanners and patient groups.

## Mental models
- **Two levels:** a tile encoder describes small patches; a slide-level model (often multiple-instance learning) pools thousands of tile embeddings into one prediction.
- **Pretrain once, adapt cheaply:** most downstream work trains a small head on frozen embeddings, so the pretraining data largely decides what the model can see.
- **Diversity, not just size:** the tissue types, sites and scanners in pretraining matter as much as the number of slides.
- **Images plus text:** vision-language models align tiles with captions, which allows zero-shot classification and retrieval.

## Core trade-offs
- Tile encoders with multiple-instance learning are simple and strong; slide-level long-context models capture tissue architecture but cost more compute.
- Bigger encoders do better on benchmarks but make each slide slower to process on hospital hardware.
- Private clinical archives give more pretraining data but make results harder to reproduce and audit.
- Benchmark averages can hide failures on rare cancers, specific sites or patient groups.

## Why it matters to your work
Evaluating pathology foundation models under multi-center shift starts with choosing encoders whose
embeddings transfer across scanners and sites, and with reporting where they fail. Treat the encoder as
a component to audit, not only a backbone to swap.

## Start here in your library
- [[chen2024uni]] — a general-purpose tile encoder and its broad evaluation; the common baseline.
- [[lu2024conch]] — the vision-language counterpart; shows what aligning images with text adds.
- [[xu2024provgigapath]] — slide-level, long-context pretraining on real-world clinical slides.
- [[vaidya2024demographic]] — why overall accuracy is not enough: performance gaps across patient groups.

## Explainers worth your time
- [UNI code and model card](https://github.com/mahmoodlab/UNI) — Mahmood Lab; loading the encoder and extracting features.
- [CONCH code and model card](https://github.com/mahmoodlab/CONCH) — Mahmood Lab; zero-shot classification and retrieval examples.
- [Prov-GigaPath repository](https://github.com/prov-gigapath/prov-gigapath) — Microsoft Research and Providence; the tile and slide pipeline.

## Sources
- [Towards a general-purpose foundation model for computational pathology](https://doi.org/10.1038/s41591-024-02857-3) — Chen et al., Nature Medicine, 2024.
- [A whole-slide foundation model for digital pathology from real-world data](https://doi.org/10.1038/s41586-024-07441-w) — Xu et al., Nature, 2024.
- [Demographic bias in misdiagnosis by computational pathology models](https://doi.org/10.1038/s41591-024-02885-z) — Vaidya et al., Nature Medicine, 2024.
"""


def seed() -> None:
    prepare_dirs()
    conn = init_db(DEMO_ROOT / "data" / "research.db")

    # 1. Seed Topics, Plans, Sources from config/examples/pathology/*.yaml
    topics_cfg = yaml.safe_load((DEMO_ROOT / "config" / "topics.yaml").read_text())
    topic_ids: dict[str, int] = {}
    for idx, t in enumerate(topics_cfg):
        cur = conn.execute(
            """
            INSERT INTO topics (slug, name, tier, description, scope_guards, seed_queries_json, color, sort_order, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                t["slug"],
                t["name"],
                t.get("tier", "core"),
                t.get("description", ""),
                t.get("scope_guards", ""),
                json.dumps(t.get("seed_queries", [])),
                t.get("color", "#2563eb"),
                idx,
            ),
        )
        topic_ids[t["slug"]] = cur.lastrowid

    plans_cfg = yaml.safe_load((DEMO_ROOT / "config" / "plans.yaml").read_text())
    plan_ids: dict[str, int] = {}
    for p in plans_cfg:
        cur = conn.execute(
            """
            INSERT INTO research_plans (slug, name, description, color, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (p["slug"], p["name"], p.get("description", ""), p.get("color", "#2563eb")),
        )
        plan_ids[p["slug"]] = cur.lastrowid

    sources_cfg = yaml.safe_load((DEMO_ROOT / "config" / "sources.yaml").read_text())
    for s in sources_cfg:
        conn.execute(
            """
            INSERT INTO sources (name, kind, category, url, openalex_id, notes, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (
                s["name"],
                s["kind"],
                s.get("category", ""),
                s.get("url", ""),
                s.get("openalex_id", ""),
                s.get("notes", ""),
            ),
        )

    # 2. Seed Sample PDF
    pdf_filename = "chen2024uni.pdf"
    pdf_size = build_sample_pdf(DEMO_ROOT / "pdfs" / pdf_filename)

    # 3. Seed 18 papers: 11 published ones (title, authors, venue and DOI as published) and 7 made up
    #    for the demo (marked below). Summaries, takeaways and numbers are illustrative throughout.
    papers_data = [
        {
            "slug": "chen2024uni",
            "title": "Towards a general-purpose foundation model for computational pathology",
            "authors": "Richard J. Chen, Tong Ding, Ming Y. Lu, Drew F. K. Williamson, Guillaume Jaume, Faisal Mahmood",
            "senior_author": "Faisal Mahmood",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School / Brigham & Women's Hospital",
            "venue": "Nature Medicine",
            "pub_date": "2024-03-19",
            "date_added": "2026-05-06",
            "doi": "10.1038/s41591-024-02857-3",
            "url": "https://www.nature.com/articles/s41591-024-02857-3",
            "code_url": "https://github.com/mahmoodlab/UNI",
            "has_code": 1,
            "pdf_path": f"pdfs/{pdf_filename}",
            "confidence": "high",
            "confidence_reason": "Peer-reviewed in Nature Medicine with 34 external multi-center benchmarks and released weights.",
            "summary": "UNI is a 307M-parameter ViT-L pathology foundation model pretrained with DINOv2 on >100M patches from 100,426 diagnostic H&E slides (Mass-100K) across 20 tissue types, establishing strong linear-probe and few-shot gains across 34 clinical tasks.",
            "key_claims": [
                "Outperforms prior TCGA-only pathology encoders on 34 ROI and slide-level benchmarks (+11.4% macro-F1 on rare cancers).",
                "Few-shot adaptation at 4 shots/class recovers >88% of full-dataset accuracy on OncoTree subtyping.",
                "Resolution-agnostic ViT features transfer cleanly across 224×224 and 512×512 tissue crops.",
            ],
            "methods": "ViT-L/16 trained via DINOv2 self-distillation on Mass-100K (excluding TCGA); evaluated via frozen linear probing, k-NN retrieval, and gated ABMIL.",
            "results": "Mean balanced accuracy 86.4% across 34 benchmarks vs. 77.2% (CTransPath) and 74.1% (RetCCL).",
            "limitations": "Pretrained exclusively on H&E slides; lacks native slide-level context beyond MIL aggregation; Mass-100K training cohort is not publicly redistributable.",
            "key_takeaway": "Scaling self-supervised H&E pretraining to 100K+ diverse clinical slides dramatically narrows the few-shot and rare-cancer gap.",
            "lemma": "Frozen patch foundation models now surpass task-specific fine-tuning on most diagnostic WSI tasks when paired with lightweight MIL.",
            "plan_implication": "Serves as the primary patch-encoder baseline for multi-site generalization and shortcut-auditing benchmarks.",
            "tags": ["foundation-model", "pathology", "self-supervised", "benchmark"],
            "datasets": ["Mass-100K", "TCGA", "CAMELYON16", "PANDA", "DHMC"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["computational-pathology-fms", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["whole-slide-foundation-models", "multiple-instance-learning", "rare-cancer-subtyping", "site-scanner-shortcut-auditing"],
            "collections": ["baseline", "must-read"],
        },
        {
            "slug": "xu2024provgigapath",
            "title": "A whole-slide foundation model for digital pathology from real-world data",
            "authors": "Hanwen Xu, Naoto Usuyama, Jaspreet Bagga, Sheng Zhang, Rajesh Rao, Tristan Naumann, Cliff Wong, Zelalem Gero, Javier González, Yu Gu, Yanbo Xu, Mu Wei, Wenhui Wang, Shuming Ma, Furu Wei, Jianwei Yang, Chunyuan Li, Jianfeng Gao, Jaylen Rosemon, Tucker Bower, Soohee Lee, Roshanthi Weerasinghe, Bill J. Wright, Ari Robicsek, Brian Piening, Carlo Bifulco, Sheng Wang, Hoifung Poon",
            "senior_author": "Hoifung Poon",
            "senior_author_role": "corresponding",
            "affiliation": "Microsoft Research / Providence Health",
            "venue": "Nature",
            "pub_date": "2024-05-22",
            "date_added": "2026-05-06",
            "doi": "10.1038/s41586-024-07441-w",
            "url": "https://www.nature.com/articles/s41586-024-07441-w",
            "code_url": "https://github.com/prov-gigapath/prov-gigapath",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Published in Nature with 1.3B patches from 171K slides and open model weights on Hugging Face.",
            "summary": "Prov-GigaPath pairs a 1.1B-parameter ViT-G tile encoder with a LongNet slide-level transformer pretrained across 171,189 whole slides from Providence Health, achieving SOTA on 25 of 26 digital pathology tasks including pan-cancer mutation prediction.",
            "key_claims": [
                "First open-weight slide-level foundation model using dilated attention (LongNet) over tens of thousands of tiles simultaneously.",
                "Improves 5-gene lung adenocarcinoma mutation AUROC by +6.5% over patch-only ABMIL aggregators.",
                "Demonstrates vision-language alignment with clinical pathology reports for zero-shot cancer subtyping.",
            ],
            "methods": "Two-stage pretraining: DINOv2 on 1.3B 256×256 tiles followed by masked autoencoder LongNet pretraining on complete slide sequences.",
            "results": "Top performance on 25/26 tasks (9 cancer subtyping + 17 pathomics/mutation tasks); 83.3% AUROC on pan-cancer mutation prediction.",
            "limitations": "High inference memory footprint for 1.1B tile encoder + LongNet; real-world Providence clinical cohort requires external scanner audits.",
            "key_takeaway": "Explicit slide-level sequence modeling captures macro-architectural cues missed by orderless MIL pooling.",
            "lemma": "Combining a billion-scale tile encoder with dilated long-context slide attention unlocks end-to-end pan-cancer genomic prediction.",
            "plan_implication": "Key slide-level architecture to benchmark against patch-only MIL under budgeted inference and cross-center shift.",
            "tags": ["foundation-model", "slide-level", "longnet", "pathology"],
            "datasets": ["Providence-171K", "TCGA", "CPTAC"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["computational-pathology-fms", "broader-ai-medicine"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["whole-slide-foundation-models", "slide-level-long-context", "morphology-genomics-alignment"],
            "collections": ["baseline", "cite-in-grant"],
        },
        {
            "slug": "lu2024conch",
            "title": "A visual-language foundation model for computational pathology",
            "authors": "Ming Y. Lu, Bowen Chen, Drew F. K. Williamson, Richard J. Chen, Ivy Liang, Tong Ding, Guillaume Jaume, Igor Odintsov, Long Phi Le, Georg Gerber, Anil V. Parwani, Andrew Zhang, Faisal Mahmood",
            "senior_author": "Faisal Mahmood",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School / Brigham & Women's Hospital",
            "venue": "Nature Medicine",
            "pub_date": "2024-03-19",
            "date_added": "2026-05-06",
            "doi": "10.1038/s41591-024-02856-4",
            "url": "https://www.nature.com/articles/s41591-024-02856-4",
            "code_url": "https://github.com/mahmoodlab/CONCH",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Nature Medicine publication with 1.17M image-caption pairs and broad zero-shot benchmark suite.",
            "summary": "CONCH trains a CoCa-style vision-language encoder on 1.17M histopathology image-caption pairs from PubMed and textbooks, enabling zero-shot classification, image-to-text retrieval, and captioning without task-specific labels.",
            "key_claims": [
                "Zero-shot classification achieves 90.7% balanced accuracy on NSCLC subtyping and 91.3% on RCC subtyping.",
                "Outperforms BiomedCLIP and PLIP by >15% on fine-grained histopathology retrieval.",
                "Supports text-prompted WSI segmentation without pixel-level masks.",
            ],
            "methods": "Contrastive Captioning (CoCa) combining contrastive image-text alignment with autoregressive caption generation.",
            "results": "SOTA across 14 pathology benchmarks spanning zero-shot subtyping, captioning, and retrieval.",
            "limitations": "Caption supervision inherits PubMed figure biases and under-represents routine negative/benign clinical biopsies.",
            "key_takeaway": "Curated domain image-text pretraining makes zero-shot pathology triage viable across major tumor subtypes.",
            "lemma": "Joint contrastive + generative captioning produces far stronger fine-grained pathology alignment than contrastive CLIP alone.",
            "plan_implication": "Enables zero-shot prompt auditing and multimodal fusion comparisons in our pathology FM evaluation suite.",
            "tags": ["vision-language", "zero-shot", "pathology", "multimodal"],
            "datasets": ["PubMed-Pathology-1.17M", "TCGA-NSCLC", "TCGA-RCC", "SICAP"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["computational-pathology-fms", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["vision-language-pathology", "whole-slide-foundation-models", "rare-cancer-subtyping"],
            "collections": ["baseline"],
        },
        {
            "slug": "vorontsov2024virchow",
            "title": "A foundation model for clinical-grade computational pathology and rare cancers detection",
            "authors": "Eugene Vorontsov, Alican Bozkurt, Adam Casson, George Shaikovski, Michal Zelechowski, Kristen Severson, Eric Zimmermann, James Hall, Neil Tenenholtz, Nicolo Fusi, Ellen Yang, Philippe Mathieu, Alexander van Eck, Donghun Lee, Julian Viret, Eric Robert, Yi Kan Wang, Jeremy D. Kunz, Matthew C. H. Lee, Jan H. Bernhard, Ran A. Godrich, Gerard Oakley, Ewan Millar, Matthew Hanna, Hannah Wen, Juan A. Retamero, William A. Moye, Razik Yousfi, Christopher Kanan, David S. Klimstra, Brandon Rothrock, Siqi Liu, Thomas J. Fuchs",
            "senior_author": "Thomas J. Fuchs",
            "senior_author_role": "corresponding",
            "affiliation": "Paige / Memorial Sloan Kettering Cancer Center",
            "venue": "Nature Medicine",
            "pub_date": "2024-07-22",
            "date_added": "2026-05-06",
            "doi": "10.1038/s41591-024-03141-0",
            "url": "https://www.nature.com/articles/s41591-024-03141-0",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Nature Medicine study trained on 1.5M clinical WSIs from MSKCC with pan-cancer rare tumor evaluation.",
            "summary": "Virchow scales DINOv2 pretraining to a 632M-parameter ViT-H across 1.5M clinical slides from 100K patients at MSKCC, achieving 0.95 specimen-level pan-cancer detection AUC across 9 common and 7 rare cancer types.",
            "key_claims": [
                "Achieves 0.95 pan-cancer specimen AUC across 16 tissue types including 7 rare cancers with limited training data.",
                "Concatenating CLS + mean patch tokens significantly boosts downstream biomarker prediction.",
                "Demonstrates strong transfer to external clinical laboratories beyond MSKCC.",
            ],
            "methods": "ViT-H/14 (632M params) trained with DINOv2 on 2B tiles sampled from 1.5M H&E slides.",
            "results": "0.95 pan-cancer AUC; +4.2% AUC over clinical-grade single-organ models on rare tumors.",
            "limitations": "Pretraining dataset is proprietary (single quaternary cancer center); open weights released under research-only license.",
            "key_takeaway": "Million-slide clinical scale unlocks strong rare-cancer generalization where supervised single-organ detectors struggle.",
            "lemma": "CLS + mean patch token pooling captures both global cellularity and focal atypia in ViT-H pathology encoders.",
            "plan_implication": "Defines the upper scaling reference for single-center million-slide pretraining vs. multi-center diversity.",
            "tags": ["foundation-model", "rare-cancer", "clinical-grade", "pathology"],
            "datasets": ["MSKCC-1.5M", "PAIP", "TCGA"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "done",
            "topics": ["computational-pathology-fms", "clinical-ai-deployment-governance"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["whole-slide-foundation-models", "rare-cancer-subtyping", "prospective-clinical-validation"],
            "collections": [],
        },
        {
            "slug": "vaidya2024demographic",
            "title": "Demographic bias in misdiagnosis by computational pathology models",
            "authors": "Anurag Vaidya, Richard J. Chen, Drew F. K. Williamson, Andrew H. Song, Guillaume Jaume, Yuzhe Yang, Thomas Hartvigsen, Emma C. Dyer, Ming Y. Lu, Jana Lipkova, Muhammad Shaban, Tiffany Y. Chen, Faisal Mahmood",
            "senior_author": "Faisal Mahmood",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School / MIT",
            "venue": "Nature Medicine",
            "pub_date": "2024-04-19",
            "date_added": "2026-05-06",
            "doi": "10.1038/s41591-024-02885-z",
            "url": "https://www.nature.com/articles/s41591-024-02885-z",
            "code_url": "https://github.com/mahmoodlab/fairpathology",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Nature Medicine fairness audit across 5,734 patients from TCGA and MGB with reproducible code.",
            "summary": "Systematic fairness audit showing that standard computational pathology models exhibit statistically significant demographic performance disparities (up to 16% TPR gap across racial groups), which self-supervised foundation models reduce but do not eliminate.",
            "key_claims": [
                "Standard supervised MIL models encode patient demographics from H&E morphology even when race is omitted from inputs.",
                "Self-supervised pathology foundation models narrow subgroup disparities by ~40% compared to ImageNet backbones.",
                "Stratified multi-center auditing is necessary because aggregate AUROC masks subgroup misdiagnosis rates.",
            ],
            "methods": "Subgroup TPR/FPR disparity analysis across breast, lung, and mutation-prediction cohorts in TCGA and Mass General Brigham.",
            "results": "Up to 16.0% subgroup TPR disparity for standard ResNet MIL; reduced to 6.8% with SSL foundation models and stain/site debiasing.",
            "limitations": "Self-reported demographic labels conflate biological, socioeconomic, and hospital-referral confounders.",
            "key_takeaway": "Aggregate AUROC is insufficient for clinical sign-off; subgroup and site-stratified audits must be standard.",
            "lemma": "Self-supervised pretraining mitigates—but does not erase—demographic and acquisition-site shortcuts in WSI models.",
            "plan_implication": "Directly informs our shortcut-auditing protocol in Plan 1.",
            "tags": ["fairness", "shortcut-learning", "auditing", "pathology"],
            "datasets": ["TCGA", "MGB-Breast", "MGB-Lung"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["trustworthy-multimodal-clinical-ai", "clinical-ai-deployment-governance", "computational-pathology-fms"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["site-scanner-shortcut-auditing", "whole-slide-foundation-models", "prospective-clinical-validation"],
            "collections": ["must-read", "cite-in-grant"],
        },
        {
            "slug": "jaume2024hest1k",
            "title": "HEST-1k: A dataset for spatial transcriptomics and histology image analysis",
            "authors": "Guillaume Jaume, Paul Doucet, Andrew H. Song, Ming Y. Lu, Cristina Almagro-Pérez, Sophia J. Wagner, Anurag J. Vaidya, Richard J. Chen, Drew F. K. Williamson, Ahrong Kim, Faisal Mahmood",
            "senior_author": "Faisal Mahmood",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School",
            "venue": "NeurIPS 2024 (Datasets & Benchmarks)",
            "pub_date": "2024-12-10",
            "date_added": "2026-05-06",
            "arxiv_id": "2406.16192",
            "url": "https://arxiv.org/abs/2406.16192",
            "code_url": "https://github.com/mahmoodlab/HEST",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "NeurIPS Datasets & Benchmarks paper with 1,229 paired ST+WSI samples and standardized HEST-Bench.",
            "summary": "HEST-1k curates 1,229 paired spatial transcriptomics and whole-slide histology profiles (2.1M expression-morphology pairs across 26 organs and 153 public cohorts) alongside HEST-Bench for evaluating H&E-to-gene expression prediction.",
            "key_claims": [
                "Largest unified public benchmark for histology-to-spatial-transcriptomics prediction (Visium, Xenium, ST).",
                "Demonstrates that pathology foundation model embeddings scale predictably with gene-expression prediction Pearson r.",
                "Reveals severe cross-cohort batch effects when training on single-lab spatial transcriptomics studies.",
            ],
            "methods": "Standardized tissue segmentation, spot-to-patch registration, nuclei segmentation, and k-fold patient-stratified HEST-Bench evaluation.",
            "results": "Top pathology foundation models improve top-50 highly variable gene Pearson r by +0.08 to +0.14 over ImageNet features.",
            "limitations": "Spatial assay heterogeneity (Visium 55µm spots vs. subcellular Xenium) complicates cross-platform pooling.",
            "key_takeaway": "HEST-1k turns histology-to-spatial-omics prediction from fragmented single-dataset demos into a reproducible multi-organ benchmark.",
            "lemma": "Patient-stratified cross-cohort splits are essential in spatial transcriptomics; spot-level random splits severely inflate Pearson r.",
            "plan_implication": "Core external benchmark dataset for Plan 2 (H&E-to-Spatial Biomarker Translation).",
            "tags": ["spatial-transcriptomics", "benchmark", "dataset", "pathology"],
            "datasets": ["HEST-1k", "Visium", "Xenium"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["spatial-omics-tumor-microenvironment", "computational-pathology-fms"],
            "plans": ["plan-spatial-biomarker-translation"],
            "concepts": ["histology-to-spatial-omics", "tumor-microenvironment-modeling", "whole-slide-foundation-models", "site-scanner-shortcut-auditing"],
            "collections": ["baseline", "must-read"],
        },
        {
            "slug": "elNahhas2024batch",
            "title": "Regression-based deep-learning predicts molecular biomarkers from pathology slides while auditing hospital-specific batch effects",
            "authors": "Omar S. M. El Nahhas, Marko van Treeck, Georg Wölflein, Michaela Unger, Marta Ligero, Tim Lenz, Sophia J. Wagner, Katherine J. Hewitt, Firas Khader, Sebastian Foersch, Daniel Truhn, Jakob Nikolas Kather",
            "senior_author": "Jakob Nikolas Kather",
            "senior_author_role": "corresponding",
            "affiliation": "TU Dresden / Else Kröner Fresenius Center",
            "venue": "Nature Communications",
            "pub_date": "2024-02-12",
            "date_added": "2026-05-05",
            "doi": "10.1038/s41467-024-45589-1",
            "url": "https://www.nature.com/articles/s41467-024-45589-1",
            "code_url": "https://github.com/KatherLab/marugoto",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Multi-center validation across TCGA and CPTAC with open end-to-end marugoto pipeline.",
            "summary": "Shows that direct continuous regression on H&E slides outperforms binarized classification for homologous recombination deficiency and immune-signature biomarkers while highlighting strong site-level batch-effect vulnerability.",
            "key_claims": [
                "Continuous regression heads preserve biomarker rank order better than arbitrary clinical cutoffs during training.",
                "Hospital-of-origin classifiers still exceed 0.85 AUC on frozen foundation model embeddings without stain normalization.",
                "External cohort validation (TCGA → CPTAC) drops AUROC by 4–9 points unless site-invariant regularization is applied.",
            ],
            "methods": "Attention MIL with Huber regression loss over frozen pathology embeddings; site-confounder probe on TCGA Tissue Source Sites.",
            "results": "Mean +0.04 AUROC gain on external CPTAC biomarker cohorts vs. binary cross-entropy training.",
            "limitations": "Evaluated mainly on colorectal and breast resection slides; biopsy tissue artifacts need separate validation.",
            "key_takeaway": "Even modern pathology foundation models retain hospital-of-origin signatures that must be audited on external cohorts.",
            "lemma": "Training on continuous molecular scores before clinical thresholding improves cross-center biomarker transfer.",
            "plan_implication": "Provides direct site-probe diagnostics for Plan 1 and continuous biomarker targets for Plan 2.",
            "tags": ["biomarkers", "batch-effects", "external-validation", "pathology"],
            "datasets": ["TCGA-CRC", "TCGA-BRCA", "CPTAC"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "done",
            "topics": ["trustworthy-multimodal-clinical-ai", "spatial-omics-tumor-microenvironment"],
            "plans": ["plan-pathology-fm-eval", "plan-spatial-biomarker-translation"],
            "concepts": ["site-scanner-shortcut-auditing", "morphology-genomics-alignment", "multiple-instance-learning"],
            "collections": ["cite-in-grant"],
        },
        {
            "slug": "conformal2025wsi",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Conformal prediction for trustworthy whole-slide histopathology diagnosis under scanner shift",
            "authors": "Sofia Lindqvist, Daniel Arcuri, Mina Okabe, Henrike Asmussen",
            "senior_author": "Henrike Asmussen",
            "senior_author_role": "corresponding",
            "affiliation": "Westfield Institute of Technology",
            "venue": "Medical Image Analysis",
            "pub_date": "2025-01-14",
            "date_added": "2026-05-05",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Peer-reviewed in Medical Image Analysis with multi-scanner colorectal and prostate cohorts.",
            "summary": "Applies weighted split conformal prediction to whole-slide MIL classifiers so diagnostic models output calibrated prediction sets with guaranteed coverage and flag out-of-distribution scanner slides for human pathologist review.",
            "key_claims": [
                "Weighted conformal calibration maintains 95% target coverage across Aperio, Hamamatsu, and 3DHISTECH scanner shifts.",
                "Deferring ambiguous multi-label conformal sets to pathologists cuts high-confidence errors by 62%.",
                "Density-ratio importance weighting in foundation-model embedding space detects unseen stain protocols before coverage degrades.",
            ],
            "methods": "Importance-weighted conformal risk control over ABMIL logits using slide-level Mahalanobis shift weights.",
            "results": "94.8% empirical coverage (target 95%) under external scanner shift vs. 81.2% for standard softmax thresholding.",
            "limitations": "Requires ~150 unlabeled target-site slides to estimate importance weights reliably.",
            "key_takeaway": "Conformal abstention turns black-box pathology classifiers into clinically auditable triage tools with explicit error budgets.",
            "lemma": "Embedding-space density ratios allow weighted conformal prediction to survive cross-scanner domain shift.",
            "plan_implication": "Direct methodological blueprint for conformal uncertainty calibration in Plan 1.",
            "tags": ["conformal-prediction", "uncertainty", "scanner-shift", "calibration"],
            "datasets": ["TCGA-CRC", "DACHS", "YCR-BCIP"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["trustworthy-multimodal-clinical-ai", "clinical-ai-deployment-governance"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["conformal-uncertainty-calibration", "site-scanner-shortcut-auditing", "prospective-clinical-validation"],
            "collections": ["must-read", "cite-in-grant"],
        },
        {
            "slug": "wang2024chief",
            "title": "A pathology foundation model for cancer diagnosis and prognosis prediction",
            "authors": "Xiyue Wang, Junhan Zhao, Eliana Marostica, Wei Yuan, Jietian Jin, Jiayu Zhang, Ruijiang Li, Hongping Tang, Kanran Wang, Yu Li, Fang Wang, Yulong Peng, Junyou Zhu, Jing Zhang, Christopher R. Jackson, Jun Zhang, Deborah Dillon, Nancy U. Lin, Lynette Sholl, Thomas Denize, David Meredith, Keith L. Ligon, Sabina Signoretti, Shuji Ogino, Jeffrey A. Golden, MacLean P. Nasrallah, Xiao Han, Sen Yang, Kun-Hsing Yu",
            "senior_author": "Kun-Hsing Yu",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School",
            "venue": "Nature",
            "pub_date": "2024-09-04",
            "date_added": "2026-05-05",
            "doi": "10.1038/s41586-024-07894-z",
            "url": "https://www.nature.com/articles/s41586-024-07894-z",
            "code_url": "https://github.com/hms-dbmi/CHIEF",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Nature paper validated across 32 independent cohorts from 24 hospitals across 19 cancer types.",
            "summary": "CHIEF combines unsupervised tile pretraining on 60,530 WSIs with weakly supervised anatomical-site attention to predict cancer detection, tumor origin, genomic mutations, and patient survival across 19 cancer types.",
            "key_claims": [
                "Achieves 0.94 cancer detection AUROC across 15 independent biopsy and resection datasets.",
                "Outperforms prior models by up to 36% on survival stratification in external multi-center cohorts.",
                "Attention heatmaps highlight tumor-infiltrating lymphocyte regions correlated with treatment response.",
            ],
            "methods": "CTransPath patch backbone + anatomical-site-conditioned attention MIL pretrained on 14 public/hospital cohorts.",
            "results": "0.94 mean cancer detection AUC; significant C-index survival gains across 17/19 cancer types.",
            "limitations": "Patch encoder (CTransPath) is smaller than newer ViT-L/ViT-G encoders; survival labels are sensitive to changing treatment regimens.",
            "key_takeaway": "Broad multi-institutional pretraining (24 hospitals) yields remarkably stable external survival and tumor-origin transfer.",
            "lemma": "Conditioning slide attention on anatomical site improves pan-cancer mutation and survival generalization.",
            "plan_implication": "Strong multi-hospital baseline for comparing institutional diversity vs. model parameter scaling.",
            "tags": ["foundation-model", "prognosis", "multi-center", "pathology"],
            "datasets": ["TCGA", "CPTAC", "PAIP", "Multi-Hospital-24"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "none",
            "topics": ["computational-pathology-fms", "clinical-ai-deployment-governance"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["whole-slide-foundation-models", "multiple-instance-learning", "morphology-genomics-alignment"],
            "collections": ["baseline"],
        },
        {
            "slug": "shaikovski2024prism",
            "title": "PRISM: A multi-modal generative foundation model for slide-level histopathology",
            "authors": "George Shaikovski, Adam Casson, Kristen Severson, Eric Zimmermann, Yi Kan Wang, Jeremy D. Kunz, Juan A. Retamero, Gerard Oakley, David Klimstra, Christopher Kanan, Matthew Hanna, Michal Zelechowski, Julian Viret, Neil Tenenholtz, James Hall, Nicolo Fusi, Razik Yousfi, Peter Hamilton, William A. Moye, Eugene Vorontsov, Siqi Liu, Thomas J. Fuchs",
            "senior_author": "Thomas J. Fuchs",
            "senior_author_role": "corresponding",
            "affiliation": "Paige / Microsoft Research",
            "venue": "arXiv (cs.CV)",
            "pub_date": "2024-05-16",
            "date_added": "2026-05-04",
            "arxiv_id": "2405.10254",
            "url": "https://arxiv.org/abs/2405.10254",
            "has_code": 0,
            "confidence": "medium",
            "confidence_reason": "Preprint from established pathology AI team (Virchow authors); large clinical training set but awaiting peer review.",
            "summary": "PRISM builds a Perceiver-based slide encoder aligned with 587K clinical pathology reports atop Virchow tile embeddings, enabling zero-shot slide diagnosis and diagnostic report generation.",
            "key_claims": [
                "Perceiver resampler compresses 10,000+ tile tokens into a compact slide representation aligned with free-text reports.",
                "Zero-shot slide classification matches supervised MIL baselines trained on hundreds of labeled cases.",
                "Generates structured diagnostic synopses including specimen type, grade, and biomarker status.",
            ],
            "methods": "Perceiver slide aggregator + BioGPT text decoder trained with contrastive + captioning loss over Virchow embeddings.",
            "results": "0.92 mean zero-shot AUC across breast, prostate, and lung subtyping benchmarks.",
            "limitations": "Clinical report phrasing reflects single-institution conventions; hallucination auditing of generated reports remains preliminary.",
            "key_takeaway": "Pairing a strong frozen tile encoder with report-level Perceiver alignment enables true slide-level zero-shot inference.",
            "lemma": "Perceiver cross-attention offers a compute-efficient alternative to quadratic or dilated slide transformers.",
            "plan_implication": "Relevant budgeted-inference slide aggregator for Plan 1.",
            "tags": ["slide-level", "vision-language", "perceiver", "report-generation"],
            "datasets": ["MSKCC-587K", "TCGA"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "none",
            "topics": ["computational-pathology-fms", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["slide-level-long-context", "vision-language-pathology", "whole-slide-foundation-models"],
            "collections": [],
        },
        {
            "slug": "ding2024titan",
            "title": "Multimodal whole-slide foundation model for pathology",
            "authors": "Tong Ding, Sophia J. Wagner, Andrew H. Song, Richard J. Chen, Ming Y. Lu, Andrew Zhang, Anurag J. Vaidya, Guillaume Jaume, Muhammad Shaban, Ahrong Kim, Drew F. K. Williamson, Bowen Chen, Cristina Almagro-Pérez, Paul Doucet, Sharifa Sahai, Chengkuan Chen, Daisuke Komura, Akihiro Kawabe, Shumpei Ishikawa, Georg Gerber, Tingying Peng, Long Phi Le, Faisal Mahmood",
            "senior_author": "Faisal Mahmood",
            "senior_author_role": "corresponding",
            "affiliation": "Harvard Medical School",
            "venue": "Nature Medicine",
            "pub_date": "2025-11-20",
            "date_added": "2026-05-06",
            "arxiv_id": "2411.19666",
            "url": "https://arxiv.org/abs/2411.19666",
            "code_url": "https://github.com/mahmoodlab/TITAN",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "Peer-reviewed multimodal slide foundation model with open weights and rare-cancer retrieval benchmarks.",
            "summary": "TITAN pretrains a multimodal slide-level Vision Transformer on 335,645 WSIs using self-supervised iBOT distillation plus synthetic region captions and 182K pathology reports, outperforming both Prov-GigaPath and PRISM on zero-shot and few-shot slide tasks.",
            "key_claims": [
                "Three-stage visual-to-report pretraining produces general slide embeddings usable directly for zero-shot subtyping and retrieval.",
                "Outperforms PRISM by +7.8% and Prov-GigaPath by +5.1% across linear probing and rare-cancer slide retrieval.",
                "Open-weight release allows reproducible academic benchmarking of slide-level representations.",
            ],
            "methods": "CONCH v1.5 tile features + 2D-ALiBi slide ViT pretrained with iBOT + multimodal contrastive/captioning alignment.",
            "results": "SOTA across 18 slide-level benchmarks including OncoTree-46 rare cancer retrieval and report generation.",
            "limitations": "Still depends on frozen patch tokenization; dense spatial-omics spot prediction requires finer spatial grids.",
            "key_takeaway": "Multimodal slide pretraining (visual SSL + synthetic region captions + reports) beats unimodal slide pretraining.",
            "lemma": "2D spatial-bias attention over pathology patch grids yields strong zero-shot slide retrieval across 46 cancer types.",
            "plan_implication": "Top open slide-level encoder candidate for Plan 1 multi-center evaluation.",
            "tags": ["foundation-model", "slide-level", "vision-language", "retrieval"],
            "datasets": ["Mass-335K", "TCGA", "OncoTree-46"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "pending",
            "topics": ["computational-pathology-fms", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["slide-level-long-context", "vision-language-pathology", "whole-slide-foundation-models", "rare-cancer-subtyping"],
            "collections": ["must-read"],
        },
        {
            "slug": "chung2024stnet",
            "title": "Accurate spatial gene expression prediction by integrating multi-resolution features",
            "authors": "Youngmin Chung, Ji Hun Ha, Kyeong Chan Im, Joo Sang Lee",
            "senior_author": "Joo Sang Lee",
            "senior_author_role": "corresponding",
            "affiliation": "Sungkyunkwan University School of Medicine",
            "venue": "CVPR 2024",
            "pub_date": "2024-06-18",
            "date_added": "2026-05-04",
            "doi": "10.1109/CVPR52733.2024.01101",
            "url": "https://openaccess.thecvf.com/content/CVPR2024/html/Chung_Accurate_Spatial_Gene_Expression_Prediction_by_Integrating_Multi-Resolution_Features_CVPR_2024_paper.html",
            "code_url": "https://github.com/cbi-bioinfo/TRIPLEX",
            "has_code": 1,
            "confidence": "high",
            "confidence_reason": "CVPR 2024 peer-reviewed method with public code and cross-cohort spatial transcriptomics validation.",
            "summary": "TRIPLEX predicts spatial gene expression from H&E slides by fusing three spatial scales—target spot morphology, local neighborhood context, and global slide context—significantly improving cross-patient correlation.",
            "key_claims": [
                "Multi-resolution fusion (target + neighbor + global) captures paracrine microenvironmental context missed by single-spot CNNs.",
                "Reduces mean squared error by 18% and boosts Pearson correlation across breast cancer and skin SCC Visium cohorts.",
                "Works as a drop-in head atop frozen pathology foundation model features.",
            ],
            "methods": "Three-branch multi-resolution transformer with cross-attention between spot, neighborhood (5×5), and global WSI tokens.",
            "results": "Mean Pearson r = 0.342 on Her2ST and 0.415 on cSCC vs. 0.278 for HisToGene.",
            "limitations": "Gene-level predictability varies widely; immune/stromal genes predict well while low-count transcription factors remain noisy.",
            "key_takeaway": "Local tissue neighborhood context is crucial for predicting spatially regulated gene programs from H&E.",
            "lemma": "Multi-resolution spot+neighborhood+slide fusion substantially narrows the H&E-to-spatial-transcriptomics accuracy gap.",
            "plan_implication": "Baseline multi-scale architecture for Plan 2 biomarker translation experiments.",
            "tags": ["spatial-transcriptomics", "multi-resolution", "tme", "pathology"],
            "datasets": ["Her2ST", "cSCC", "Visium-Breast"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "done",
            "topics": ["spatial-omics-tumor-microenvironment"],
            "plans": ["plan-spatial-biomarker-translation"],
            "concepts": ["histology-to-spatial-omics", "tumor-microenvironment-modeling", "slide-level-long-context"],
            "collections": ["baseline"],
        },
        {
            "slug": "virtualstain2025mif",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Virtual multiplex immunofluorescence from routine H&E slides maps immune-excluded tumor microenvironments",
            "authors": "Elena Marchetti, Hannah Lindholm, Jonas Brekke, Amara Oyelaran",
            "senior_author": "Amara Oyelaran",
            "senior_author_role": "corresponding",
            "affiliation": "Northbridge University Hospital",
            "venue": "Nature Biomedical Engineering",
            "pub_date": "2025-09-12",
            "date_added": "2026-05-06",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Multi-center validation against paired CODEX/Orion multiplex immunofluorescence on 480 patients.",
            "summary": "Conditional latent diffusion paired with pathology foundation model conditioning synthesizes 8-plex immune-panel immunofluorescence (CD3, CD8, CD20, FOXP3, PD-L1, PanCK) directly from routine H&E, preserving spatial immune infiltration scores across three hospitals.",
            "key_claims": [
                "Synthesizes 8-marker spatial immune maps achieving r = 0.81 correlation with real CODEX CD8+ T-cell infiltration density.",
                "Uncertainty maps derived from diffusion ensemble variance flag regions with ambiguous staining or necrotic debris.",
                "Stratifies immunotherapy responders in an external NSCLC cohort without requiring physical multiplex staining.",
            ],
            "methods": "Conditioned latent diffusion anchored on frozen UNI features + paired H&E/CODEX restaining registration.",
            "results": "0.81 spatial correlation on CD8/PanCK; +0.07 AUROC over H&E-only MIL for anti-PD-1 response prediction.",
            "limitations": "Weak performance on low-abundance checkpoint markers (PD-L1 r = 0.49) when expression lacks clear morphological correlates.",
            "key_takeaway": "Virtual staining works best for morphologically grounded lineage markers (T-cells, epithelium) and needs calibrated uncertainty for molecular checkpoints.",
            "lemma": "Ensemble diffusion variance provides a practical spatial confidence map for virtual multiplex immunohistochemistry.",
            "plan_implication": "Directly tests which spatial TME biomarkers are genuinely recoverable from H&E in Plan 2.",
            "tags": ["virtual-staining", "multiplex-if", "tme", "diffusion"],
            "datasets": ["CODEX-NSCLC", "Orion-CRC", "TCGA-LUAD"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["spatial-omics-tumor-microenvironment", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-spatial-biomarker-translation"],
            "concepts": ["virtual-staining-multiplex-if", "tumor-microenvironment-modeling", "conformal-uncertainty-calibration"],
            "collections": ["must-read"],
        },
        {
            "slug": "pccp2025drift",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Silent-mode clinical monitoring detects post-deployment stain and scanner drift before diagnostic accuracy drops",
            "authors": "Claire H. Bennett, Rafael Okonkwo-Lindt, Mei Tanabe, Samuel Achterberg",
            "senior_author": "Samuel Achterberg",
            "senior_author_role": "corresponding",
            "affiliation": "Lakemont Cancer Institute",
            "venue": "NEJM AI",
            "pub_date": "2025-10-08",
            "date_added": "2026-05-06",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "18-month prospective silent clinical deployment across 14,200 routine surgical pathology slides.",
            "summary": "Reports an 18-month silent-mode clinical trial monitoring a deployed prostate-biopsy AI system, showing that embedding-space drift alarms triggered 11 days after a reagent-lot change—three weeks before human QA detected elevated false positives.",
            "key_claims": [
                "Continuous MMD drift monitoring on foundation-model patch embeddings detected an eosin stain-lot shift within 400 slides.",
                "Test-time recalibration under an FDA Predetermined Change Control Plan (PCCP) restored specificity from 84.1% back to 93.6%.",
                "Routine clinician-in-the-loop audit logs caught failure modes missed by retrospective static benchmarks.",
            ],
            "methods": "Prospective 18-month silent deployment (n=14,200 biopsies) with weekly kernel-MMD covariate shift alarms and PCCP threshold recalibration.",
            "results": "Mean detection lead time of 21 days prior to manual QA; specificity recovered +9.5% after bounded recalibration.",
            "limitations": "Single-specialty (uropathology) workflow; automated recalibration still required human sign-off per hospital governance.",
            "key_takeaway": "Post-deployment monitoring in embedding space is an operational necessity—reagent and scanner firmware updates break static thresholds silently.",
            "lemma": "Coupling embedding-space drift alarms with pre-authorized PCCP recalibration operationalizes safe continual clinical AI.",
            "plan_implication": "Provides a concrete deployment-governance framework bridging Plan 1 calibration with clinical reality.",
            "tags": ["deployment", "drift-monitoring", "fda-pccp", "silent-trial"],
            "datasets": ["Prospective-Biopsy-14K"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["clinical-ai-deployment-governance", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["post-deployment-drift-monitoring", "prospective-clinical-validation", "conformal-uncertainty-calibration"],
            "collections": ["cite-in-grant"],
        },
        {
            "slug": "multimodal2025oncology",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Multimodal oncology foundation models fusing histopathology, radiology, and bulk genomics",
            "authors": "Lucia Ferrand, Noor Haddad, Pavel Dorn, Henrike Asmussen",
            "senior_author": "Henrike Asmussen",
            "senior_author_role": "corresponding",
            "affiliation": "Westfield Institute of Technology",
            "venue": "The Lancet Digital Health",
            "pub_date": "2025-12-03",
            "date_added": "2026-05-05",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Multi-modal survival & therapy-response benchmark across 4,100 paired CT+WSI+RNA-seq oncology patients.",
            "summary": "Evaluates late, cross-attention, and missing-modality-tolerant fusion of WSI foundation models, 3D CT encoders, and RNA-seq pathways across six solid tumors, showing modest but consistent gains (+0.05 C-index) only when missing-modality dropout is explicitly modeled.",
            "key_claims": [
                "Cross-modal fusion beats unimodal pathology by +0.048 C-index on pan-cancer overall survival when all modalities are present.",
                "Naive multimodal transformers collapse below unimodal WSI performance when radiology or genomics is missing at test time.",
                "Modality-dropout training with learned missingness tokens preserves graceful degradation in routine clinical cohorts.",
            ],
            "methods": "Paired WSI (UNI) + CT + bulk RNA-seq cross-attention fusion with structured modality dropout and external CPTAC validation.",
            "results": "Pan-cancer C-index 0.742 (multimodal) vs. 0.694 (WSI-only) and 0.671 (genomics-only).",
            "limitations": "Paired tri-modal cohorts remain small and biased toward academic trial patients.",
            "key_takeaway": "Multimodal oncology models must handle missing modalities gracefully by design, or they underperform simpler WSI models in clinics.",
            "lemma": "Modality-dropout training is required to prevent multimodal clinical transformers from failing on incomplete patient workups.",
            "plan_implication": "Guides multimodal integration strategy linking pathology foundation models with molecular assays.",
            "tags": ["multimodal-fusion", "oncology", "missing-modality", "survival"],
            "datasets": ["TCGA-Paired", "CPTAC-Paired"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "done",
            "topics": ["trustworthy-multimodal-clinical-ai", "broader-ai-medicine", "spatial-omics-tumor-microenvironment"],
            "plans": ["plan-spatial-biomarker-translation"],
            "concepts": ["morphology-genomics-alignment", "tumor-microenvironment-modeling", "conformal-uncertainty-calibration"],
            "collections": [],
        },
        {
            "slug": "budgeted2026wsi",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Budgeted patch selection cuts whole-slide foundation model inference cost by 10x without losing diagnostic accuracy",
            "authors": "Ravi Kestrel, Ana Duarte-Lowe, Jun Okafor, Mira Castellan",
            "senior_author": "Mira Castellan",
            "senior_author_role": "corresponding",
            "affiliation": "Northbridge University Hospital",
            "venue": "Nature Machine Intelligence",
            "pub_date": "2026-04-28",
            "date_added": "2026-05-06",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Peer-reviewed in Nature Machine Intelligence with wall-clock GPU profiling across 12 clinical tasks.",
            "summary": "Introduces a coarse-to-fine policy that uses low-magnification (5×) morphology embeddings to route only the top 10% most informative tissue regions to billion-parameter 20× encoders, cutting per-slide compute by 9.6× with <0.4% AUROC change.",
            "key_claims": [
                "Reduces ViT-G tile extraction latency from 42 seconds/slide to 4.4 seconds/slide on a single clinical workstation GPU.",
                "Maintains within 0.3% AUROC of exhaustive tiling across cancer subtyping, grading, and mutation prediction.",
                "Uncertainty-guided second-pass zooming recovers focal micrometastases missed at 5× magnification.",
            ],
            "methods": "Two-stage coarse 5× gating + conformal uncertainty-triggered 20× high-res zooming over frozen slide encoders.",
            "results": "9.6× throughput speedup; 99.6% relative accuracy retention across 12 WSI benchmarks.",
            "limitations": "Extremely tiny micrometastases (<150µm) in lymph nodes still benefit from higher minimum zoom budgets.",
            "key_takeaway": "Coarse-to-fine routing resolves the practical GPU bottleneck blocking billion-parameter pathology foundation models from clinical servers.",
            "lemma": "Uncertainty-triggered multi-magnification routing eliminates ~90% of redundant WSI patch encoding at negligible accuracy cost.",
            "plan_implication": "Directly addresses the budgeted-inference objective in Plan 1.",
            "tags": ["efficiency", "budgeted-inference", "foundation-model", "deployment"],
            "datasets": ["CAMELYON16", "TCGA-NSCLC", "PANDA", "BWH-Clinical"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "deferred",
            "deferred_reason": "Publisher paywall (Nature Portfolio) — use Open & Catch PDF with institutional access.",
            "topics": ["computational-pathology-fms", "clinical-ai-deployment-governance"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["whole-slide-foundation-models", "post-deployment-drift-monitoring", "conformal-uncertainty-calibration"],
            "collections": ["must-read"],
        },
        {
            "slug": "spatialbench2026tme",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Spatial confounding inflates reported accuracy of histology-to-transcriptomics predictors by up to 40%",
            "authors": "Oskar Pellmann, Yuki Arendt, Amara Oyelaran, Lena Hartwig",
            "senior_author": "Lena Hartwig",
            "senior_author_role": "corresponding",
            "affiliation": "Westfield Institute of Technology / Northbridge University Hospital",
            "venue": "Nature Methods",
            "pub_date": "2026-05-02",
            "date_added": "2026-05-06",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Nature Methods methodological audit across 14 published H&E-to-ST pipelines and 900+ Visium/Xenium slides.",
            "summary": "Demonstrates that spot-level autocorrelation, slide-level mean expression shifts, and tissue-composition shortcuts account for 28–42% of reported Pearson correlation in H&E-to-spatial-transcriptomics papers, and proposes a spatially block-held-out evaluation protocol.",
            "key_claims": [
                "A trivial cell-type composition baseline predicts 60% of the variance attributed to deep H&E-to-gene models.",
                "Evaluating within-tissue-compartment residual expression separates true morphological gene inference from macro-tissue segmentation.",
                "Releases a standardized spatial-block cross-validation benchmark compatible with HEST-1k.",
            ],
            "methods": "Variance decomposition comparing spatial-block CV, slide-demeaned correlations, and cell-type proportion baselines across 14 models.",
            "results": "Median top-100 gene Pearson r drops from 0.44 (naive spot split) to 0.26 (slide-demeaned patient-held-out split).",
            "limitations": "Focuses on Visium and Xenium cancer cohorts; healthy developmental tissue atlases may show distinct variance structure.",
            "key_takeaway": "Always report slide-demeaned, patient-held-out correlations alongside raw Pearson r when claiming image-to-gene prediction.",
            "lemma": "Separating coarse tissue-compartment composition from within-compartment gene variance prevents overstated H&E-to-ST claims.",
            "plan_implication": "Essential methodological guardrail for Plan 2 biomarker validation.",
            "tags": ["spatial-transcriptomics", "confounding", "evaluation", "rigor"],
            "datasets": ["HEST-1k", "Visium-PanCancer", "Xenium-Breast"],
            "is_read": 0,
            "is_starred": 1,
            "deep_read_status": "done",
            "topics": ["spatial-omics-tumor-microenvironment", "trustworthy-multimodal-clinical-ai"],
            "plans": ["plan-spatial-biomarker-translation"],
            "concepts": ["histology-to-spatial-omics", "site-scanner-shortcut-auditing", "tumor-microenvironment-modeling"],
            "collections": ["must-read", "cite-in-grant"],
        },
        {
            "slug": "panonco2026trial",
            # Made up for the demo: invented authors and institutions, no DOI or link.
            "title": "Prospective multi-center randomized evaluation of AI-assisted pathology grading in colorectal cancer",
            "authors": "Hana Westergaard, Matteo Lindgren, Grace Abernathy, Tobias Rehm, Amara Oyelaran",
            "senior_author": "Amara Oyelaran",
            "senior_author_role": "corresponding",
            "affiliation": "Northbridge University Hospital / Lakemont Cancer Institute",
            "venue": "The Lancet Digital Health",
            "pub_date": "2026-04-15",
            "date_added": "2026-05-04",
            "url": "",
            "has_code": 0,
            "confidence": "high",
            "confidence_reason": "Prospective multi-center randomized trial across 6 UK & German hospitals (n=2,840 cases).",
            "summary": "Prospective six-hospital trial showing that AI-assisted colorectal biopsy triage reduces pathologist review time by 34% and improves inter-observer kappa from 0.71 to 0.86, while surfacing automation-bias pitfalls on borderline dysplasia.",
            "key_claims": [
                "Reduces median case sign-out time by 34% without sacrificing sensitivity for high-grade dysplasia.",
                "Inter-pathologist grading agreement rises from κ = 0.71 to κ = 0.86 when AI heatmaps are paired with calibrated uncertainty badges.",
                "Hiding raw AI probability scores and showing conformal deferral flags reduced automation bias on rare serrated lesions.",
            ],
            "methods": "Randomized crossover reader study embedded in routine clinical LIS workflows across 6 European pathology departments.",
            "results": "κ = 0.86 vs. 0.71 (p < 0.001); 34% faster turnaround; 1.8% false-reassurance rate reduced to 0.4% with uncertainty UI.",
            "limitations": "Workflow integration required custom LIS/scanner middleware that varies across hospital vendors.",
            "key_takeaway": "Showing calibrated uncertainty flags—not just confident heatmaps—is what protects clinicians against automation bias.",
            "lemma": "Human-factors UI design (deferral flags over raw probabilities) materially reduces diagnostic automation bias in live clinical trials.",
            "plan_implication": "Anchor clinical evidence for deployment governance and human-AI calibration.",
            "tags": ["prospective-trial", "human-factors", "clinical-ai", "pathology"],
            "datasets": ["MultiCenter-CRC-2840"],
            "is_read": 0,
            "is_starred": 0,
            "deep_read_status": "done",
            "topics": ["clinical-ai-deployment-governance", "broader-ai-medicine"],
            "plans": ["plan-pathology-fm-eval"],
            "concepts": ["prospective-clinical-validation", "conformal-uncertainty-calibration", "post-deployment-drift-monitoring"],
            "collections": ["cite-in-grant"],
        },
    ]

    # 4. Seed Concepts (rich hubs + bridges spanning multiple topics)
    concepts_data = [
        (
            "whole-slide-foundation-models",
            "Whole-Slide Foundation Models",
            ["Pathology Foundation Models", "WSI Encoders", "DINOv2 Pathology"],
            "hub",
            "Self-supervised vision transformers pretrained on tens of millions to billions of histopathology tissue patches (and increasingly full slides), serving as general-purpose morphological feature extractors across cancer subtyping, grading, retrieval, and biomarker prediction.",
            "- How much of the gain from 100K → 1.5M slides comes from institutional diversity versus sheer patch volume?\n- Can compact distilled encoders match ViT-L/ViT-G accuracy on routine clinical workstation GPUs?",
        ),
        (
            "site-scanner-shortcut-auditing",
            "Site & Scanner Shortcut Auditing",
            ["Batch-Effect Leakage", "Hospital-of-Origin Confounding", "Stain Shift"],
            "hub",
            "Diagnostic protocols for detecting whether pathology and spatial-omics AI models exploit non-biological hospital, scanner, reagent-lot, or demographic artifacts instead of genuine histomorphology.",
            "- Why do hospital-of-origin probes still exceed 0.85 AUC on frozen foundation-model embeddings?\n- What minimal multi-center validation protocol should be mandatory before clinical translation?",
        ),
        (
            "conformal-uncertainty-calibration",
            "Conformal Uncertainty Calibration",
            ["Conformal Prediction", "Selective Abstention", "Calibrated Deferral"],
            "hub",
            "Distribution-free uncertainty quantification frameworks that produce statistically guaranteed prediction sets and clinically actionable deferral flags when slides fall outside the training scanner or tissue distribution.",
            "- How many unlabeled target-hospital slides are needed to maintain coverage under real-world reagent drift?\n- How should deferral badges be presented in LIS viewers to minimize automation bias?",
        ),
        (
            "histology-to-spatial-omics",
            "Histology-to-Spatial-Omics Prediction",
            ["Virtual Spatial Transcriptomics", "H&E-to-Gene Prediction"],
            "hub",
            "Models that infer spatially resolved gene expression or pathway activity directly from routine H&E histology slides using paired Visium, Xenium, or CosMx supervision.",
            "- Which gene programs carry genuine within-compartment morphological signal beyond coarse cell-type proportions?\n- How do multi-resolution spot+neighborhood models transfer across unseen spatial platforms?",
        ),
        (
            "tumor-microenvironment-modeling",
            "Tumor Microenvironment Modeling",
            ["TME Spatial Architecture", "Immune Infiltration Mapping"],
            "hub",
            "Quantitative modeling of spatial interactions among tumor epithelium, infiltrating lymphocytes, fibroblasts, and vasculature across H&E histology and spatial molecular assays.",
            "- Do spatially resolved TME graph metrics outperform bulk immune signatures for immunotherapy stratification?",
        ),
        (
            "morphology-genomics-alignment",
            "Morphology-Genomics Alignment",
            ["Pathomics Biomarkers", "Mutation Prediction from H&E"],
            "hub",
            "Predicting somatic mutations, homologous recombination deficiency, transcriptomic subtypes, and survival phenotypes directly from H&E morphology or multimodal pathology-genomics fusion.",
            "- Which molecular biomarkers are reliably recoverable from H&E alone versus requiring multimodal fusion?",
        ),
        (
            "vision-language-pathology",
            "Vision-Language Pathology Models",
            ["Pathology VLMs", "Zero-Shot Histopathology"],
            "hub",
            "Contrastive and generative multimodal encoders aligning pathology tiles or whole slides with medical captions and diagnostic reports to unlock zero-shot subtyping, retrieval, and synopsis generation.",
            "- How can report-aligned slide encoders avoid inheriting institution-specific reporting templates and hallucinations?",
        ),
        (
            "slide-level-long-context",
            "Slide-Level Long-Context Aggregation",
            ["LongNet WSI", "Slide Transformers", "Perceiver WSI"],
            "hub",
            "Architectures that model spatial and long-range interactions across 10,000+ tissue patches per gigapixel slide using dilated attention, 2D positional biases, or Perceiver resamplers.",
            "- When does explicit slide-level pretraining meaningfully outperform lightweight gated ABMIL over strong frozen tile encoders?",
        ),
        (
            "multiple-instance-learning",
            "Multiple Instance Learning (WSI)",
            ["ABMIL", "Weakly Supervised Pathology"],
            "hub",
            "Weakly supervised slide aggregation methods (attention MIL, TransMIL, clustering-constrained MIL) that map bags of thousands of unannotated tissue patches to slide-level clinical labels.",
            "- How sensitive are MIL attention heatmaps to stain artifacts compared to true diagnostic foci?",
        ),
        (
            "prospective-clinical-validation",
            "Prospective & Silent Clinical Validation",
            ["Silent-Mode AI Trials", "Clinical Pathologist-AI Studies"],
            "hub",
            "Prospective, silent-mode, and randomized clinical studies evaluating diagnostic AI embedded inside live hospital pathology workflows on turnaround time, concordance, and patient safety.",
            "- How do we standardize silent-trial endpoints across diverse hospital LIS and scanner infrastructures?",
        ),
        (
            "post-deployment-drift-monitoring",
            "Post-Deployment Drift & PCCP Governance",
            ["Covariate Shift Monitoring", "FDA PCCP", "Test-Time Recalibration"],
            "hub",
            "Continuous monitoring of slide-embedding distributions, reagent/scanner shifts, and pre-authorized recalibration protocols (such as FDA Predetermined Change Control Plans) after clinical launch.",
            "- What statistical alarm thresholds balance early shift detection against alert fatigue in busy pathology labs?",
        ),
        (
            "rare-cancer-subtyping",
            "Rare Cancer Subtyping & Retrieval",
            ["Few-Shot Pathology", "OncoTree Retrieval"],
            "hub",
            "Leveraging foundation-model representations and cosine-similarity slide retrieval to classify and match rare tumor entities where labeled training cohorts contain only a handful of cases.",
            "- Can retrieval-augmented pathology assistants provide auditable visual precedents for rare sarcomas and pediatric tumors?",
        ),
        (
            "virtual-staining-multiplex-if",
            "Virtual Multiplex Staining",
            ["H&E-to-mIF", "Conditional Diffusion Staining"],
            "minor",
            "Generative translation of routine H&E histology into synthetic immunohistochemistry or multiplex immunofluorescence channels using paired restaining cohorts.",
            "- How can diffusion uncertainty maps prevent clinicians from over-trusting hallucinated checkpoint markers?",
        ),
    ]

    concept_ids: dict[str, int] = {}
    for slug, name, aliases, tier, overview, oq in concepts_data:
        cur = conn.execute(
            """
            INSERT INTO concepts (slug, canonical_name, aliases_json, tier, overview, open_questions)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (slug, name, json.dumps(aliases), tier, overview, oq),
        )
        concept_ids[slug] = cur.lastrowid

    collection_ids = {
        r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM collections").fetchall()
    }

    # Insert Papers & join tables
    paper_ids: dict[str, int] = {}
    for p in papers_data:
        cur = conn.execute(
            """
            INSERT INTO papers (
                slug, title, authors, senior_author, senior_author_role, affiliation,
                venue, pub_date, date_added, doi, arxiv_id, url, code_url, has_code,
                pdf_path, confidence, confidence_reason, summary, key_claims_json,
                methods, results, limitations, key_takeaway, lemma, plan_implication,
                tags_json, datasets_json, is_read, is_starred, deep_read_status, deferred_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                p["slug"],
                p["title"],
                p["authors"],
                p["senior_author"],
                p["senior_author_role"],
                p["affiliation"],
                p["venue"],
                p["pub_date"],
                p["date_added"],
                p.get("doi", ""),
                p.get("arxiv_id", ""),
                p.get("url", ""),
                p.get("code_url", ""),
                p.get("has_code", 0),
                p.get("pdf_path", ""),
                p.get("confidence", "high"),
                p.get("confidence_reason", ""),
                p["summary"],
                json.dumps(p.get("key_claims", [])),
                p.get("methods", ""),
                p.get("results", ""),
                p.get("limitations", ""),
                p.get("key_takeaway", ""),
                p.get("lemma", ""),
                p.get("plan_implication", ""),
                json.dumps(p.get("tags", [])),
                json.dumps(p.get("datasets", [])),
                p.get("is_read", 0),
                p.get("is_starred", 0),
                p.get("deep_read_status", "none"),
                p.get("deferred_reason", ""),
            ),
        )
        pid = cur.lastrowid
        paper_ids[p["slug"]] = pid

        for i, tslug in enumerate(p.get("topics", [])):
            if tslug in topic_ids:
                conn.execute(
                    "INSERT INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, ?, ?)",
                    (pid, topic_ids[tslug], 1 if i == 0 else 0, 0.95 - i * 0.1),
                )
        for pslug in p.get("plans", []):
            if pslug in plan_ids:
                conn.execute(
                    "INSERT INTO paper_plans (paper_id, plan_id, relevance_note) VALUES (?, ?, ?)",
                    (pid, plan_ids[pslug], p.get("plan_implication", "")),
                )
        for cslug in p.get("concepts", []):
            if cslug in concept_ids:
                conn.execute(
                    "INSERT INTO paper_concepts (paper_id, concept_id, contribution_note) VALUES (?, ?, ?)",
                    (pid, concept_ids[cslug], p.get("key_takeaway", "")),
                )
        for colslug in p.get("collections", []):
            if colslug in collection_ids:
                conn.execute(
                    "INSERT INTO paper_collections (paper_id, collection_id) VALUES (?, ?)",
                    (pid, collection_ids[colslug]),
                )

    # Register sample PDF in paper_pdfs with one extracted annotation
    uni_id = paper_ids["chen2024uni"]
    conn.execute(
        """
        INSERT INTO paper_pdfs (paper_id, label, file_path, orig_filename, size_bytes, is_primary, annotations_json, annotations_text)
        VALUES (?, 'Main Paper', ?, ?, ?, 1, ?, ?)
        """,
        (
            uni_id,
            f"pdfs/{pdf_filename}",
            "Chen_et_al_2024_UNI_NatureMedicine.pdf",
            pdf_size,
            json.dumps([{"page": 1, "type": "Highlight", "text": "Pretraining scale: more than 100 million tissue patches from about 100,000 slides."}]),
            "Pretraining scale: more than 100 million tissue patches from about 100,000 slides.",
        ),
    )

    # 5. Seed Pinned & Suggested Key Labs
    # Real PIs carry their OpenAlex ID, h-index and works count and only their real papers as
    # signatures, with citation counts (all from OpenAlex, December 2026); the field and library
    # numbers are illustrative. The PIs of the made-up papers are invented too, with "demo-" IDs
    # that are not OpenAlex IDs, and so are their signature citation counts.
    labs = [
        ("A5080050834", "Faisal Mahmood", "Harvard Medical School / Brigham & Women's Hospital", 51, 150, "computational-pathology-fms", "pinned", 96.4, 42, 5, [("Towards a general-purpose foundation model for computational pathology", 2024, "Nature Medicine", 2951), ("A visual-language foundation model for computational pathology", 2024, "Nature Medicine", 1889), ("A multimodal whole-slide foundation model for pathology", 2025, "Nature Medicine", 617)]),
        ("A5073483894", "Jakob Nikolas Kather", "TU Dresden / Else Kröner Fresenius Center", 87, 559, "trustworthy-multimodal-clinical-ai", "pinned", 94.8, 55, 1, [("Regression-based Deep-Learning predicts molecular biomarkers from pathology slides", 2024, "Nature Communications", 152)]),
        ("A5019494985", "Hoifung Poon", "Microsoft Research Health Futures", 56, 172, "computational-pathology-fms", "pinned", 91.2, 24, 1, [("A whole-slide foundation model for digital pathology from real-world data", 2024, "Nature", 1663)]),
        ("A5014100513", "Thomas J. Fuchs", "Icahn School of Medicine at Mount Sinai", 46, 164, "computational-pathology-fms", "pinned", 89.5, 38, 2, [("A foundation model for clinical-grade computational pathology and rare cancers detection", 2024, "Nature Medicine", 1236), ("PRISM: A Multi-Modal Generative Foundation Model for Slide-Level Histopathology", 2024, "arXiv", 202)]),
        ("demo-oyelaran", "Amara Oyelaran", "Northbridge University Hospital", 0, 0, "spatial-omics-tumor-microenvironment", "pinned", 92.1, 48, 3, [("Virtual multiplex immunofluorescence from routine H&E slides maps immune-excluded tumor microenvironments", 2025, "Nature Biomedical Engineering", 14)]),
        ("A5061562703", "Kun-Hsing Yu", "Harvard Medical School (DBMI)", 41, 136, "computational-pathology-fms", "suggested", 84.7, 19, 1, [("A pathology foundation model for cancer diagnosis and prognosis prediction", 2024, "Nature", 918)]),
        ("demo-hartwig", "Lena Hartwig", "Westfield Institute of Technology", 0, 0, "spatial-omics-tumor-microenvironment", "suggested", 88.3, 31, 1, [("Spatial confounding inflates reported accuracy of histology-to-transcriptomics predictors by up to 40%", 2026, "Nature Methods", 3)]),
    ]
    for oaid, name, affil, hidx, works, tslug, status, score, fw, lcnt, sigs in labs:
        cur = conn.execute(
            "INSERT INTO researchers (openalex_author_id, name, affiliation, h_index, works_count, is_active) VALUES (?, ?, ?, ?, ?, 1)",
            (oaid, name, affil, hidx, works),
        )
        rid = cur.lastrowid
        conn.execute(
            """
            INSERT INTO topic_researchers (topic_id, researcher_id, role, status, pi_score, field_works, field_cites, recent_works, local_count, local_starred, signature_papers_json)
            VALUES (?, ?, 'pi', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (topic_ids[tslug], rid, status, score, fw, fw * 120, max(4, fw // 3), lcnt, min(lcnt, 2),
             json.dumps([{"title": t, "year": y, "venue": v, "cites": c, "role": "last", "in_lib": True} for t, y, v, c in sigs])),
        )

    # 6. Seed Pending Topic Proposal
    conn.execute(
        """
        INSERT INTO topic_proposals (slug, title, track, proposed_date, summary, brief_md, suggested_topic_slug, supporting_paper_slugs_json, independent_group_count, status)
        VALUES (?, ?, 'convergence', '2026-05-06', ?, ?, 'agentic-pathology-copilots', ?, 3, 'pending')
        """,
        (
            "agentic-pathology-copilots",
            "Agentic Pathology Copilots & Tool-Using Slide Reasoners",
            "Three independent groups published multi-step zooming and tool-calling WSI agents that couple 5× overview routing with dynamic 20× patch inspection and report grounding.",
            "## Why Now\nRecent budgeted-inference and multimodal slide models are converging into active-perception diagnostic agents that iteratively zoom into suspicious tissue foci before issuing a calibrated synopsis.",
            json.dumps(["budgeted2026wsi", "ding2024titan", "shaikovski2024prism"]),
        ),
    )

    # 6b. One topic primer (the other topics show "Add primer")
    conn.execute(
        """
        INSERT INTO topic_primers (topic_id, status, primer_md, source, model, generated_at)
        VALUES (?, 'ready', ?, 'agent', '', '2026-05-05T07:12:00')
        """,
        (topic_ids["computational-pathology-fms"], PRIMER_CPATH_FMS),
    )

    # 7. Seed 2 Rich v2 Digests
    big_picture = [
        {
            "theme": "Efficiency & Rigor Overtake Raw Parameter Scaling",
            "body": "Leading pathology labs are now attacking clinical compute bottlenecks (9.6× faster coarse-to-fine WSI routing) and evaluation inflation (showing spatial confounding accounts for up to 40% of reported H&E-to-gene Pearson r).",
        },
        {
            "theme": "Post-Deployment Governance Moves from Theory to Silent Trials",
            "body": "Two prospective multi-hospital studies show how continuous embedding-space drift monitoring and conformal deferral badges protect pathologists against reagent shifts and automation bias under FDA PCCP workflows.",
        },
    ]
    spotlights = [
        {
            "track": "peer_reviewed",
            "paper_slug": "spatialbench2026tme",
            "label": "Methodological Audit of the Week",
            "finding": "Across 14 published H&E-to-spatial-transcriptomics pipelines, naive spot-level splits and tissue-compartment shortcuts inflate Pearson r from 0.26 to 0.44.",
            "takeaway": "Adopt slide-demeaned, spatially blocked cross-validation immediately for any H&E-to-spatial-biomarker manuscript.",
        },
        {
            "track": "peer_reviewed",
            "paper_slug": "budgeted2026wsi",
            "label": "Clinical Systems Breakthrough",
            "finding": "Coarse 5× gating + uncertainty-triggered 20× zooming cuts billion-parameter WSI inference from 42 s to 4.4 s per slide with <0.4% AUROC loss.",
            "takeaway": "Unlocks ViT-L/ViT-G pathology foundation models on single clinical workstation GPUs.",
        },
    ]
    landscape = [
        {
            "category": "Benchmark & Dataset",
            "title": "HEST-1k expands standardized spatial transcriptomics benchmarking to 1,229 paired slides",
            "paper_slug": "jaume2024hest1k",
            "summary": "Unified tissue segmentation, spot-to-patch registration, and patient-stratified HEST-Bench across 26 organs.",
            "why_it_matters": "Establishes a shared yardstick for Plan 2 H&E-to-spatial biomarker comparisons.",
        },
        {
            "category": "Regulatory & Deployment",
            "title": "18-month silent trial validates FDA PCCP recalibration after eosin reagent-lot shift",
            "paper_slug": "pccp2025drift",
            "summary": "Embedding-space MMD alarms flagged stain drift 21 days ahead of manual QA across 14,200 biopsies.",
            "why_it_matters": "Provides an auditable blueprint for post-deployment monitoring of pathology foundation models.",
        },
    ]
    emerging_links = [
        {
            "proposal_slug": "agentic-pathology-copilots",
            "proposal_id": 1,
            "title": "Agentic Pathology Copilots & Tool-Using Slide Reasoners",
            "track": "convergence",
            "status": "pending",
            "note": "3 independent groups converged on coarse-to-fine zooming + slide-level reasoning.",
        }
    ]

    cur = conn.execute(
        """
        INSERT INTO digests (
            slug, date, title, covers, is_read, schema_version, counts_line,
            big_picture_json, spotlights_json, landscape_json, emerging_links_json, paper_count
        ) VALUES (?, ?, ?, ?, 0, 2, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-05-06",
            "2026-05-06",
            "Daily Research Digest — 2026-05-06",
            "2026-05-04 to 2026-05-06",
            "6 papers · 2 peer-reviewed spotlights · 3 core topics · 1 emerging proposal",
            json.dumps(big_picture),
            json.dumps(spotlights),
            json.dumps(landscape),
            json.dumps(emerging_links),
            6,
        ),
    )
    d1_id = cur.lastrowid

    d1_items = [
        (
            "spatialbench2026tme",
            1,
            1,
            "lead",
            "spatial-omics-tumor-microenvironment",
            "plan-spatial-biomarker-translation",
            "Spatial Omics & Tumor Microenvironment",
            "Spatial confounding inflates H&E-to-transcriptomics accuracy by up to 40%",
            "Audit across 14 pipelines and 900+ Visium/Xenium slides reveals cell-type composition and spot autocorrelation drive up to 42% of reported Pearson r.",
            [
                {"label": "Inflation gap", "detail": "Median top-100 gene Pearson r drops from 0.44 to 0.26 under slide-demeaned, patient-held-out evaluation."},
                {"label": "Composition baseline", "detail": "A simple tissue-compartment composition baseline recovers 60% of variance claimed by deep H&E-to-gene models."},
            ],
            "Evaluated primarily on cancer Visium/Xenium cohorts; healthy developmental atlases may differ.",
            "Always report slide-demeaned, spatially blocked correlations alongside raw Pearson r.",
            "Directly sets the validation protocol for Plan 2 (H&E-to-Spatial Biomarker Translation).",
        ),
        (
            "budgeted2026wsi",
            2,
            1,
            "lead",
            "computational-pathology-fms",
            "plan-pathology-fm-eval",
            "Computational Pathology & Whole-Slide Foundation Models",
            "Coarse-to-fine patch routing cuts WSI foundation model compute by 9.6×",
            "Using 5× overview embeddings to gate 20× ViT-G inference cuts runtime from 42 s to 4.4 s per slide while retaining 99.6% relative AUROC.",
            [
                {"label": "Throughput", "detail": "9.6× speedup on single-GPU clinical workstations across 12 diagnostic benchmarks."},
                {"label": "Micrometastasis recall", "detail": "Uncertainty-triggered second-pass zooming recovers small foci missed at 5× magnification."},
            ],
            "Sub-150 µm lymph-node micrometastases still benefit from higher minimum zoom budgets.",
            "Uncertainty-triggered multi-magnification routing eliminates ~90% of redundant patch encoding.",
            "Directly benchmarks budgeted inference for Plan 1.",
        ),
        (
            "pccp2025drift",
            3,
            1,
            "notable",
            "clinical-ai-deployment-governance",
            "plan-pathology-fm-eval",
            "Clinical AI Deployment, Calibration & Governance",
            "18-month silent clinical trial catches stain-lot drift 21 days ahead of manual QA",
            "Embedding-space MMD alarms over 14,200 routine biopsies detected an eosin reagent shift within 400 slides and restored specificity (+9.5%) via PCCP recalibration.",
            [
                {"label": "Early warning", "detail": "Triggered 21 days earlier than routine manual QA after a reagent-lot change."},
                {"label": "Recalibration", "detail": "Pre-authorized PCCP threshold update restored specificity from 84.1% to 93.6%."},
            ],
            "Single-specialty uropathology deployment; recalibration required human QA sign-off.",
            "Embedding-space drift alarms + pre-authorized PCCP updates operationalize safe continual clinical AI.",
            "Bridges Plan 1 conformal calibration with hospital deployment governance.",
        ),
        (
            "virtualstain2025mif",
            4,
            1,
            "notable",
            "spatial-omics-tumor-microenvironment",
            "plan-spatial-biomarker-translation",
            "Spatial Omics & Tumor Microenvironment",
            "Virtual 8-plex immunofluorescence from H&E maps immune-excluded TMEs with diffusion uncertainty",
            "Foundation-model-conditioned latent diffusion synthesizes CD3/CD8/PanCK/PD-L1 maps matching CODEX CD8 infiltration (r = 0.81) across three hospitals.",
            [
                {"label": "Lineage fidelity", "detail": "Achieves r = 0.81 spatial correlation with paired CODEX CD8+ T-cell density."},
                {"label": "Honest ceiling", "detail": "Molecular checkpoints like PD-L1 drop to r = 0.49, flagged via ensemble variance maps."},
            ],
            "Weak fidelity on markers lacking strong morphological correlates (e.g., PD-L1).",
            "Ensemble diffusion variance provides a calibrated spatial confidence mask for virtual mIF.",
            "Defines which spatial immune biomarkers can be reliably imputed from H&E in Plan 2.",
        ),
        (
            "chen2024uni",
            5,
            1,
            "notable",
            "computational-pathology-fms",
            "plan-pathology-fm-eval",
            "Computational Pathology & Whole-Slide Foundation Models",
            "UNI establishes 100K-slide DINOv2 baseline across 34 clinical pathology benchmarks",
            "Pretrained on >100M patches from 20 organ systems, UNI boosts rare-cancer macro-F1 by +11.4% and cuts labeled data needs by up to 8×.",
            [
                {"label": "Rare cancers", "detail": "+11.4% macro-F1 over prior TCGA-pretrained encoders across rare tumor subtypes."},
                {"label": "Few-shot transfer", "detail": "Recovers >88% of full-dataset accuracy at just 4 shots per class."},
            ],
            "H&E-only pretraining; relies on separate MIL aggregation for long-range slide context.",
            "Frozen clinical-scale patch encoders now beat end-to-end supervised training on most WSI benchmarks.",
            "Primary patch-encoder baseline for Plan 1.",
        ),
        (
            "vaidya2024demographic",
            6,
            0,
            "radar",
            "trustworthy-multimodal-clinical-ai",
            "plan-pathology-fm-eval",
            "Trustworthy & Multimodal Clinical AI",
            "Demographic misdiagnosis audit shows SSL foundation models narrow—but don't erase—subgroup gaps",
            "Across 5,734 patients in TCGA and MGB, standard MIL exhibits up to 16% subgroup TPR gaps; SSL pathology encoders cut disparities by ~40%.",
            [
                {"label": "Disparity reduction", "detail": "Subgroup TPR gap shrinks from 16.0% to 6.8% with SSL foundation models and stain debiasing."},
            ],
            "Self-reported demographic labels conflate biological and hospital-referral confounders.",
            "Subgroup- and site-stratified evaluation must accompany aggregate AUROC on every clinical benchmark.",
            "Core fairness auditing metric for Plan 1.",
        ),
    ]
    for slug, num, starred, tier, tslug, pslug, sec, hl, tldr, kf, lim, lem, pconn in d1_items:
        conn.execute(
            """
            INSERT INTO digest_items (
                digest_id, paper_id, paper_slug, item_number, is_starred, tier,
                topic_slug, plan_slug, section_name, headline, tldr,
                key_findings_json, limitation, lemma, plan_connection
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (d1_id, paper_ids[slug], slug, num, starred, tier, tslug, pslug, sec, hl, tldr, json.dumps(kf), lim, lem, pconn),
        )

    # Older digest (read) so sidebar digest archive looks authentic
    cur2 = conn.execute(
        """
        INSERT INTO digests (
            slug, date, title, covers, is_read, schema_version, counts_line,
            big_picture_json, spotlights_json, paper_count
        ) VALUES (?, ?, ?, ?, 1, 2, ?, ?, ?, ?)
        """,
        (
            "2026-05-04",
            "2026-05-04",
            "Daily Research Digest — 2026-05-04",
            "2026-05-01 to 2026-05-04",
            "4 papers · 1 spotlight · 3 core topics",
            json.dumps([{"theme": "Slide-Level & Conformal Methods Mature", "body": "Slide-level long-context models (Prov-GigaPath, TITAN) and weighted conformal prediction converge on multi-center robustness."}]),
            json.dumps([{"track": "peer_reviewed", "paper_slug": "conformal2025wsi", "label": "Calibration Spotlight", "finding": "Weighted conformal prediction holds **94.8% coverage** across 3 unseen WSI scanners.", "takeaway": "Deferring multi-label conformal sets slashes high-confidence misdiagnoses by 62%."}]),
            4,
        ),
    )
    d2_id = cur2.lastrowid
    for num, slug in enumerate(["conformal2025wsi", "xu2024provgigapath", "lu2024conch", "elNahhas2024batch"], start=1):
        p = next(x for x in papers_data if x["slug"] == slug)
        conn.execute(
            """
            INSERT INTO digest_items (digest_id, paper_id, paper_slug, item_number, is_starred, tier, topic_slug, section_name, headline, tldr, lemma)
            VALUES (?, ?, ?, ?, ?, 'notable', ?, ?, ?, ?, ?)
            """,
            (d2_id, paper_ids[slug], slug, num, p["is_starred"], p["topics"][0], "Core Pathology & Clinical AI", p["title"], p["summary"], p["lemma"]),
        )

    # 8. Seed 2 Living Surveys (with inline [[slug]] links & Markdown tables)
    survey1_body = """## Executive Summary

Whole-slide computational pathology has shifted from narrow, organ-specific supervised CNNs to **two-tier foundation model stacks**: self-supervised patch encoders trained on $10^8$–$10^9$ tissue tiles paired with either lightweight Multiple Instance Learning (MIL) or long-context slide transformers. Across recent multi-center evaluations, scaling patch diversity improves rare-cancer subtyping and few-shot transfer most dramatically, whereas slide-level pretraining pays off chiefly on macro-architectural and pan-cancer genomic prediction tasks.

## Landscape Comparison

| Model | Scope | Pretraining Scale | Architecture | Primary Strength | Key Limitation |
|---|---|---|---|---|---|
| **UNI** [[chen2024uni]] | Patch-level | 100K slides (100M patches) | ViT-L/16 (DINOv2) | +11.4% rare cancer macro-F1; 8× label efficiency | H&E-only; no native slide-level context |
| **CONCH** [[lu2024conch]] | Patch VLM | 1.17M image-caption pairs | CoCa | Zero-shot subtyping (>90% NSCLC/RCC) | PubMed figure bias |
| **Virchow** [[vorontsov2024virchow]] | Patch-level | 1.5M clinical slides (2B tiles) | ViT-H/14 (DINOv2) | 0.95 pan-cancer specimen AUC | Single-institution MSKCC pretraining |
| **Prov-GigaPath** [[xu2024provgigapath]] | Slide-level | 171K slides (1.3B tiles) | ViT-G + LongNet | +6.5% mutation AUROC via long-context attention | Heavy inference memory (42 s/slide) |
| **TITAN** [[ding2024titan]] | Multimodal Slide | 335K slides + 182K reports | CONCH v1.5 + 2D-ALiBi ViT | SOTA zero-shot slide retrieval (OncoTree-46) | Frozen patch tokenization |
| **CHIEF** [[wang2024chief]] | Multi-hospital Slide | 60K slides (24 hospitals) | CTransPath + Site-ABMIL | Strong external survival & tumor-origin transfer | Smaller patch backbone |

## Key Methodological Tensions

1. **Institutional Diversity vs. Raw Slide Count:** Multi-hospital models like [[wang2024chief]] demonstrate unusually stable external transfer despite smaller backbones, while [[vaidya2024demographic]] and [[elNahhas2024batch]] show that even billion-patch encoders still encode hospital-of-origin and demographic shortcuts unless explicitly audited.
2. **Clinical Compute Bottlenecks:** Exhaustive 20× ViT-G tiling takes ~42 seconds per slide, creating a barrier for hospital servers. Coarse-to-fine 5×→20× routing in [[budgeted2026wsi]] recovers **99.6% of full accuracy at 9.6× speedup**, making billion-parameter encoders practical on single workstations.
3. **Uncertainty & Governance:** Conformal deferral [[conformal2025wsi]] and silent-mode embedding drift alarms [[pccp2025drift]] now provide concrete operational guardrails for clinical deployment under scanner and reagent-lot shift.

## Open Questions for Our Research Program

- Does slide-level long-context pretraining ([[xu2024provgigapath]], [[ding2024titan]]) retain its advantage over gated ABMIL when evaluated strictly on **external scanners**?
- Can budgeted coarse-to-fine routing [[budgeted2026wsi]] be coupled directly with weighted conformal prediction [[conformal2025wsi]] so uncertain slides trigger higher-magnification zoom budgets automatically?
"""
    cur_s1 = conn.execute(
        """
        INSERT INTO surveys (slug, title, date, question, category, survey_method, body_md, is_pinned, status)
        VALUES (?, ?, '2026-05-06', ?, 'Foundation Models', 'hybrid-library+openalex', ?, 1, 'living')
        """,
        (
            "pathology-fm-scaling-2026",
            "Pathology Foundation Models: Patch-Level vs. Slide-Level Scaling (2024–2026)",
            "When does slide-level long-context pretraining meaningfully beat frozen patch foundation models + MIL under multi-center shift and clinical compute budgets?",
            survey1_body,
        ),
    )
    s1_id = cur_s1.lastrowid
    for slug in ["chen2024uni", "lu2024conch", "vorontsov2024virchow", "xu2024provgigapath", "ding2024titan", "wang2024chief", "vaidya2024demographic", "elNahhas2024batch", "budgeted2026wsi", "conformal2025wsi", "pccp2025drift"]:
        conn.execute("INSERT OR IGNORE INTO survey_papers (survey_id, paper_id) VALUES (?, ?)", (s1_id, paper_ids[slug]))

    survey2_body = """## Executive Summary

Predicting spatially resolved transcriptomics and multiplex immune maps directly from routine H&E slides promises scalable tumor microenvironment (TME) profiling without costly molecular assays. However, recent benchmark audits [[spatialbench2026tme]] demonstrate that naive spot-level splits dramatically overstate predictability.

## Verified Findings

- **Standardized Multi-Organ Data:** [[jaume2024hest1k]] (HEST-1k, 1,229 paired slides) enables patient-stratified evaluation across 26 organs and confirms pathology foundation model embeddings raise top-50 HVG correlation by +0.08 to +0.14.
- **Multi-Resolution Context Helps:** [[chung2024stnet]] (TRIPLEX) shows fusing target spot, local 5×5 neighborhood, and global slide tokens cuts MSE by 18%.
- **Know the Biological Ceiling:** Virtual multiplex immunofluorescence [[virtualstain2025mif]] excels on morphologically grounded lineage markers (**CD8+ T-cell density r = 0.81**) while struggling on weakly morphological checkpoints (**PD-L1 r = 0.49**).
- **Mandatory Guardrail:** Per [[spatialbench2026tme]], all future benchmarks should report **slide-demeaned, spatially blocked** correlations alongside tissue-composition baselines.
"""
    cur_s2 = conn.execute(
        """
        INSERT INTO surveys (slug, title, date, question, category, survey_method, body_md, is_pinned, status)
        VALUES (?, ?, '2026-05-05', ?, 'Spatial Omics', 'library-synthesis', ?, 0, 'living')
        """,
        (
            "he-to-spatial-biomarkers-2026",
            "H&E-to-Spatial Biomarker Translation: Signal vs. Spatial Confounding",
            "Which spatial transcriptomics and multiplex TME signatures are genuinely recoverable from routine H&E histology across external cohorts?",
            survey2_body,
        ),
    )
    s2_id = cur_s2.lastrowid
    for slug in ["jaume2024hest1k", "chung2024stnet", "virtualstain2025mif", "spatialbench2026tme", "multimodal2025oncology"]:
        conn.execute("INSERT OR IGNORE INTO survey_papers (survey_id, paper_id) VALUES (?, ?)", (s2_id, paper_ids[slug]))

    # 9. Seed 2 Recent Runs so Health / Sidebar status looks clean
    conn.execute(
        """
        INSERT INTO runs (task_name, started_at, finished_at, status, window_start, window_end, papers_added, papers_updated, summary)
        VALUES
        ('daily-feed', '2026-05-06T07:00:00', '2026-05-06T07:04:18', 'ok', '2026-05-04', '2026-05-06', 6, 2, 'Swept 24 sources + 5 topics; shortlisted 6 papers into Digest 2026-05-06.'),
        ('backup', '2026-05-06T07:05:00', '2026-05-06T07:05:03', 'ok', '', '', 0, 0, 'SQLite snapshot (1.2 MB) + config/*.yaml synced.')
        """
    )

    conn.commit()
    refresh_concept_counts_and_tiers(conn)
    rebuild_all_fts(conn)
    # Local embeddings (fastembed, no network once the model is cached), so similar-paper concept
    # suggestions, semantic search and Ask My Library work in the demo.
    sync_all_embeddings(conn)
    conn.close()
    print(f"Seeded demo DB cleanly at {DEMO_ROOT / 'data' / 'research.db'} (PDF {pdf_size} bytes)")


if __name__ == "__main__":
    seed()
