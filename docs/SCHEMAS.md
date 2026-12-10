# CLI JSON Payload Schemas (`./rf`)

This document defines the exact JSON contracts accepted by Commonplace's write CLI commands (`backend/ingest/writer.py`). Any AI agent or script producing valid JSON matching these schemas can write atomically to SQLite, update FTS5 full-text indexes, and refresh local ONNX (`BAAI/bge-small-en-v1.5`) embeddings in a single step.

---

## 1. `rf upsert-papers --file /tmp/rf_papers.json`

Accepts either a JSON **array** of paper objects or a single paper object. Deduplicates automatically on `slug`, `doi`, `arxiv_id`, and `pmid`. **Never sets `is_read = 1`.**

```json
[
  {
    "slug": "shared-geometry-cross-modal-alignment-unpaired-2026",
    "title": "Shared Geometry As A Rosetta Stone: Cross-Modal Alignment Without Paired Data",
    "authors": "Dominik Schnaus, Thomas Dages, Daniel Cremers, Xi Wang, Phillip Isola",
    "senior_author": "Phillip Isola",
    "senior_author_role": "last",
    "affiliation": "Massachusetts Institute of Technology",
    "venue": "arXiv",
    "pub_date": "2026-10-07",
    "doi": "",
    "arxiv_id": "2610.09411",
    "biorxiv_id": "",
    "pmid": "",
    "url": "https://arxiv.org/abs/2610.09411",
    "code_url": "https://github.com/example/repo",
    "has_code": true,
    "pdf_path": "",
    "confidence": "high",
    "confidence_reason": "Preprint +3.5: Isola/Cremers labs (h>=25, provenance gate passed), verified code repo, strong cross-domain ablations.",
    "abstract": "Full abstract text...",
    "summary": "Concise 2–3 sentence technical summary.",
    "key_takeaway": "Single decisive takeaway with bolded numbers.",
    "lemma": "Transferable methodological principle that outlives this specific paper.",
    "plan_implication": "",
    "body_md": "Optional fuller markdown notes.",
    "tags": ["representation-alignment", "cross-modal"],
    "topics": ["platonic-representation-hypothesis", "core-ml-foundation-methods"],
    "plans": [],
    "concepts": [
      {
        "name": "Platonic Representation Hypothesis",
        "note": "Demonstrates constructive unpaired cross-modal alignment via shared neighborhood geometry."
      }
    ],
    "source_channel": "feed",
    "is_starred": false,
    "queue_deep_read": false,
    "is_non_paper": false
  }
]
```

### Field Notes
- **Required:** `title`. (`slug` is auto-slugified from `title` if omitted, max 75 chars.)
- **`confidence`:** `"high"` | `"medium"` | `"low"` (scored per [`config/quality-heuristics.md`](../config/quality-heuristics.md)).
- **`confidence_reason`:** Crisp `<= 160` char score/flag explanation shown in the Web GUI's hover/click confidence popover.
- **`topics`:** List of active topic slugs from `config/topics.yaml` (first slug is marked `is_primary = 1`).
- **`plans`:** Optional list of active plan slugs from `config/plans.yaml` — populate *only* when a paper genuinely affects a plan.
- **`concepts`:** List of strings or `{ "name", "note", "overview" }` dicts; passed through the embedding-gated concept resolver (`CONCEPT_AUTO_REUSE_THRESHOLD = 0.85`) to prevent synonym duplication.
- **`source_channel`:** `"feed"` | `"scholar-alert"` | `"linkedin-email"` | `"notion"` | `"inbox"` | `"linkedin"` | `"external-search"` | `"browser-import"`.
- **`queue_deep_read`:** Boolean shorthand for `deep_read_status: "pending"`.

---

## 2. `rf save-digest --file /tmp/rf_digest.json` (Structured Briefing v2)

Upserts a structured editorial digest (`schema_version: 2`), replaces its `digest_items`, syncs `tldr`/`lemma`/`plan_connection` back onto linked `papers`, and optionally upserts `emerging_proposals` into `topic_proposals`.

```json
{
  "schema_version": 2,
  "slug": "research-digest-2026-12-03",
  "date": "2026-12-03",
  "title": "Research Briefing — December 3, 2026",
  "covers": "Dec 1 – Dec 3, 2026",
  "big_picture": [
    {
      "theme": "Concise theme title (plain text, no backticks)",
      "body": "2–3 natural sentences synthesizing the cross-paper pattern with decisive numbers and honest caveats. Never anchor on low-confidence papers or wiki housekeeping."
    },
    {
      "theme": "Idea worth stealing",
      "body": "Optional concrete 2-sentence experiment sitting between two papers in this issue."
    }
  ],
  "spotlights": [
    {
      "track": "peer_reviewed",
      "paper_slug": "example-tier1-paper-slug",
      "label": "FirstAuthor et al. (2026)",
      "venue": "Nature Biomedical Engineering",
      "confidence": "high",
      "finding": "Single concrete quantitative finding.",
      "takeaway": "Why it changes how you think or build."
    },
    {
      "track": "preprint",
      "paper_slug": "example-verified-preprint-slug",
      "label": "FirstAuthor et al. (2026)",
      "venue": "arXiv",
      "confidence": "high",
      "finding": "Single concrete quantitative finding.",
      "takeaway": "Why it is worth watching."
    }
  ],
  "items": [
    {
      "item_number": 1,
      "paper_slug": "example-tier1-paper-slug",
      "tier": "lead",
      "topic_slug": "multimodal-clinical-ai",
      "plan_slug": "",
      "headline": "Short editorial headline capturing the core result",
      "tldr": "1–2 plain sentences stating what they did and what happened.",
      "key_findings": [
        { "label": "Benchmark gain", "detail": "+4.2 AUROC across 3 external hospital cohorts (n=4,120)." },
        { "label": "Ablation", "detail": "Removing uncertainty gating drops OOD specificity by 11.8pp." }
      ],
      "limitation": "Retrospective cohorts only; no prospective clinical reader study.",
      "lemma": "Transferable principle worth remembering next year.",
      "plan_connection": ""
    },
    {
      "item_number": 2,
      "paper_slug": "example-notable-slug",
      "tier": "notable",
      "topic_slug": "core-ml-foundation-methods",
      "headline": "Compact notable headline",
      "tldr": "2–3 sentence 20-second read.",
      "limitation": "Tested only on synthetic shifts.",
      "key_findings": []
    },
    {
      "item_number": 3,
      "paper_slug": "example-radar-slug",
      "tier": "radar",
      "topic_slug": "broader-ai-ml",
      "headline": "One-line radar headline",
      "tldr": "Single-sentence hook."
    }
  ],
  "landscape": [
    {
      "category": "FDA / Policy",
      "title": "Short title of external release, trial, or policy update",
      "url": "https://verified-source-url.example/article",
      "paper_slug": "",
      "summary": "2–3 sentence factual summary.",
      "why_it_matters": "Concrete implication for practitioners or researchers."
    }
  ],
  "emerging_links": [
    {
      "proposal_slug": "slug-matching-topic-proposals",
      "title": "Emerging Topic Title",
      "track": "convergence",
      "note": "1-sentence update on why this cluster just crossed threshold."
    }
  ],
  "emerging_proposals": [
    {
      "title": "Emerging Topic Title",
      "track": "convergence",
      "summary": "2-sentence executive summary.",
      "brief_md": "## The Core Idea\n...\n\n## What Just Changed\n...\n\n## Why It Might Matter to You\n...\n\n## Honest Reasons to Skip or Wait\n...",
      "supporting_papers": ["paper-slug-1", "paper-slug-2"],
      "independent_group_count": 3,
      "status": "pending"
    }
  ],
  "counts_line": "Swept 412 candidates (OpenAlex 240, arXiv 172) -> 298 new -> 50 ranked -> 18 selected.",
  "cross_run_md": "Skipped 2 paywalled items with no abstract. 0 pending concept merges."
}
```

### Field Notes
- **Always run `rf upsert-papers` BEFORE `rf save-digest`** so every `paper_slug` resolves to an existing `paper_id` in SQLite.
- **`spotlights[].track`:** `"peer_reviewed"` (Tier-1 or strong Tier-2 `high`-confidence only; never Tier-3 caution venues) or `"preprint"` (verified `high`/`medium` preprints; never `low` or unverified startups).
- **`items[].tier`:** `"lead"` (auto-starred, 3–5 items) | `"notable"` (6–10 items) | `"radar"` (remaining one-liners).
- **`emerging_proposals[].track`:** `"convergence"` (in-scope multi-group pattern) or `"horizon"` (outside-scope breakout signal).

---

## 3. `rf save-deep-reads-dir --dir /tmp/rf_dr` (or `rf save-deep-read --slug <slug> --file <path>`)

When using `save-deep-reads-dir`, place one JSON file per paper at `/tmp/rf_dr/dr_<slug>.json`. Each file atomically marks `deep_read_status = 'complete'`, updates FTS5 + embeddings, and links concepts through the embedding gate.

```json
{
  "slug": "shared-geometry-cross-modal-alignment-unpaired-2026",
  "summary": "3–5 sentence full-text synthesis covering motivation, core mechanism, and primary empirical result.",
  "key_claims": [
    "Claim 1 with **bolded decisive metrics** and dataset sizes.",
    "Claim 2 highlighting ablation or failure mode.",
    "Claim 3 noting theoretical or computational bound."
  ],
  "methods": "Concise technical summary of architecture, loss, optimization, and evaluation protocol.",
  "results": "Key quantitative comparisons against strongest baselines (with sample sizes / CIs).",
  "limitations": "Honest methodological limits, confounds, and unverified assumptions.",
  "key_takeaway": "One sharp takeaway sentence.",
  "lemma": "Generalizable lesson for future work.",
  "plan_implication": "",
  "pdf_path": "pdfs/shared-geometry-cross-modal-alignment-unpaired-2026.pdf",
  "figures": [
    "pdfs/images/shared-geometry-cross-modal-alignment-unpaired-2026/fig1.png"
  ],
  "body_md": "## Overview\n...\n\n## Method\n...\n\n## Key Results\n...\n\n## Critical Appraisal & Limitations\n...",
  "concepts": [
    {
      "name": "Platonic Representation Hypothesis",
      "note": "Shows alternating Hungarian/Procrustes matching recovers cross-modal alignment without paired data.",
      "overview": "Optional 1–2 sentence definition if creating a brand-new concept.",
      "append_findings": "Optional dated finding paragraph appended to the hub concept page."
    }
  ]
}
```

---

## 4. `rf save-survey --file /tmp/rf_survey.json`

Atomically creates or refreshes a Living Survey, links cited papers (`paper_slugs` plus any `[[slug]]` / `[slug]` tokens found in `body_md`), and updates `surveys_fts` + ONNX embeddings. Existing `user_notes` and `is_pinned` are preserved on refresh unless explicitly passed.

```json
{
  "slug": "optional-existing-slug-to-refresh",
  "title": "Test-Time Calibration & Budgeted Escalation in Computational Pathology",
  "date": "2026-12-08",
  "question": "Which inference-time calibration and routing methods hold up under multi-site WSI shift?",
  "category": "Computational Pathology",
  "survey_method": "hybrid-kb+external",
  "status": "living",
  "is_pinned": false,
  "paper_slugs": [
    "example-paper-slug-1",
    "example-paper-slug-2"
  ],
  "body_md": "## Executive Verdict\n\nSynthesize with clickable [[example-paper-slug-1]] citations..."
}
```

---

## 5. `rf sweep` Output Shortlist (`/tmp/rf_shortlist.json`)

Each candidate in `shortlist[]` includes deterministic provenance fields pre-computed by `backend/ingest/provenance.py` for applying [`config/quality-heuristics.md`](../config/quality-heuristics.md):

- `venue_tier` (`1` = Tier-1 flagship, `2` = Tier-2 peer-reviewed, `3` = Tier-3 caution/red-flag, `0` = preprint/news)
- `source_type` (`"peer_reviewed"` | `"preprint"` | `"caution_venue"` | `"news"`)
- `author_provenance` (`max_h_index`, `max_works_count`, `institutions`, `institution_count`, `senior_author`)
- `code_check` (when a GitHub URL is present: `repo`, `has_code`, `potemkin_warning`, `code_files_sample`, `stars`)
- `topic_scores` & `combined_score` (cosine similarity against active `topics` + starred taste boost − downvote penalty)

---

## 6. Local Extension API (`/api/ext/v1`)

Used optionally by `extension/` to resolve the active browser tab against the library and import directly:

- `POST /api/ext/v1/resolve` — normalizes page/URL identifiers (`doi`, `arxiv_id`, `pmid`, `pmcid`, `biorxiv_id`), checks exact library matches (`exists`) and semantic/title near-duplicates (`possible_duplicate`), resolves metadata via OpenAlex/arXiv, scores confidence, and suggests active topics (`new` | `unresolved`).
- `POST /api/ext/v1/resolve-pdf` — multipart fallback (`file` + `page` JSON) for raw PDF tabs lacking URL identifiers; extracts Page-1 identifiers/title via `backend/ingest/pdf_identify.py` and runs the same resolve pipeline.
- `POST /api/ext/v1/import` — enforces `request_id` idempotency (`ext_import_requests`), never overwrites already-existing library entries (`status: "existing"`), writes new entries via `upsert_papers_batch` with `source_channel = "browser-import"` (`is_read = 0`), and returns the upload path for optional PDF attachment (`POST /api/papers/{slug}/pdf` with sanitized `source_url`).
