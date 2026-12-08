---
name: rf-write-survey
description: Synthesize or refresh a rigorous, citation-grounded Living Survey by tapping into the curated Commonplace knowledge base (papers, deep-reads, concepts, PDF highlights, existing surveys) plus external literature search, and save atomically via `./rf save-survey`.
---

# Commonplace — On-Demand Living Survey Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository)
**CLI wrapper:** `<REPO_ROOT>/rf` (wraps `.venv/bin/python -m backend.cli`)
**JSON schema reference:** `<REPO_ROOT>/docs/SCHEMAS.md` (§ `save-survey`)

Use this skill whenever the user asks for a deep literature survey, gap analysis, competing-labs comparison, grant background synthesis, or refresh of an existing Living Survey.

---

## Core Design Principles

1. **Curated Knowledge Base First, External Search Second:** The power of Commonplace is its curated corpus — deep-read syntheses, bolded claims, honest limitations, reader `user_notes`, synced PDF highlights, and concept hubs. Always mine the local library thoroughly *before* going to external search.
2. **Same Search & Anti-Slop Rigor as `daily-feed`:** Follow `config/quality-heuristics.md` strictly. Never anchor major conclusions on `low`-confidence or unverified preprints. Separate Tier-1 peer-reviewed consensus from preliminary preprints explicitly.
3. **Every Citation Is Clickable & Exportable:** Cite library papers inline using `[[paper-slug]]` (and list them in `paper_slugs`). `./rf save-survey` automatically links all referenced slugs into `survey_papers` so the **Surveys** tab renders clickable paper cards and 1-click `.bib` / `.ris` / `.json` citation export.
4. **Hard Rule:** NEVER set `is_read = true` when upserting newly discovered external papers.

---

## Procedure

### 1. Orient & Check Existing Surveys
1. Read `config/quality-heuristics.md`, `config/topics.yaml`, and `config/plans.yaml`.
2. Inspect existing surveys so you either **refresh** an existing living survey in place (reusing its `slug`) or cross-link related surveys instead of duplicating:
   ```bash
   ./rf surveys
   # If refreshing an existing survey:
   ./rf surveys --slug <existing-slug>
   ```

### 2. Mine the Curated Knowledge Base Thoroughly
Run 2–4 targeted hybrid searches across different facets of the user's question (methods, benchmarks, failure modes, clinical translation):
```bash
./rf search "<core question>" --mode hybrid --limit 30 --json
./rf search "<core question>" --deep-read complete --limit 20 --json
./rf search "<adjacent method or benchmark>" --mode hybrid --limit 20 --json
```
For the highest-signal retrieved papers (especially starred papers, deep-reads, and papers with PDF highlights or `user_notes`), inspect their full structured fields (`key_claims`, `methods`, `results`, `limitations`, `lemma`, `user_notes`, `body_md`, and synced PDF annotations) via SQLite or `GET http://127.0.0.1:8765/api/papers/<slug>` so your synthesis carries exact sample sizes, metrics, and honest caveats rather than abstract-only summaries.

### 3. Supplement with External Literature (Same Resources as `daily-feed`)
Identify gaps not covered by the local library (very recent preprints/publications, seminal older baselines, or competing labs outside current topics):
- Use web search and/or OpenAlex/arXiv/PubMed lookup (`./rf lookup "<DOI, arXiv ID, or title>"`, or `POST http://127.0.0.1:8765/api/external/search`).
- Apply `config/quality-heuristics.md` to every external candidate (verify venue tier, senior-author provenance, and code claims).
- For any genuinely load-bearing external papers you want cited in the survey, upsert them first via `./rf upsert-papers --file /tmp/rf_survey_new_papers.json` (with `is_read` untouched / `false`) so they receive real `slug`s and appear in the survey's clickable cited-papers list and `.bib`/`.ris` export.

### 4. Draft the Synthesis (Consistent 7-Section Structure)
Write rigorous, publication-grade prose tailored to a NeurIPS / MICCAI / Nature Medicine researcher — concrete numbers bolded, zero filler, explicit distinction between peer-reviewed evidence and preprints:

1. **Executive Verdict (1–2 tight paragraphs):** What is settled, what is overhyped, and the 1–3 highest-leverage takeaways.
2. **Scope, Evidence Base & Confidence Profile:** How many local deep-reads vs. peer-reviewed vs. preprints anchor this review; date window covered.
3. **Landscape & Methodological Taxonomy:** Group approaches cleanly (with a crisp comparison Markdown table: Paper `[[slug]]` | Venue/Year | Modality/Scale | Core Mechanism | Key Numbers | Primary Caveat).
4. **Where the Field Agrees vs. Contradicts:** Explicit contradictions across benchmarks, datasets, or labs, plus recurring methodological failure modes (leakage, site shortcuts, missing external validation, weak baselines).
5. **Key Labs & Competing Schools of Thought *(when applicable)*:** Contrast 2–4 leading research groups' assumptions and toolboxes.
6. **Open Gaps & Decisive Next Experiments:** Concrete, testable research questions or experimental designs that would separate competing claims (connect to active `config/plans.yaml` items *only* if genuinely relevant).
7. **Change Log *(when refreshing an existing living survey)*:** Brief dated bullet list of what changed since the prior version.

### 5. Save Atomically to Commonplace
Write `/tmp/rf_survey.json` using your file-write tool (never a bash heredoc):
```json
{
  "slug": "optional-existing-slug-to-refresh-in-place",
  "title": "Descriptive Survey Title",
  "date": "YYYY-MM-DD",
  "question": "The core research question this survey answers",
  "category": "Topic or Domain Name",
  "survey_method": "hybrid-kb+external",
  "status": "living",
  "paper_slugs": ["slug-1", "slug-2"],
  "body_md": "## Executive Verdict\n\n..."
}
```
Persist atomically and run backup:
```bash
./rf save-survey --file /tmp/rf_survey.json
./rf backup
```
Return a concise 6–10 line summary to the user naming the saved survey `slug`, total linked library papers, any newly added external papers, and top 2–3 takeaways.
