---
name: rf-daily-feed
description: Run the Commonplace periodic discovery & digest curation into local SQLite.
---

# Commonplace — Daily / Periodic Feed Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository; `backend/config.py` resolves paths automatically from repo root, or override via `RF_ROOT_DIR`).
**CLI wrapper:** `<REPO_ROOT>/rf` (wraps `PYTHONPATH=<REPO_ROOT> <REPO_ROOT>/.venv/bin/python -m backend.cli`).
**JSON payload schemas:** See `docs/SCHEMAS.md`.

## Hard Rules
1. **Never set `is_read = true`.** Read state belongs strictly to the user.
2. **General Knowledge Base first; Research Plans optional.** Assign papers to any matching active `topics` (many-to-many). Write a sharp **Key Takeaway** and **Lemma** on every paper; add **Plan Connection** (`plan_implication`) *only* when a paper genuinely affects an active plan in `config/plans.yaml`.
3. **No abstract, no paper.** Skip items where no abstract can be retrieved; note them in `cross_run_md`.
4. **Full depth in SQLite/digest; concise 6–10 line summary in chat.** Bold key numbers; state honest limits in the same breath as findings.

## Procedure

### 1. Read live configuration & existing living surveys
Read `config/topics.yaml`, `config/plans.yaml`, and **`config/quality-heuristics.md`** to load active Topics, scope guards, optional Research Plans, and the quantitative **3-tier venue & preprint confidence rubric**. Optionally run `<REPO_ROOT>/rf surveys` so you know which pinned Living Surveys exist and can note in `big_picture` or `key_takeaway` when a new paper directly updates or contradicts an active survey.

### 2. Run dynamic recall + embedding ranking
```bash
<REPO_ROOT>/rf sweep --sources journals,topics,arxiv,authors --top 50 --out /tmp/rf_shortlist.json
```
This automatically derives `--since` from the latest digest in SQLite (minus 1 day overlap), sweeps all active OpenAlex journals, active topic queries + bioRxiv/medRxiv, arXiv listings, and pinned Hall-of-Fame PIs (`authors`), deduplicates against SQLite, and ranks candidates against live Topic embeddings + starred taste + downvote penalties.

### 3. Broader Landscape (Part B) sweep
Run 3–4 focused `search_web` queries for the window covering:
- Frontier AI/ML releases, benchmarks, policy/regulation
- Major clinical trials & FDA/EMA medical-AI decisions
- Science funding (NIH/NSF) and adjacent-field breakthroughs

### 4. Select & Synthesize — Structured v2 Briefing (Target: ~6–10 min read, ~1,800–2,500 words)
From `/tmp/rf_shortlist.json`, select **10–25 papers** (quality over quantity; never pad) and emit a **structured v2 JSON payload** (`schema_version: 2`) instead of a monolithic Markdown blob.

#### Credibility, Confidence & Anti-Slop Rubric (Apply `config/quality-heuristics.md` BEFORE Ranking)
- Follow **`config/quality-heuristics.md`** strictly using the deterministic `provenance` metadata pre-attached to `/tmp/rf_shortlist.json` (`venue_tier`, `source_type`, `author_provenance` h-index/works/institutions from OpenAlex, and `code_check` GitHub repo verification).
- **3-Tier Venue Rules:**
  - **Tier-1 Flagship Peer-Reviewed** → auto-`high` (downgrade if major red flags).
  - **Tier-2 Solid Peer-Reviewed** → starts at `+1.5`.
  - **Tier-3 Caution / Red-Flag Journals** (*Scientific Reports*, *Cureus*, *Heliyon*, *PLOS ONE*, *MDPI*, *Frontiers*) → starts at **`-1.0` (`low` by default)**, zero peer-review credit, excluded from Peer-Reviewed Top Picks.
  - **Preprints** → start at `0.0` (`-0.5` for Research Square / non-standard servers); require **net score `>= 3.0` AND a Provenance Gate** (tracked author, senior PI `h-index >= 25`, top institution, >=3 institutions, or named top-venue acceptance) for `high`.
- **Potemkin-Code & Anti-Slop Checks:** Empty/README-only GitHub repos advertised as "code released" incur `-1.5`; figure-scraped baselines (`-1`), sweeping universal SOTA claims without peer review (`-1`), and unverified newly founded startups (`-0.5`, blocked from Spotlights).
- **Required `confidence_reason`:** Populate a crisp `<= 160 char` score/flag breakdown on every paper (`rf upsert-papers`) — the GUI renders it in a hover/click popover on the confidence badge.

#### Structured Sections
- **Big Picture (`big_picture`):** 2 short theme blocks + optional 3rd `"Idea worth stealing"` experiment block (`{ "theme": "...", "body": "..." }`, **~150–200 words total**). Write like a sharp lab colleague talking over coffee, following strict anti-AI-prose discipline:
  - **No aphorism openers** (never *"X is not Y, in N unrelated literatures"*). State the concrete scientific pattern directly.
  - **No `#17 / #24` spreadsheet soup** — the reader hasn't scrolled down to the papers yet, so describe the actual findings plainly in 1–2 natural sentences with decisive numbers.
  - **Never anchor a `big_picture` theme on `low`-confidence or unverified startup preprints** — ground themes in peer-reviewed studies and credible `high`/`medium` evidence.
  - **No backticks around paper/model names** in `big_picture` prose (plain text renders cleanly without literal `` ` `` characters).
  - **No wiki housekeeping** (never mention overdue concept pages, candidate counts, or vault bookkeeping in `big_picture`; keep those strictly in `cross_run_md`).
  - **Avoid `not X, but Y` formulas and filler closers**; vary sentence length and keep caveats intact.
  - If two papers suggest a concrete unrun experiment sitting between them, put it in a crisp 2-sentence `"Idea worth stealing"` block.
- **Two-Track Top Picks (`spotlights`):** Emit 3–5 picks tagged with `"track": "peer_reviewed"` (**1–2** Tier-1/strong Tier-2 `high`-confidence papers) and `"track": "preprint"` (**2–3** verified high-impact preprints — never `low` or unverified startups). Each entry: `{ "track": "peer_reviewed"|"preprint", "paper_slug", "label", "venue", "confidence", "finding", "takeaway" }`. Keep Broader Landscape / AI News in its own separate `landscape` section.
- **3-Tier Paper Coverage (`items`):** Assign every item an explicit `tier` (`"lead"` | `"notable"` | `"radar"`) and active `topic_slug` from `config/topics.yaml` (plus optional `plan_slug` + `plan_connection` **only** when it genuinely affects a Research Plan):
  - **Lead (`lead`, 3–5 papers, auto-starred):** Crisp `headline`, plain 1–2 sentence `tldr`, 2–3 structured `key_findings` (`{ "label": "...", "detail": "..." }`, no wall-of-bold), 1 honest `limitation`, and optional `lemma` + `plan_connection`.
  - **Notable (`notable`, 6–10 papers):** Crisp `headline`, 2–3 sentence `tldr`, 1-line `limitation`, optional 1–2 `key_findings` (collapsed by default in the UI).
  - **Radar (`radar`, remaining papers):** Tight 1-line `headline` + 1-sentence `tldr` hook so nothing is missed without adding reading fatigue.
- **Broader Landscape (`landscape`):** 4–6 structured external items (`{ "category", "title", "url", "paper_slug", "summary", "why_it_matters" }`) with verified source URLs.
- **Emerging Signals (`emerging_links` + `emerging_proposals`):**
  - `convergence` (in-scope): 1–2 genuine multi-group patterns (`rf convergence --days 60`) with `track: "convergence"`.
  - `horizon` (outside-scope): Weekly `rf horizon --days 14 --out /tmp/rf_horizon.json` over HF Daily Papers, flagship journals, and tracked-author pivots outside `config/topics.yaml`, with `track: "horizon"`.
  - **Only link active proposals:** Query `topic_proposals WHERE status IN ('pending', 'watch')` before emitting `emerging_links` — never carry forward `rejected` or already-promoted proposals.
  - **Required `brief_md` Primer on every proposal (300–500 words, readable blog-post tone):** Every emitted proposal MUST include a gentle, intuitive `brief_md` primer: (1) `## The Core Idea` (plain intuition + concrete example before jargon), (2) `## What Just Changed` (concrete empirical findings & anchor papers with `[[slug]]` links and verified external URLs), (3) `## Why It Might Matter to You`, and (4) `## Honest Reasons to Skip or Wait`. Link each active signal in `emerging_links` (`{ "proposal_slug", "title", "track", "note" }`) so the digest cards open the Primer Page directly.
- **Run Diagnostics (`counts_line`, `cross_run_md`):** Put sweep counts, duplicates skipped, and concept housekeeping here — the UI tucks them into a collapsed footer drawer out of the reading flow.

### Concepts on every paper
Concepts tie papers together across topics, so every research paper you upsert gets **1–3 concepts**
(non-paper items may skip them). Pick reusable ideas — methods, problems, phenomena — never a label
that only names this paper's system.
1. Write the candidates to `/tmp/rf_concepts.json` as `[{"name": "...", "desc": "1-sentence definition"}]`
   and resolve them all in one call: `<REPO_ROOT>/rf resolve-concepts --file /tmp/rf_concepts.json`.
2. `reuse` → use the returned `use_name`. `review` → reuse the closest candidate unless the paper's idea
   is clearly different. `new_candidate` → keep your name.
3. Give each paper `"concepts": [{"name", "note", "overview"}]`: `note` is one line on what this paper
   adds; `overview` (1–2 sentences defining the concept, not the paper) is **required for any concept
   that does not exist yet**.
4. If the upsert output lists `concepts_missing_overview`, write a short description for each and save it
   with `<REPO_ROOT>/rf save-concept-overview --slug <slug> --file <file>`.

### 5. Persist atomically to SQLite & Backup
1. Write selected papers JSON to `/tmp/rf_papers.json` (schema in `docs/SCHEMAS.md`; concepts as above, on lead, notable and radar papers alike) and run `<REPO_ROOT>/rf upsert-papers --file /tmp/rf_papers.json`.
2. Write digest JSON to `/tmp/rf_digest.json` (v2 schema in `docs/SCHEMAS.md`) and run `<REPO_ROOT>/rf save-digest --file /tmp/rf_digest.json`.
3. Log the run: `<REPO_ROOT>/rf log-run --task daily-feed --status ok --window-start ... --window-end ... --added N --summary "..."`.
4. Run safe backup: `<REPO_ROOT>/rf backup`.

### 6. Chat Summary
Return 6–10 crisp lines: counts + window, top 3 picks (`slug — why it matters`), and any blockers or emerging-topic proposals.
