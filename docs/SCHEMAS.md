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
        "note": "Demonstrates constructive unpaired cross-modal alignment via shared neighborhood geometry.",
        "overview": "Required only if the concept is new: a 1-2 sentence definition of the concept (not of the paper)."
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
- **`topics`:** List of active topic slugs from `config/topics.yaml` (first slug is marked `is_primary = 1`). A topic the user removed from this paper is skipped (`paper_topic_removals`, §9).
- **`plans`:** Optional list of active plan slugs from `config/plans.yaml` — populate *only* when a paper genuinely affects a plan. A plan the user removed from this paper is skipped (`paper_plan_removals`).
- **`concepts`:** 1–3 per research paper, as strings or `{ "name", "note", "overview" }` dicts; passed through the embedding-gated concept resolver (`CONCEPT_AUTO_REUSE_THRESHOLD = 0.85`) to prevent synonym duplication. Resolve candidates first with `rf resolve-concepts --file <json>` (a list of names or `{"name", "desc"}`; returns `decision`, `use_name`, `matched` and, for `review`, the top 3 `candidates`). `overview` is required for a concept that does not exist yet; for an existing concept it only fills in an empty description. A concept the user removed from this paper on the paper page is skipped (`paper_concept_removals`; see §9).
- **Output:** `{"added", "updated", "slugs"}`, plus `new_concepts` (`[{"slug", "name", "has_overview", "closest_existing"}]`) when concepts were created and `concepts_missing_overview` (slugs) when any of them got no description. `rf save-deep-read` / `save-deep-reads-dir` report the same keys per paper.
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
    "pdfs/images/shared-geometry-cross-modal-alignment-unpaired-2026/key1_figure_1.png"
  ],
  "body_md": "## Overview\n...\n\n## Method\n...\n\n## Key Results\n...\n\n## Critical Appraisal & Limitations\n...",
  "concepts": [
    {
      "name": "Platonic Representation Hypothesis",
      "note": "Shows alternating Hungarian/Procrustes matching recovers cross-modal alignment without paired data.",
      "overview": "1–2 sentence definition; required if the concept is new.",
      "append_findings": "Optional: this paper's main result for the concept, added as a dated line on the concept page (a repeat deep read replaces it)."
    }
  ]
}
```

### Field Notes
- **`figures`** (the paper page's **Key Figures**): `[]` keeps the current set. A different non-empty list replaces it and clears `papers.key_figures_json`, so the set counts as hand-curated and automatic refreshes (`rf refigure`, attaching a PDF) keep it. To get automatic picks, call `backend.api.helpers.extract_pdf_figures(pdf_path, slug)`, which writes `pdfs/images/<slug>/key<N>_<label>.png` from caption-anchored detection (see §7).
- **Images in `body_md`** are independent of `figures`: embed any file under `pdfs/images/<slug>/`. Commonplace only ever deletes the `key<N>_*.png` files it writes itself.
- **`concepts`:** a concept the user removed from this paper is not re-linked and gets no `append_findings` line (§9).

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
- `POST /api/ext/v1/import` — enforces `request_id` idempotency (`ext_import_requests`), never overwrites already-existing library entries (`status: "existing"`), writes new entries via `upsert_papers_batch` with `source_channel = "browser-import"` (or `"reader-citation"` from the reader's References tab; `is_read = 0`), and returns the upload path for optional PDF attachment (`POST /api/papers/{slug}/pdf` with sanitized `source_url`). Body: `request_id`, `metadata`, `topic_slugs`, `queue_deep_read` (default `false`; the extension sends `true` unless unticked), `star` (default `true`, like Quick Inbox saves), `source_url`, `source_channel`.
- `POST /api/external/import` (External Search) — `{"items": [...], "topic_slug", "queue_deep_read", "star"}`; **Add & Deep-Read** sends both flags `true`, **Add only** sends `false`.

---

## 7. Reader & PDF Analysis API (local web app)

Used by the in-app reader (`frontend/src/components/reader/`). All routes are local-only (same Host/Origin rules as the rest of the API) and none of them sets `is_read`.

**PDF files**
- `POST /api/papers/{slug}/pdf` (multipart): `file`, optional `label`, `replace_pdf_id` (replace that attachment in place), `skip_figures=1` (annotation-only save: keeps the figure/reference caches and Key Figures), `expected_sha256` (returns `409 {"conflict": "modified_on_disk"}` if the file changed since the reader opened it), `source_url`. Attaching or replacing the **primary** PDF without `skip_figures` re-detects figures and re-picks automatic Key Figures.
- `PUT /api/papers/{slug}/pdfs/{pdf_id}/position` — `{"page": 12, "top": 0.4, "sha256": "..."}`; stores the resume point in `paper_pdfs.last_page` / `last_position_json` / `last_opened_at`.
- `POST /api/papers/{slug}/pdfs/{pdf_id}/reveal` — shows the file in Finder (or the OS file manager).
- `GET /api/papers/{slug}/pdfs/{pdf_id}/download` — the file as `FirstAuthor_Year_slug.pdf` (Save As).

**Figures & Key Figures**
- `GET /api/papers/{slug}/pdfs/{pdf_id}/figures[?refresh=1]` — caption-anchored figures and tables (`backend/pdf/figures.py`, cached in `pdf_figures`, crops under `pdfs/images/<slug>/catalog_<pdf_id>/`). Returns `{"pdf_id", "figures": [...], "all_paper_figures": [...], "key_figures": {"source", "items", "max"}}`; each figure has `pdf_id`, `page`, `label`, `kind` (`figure` | `table`), `caption`, `bbox` (PDF points), `image_url`.
- `key_figures.source`: `auto` (picked automatically), `user` (chosen in the reader), `curated` (an older hand-picked set, e.g. from a deep read) or `legacy` (an older automatic capture). `items` are `{"pdf_id", "page", "label"}`.
- `PUT /api/papers/{slug}/key-figures` — `{"items": [{"pdf_id": 215, "page": 3, "label": "Figure 1"}]}` (up to 4, in display order; `400` for a figure not detected in this paper) or `{"auto": true}` to reset to automatic picks. Returns `{"ok", "figures", "key_figures"}`; `figures` is the new `papers.figures_json`.
- Automatic ranking (`backend/pdf/key_figures.py`): main-text `Figure N` by number, then other figures (Supplementary / Extended Data), then tables; the first occurrence of a label wins; crops under 150 × 80 pt are skipped; raw embedded images are never used. `rf refigure --slug <slug> | --all [--dry-run] [--include-curated]` re-runs detection and re-picks automatic sets (reader choices are always kept).

**References & Ask**
- `GET /api/papers/{slug}/pdfs/{pdf_id}/references[?refresh=1]` — parsed bibliography (`backend/pdf/references.py`, cached in `pdf_references`) with `doi` / `arxiv_id` and `paper_id` when the entry is already in the library.
- `POST /api/papers/{slug}/ask` — `{"question", "pdf_id"?, "pages"?: [start, end], "selection"?, "figure"?, "notes_only"?, "provider": "auto", "mode": "auto" | "handoff"}`. Grounds the answer in the paper's notes plus page-tagged PDF text (`pdf_page_text`). Returns `mode` = `answer`, `handoff` (a `$0` prompt to paste into an agent, no LLM call), or `too_long` (with `suggestions`: `notes_only`, `page_range`, `handoff`).
- `GET /api/ask/status?provider=auto` — which LLM providers are configured.
- `GET /api/papers/{slug}/deep-read-prompt` — `{"slug", "prompt"}`: a `$0` prompt asking a desktop agent to deep-read this paper now with `skills/deep-read-sweep/SKILL.md` and save it via `rf save-deep-read` (the **Deep-read now** button).

**Tables added in v1.1.0**

| Table / column | Purpose |
| :--- | :--- |
| `pdf_figures (pdf_id, label, page)` | Caption-anchored figure/table catalog: `kind`, `caption`, `bbox_json`, `image_path`, `rules_version` |
| `pdf_references (pdf_id, idx)` | Parsed bibliography: `label`, `text`, `doi`, `arxiv_id`, `page`, `bbox_json`, `paper_id` (library match) |
| `pdf_page_text (pdf_id, page)` | Per-page text for Ask, keyed by `content_sha256` |
| `ext_import_requests (request_id)` | Idempotency for `/api/ext/v1/import` |
| `paper_pdfs.content_sha256`, `last_page`, `last_position_json`, `last_opened_at`, `source_url` | Save-conflict check, resume point, capture source |
| `papers.key_figures_json` | Where `figures_json` came from: `""` (older set) or `{"source": "auto" \| "user", "items": [...]}` |

## 8. Library Housekeeping API (v1.2.0)

All local-only; none of these sets `is_read`.

**Archive & delete**
- `PATCH /api/papers/{slug}` and `PATCH /api/topics/{slug}` accept `{"is_archived": true|false}`. Archiving a topic also pauses it (`is_active = 0`); unarchiving resumes it.
- `GET /api/papers?archived=hide|only|include` (default `hide`). Archived papers are also left out of Ask, exports, `rf queue`, `/api/queue` and `rf queue-imports`.
- `DELETE /api/papers/{slug}?confirm=<slug>` — permanent: the paper row (topic, plan, concept, collection, survey and PDF links cascade; digest items keep their text), its FTS row and embeddings, then its PDFs, attachments and `pdfs/images/<slug>/`. Returns `{"files_removed": n}`. Without a matching `confirm` it answers `400`.
- `DELETE /api/topics/{slug}?confirm=<slug>` — permanent; papers stay. Returns `{"papers_left_without_topic": n}`. `config/topics.yaml` is re-exported (archived topics are written with `archived: true`, and `rf init` reads that back).

**Stale gems & retractions**
- `GET /api/papers?stale=deep|starred|any` — unread papers whose deep read is done (`deep`), unread papers starred 60+ days ago (`starred`; `papers.starred_at`, or `date_added` for stars from before v1.2.0), or both. `retracted=true` lists papers marked retracted.
- `GET /api/reading/unfinished?limit=8` — `{"deep_read_unread", "starred_unread", "retracted": {"count", "items"}, "retraction_check": {"in_scope", "checked", "last_checked"}}`.
- `POST /api/reading/check-retractions` — `{"scope": "key" | "all", "limit": 400}`. `key` = starred, plan-linked or collected papers with a DOI. Looks them up in OpenAlex in batches of 40, never-checked first; returns `checked`, `not_found`, `failed_batches`, `retracted`, `newly_retracted`.

**Collections**
- `GET /api/collections` — every collection with `paper_count`.
- `POST /api/collections` — `{"name", "color"?: "#rrggbb", "description"?}`. The slug comes from the name (`collection` for a name with no Latin letters; `-2`, `-3` … on a clash). `409` for a name already in use (case-insensitive), `400` for an empty name or a bad color.
- `PATCH /api/collections/{slug}` — `{"name"?, "color"?, "description"?}`. The slug never changes, so filters (`?collection=<slug>`) and exports keep working after a rename.
- `DELETE /api/collections/{slug}?confirm=<slug>` — returns `{"papers_unlinked": n}`; the papers stay in the library.
- The three defaults (`cite-in-grant`, `baseline`, `must-read`) are added once per library (`app_meta.default_collections_seeded`), so a renamed or deleted default stays that way.

**Metadata repair**
- `POST /api/metadata-suggestions/scan` — `{"limit": 10, "slug"?: "..."}`: checks unchecked papers (no identifier first, then missing authors or venue) and stores suggestions. Changes no paper.
- `GET /api/metadata-suggestions?status=pending` — `{"items": [...], "pending", "papers_total", "papers_checked"}`.
- `POST /api/metadata-suggestions/{id}/apply` (`409` if already decided, or if the DOI belongs to another paper) and `POST /api/metadata-suggestions/{id}/dismiss`.

**Advanced search**
- `GET /api/papers?adv=<JSON>` (also `/api/export/citations`, `/api/export/packet` and `filters.adv` in `POST /api/ask`): a list of rows `{"op": "and"|"or"|"not", "field", "value"}`, combined left to right (`NOT` on the first row excludes). Fields: `any`, `title`, `author` (authors + senior author), `affiliation`, `venue`, `year` (`2021`, `2019-2023`, `>=2020`, `<2015`, `2020-`, `-2015`), `abstract`, `deep_read` (summary, claims, methods, results, limitations, takeaway, lemma, plan implication, body), `notes` (your notes + PDF highlight text), `dataset`, `identifier` (DOI, arXiv, bioRxiv, PMID, PMCID, URL; `doi.org/`, `doi:`, `arxiv:` prefixes are ignored). Words in a value are ANDed; `"quoted phrases"` stay whole; matching is case-insensitive substring. Empty rows are ignored. At most 12 rows and 200 characters per value; a bad query answers `400` with a readable `detail`.
- `GET /api/advanced-search/fields` — `{"fields": [{"id", "label"}], "ops", "max_rows"}`.

**Synthesis packet**
- `GET /api/export/packet` — the same selection parameters as `/api/export/citations` (`slug`, `survey`, `q`, `mode` and every Library filter), plus `bibtex=true` (append a BibTeX block) and `download=true` (`Content-Disposition: <stem>-packet.md`). Returns `text/markdown` with `X-Export-Count`. At most 300 papers (oldest first, the BibTeX export's order, so citekeys match); the header says *First 300 of N* when there are more.

**Topic primers**
- `GET /api/topics/{slug}/primer` — `{"status": "none"|"queued"|"ready", "queued", "primer_md", "source": "agent"|"api"|"emerging-signal", "model", "queued_at", "generated_at", "last_error"}`. `status` is `ready` whenever a primer exists, even if a refresh is `queued`.
- `POST /api/topics/{slug}/primer/queue` — queue (or re-queue to refresh) for the daily agent run. `DELETE` the same path cancels.
- `POST /api/topics/{slug}/primer/synthesize` — `{"provider": "auto"}`: one call to a heavier model with web search (OpenAI Responses `web_search`, Gemini `google_search`, Anthropic `web_search`); falls back to no web search (and no external links) if the tool is refused. Model names with `x` resolve to the newest stable match from the provider's model list. External links answering 404/410, unknown hosts and local addresses are unlinked. `400` without a key, `502` when the provider fails (the message is also stored in `last_error`).
- `GET /api/topics/{slug}/primer-prompt` — a `$0` prompt for a desktop agent. `GET /api/primers/status` — the provider and model pattern Synthesize Now would use (no network call).
- `GET /api/topics` adds `primer_status`, `primer_queued`, `primer_generated_at`. `POST /api/topics` queues a primer for the new topic; approving an Emerging Signal with `create_topic` saves its `brief_md` as the primer (`source = emerging-signal`), or queues one when it has none.
- CLI: `rf primer-queue [--limit 2]` (JSON), `rf primer-context --slug S` (instructions + topic + citable `[[slug]]` papers), `rf save-primer --slug S --file F [--source agent] [--model M]` (prints `unlinked_slugs`), `rf queue-primers --slug S | --all-missing`. A primer must be 200–20,000 characters; a leading `# Title` is dropped and `[[slug]]` references to papers not in the library are unlinked.

**Concept upkeep**
- A description (`concepts.overview`) is **due** when it is empty and the concept has papers, or when at least 2 papers were linked or deep-read (distinct papers with a dated finding line) after `overview_updated_at`.
- `rf concept-queue [--limit 5] [--min-new 2]` — `{"total", "missing", "items": [{"slug", "name", "tier", "paper_count", "reason": "missing"|"new_evidence", "new_findings", "new_papers", "written_at"}]}`, missing first, then most new evidence.
- `rf concept-context --slug S` — writing rules, the current description, findings since and before it, up to 20 linked papers (deep-read first) and related concepts with citable `[[paper-slug]]` / `[[concepts/slug|Name]]` links.
- `rf save-concept-overview --slug S --file F` — 60–4,000 characters; a leading title or `## Overview` heading is dropped and unknown links are unlinked (`unlinked_slugs`). Also rewrites the page's `## Overview` section (added if missing; dated finding lines are kept), stores the old text in `overview_prev` and re-embeds the concept. `--revert` swaps the two texts back. `PATCH /api/concepts/{slug}` with `overview` takes the same path.
- `rf hygiene [--if-older-than DAYS]` — refreshes tiers and merge suggestions and logs a `concept-hygiene` run; skipped (`"skipped": true`) when the last run is newer than DAYS. Suggestion reasons: `embedding_similarity` (≥ 0.89), `token_permutation`, `new_concept_near_match` (created in the last 45 days after any vault import, ≤ 1 paper, nearest concept ≥ 0.805; the new concept is the merge source). `POST /api/concepts/hygiene/recompute` runs it too.
- `GET /api/concepts/upkeep` — `{"last_hygiene_run", "descriptions_due", "descriptions_missing", "merge_suggestions_pending", "concepts_without_papers"}`. `GET /api/concepts/{slug}` adds `overview_status` (`due`, `reason`, `written_at`, `new_findings`, `new_papers`, `has_previous`).
- `rf prune-concepts` — dry run: concepts with no papers, each with `overview_chars`, `inbound_links` (pages linking to it), `has_notes`, `suggestion` (`delete` for leftover files and probes or entries with no description, notes or links; else `keep`) and `why`. `--apply --slug S [--slug T]` or `--apply --suggested` deletes; concepts with papers or notes are refused.

**Tables and columns added in v1.2.0**

| Table / column | Purpose |
| :--- | :--- |
| `papers.is_archived`, `topics.is_archived` | Archive flag (hidden from active views, links kept) |
| `papers.starred_at` | When the paper was starred (`''` for older stars) |
| `papers.retraction_status`, `retraction_checked_at` | `''` unchecked or not in OpenAlex, `ok`, `retracted`; time of the last lookup |
| `papers.metadata_checked_at` | Last metadata-repair lookup |
| `app_meta (key)` | One-off app state: `default_collections_seeded`, `concept_overview_baseline` |
| `topic_primers (topic_id)` | `status` (`queued` / `ready`), `primer_md`, `source`, `model`, `queued_at`, `generated_at`, `last_error`; deleted with its topic, not exported to `topics.yaml` |
| `metadata_suggestions (paper_id, field, proposed_value)` | `current_value`, `source` (Crossref / arXiv / DBLP), `basis` (`doi`, `arxiv`, `arxiv-published-doi`, `title`), `similarity`, `note`, `status` (`pending` / `applied` / `dismissed`) |
| `concepts.overview_updated_at`, `overview_paper_count`, `overview_prev` | When the description was last written (existing ones: the concept's creation), the paper count then, and the text it replaced |

---

## 9. Paper Labels API: topics, collections, concepts (v1.3.0)

The paper page's *Topics*, *Collections* and *Concepts* rows. All local-only; none of these sets `is_read`.

- `GET /api/papers/{slug}` — `topics` (primary first) and `plans` carry `description`; each item in `concepts` carries `source`: `agent` (saves, deep reads, the vault import, merges of those) or `user` (added on the paper page), and `description` (the concept's description as plain text: wiki links shown as names, at most 600 characters).

**Topics and plans**
- `POST /api/papers/{slug}/topics` — `{"topic_slug"}`; the paper's first topic becomes primary. `POST /api/papers/{slug}/plans` — `{"plan_slug"}`. Both clear an earlier removal and return `{"ok", "topics", "plans"}`; `404` for an unknown paper, topic or plan.
- `DELETE /api/papers/{slug}/topics/{topic_slug}` and `DELETE /api/papers/{slug}/plans/{plan_slug}` — remove the link and record the removal; a removed primary topic passes to the remaining topic with the highest `score`. `404` when the paper does not have it.
- Agent writes skip removed pairs: `rf upsert-papers` (`topics`, `plans`), the vault import and `POST /api/topics/{slug}/backfill` without `paper_ids` (automatic matches). Backfill with `paper_ids` is a hand pick and links them (clearing the removal).
- `PATCH /api/concepts/{slug}` takes `{"is_hidden": true|false}`. A hidden concept keeps its links and paper count but is left out of paper pages (`concepts` in `GET /api/papers/{slug}`), `concept-options`, `GET /api/concepts` (except `tier=hidden`, which lists only hidden concepts), bridges, related concepts and the description queue (`rf concept-queue`); agent links to it are refused. `GET /api/concepts/{slug}` returns `is_hidden`.
- `PATCH /api/collections/{slug}` takes `{"is_hidden": true|false}`: hidden collections are left out of the paper page's *Collections* row unless the paper is in them. `GET /api/collections` and `GET /api/facets` return `is_hidden`.

**Concepts**
- `GET /api/papers/{slug}/concept-options?q=` — `{"query", "options": [{"slug", "canonical_name", "paper_count", "why", "description", "exact"?}], "create", "already_linked"}`.
  - Empty `q`: up to 5 suggestions, scored by the similarity-weighted share of the paper's 20 nearest papers (stored embeddings; real, unarchived papers that have concepts) carrying each concept; `why` = `in N of 20 similar papers`. Leaves out concepts already on the paper, removed from it, in the Archive tier, or with fewer than 2 papers.
  - Otherwise: up to 8 concepts from the concept search (`search_concepts`: keyword index over names, aliases and descriptions, plus meaning), the concept whose name, slug or alias is exactly `q` first (`exact: true`), none already on the paper and none in the Archive tier except an exact match. `why` is `alias: <alias>`, `similar meaning`, or `""` when the name shows the match. `create` is `q` unless a concept has exactly that name or alias; `already_linked` names such a concept when it is already on the paper, and `hidden` when it is hidden (adding it then returns `400`).
- `POST /api/papers/{slug}/concepts` — `{"concept_slug": "..."}` links an existing concept; `{"name": "..."}` (2–120 characters) links the concept with exactly that name or alias, or creates a minor concept with the name only (no description; it joins `rf concept-queue` as `missing`). The link is `source = 'user'` and clears an earlier removal. Returns `{"ok", "concept_slug", "created", "concepts"}`. `400` without either field or for a bad name, `404` for an unknown paper or concept.
- `DELETE /api/papers/{slug}/concepts/{concept_slug}` — removes the link, records the removal and deletes the paper's dated finding line (`- [[paper-slug]] (YYYY-MM-DD): …`) from the concept's `body_md`. Returns `{"ok", "concepts"}`; `404` when the paper is not linked to that concept. A concept left with no papers drops to the Archive tier; nothing is deleted.

**Tables and columns added in v1.3.0**

| Table / column | Purpose |
| :--- | :--- |
| `paper_concepts.source` | `agent` (default; every link from before v1.3.0) or `user` |
| `paper_concept_removals (paper_id, concept_id)` | Concepts the user removed from a paper, with `removed_at`. Agent links to these are refused (`backend/db/paper_concepts.py` `link_paper_concept`); a user link clears the row. `merge_concepts` moves the source's rows to the target, except for papers linked to the target. |
| `paper_topic_removals (paper_id, topic_id)`, `paper_plan_removals (paper_id, plan_id)` | The same for topics and plans (`backend/db/paper_labels.py` `link_paper_topic`, `link_paper_plan`) |
| `collections.is_hidden` | `1` = not offered on the paper page's *Collections* row (still listed in Search & Library) |
| `concepts.is_hidden` | `1` = hidden by the user everywhere except the Concepts page's *hidden* filter; links kept, agent links refused (`backend/db/paper_concepts.py` `is_hidden`) |
| `paper_ask_exchanges` | Each answered question in the reader's Ask (§10): `question`, `answer`, `meta_json`, `compaction_json`, `is_pinned`, `in_chat`, `is_discarded`, `discarded_at`. Deleted with its paper. |

## 10. Reader Ask: models, Web, follow-ups and history (v1.3.0)

All local routes; the only remote call is the model request of `POST /api/papers/{slug}/ask` when a provider key is set. None sets `is_read`.

- `POST /api/papers/{slug}/ask` also takes `"web": true` (the model may search the web; not Ollama or the handoff), `"history": [{"question", "answer"}]` (the current conversation, oldest first) and `"compaction"` (the state the last answer returned, sent back unchanged). `provider` may name a model, e.g. `openai:gpt-6.2-sol`. The reply adds `web`, `sources` (`[{"url", "title"}]`), `history_used`, `history_dropped`, `compaction`, `compacted` and `exchange`: the answered question as saved (`mode` `synthesized` only).
- `GET /api/papers/{slug}/ask/history` — `{"chat": [...], "pinned": [...], "compaction"}`: the current conversation (oldest first), pinned Q&As from earlier chats (newest first; shown, not sent) and the compaction state the next question sends back. Deletes Q&As discarded more than 2 minutes ago.
- `PATCH /api/papers/{slug}/ask/history/{id}` — `{"pinned"?, "discarded"?}`; returns the history. Unpinning a Q&A outside the conversation discards it. Discarding a Q&A clears any saved compaction state that covered it. Pinned Q&As are indexed with the paper's notes (`papers_fts.user_notes`) and their questions join its embedding text.
- `POST /api/papers/{slug}/ask/new-chat` — discards unpinned Q&As of the conversation and moves pinned ones out of it; returns the history plus `undo: {"cleared", "kept"}`. `POST /api/papers/{slug}/ask/new-chat/undo` with that `undo` restores them unless a question was asked since.
- `GET /api/papers/{slug}` returns `pinned_qa` (newest first).

