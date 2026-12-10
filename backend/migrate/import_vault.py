"""Lossless one-time importer from the legacy Obsidian Research Feed vault into SQLite v2."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import yaml

from backend.config import CONFIG_DIR, DB_PATH, IMAGES_DIR, OLD_VAULT_DIR, PDF_DIR
from backend.db.concepts import compute_merge_suggestions, refresh_concept_counts_and_tiers
from backend.db.embeddings import sync_all_embeddings
from backend.db.schema import init_db, rebuild_all_fts

# Broadened general research topics (decoupled from rigid 4-thrust research plans)
INITIAL_TOPICS = [
    {
        "slug": "multimodal-clinical-ai",
        "name": "Multimodal & Trustworthy Clinical AI",
        "tier": "core",
        "color": "#2563eb",
        "sort_order": 1,
        "description": "Computational pathology, medical imaging foundation models, uncertainty quantification, conformal prediction, OOD detection, fairness, interpretability, evidence-aware reasoning, and clinical LLM/VLM agents.",
        "scope_guards": "Primary modalities: whole-slide images, CT, MRI, clinical text/EHR. Surface other modalities when methods transfer.",
        "seed_queries": [
            "computational pathology foundation model whole slide image",
            "uncertainty quantification conformal prediction medical AI",
            "out-of-distribution detection shortcut fairness clinical AI",
            "concept bottleneck interpretability medical vision language model",
            "clinical agentic AI trustworthiness evidence-aware reasoning",
        ],
    },
    {
        "slug": "spatial-biology-causal-omics",
        "name": "Spatial Biology, Single-Cell & Causal Genomics",
        "tier": "core",
        "color": "#059669",
        "sort_order": 2,
        "description": "Spatial transcriptomics and proteomics, single-cell foundation models, tumor microenvironment, virtual staining/ST, causal representation learning and GNNs for biology, and honest evaluation of image-derived molecular biomarkers.",
        "scope_guards": "Focus on methodological rigor, spatial confounding, causal identifiability, and translational biomarker validity.",
        "seed_queries": [
            "spatial transcriptomics foundation model tumor microenvironment",
            "single-cell foundation model perturbation causal inference",
            "virtual staining virtual spatial transcriptomics histology evaluation",
            "causal graph neural network biology cell-cell communication",
        ],
    },
    {
        "slug": "neuroimaging-brain-health",
        "name": "Neuroimaging, Brain Health & Neuropathology",
        "tier": "core",
        "color": "#7c3aed",
        "sort_order": 3,
        "description": "Brain MRI/fMRI/dMRI, tissue-anchored neuroimaging, neuropathology-anchored MRI (CAA, arteriolosclerosis, AD co-pathology, ARIA), cancer neuroscience (glioma-neuron interactions), histology-MRI registration, brain foundation models, stroke, and cognitive aging.",
        "scope_guards": "Prioritize tissue-anchored imaging, imperfect autopsy/biopsy references, neuro-oncology, and neurodegeneration.",
        "seed_queries": [
            "neuropathology anchored MRI Alzheimer vascular copathology ARIA",
            "cancer neuroscience glioma neuron interaction MRI histology",
            "histology MRI registration cross-scale brain neuroimaging foundation model",
            "stroke imaging lesion network mapping cognitive resilience",
        ],
    },
    {
        "slug": "clinical-ai-deployment",
        "name": "Clinical AI Deployment, Evaluation & Governance",
        "tier": "core",
        "color": "#d97706",
        "sort_order": 4,
        "description": "Post-deployment monitoring, drift detection, recalibration under shift, continual learning, FDA PCCP/regulatory science, silent/pragmatic trials, implementation science, clinician-AI human factors, and auditability.",
        "scope_guards": "Post-deployment methodology, real-world clinical validation, decision-level evaluation, and healthcare governance.",
        "seed_queries": [
            "clinical AI deployment drift detection postmarket monitoring",
            "silent trial prospective evaluation implementation science medical AI",
            "FDA predetermined change control plan continual learning calibration",
            "human-AI deferral clinician decision support audit trail",
        ],
    },
    {
        "slug": "ai-for-science-meta-research",
        "name": "AI for Science & Meta-Research",
        "tier": "active",
        "color": "#0891b2",
        "sort_order": 5,
        "description": "Autonomous research agents, AI scientist workflows, automated literature review, AI peer review, scientific benchmark validity, and reproducibility.",
        "scope_guards": "Emphasize empirical evaluations, failure modes, and reusable scientific harnesses.",
        "seed_queries": [
            "autonomous research agent AI scientist scientific discovery",
            "LLM literature review peer review benchmark validity reproducibility",
        ],
    },
    {
        "slug": "core-ml-foundation-methods",
        "name": "Core ML Methods, Reasoning & Foundation Models",
        "tier": "active",
        "color": "#4f46e5",
        "sort_order": 6,
        "description": "Self-supervised learning, multimodal alignment, test-time scaling/adaptation, RLVR, causal inference, agentic harness engineering, and AI safety/alignment transferable to science & healthcare.",
        "scope_guards": "Methods that generalize across scientific and safety-critical domains.",
        "seed_queries": [
            "multimodal foundation model self-supervised representation learning",
            "test-time scaling reinforcement learning verifiable rewards reasoning",
            "causal inference counterfactual machine learning safety alignment",
        ],
    },
    {
        "slug": "broader-ai-ml",
        "name": "Broader AI / ML Frontier",
        "tier": "broader",
        "color": "#64748b",
        "sort_order": 7,
        "description": "Frontier model releases, AI infrastructure, open-weight vs closed dynamics, embodied/world models, and global AI policy/regulation.",
        "scope_guards": "High-signal trend shifts and landmark releases only.",
        "seed_queries": ["frontier LLM release AI regulation EU AI Act world model"],
    },
    {
        "slug": "broader-medicine",
        "name": "Broader Medicine & Clinical Trials",
        "tier": "broader",
        "color": "#e11d48",
        "sort_order": 8,
        "description": "Major Phase 2/3 clinical trial readouts, precision medicine, drug discovery, digital health, and biomedical data ecosystems.",
        "scope_guards": "Landmark trials and translational shifts.",
        "seed_queries": ["landmark clinical trial precision medicine biomedical biobank"],
    },
    {
        "slug": "science-policy-funding",
        "name": "Science, Tech, Funding & Policy",
        "tier": "broader",
        "color": "#65a30d",
        "sort_order": 9,
        "description": "NIH/NSF funding updates, FDA/EMA regulatory news, adjacent breakthroughs in instrumentation/physics/CS, and major venue calls.",
        "scope_guards": "Actionable funding, regulatory, or cross-disciplinary inspiration.",
        "seed_queries": ["NIH NSF funding FDA AI medical device scientific instrumentation"],
    },
]

# Optional Research Plans overlay (decoupled from general topics)
INITIAL_PLANS = [
    {
        "slug": "plan-trustworthy-multimodal",
        "name": "Plan 1: Evidence-Aware Multimodal Clinical AI",
        "color": "#2563eb",
        "description": "Evidence-aware representations, uncertainty-triggered evidence seeking, fairness of image-derived molecular prediction, and reliable clinical agents.",
    },
    {
        "slug": "plan-causal-spatial-biology",
        "name": "Plan 2: Causal Graph Learning for Spatial Biology",
        "color": "#059669",
        "description": "Causal shortcut mitigation in pathology, honest evaluation of image-derived biology, translational H&E biomarker designs, and spatial-omics method gaps.",
    },
    {
        "slug": "plan-tissue-anchored-brain",
        "name": "Plan 3: Brain Health via Tissue-Anchored Neuroimaging",
        "color": "#7c3aed",
        "description": "Neuropathology-anchored MRI (CAA, arteriolosclerosis, ARIA), learning from imperfect autopsy/biopsy references, and cancer neuroscience (glioma-brain interactions).",
    },
    {
        "slug": "plan-trustworthy-deployment",
        "name": "Plan 4: Trustworthy Deployment of Clinical AI",
        "color": "#d97706",
        "description": "Post-deployment drift, recalibration, PCCP-compatible continual learning, silent trials, implementation science, and clinician-supervised decision support.",
    },
]

THRUST_TO_TOPIC = {
    "thrust-1": "multimodal-clinical-ai",
    "thrust-2": "spatial-biology-causal-omics",
    "thrust-3": "neuroimaging-brain-health",
    "thrust-4": "clinical-ai-deployment",
    "meta-research": "ai-for-science-meta-research",
    "cross-cutting": "core-ml-foundation-methods",
    "broader-ai": "broader-ai-ml",
    "broader-medicine": "broader-medicine",
    "funding-venues": "science-policy-funding",
    "general-science": "science-policy-funding",
}

THRUST_TO_PLAN = {
    "thrust-1": "plan-trustworthy-multimodal",
    "thrust-2": "plan-causal-spatial-biology",
    "thrust-3": "plan-tissue-anchored-brain",
    "thrust-4": "plan-trustworthy-deployment",
}

MODALITY_PATTERNS = [
    ("WSI / Pathology", r"\b(wsi|whole[- ]slide|histopatholog|h&e|computational pathology|digital pathology|histolog)\b"),
    ("MRI / Neuroimaging", r"\b(mri|fmri|dmri|diffusion mri|neuroimag|brain scan|tractography|pet scan)\b"),
    ("CT / Radiology", r"\b(ct scan|chest ct|3d ct|radiolog|chest x-ray|cxr|radiograph|ultrasound)\b"),
    ("Spatial Omics", r"\b(spatial transcriptom|spatial omic|visium|xenium|merfish|cosmx|stereo-seq|multiplexed imaging)\b"),
    ("Single-Cell / Genomics", r"\b(scrna-seq|single[- ]cell|scatac|multi-omic|genomic|methylation|nanopore)\b"),
    ("EHR / Clinical Text", r"\b(ehr|electronic health|clinical note|discharge summary|medqa|clinical llm|medical qa)\b"),
]

DATASET_PATTERNS = [
    ("TCGA", r"\btcga\b"),
    ("CAMELYON17", r"\bcamelyon\s*17\b"),
    ("CAMELYON16", r"\bcamelyon\s*16\b"),
    ("ADNI", r"\badni\b"),
    ("NACC", r"\bnacc\b"),
    ("ROS/MAP", r"\bros/?map\b"),
    ("UK Biobank", r"\buk\s*biobank\b|\bukb\b"),
    ("MIMIC", r"\bmimic(?:-[ivx0-9]+)?\b"),
    ("CPTAC", r"\bcptac\b"),
    ("METABRIC", r"\bmetabric\b"),
    ("MedQA", r"\bmedqa\b"),
    ("PubMed", r"\bpubmed\b"),
    ("CheXpert", r"\bchexpert\b"),
    ("BraTS", r"\bbrats\b"),
    ("TCIA", r"\btcia\b"),
    ("OpenTME", r"\bopentme\b"),
    ("NextBrain", r"\bnextbrain\b"),
    ("ALZ-NET", r"\balz-net\b"),
]


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    raw_yaml, body = m.group(1), m.group(2)
    try:
        data = yaml.safe_load(raw_yaml)
        if not isinstance(data, dict):
            data = {}
    except Exception:
        # Fallback simple line parser for malformed YAML
        data = {}
        current_list_key = None
        for line in raw_yaml.splitlines():
            if re.match(r"^\s*-\s+", line) and current_list_key:
                val = re.sub(r"^\s*-\s+", "", line).strip().strip('"').strip("'")
                data.setdefault(current_list_key, []).append(val)
            elif ":" in line:
                k, v = line.split(":", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if v == "":
                    data[k] = []
                    current_list_key = k
                else:
                    if v.startswith("[") and v.endswith("]"):
                        data[k] = [x.strip().strip('"').strip("'") for x in v[1:-1].split(",") if x.strip()]
                    elif v.lower() in ("true", "false"):
                        data[k] = v.lower() == "true"
                    else:
                        data[k] = v
                    current_list_key = None
    return data, body


def _as_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, list):
        return ", ".join(str(x) for x in val if x is not None)
    return str(val).strip()


def _as_tags(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, str):
        return [t.strip().lstrip("#") for t in re.split(r"[,\s]+", val) if t.strip()]
    if isinstance(val, list):
        return [str(x).strip().lstrip("#") for x in val if x is not None and str(x).strip()]
    return []


def _extract_sections(body: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    matches = list(re.finditer(r"^##\s+(.+?)\s*$", body, re.M))
    if not matches:
        return sections
    for i, m in enumerate(matches):
        name = m.group(1).strip().lower()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        sections[name] = body[start:end].strip()
    return sections


def _detect_modality(text: str) -> str:
    hits = [label for label, pat in MODALITY_PATTERNS if re.search(pat, text, re.I)]
    return ", ".join(hits[:2]) if hits else ""


def _detect_datasets(text: str) -> list[str]:
    return [label for label, pat in DATASET_PATTERNS if re.search(pat, text, re.I)]


def _extract_claims_list(claims_md: str) -> list[str]:
    if not claims_md:
        return []
    items = []
    for line in claims_md.splitlines():
        s = line.strip()
        if re.match(r"^(\-|\*|\d+\.)\s+", s):
            items.append(re.sub(r"^(\-|\*|\d+\.)\s+", "", s).strip())
    return items[:12]


def _extract_wikilinks(text: str) -> tuple[set[str], set[str]]:
    """Return (entity_slugs, concept_slugs) referenced via [[...]] links."""
    entities: set[str] = set()
    concepts: set[str] = set()
    for m in re.finditer(r"\[\[([^\]]+)\]\]", text):
        raw = m.group(1).split("|")[0].split("#")[0].strip()
        if not raw or raw.startswith("pdfs/") or raw.startswith("Clippings/") or raw.startswith("surveys/") or raw.startswith("by-topic/") or raw.startswith("research-digest"):
            continue
        if raw.startswith("concepts/"):
            concepts.add(raw.split("/", 1)[1].replace(".md", "").strip())
        elif raw.startswith("entities/"):
            entities.add(raw.split("/", 1)[1].replace(".md", "").strip())
        elif "/" not in raw:
            entities.add(raw.replace(".md", "").strip())
    return entities, concepts


def seed_topics_and_plans(conn: sqlite3.Connection) -> tuple[dict[str, int], dict[str, int]]:
    topic_ids: dict[str, int] = {}
    for t in INITIAL_TOPICS:
        conn.execute(
            """
            INSERT INTO topics (slug, name, tier, description, scope_guards, seed_queries_json, color, sort_order, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(slug) DO UPDATE SET
                name=excluded.name, tier=excluded.tier, description=excluded.description,
                scope_guards=excluded.scope_guards, seed_queries_json=excluded.seed_queries_json,
                color=excluded.color, sort_order=excluded.sort_order
            """,
            (
                t["slug"], t["name"], t["tier"], t["description"], t["scope_guards"],
                json.dumps(t["seed_queries"]), t["color"], t["sort_order"],
            ),
        )
        tid = conn.execute("SELECT id FROM topics WHERE slug = ?", (t["slug"],)).fetchone()[0]
        topic_ids[t["slug"]] = tid

    plan_ids: dict[str, int] = {}
    for p in INITIAL_PLANS:
        conn.execute(
            """
            INSERT INTO research_plans (slug, name, description, color, is_active)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(slug) DO UPDATE SET name=excluded.name, description=excluded.description, color=excluded.color
            """,
            (p["slug"], p["name"], p["description"], p["color"]),
        )
        pid = conn.execute("SELECT id FROM research_plans WHERE slug = ?", (p["slug"],)).fetchone()[0]
        plan_ids[p["slug"]] = pid

    conn.commit()
    return topic_ids, plan_ids


def export_yaml_configs(conn: sqlite3.Connection) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    topics = [
        {
            "slug": r["slug"],
            "name": r["name"],
            "tier": r["tier"],
            "is_active": bool(r["is_active"]),
            "color": r["color"],
            "description": r["description"],
            "scope_guards": r["scope_guards"],
            "seed_queries": json.loads(r["seed_queries_json"] or "[]"),
            **({"archived": True} if "is_archived" in r.keys() and r["is_archived"] else {}),
        }
        for r in conn.execute("SELECT * FROM topics ORDER BY sort_order ASC, id ASC").fetchall()
    ]
    (CONFIG_DIR / "topics.yaml").write_text(yaml.safe_dump(topics, sort_keys=False, allow_unicode=True), encoding="utf-8")

    plans = [
        {
            "slug": r["slug"],
            "name": r["name"],
            "is_active": bool(r["is_active"]),
            "color": r["color"],
            "description": r["description"],
        }
        for r in conn.execute("SELECT * FROM research_plans ORDER BY id ASC").fetchall()
    ]
    (CONFIG_DIR / "plans.yaml").write_text(yaml.safe_dump(plans, sort_keys=False, allow_unicode=True), encoding="utf-8")

    sources = [
        {
            "name": r["name"],
            "kind": r["kind"],
            "category": r["category"],
            "url": r["url"],
            "openalex_id": r["openalex_id"],
            "notes": r["notes"],
            "is_active": bool(r["is_active"]),
        }
        for r in conn.execute("SELECT * FROM sources ORDER BY kind, category, name").fetchall()
    ]
    (CONFIG_DIR / "sources.yaml").write_text(yaml.safe_dump(sources, sort_keys=False, allow_unicode=True), encoding="utf-8")


def import_entities(
    conn: sqlite3.Connection,
    vault_dir: Path,
    topic_ids: dict[str, int],
    plan_ids: dict[str, int],
) -> tuple[dict[str, int], list[tuple[int, set[str]]]]:
    entities_dir = vault_dir / "entities"
    files = sorted(entities_dir.glob("*.md"))
    slug_to_id: dict[str, int] = {}
    entity_concept_refs: list[tuple[int, set[str]]] = []

    col_ids = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM collections").fetchall()}

    for f in files:
        if f.name.startswith("."):
            continue
        slug = f.stem
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm, body = parse_frontmatter(raw)
        sections = _extract_sections(body)

        title = _as_str(fm.get("title")) or slug.replace("-", " ").title()
        authors = _as_str(fm.get("authors"))
        venue = _as_str(fm.get("journal") or fm.get("venue"))
        pub_date = _as_str(fm.get("date") or fm.get("year"))
        date_added = _as_str(fm.get("date_added") or fm.get("first_surfaced") or pub_date)
        doi = _as_str(fm.get("doi")).replace("https://doi.org/", "").replace("http://doi.org/", "")
        arxiv_id = _as_str(fm.get("arxiv_id") or fm.get("arxiv"))
        biorxiv_id = _as_str(fm.get("biorxiv_id"))
        pmid = _as_str(fm.get("pmid"))
        pmcid = _as_str(fm.get("pmcid"))
        url = _as_str(fm.get("url") or fm.get("link"))
        code_url = _as_str(fm.get("code"))
        if not code_url:
            gh = re.search(r"https?://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", body)
            if gh:
                code_url = gh.group(0).rstrip(".,);]")
        has_code = 1 if (code_url or re.search(r"\bcode\s+(?:available|released|public)\b", _as_str(fm.get("confidence_reason")) + " " + body[:1500], re.I)) else 0

        # PDF & figures
        pdf_rel = ""
        pdf_fm = _as_str(fm.get("pdf"))
        if pdf_fm:
            m = re.search(r"(pdfs/[^\]\"']+)", pdf_fm)
            pdf_rel = m.group(1) if m else f"pdfs/{slug}.pdf"
        elif (vault_dir / "pdfs" / f"{slug}.pdf").exists():
            pdf_rel = f"pdfs/{slug}.pdf"
        # Verify on disk in old vault
        if pdf_rel and not (vault_dir / pdf_rel).exists():
            if (vault_dir / "pdfs" / f"{slug}.pdf").exists():
                pdf_rel = f"pdfs/{slug}.pdf"
            else:
                pdf_rel = ""

        figs: list[str] = []
        img_dir = vault_dir / "pdfs" / "images" / slug
        if img_dir.is_dir():
            figs = [f"pdfs/images/{slug}/{p.name}" for p in sorted(img_dir.iterdir()) if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]

        tags = _as_tags(fm.get("tags"))
        tags_set = {t.lower() for t in tags}

        is_read = 1 if fm.get("read") is True or str(fm.get("read", "")).lower() == "true" else 0
        is_starred = 1 if "favorite" in tags_set else 0

        deep_read_date = _as_str(fm.get("deep_read_date"))
        deferred_reason = _as_str(fm.get("deferred_reason"))
        if deep_read_date:
            deep_read_status = "complete"
        elif deferred_reason and not pdf_rel:
            deep_read_status = "deferred"
        elif "deep-read" in tags_set:
            deep_read_status = "pending"
        else:
            deep_read_status = "none"

        if "scholar-alert" in tags_set:
            source_channel = "scholar-alert"
        elif "notion-import" in tags_set:
            source_channel = "notion"
        elif "inbox-import" in tags_set:
            source_channel = "inbox"
        else:
            source_channel = "feed"

        is_non_paper = 1 if (not doi and not arxiv_id and any(k in tags_set for k in ("news", "blog", "policy", "funding", "industry"))) else 0

        summary = sections.get("summary") or sections.get("tl;dr") or ""
        if not summary:
            # Take first non-heading paragraph of body
            paras = [p.strip() for p in body.split("\n\n") if p.strip() and not p.strip().startswith("#") and not p.strip().startswith("**")]
            summary = paras[0][:1800] if paras else ""

        claims = _extract_claims_list(sections.get("key claims", ""))
        methods = sections.get("methods", "")
        results = sections.get("results", "")
        limitations = sections.get("limitations") or sections.get("limitations & open questions") or ""
        why_in_vault = sections.get("why it is in the vault") or sections.get("relevance to my research") or ""

        full_text_for_facets = f"{title} {venue} {' '.join(tags)} {summary[:1000]}"
        modality = _detect_modality(full_text_for_facets)
        datasets = _detect_datasets(f"{title} {summary} {methods[:1500]} {' '.join(tags)}")

        confidence = _as_str(fm.get("confidence")).lower()
        if confidence not in ("high", "medium", "low"):
            confidence = ""
        confidence_reason = _as_str(fm.get("confidence_reason"))

        conn.execute(
            """
            INSERT INTO papers (
                slug, title, authors, venue, pub_date, date_added,
                doi, arxiv_id, biorxiv_id, pmid, pmcid, url, code_url, has_code,
                pdf_path, figures_json, confidence, confidence_reason,
                abstract, summary, key_claims_json, methods, results, limitations,
                plan_implication, body_md, modality, datasets_json, tags_json,
                is_read, is_starred, deep_read_status, deep_read_date, deferred_reason,
                source_channel, is_non_paper
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET
                title=excluded.title, authors=excluded.authors, venue=excluded.venue,
                pub_date=excluded.pub_date, date_added=excluded.date_added,
                doi=excluded.doi, arxiv_id=excluded.arxiv_id, url=excluded.url,
                code_url=excluded.code_url, has_code=excluded.has_code,
                pdf_path=excluded.pdf_path, figures_json=excluded.figures_json,
                confidence=excluded.confidence, confidence_reason=excluded.confidence_reason,
                summary=excluded.summary, key_claims_json=excluded.key_claims_json,
                methods=excluded.methods, results=excluded.results, limitations=excluded.limitations,
                plan_implication=excluded.plan_implication, body_md=excluded.body_md,
                modality=excluded.modality, datasets_json=excluded.datasets_json, tags_json=excluded.tags_json,
                is_read=excluded.is_read, is_starred=excluded.is_starred,
                deep_read_status=excluded.deep_read_status, deep_read_date=excluded.deep_read_date,
                deferred_reason=excluded.deferred_reason, source_channel=excluded.source_channel
            """,
            (
                slug, title, authors, venue, pub_date, date_added,
                doi, arxiv_id, biorxiv_id, pmid, pmcid, url, code_url, has_code,
                pdf_rel, json.dumps(figs), confidence, confidence_reason,
                summary if not deep_read_date else "", summary, json.dumps(claims), methods, results, limitations,
                why_in_vault, body, modality, json.dumps(datasets), json.dumps(tags),
                is_read, is_starred, deep_read_status, deep_read_date, deferred_reason,
                source_channel, is_non_paper,
            ),
        )
        pid = conn.execute("SELECT id FROM papers WHERE slug = ?", (slug,)).fetchone()[0]
        slug_to_id[slug] = pid

        # Map thrust & tags → many-to-many general Topics + optional Research Plans
        raw_thrust = _as_str(fm.get("thrust")).lower()
        primary_topic = THRUST_TO_TOPIC.get(raw_thrust)
        assigned_topics: set[str] = set()
        if primary_topic and primary_topic in topic_ids:
            conn.execute(
                "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, 1, 1.0)",
                (pid, topic_ids[primary_topic]),
            )
            assigned_topics.add(primary_topic)

        for tag in tags_set:
            if tag in THRUST_TO_TOPIC:
                tslug = THRUST_TO_TOPIC[tag]
                if tslug in topic_ids and tslug not in assigned_topics:
                    conn.execute(
                        "INSERT OR IGNORE INTO paper_topics (paper_id, topic_id, is_primary, score) VALUES (?, ?, ?, 0.85)",
                        (pid, topic_ids[tslug], 1 if not assigned_topics else 0),
                    )
                    assigned_topics.add(tslug)
            if tag in THRUST_TO_PLAN:
                pslug = THRUST_TO_PLAN[tag]
                if pslug in plan_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO paper_plans (paper_id, plan_id) VALUES (?, ?)",
                        (pid, plan_ids[pslug]),
                    )

        if raw_thrust in THRUST_TO_PLAN:
            pslug = THRUST_TO_PLAN[raw_thrust]
            if pslug in plan_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO paper_plans (paper_id, plan_id) VALUES (?, ?)",
                    (pid, plan_ids[pslug]),
                )

        # Workflow collections
        for col_slug in ("cite-in-grant", "baseline"):
            if col_slug in tags_set and col_slug in col_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO paper_collections (paper_id, collection_id) VALUES (?, ?)",
                    (pid, col_ids[col_slug]),
                )

        _, concept_refs = _extract_wikilinks(body)
        if concept_refs:
            entity_concept_refs.append((pid, concept_refs))

    conn.commit()
    return slug_to_id, entity_concept_refs


def import_concepts(
    conn: sqlite3.Connection,
    vault_dir: Path,
    paper_slug_to_id: dict[str, int],
    entity_concept_refs: list[tuple[int, set[str]]],
) -> dict[str, int]:
    concepts_dir = vault_dir / "concepts"
    files = sorted(concepts_dir.glob("*.md"))
    concept_slug_to_id: dict[str, int] = {}

    for f in files:
        if f.name.startswith("."):
            continue
        slug = f.stem
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm, body = parse_frontmatter(raw)
        sections = _extract_sections(body)
        canonical = _as_str(fm.get("title")) or slug.replace("-", " ").title()
        aliases = _as_tags(fm.get("aliases"))
        overview = sections.get("overview", "")
        if not overview:
            paras = [p.strip() for p in body.split("\n\n") if p.strip() and not p.strip().startswith("#")]
            overview = paras[0][:1500] if paras else ""
        key_papers_md = sections.get("key papers", "")
        open_q = sections.get("open questions", "")
        connections_md = sections.get("connections", "")

        conn.execute(
            """
            INSERT INTO concepts (slug, canonical_name, aliases_json, overview, key_papers_md, open_questions, connections_md, body_md)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET
                canonical_name=excluded.canonical_name, overview=excluded.overview,
                key_papers_md=excluded.key_papers_md, open_questions=excluded.open_questions,
                connections_md=excluded.connections_md, body_md=excluded.body_md
            """,
            (slug, canonical, json.dumps(aliases), overview, key_papers_md, open_q, connections_md, body),
        )
        cid = conn.execute("SELECT id FROM concepts WHERE slug = ?", (slug,)).fetchone()[0]
        concept_slug_to_id[slug] = cid

        # Link papers mentioned in this concept page
        entity_refs, _ = _extract_wikilinks(body)
        for eslug in entity_refs:
            pid = paper_slug_to_id.get(eslug)
            if pid:
                # Try to capture the 1-line note next to [[eslug]]
                note_m = re.search(rf"\[\[{re.escape(eslug)}(?:\|[^\]]+)?\]\]\s*[—–\-:]\s*([^\n]+)", body)
                note = note_m.group(1).strip()[:500] if note_m else ""
                conn.execute(
                    "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id, contribution_note) VALUES (?, ?, ?)",
                    (pid, cid, note),
                )

    # Also wire reverse links from entity pages → concepts
    for pid, cslugs in entity_concept_refs:
        for cslug in cslugs:
            cid = concept_slug_to_id.get(cslug)
            if cid:
                conn.execute(
                    "INSERT OR IGNORE INTO paper_concepts (paper_id, concept_id) VALUES (?, ?)",
                    (pid, cid),
                )

    conn.commit()
    refresh_concept_counts_and_tiers(conn)
    return concept_slug_to_id


def import_digests(conn: sqlite3.Connection, vault_dir: Path, paper_slug_to_id: dict[str, int]) -> int:
    files = sorted(vault_dir.glob("research-digest-*.md"))
    count = 0
    for f in files:
        if f.name.startswith("."):
            continue
        stem = f.stem
        is_read_suffix = stem.endswith("_READ") or stem.endswith("_DONE")
        clean_slug = re.sub(r"_(READ|DONE)$", "", stem)
        m_date = re.search(r"(\d{4}-\d{2}-\d{2})", clean_slug)
        date_str = m_date.group(1) if m_date else ""
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm, body = parse_frontmatter(raw)
        is_read = 1 if (is_read_suffix or fm.get("read") is True or str(fm.get("read", "")).lower() == "true") else 0
        title = _as_str(fm.get("title")) or f"Research Digest — {date_str}"
        covers = _as_str(fm.get("covers"))

        # Counts line (first bold stats line after H1)
        counts_m = re.search(r"^\*\*\d+\s+new[^\n]+", body, re.M)
        counts_line = counts_m.group(0).strip() if counts_m else ""

        # Read-first callout
        rf_m = re.search(r"(> \[!tip\] Read these three first.*?)(?=\n\n(?!>)|\Z)", body, re.S)
        read_first_md = rf_m.group(1).strip() if rf_m else ""

        # Run character blockquote (first blockquote after abstract table or tip that isn't [!tip]/[!abstract])
        rc_blocks = re.findall(r"(?:^> [^\n]+(?:\n>[^\n]*)*)", body, re.M)
        run_character_md = ""
        for blk in rc_blocks:
            if not blk.startswith("> [!tip]") and not blk.startswith("> [!abstract]") and len(blk) > 120:
                run_character_md = blk.strip()
                break

        sections = _extract_sections(body)
        part_b_md = ""
        emerging_md = ""
        cross_run_md = ""
        for k, v in sections.items():
            if "part b" in k or "broader landscape" in k:
                part_b_md = v
            elif "emerging" in k:
                emerging_md = v
            elif "cross-run" in k:
                cross_run_md = v

        # Parse ### paper sections to populate digest_items and enrich papers (lemma, key_takeaway, plan_implication)
        h3_matches = list(re.finditer(r"^###\s+(.+?)\s*$", body, re.M))
        items_data: list[dict[str, Any]] = []
        current_h2 = ""
        h2_positions = [(m.start(), m.group(1).strip()) for m in re.finditer(r"^##\s+(.+?)\s*$", body, re.M)]

        for idx, hm in enumerate(h3_matches):
            pos = hm.start()
            for h2_pos, h2_name in h2_positions:
                if h2_pos < pos:
                    current_h2 = h2_name
                else:
                    break
            if "part b" in current_h2.lower() or "emerging" in current_h2.lower() or "cross-run" in current_h2.lower():
                continue

            heading = hm.group(1).strip()
            end_pos = h3_matches[idx + 1].start() if idx + 1 < len(h3_matches) else len(body)
            # Clip at next ## heading if earlier
            for h2_pos, _ in h2_positions:
                if pos < h2_pos < end_pos:
                    end_pos = h2_pos
                    break
            excerpt = body[hm.end() : end_pos].strip()

            link_m = re.search(r"\[\[([^\|\]]+)(?:\|[^\]]+)?\]\]", heading)
            if not link_m:
                continue
            pslug = link_m.group(1).strip().replace("entities/", "")
            num_m = re.match(r"^(\d+)\s*[·\.\-]", heading)
            item_num = int(num_m.group(1)) if num_m else idx + 1
            starred = 1 if "⭐" in heading else 0
            hl_m = re.search(r"—\s*(.+)$", heading)
            headline = hl_m.group(1).strip() if hl_m else heading

            lemma_m = re.search(r"\*\*Lemma:?\*\*\s*\*?([^\n]+?)\*?\s*$", excerpt, re.M | re.I)
            lemma = lemma_m.group(1).strip().strip("*") if lemma_m else ""

            pi_m = re.search(r"\*\*Program implication\.?\*\*\s*(.+?)(?=\n\n|\Z)", excerpt, re.S | re.I)
            pi_text = pi_m.group(1).strip() if pi_m else ""

            pid = paper_slug_to_id.get(pslug)
            items_data.append(
                {
                    "paper_id": pid,
                    "paper_slug": pslug,
                    "item_number": item_num,
                    "is_starred": starred,
                    "section_name": current_h2,
                    "headline": headline,
                    "carry_for_work": pi_text[:300],
                    "excerpt_md": excerpt,
                }
            )
            # Enrich paper row with digest takeaway/lemma/plan_implication if not already richer
            if pid:
                conn.execute(
                    """
                    UPDATE papers SET
                        key_takeaway = CASE WHEN key_takeaway = '' THEN ? ELSE key_takeaway END,
                        lemma = CASE WHEN lemma = '' THEN ? ELSE lemma END,
                        plan_implication = CASE WHEN length(?) > length(plan_implication) THEN ? ELSE plan_implication END
                    WHERE id = ?
                    """,
                    (headline, lemma, pi_text, pi_text, pid),
                )

        conn.execute(
            """
            INSERT INTO digests (slug, date, title, covers, is_read, counts_line, read_first_md, run_character_md, part_b_md, emerging_md, cross_run_md, body_md, paper_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET
                is_read=MAX(digests.is_read, excluded.is_read),
                body_md=excluded.body_md, paper_count=excluded.paper_count
            """,
            (
                clean_slug, date_str, title, covers, is_read, counts_line,
                read_first_md, run_character_md, part_b_md, emerging_md, cross_run_md,
                body, len(items_data),
            ),
        )
        did = conn.execute("SELECT id FROM digests WHERE slug = ?", (clean_slug,)).fetchone()[0]
        conn.execute("DELETE FROM digest_items WHERE digest_id = ?", (did,))
        for it in items_data:
            conn.execute(
                """
                INSERT INTO digest_items (digest_id, paper_id, paper_slug, item_number, is_starred, section_name, headline, carry_for_work, excerpt_md)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    did, it["paper_id"], it["paper_slug"], it["item_number"], it["is_starred"],
                    it["section_name"], it["headline"], it["carry_for_work"], it["excerpt_md"],
                ),
            )
        count += 1

    conn.commit()
    return count


def import_surveys(conn: sqlite3.Connection, vault_dir: Path, paper_slug_to_id: dict[str, int]) -> int:
    surveys_dir = vault_dir / "surveys"
    if not surveys_dir.is_dir():
        return 0
    count = 0
    for f in sorted(surveys_dir.glob("*.md")):
        if f.name in ("README.md",) or f.name.startswith("."):
            continue
        slug = f.stem
        try:
            raw = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm, body = parse_frontmatter(raw)
        title = _as_str(fm.get("title")) or slug.replace("-", " ").title()
        m_date = re.search(r"(\d{4}-\d{2}-\d{2})", slug)
        date_str = _as_str(fm.get("date")) or (m_date.group(1) if m_date else "")
        method = _as_str(fm.get("survey_method"))
        category = "Spatial Omics" if "spatial-omics" in slug else "Brain Health & Neuroimaging"
        q_m = re.search(r"^>\s*(.+)$", body, re.M)
        question = _as_str(fm.get("question")) or (q_m.group(1).strip() if q_m else "")

        conn.execute(
            """
            INSERT INTO surveys (slug, title, date, question, category, survey_method, body_md)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slug) DO UPDATE SET title=excluded.title, body_md=excluded.body_md
            """,
            (slug, title, date_str, question, category, method, body),
        )
        sid = conn.execute("SELECT id FROM surveys WHERE slug = ?", (slug,)).fetchone()[0]
        entities, _ = _extract_wikilinks(body)
        for eslug in entities:
            pid = paper_slug_to_id.get(eslug)
            if pid:
                conn.execute("INSERT OR IGNORE INTO survey_papers (survey_id, paper_id) VALUES (?, ?)", (sid, pid))
        count += 1
    conn.commit()
    return count


def import_emerging_topics(conn: sqlite3.Connection, vault_dir: Path) -> int:
    et_file = vault_dir / "by-topic" / "emerging-topics.md"
    if not et_file.exists():
        return 0
    raw = et_file.read_text(encoding="utf-8", errors="replace")
    _, body = parse_frontmatter(raw)
    current_date = ""
    count = 0

    blocks = re.split(r"(?m)(?=^##\s+|^###\s+)", body)
    for blk in blocks:
        blk = blk.strip()
        if blk.startswith("## "):
            dm = re.search(r"(\d{4}-\d{2}-\d{2})", blk)
            if dm:
                current_date = dm.group(1)
            if "Candidate:" in blk:
                title = blk.split("Candidate:", 1)[1].splitlines()[0].strip().strip('"')
                summary = "\n".join(blk.splitlines()[1:]).strip()
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70]
                entities, _ = _extract_wikilinks(summary)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO topic_proposals (slug, title, proposed_date, summary, supporting_paper_slugs_json, independent_group_count, status)
                    VALUES (?, ?, ?, ?, ?, ?, 'pending')
                    """,
                    (slug, title, current_date, summary, json.dumps(sorted(entities)), max(1, len(entities))),
                )
                count += 1
        elif blk.startswith("### "):
            lines = blk.splitlines()
            heading = re.sub(r"^###\s+(?:🆕\s*)?", "", lines[0]).strip()
            status = "pending"
            if "✅" in heading:
                status = "approved"
            elif "❌" in heading:
                status = "rejected"
            title = re.sub(r"\*\([^)]*\)\*", "", heading).strip()
            summary = "\n".join(lines[1:]).strip()
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70]
            if not slug:
                continue
            entities, _ = _extract_wikilinks(summary)
            conn.execute(
                """
                INSERT OR IGNORE INTO topic_proposals (slug, title, proposed_date, summary, supporting_paper_slugs_json, independent_group_count, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (slug, title, current_date, summary, json.dumps(sorted(entities)), max(1, len(entities)), status),
            )
            count += 1
    conn.commit()
    return count


def import_sources(conn: sqlite3.Connection, vault_dir: Path) -> int:
    # Pull cached OpenAlex source IDs from scripts/oa_source_sweep.py
    oa_ids: dict[str, str] = {}
    oa_script = vault_dir / "scripts" / "oa_source_sweep.py"
    if oa_script.exists():
        txt = oa_script.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'"([^"]+)":\s*"(S\d+)"', txt):
            oa_ids[m.group(1).lower()] = m.group(2)

    src_file = vault_dir / "config" / "sources.md"
    if not src_file.exists():
        return 0
    raw = src_file.read_text(encoding="utf-8", errors="replace")
    category = ""
    count = 0
    for line in raw.splitlines():
        if line.startswith("## "):
            category = re.sub(r"^##\s+[^\w]*", "", line).strip()
            continue
        m = re.match(r"^\-\s+\*\*([^*]+)\*\*\s*(?:\[([^\]]+)\])?\s*(?:—\s*(.+))?$", line.strip())
        if not m:
            continue
        name = m.group(1).strip()
        kind = (m.group(2) or "source").strip().lower().split("/")[0]
        rest = (m.group(3) or "").strip()
        url_m = re.search(r"(https?://\S+)", rest)
        url = url_m.group(1).rstrip(".,)") if url_m else ""
        notes = rest.replace(url, "").strip(" —-") if url else rest
        oaid = oa_ids.get(name.lower(), "")
        conn.execute(
            """
            INSERT OR IGNORE INTO sources (name, kind, category, url, openalex_id, notes, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (name, kind, category, url, oaid, notes),
        )
        count += 1

    # Also ensure every cached OpenAlex journal from oa_source_sweep.py is in sources
    for jname, sid in oa_ids.items():
        if sid in ("S4306402567", "S3005729997"):
            continue
        existing = conn.execute("SELECT id FROM sources WHERE openalex_id = ? OR LOWER(name) = ?", (sid, jname)).fetchone()
        if existing:
            conn.execute("UPDATE sources SET openalex_id = ? WHERE id = ?", (sid, existing[0]))
        else:
            conn.execute(
                "INSERT OR IGNORE INTO sources (name, kind, category, openalex_id, is_active) VALUES (?, 'journal', 'OpenAlex Cached', ?, 1)",
                (jname.title(), sid),
            )
            count += 1

    conn.commit()
    return count


def copy_pdfs(vault_dir: Path) -> tuple[int, int]:
    src_pdfs = vault_dir / "pdfs"
    if not src_pdfs.is_dir():
        return 0, 0
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    n_pdfs = 0
    for f in src_pdfs.glob("*.pdf"):
        dst = PDF_DIR / f.name
        if not dst.exists() or dst.stat().st_size != f.stat().st_size:
            shutil.copy2(f, dst)
            n_pdfs += 1
    n_imgs = 0
    src_imgs = src_pdfs / "images"
    if src_imgs.is_dir():
        for sub in src_imgs.iterdir():
            if not sub.is_dir():
                continue
            dst_sub = IMAGES_DIR / sub.name
            dst_sub.mkdir(parents=True, exist_ok=True)
            for img in sub.iterdir():
                if img.is_file():
                    dst_img = dst_sub / img.name
                    if not dst_img.exists():
                        shutil.copy2(img, dst_img)
                        n_imgs += 1
    return n_pdfs, n_imgs


def run_migration(vault_dir: Path = OLD_VAULT_DIR, copy_pdf_files: bool = True) -> dict[str, Any]:
    t0 = time.time()
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    print(f"[migrate] Initializing SQLite DB at {DB_PATH} ...")
    conn = init_db(DB_PATH)

    print("[migrate] Seeding general topics & optional research plans ...")
    topic_ids, plan_ids = seed_topics_and_plans(conn)

    print(f"[migrate] Importing entities from {vault_dir / 'entities'} ...")
    paper_slug_to_id, entity_concept_refs = import_entities(conn, vault_dir, topic_ids, plan_ids)
    print(f"  -> {len(paper_slug_to_id)} papers imported")

    print(f"[migrate] Importing concepts from {vault_dir / 'concepts'} ...")
    concept_slug_to_id = import_concepts(conn, vault_dir, paper_slug_to_id, entity_concept_refs)
    tier_counts = dict(conn.execute("SELECT tier, COUNT(*) FROM concepts GROUP BY tier").fetchall())
    print(f"  -> {len(concept_slug_to_id)} concepts imported; tiers={tier_counts}")

    print("[migrate] Importing digests & backfilling takeaways/lemmas ...")
    n_digests = import_digests(conn, vault_dir, paper_slug_to_id)
    print(f"  -> {n_digests} digests imported")

    print("[migrate] Importing surveys ...")
    n_surveys = import_surveys(conn, vault_dir, paper_slug_to_id)
    print(f"  -> {n_surveys} surveys imported")

    print("[migrate] Importing emerging topics & curated sources ...")
    n_proposals = import_emerging_topics(conn, vault_dir)
    n_sources = import_sources(conn, vault_dir)
    export_yaml_configs(conn)
    print(f"  -> {n_proposals} topic proposals, {n_sources} sources")

    n_pdfs, n_imgs = (0, 0)
    if copy_pdf_files:
        print("[migrate] Copying PDFs and extracted figures ...")
        n_pdfs, n_imgs = copy_pdfs(vault_dir)
        print(f"  -> {n_pdfs} PDFs, {n_imgs} figure images copied")

    print("[migrate] Rebuilding FTS5 full-text indexes ...")
    fts_counts = rebuild_all_fts(conn)
    print(f"  -> FTS5 indexed: {fts_counts}")

    print("[migrate] Computing local ONNX embeddings (first run downloads ~67MB model) ...")
    emb_counts = sync_all_embeddings(conn, batch_size=64)
    print(f"  -> Embeddings written: {emb_counts}")

    print("[migrate] Computing concept duplicate merge suggestions ...")
    n_merges = compute_merge_suggestions(conn)
    print(f"  -> {n_merges} merge suggestions queued")

    elapsed = round(time.time() - t0, 1)
    stats = {
        "papers": len(paper_slug_to_id),
        "concepts": len(concept_slug_to_id),
        "concept_tiers": tier_counts,
        "digests": n_digests,
        "surveys": n_surveys,
        "topic_proposals": n_proposals,
        "sources": n_sources,
        "pdfs_copied": n_pdfs,
        "figures_copied": n_imgs,
        "embeddings": emb_counts,
        "merge_suggestions": n_merges,
        "elapsed_sec": elapsed,
    }

    conn.execute(
        """
        INSERT INTO runs (task_name, started_at, finished_at, status, papers_added, summary, details_json)
        VALUES ('vault-migration', ?, ?, 'ok', ?, ?, ?)
        """,
        (
            started,
            time.strftime("%Y-%m-%dT%H:%M:%S"),
            len(paper_slug_to_id),
            f"Migrated {len(paper_slug_to_id)} papers, {len(concept_slug_to_id)} concepts ({tier_counts.get('hub', 0)} hubs), {n_digests} digests, {n_surveys} surveys in {elapsed}s.",
            json.dumps(stats),
        ),
    )
    conn.commit()
    conn.close()
    print(f"[migrate] DONE in {elapsed}s!")
    return stats


if __name__ == "__main__":
    run_migration()
