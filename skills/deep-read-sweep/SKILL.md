---
name: rf-deep-read-sweep
description: Expand up to 10 pending deep-read papers in Commonplace SQLite with full-text reading, figure extraction, and embedding-gated concept updates.
---

# Commonplace — Deep-Read Sweep Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository)
**CLI wrapper:** `<REPO_ROOT>/rf` (or `<REPO_ROOT>/.venv/bin/python -m backend.cli`)
**JSON payload schemas:** See `docs/SCHEMAS.md`.

## Phase 1 — Fetch Prioritized Queue (No Grep!)
```bash
<REPO_ROOT>/rf queue --limit 10
```
SQLite automatically orders: starred first → local PDF ready → high confidence → oldest `date_added`.

## Phase 2 — Parallel Worker Deep-Reads
For each queued paper (launch parallel subagents or process cleanly in batches):

### Step A — Obtain Full Text (in order)
1. **Local PDF:** Check `pdf_path` (`<REPO_ROOT>/pdfs/<slug>.pdf`).
2. **Paperclip CLI (optional):** If installed, run `paperclip lookup doi <DOI>` or `paperclip search "<title>" -n 3` → read sections (`Methods`, `Results`, `Limitations`).
3. **Direct OA / Preprint PDF Download:**
   - arXiv: `curl -fSL -o pdfs/<slug>.pdf "https://arxiv.org/pdf/<arxiv_id>.pdf"`
   - OpenAlex `oa_pdf_url` (if available)
   - Verify file begins with `%PDF` and size > 15 KB.
4. **Defer Rule (research papers only):** If no full text can be obtained by any route, run:
   ```bash
   rf defer-paper --slug <slug> --reason "<brief reason, e.g. Paywalled Nature article; drop PDF in GUI Queue tab>"
   ```
   and stop. Never fabricate a deep-read from an abstract alone. (Non-paper items like blog posts/policy announcements may proceed from web content.)

### Step B — Extract Figures (optional, if PDF present)
If a local PDF exists and `figures` is empty, extract up to 2 key figures using PyMuPDF (`backend.api.helpers.extract_pdf_figures(pdf_path, slug)`). It uses caption-anchored detection (main-text figures by number, then supplementary figures, then tables), writes `pdfs/images/<slug>/key<N>_<label>.png` and returns their paths, or `[]` when no captioned figure is found. Pass `figures: []` to keep the paper's current Key Figures (for example ones the user chose in the reader). Images you embed in `body_md` are never deleted by Commonplace.

### Step C — Concept Resolution (Anti-Synonym Guard!)
For 2–4 major concepts touched by the paper, call:
```bash
rf resolve-concept "<candidate name>" --desc "<1-sentence definition>"
```
- If `decision == "reuse"`: use the returned `matched_concept.canonical_name`.
- If `decision == "review"`: inspect top-3 candidates; prefer reusing an existing hub unless clearly distinct.
- Never mint trivial single-paper paraphrases of existing hubs.
- A concept that does not exist yet **must** carry an `overview` (1–2 sentences defining the concept, not the paper). If the save output lists `concepts_missing_overview`, write one for each (`rf save-concept-overview`).
- (`rf resolve-concepts --file <json>` resolves several candidates in one call.)

### Step D — Save Deep-Reads Atomically (Prefix-Matchable Commands Only!)
Use `write_file` (never `cat << 'EOF'` heredocs) to write `/tmp/rf_dr/dr_<slug>.json` containing:
- `summary`, `key_claims` (list of 3–6 falsifiable claims with bold numbers), `methods`, `results`, `limitations`, `key_takeaway`, `lemma`, `plan_implication` (optional, only if relevant to an active plan in `config/plans.yaml`), `body_md` (full structured 8-section markdown), `pdf_path`, `figures`, and `concepts` (`[{"name": "...", "note": "1-line contribution", "overview": "1-2 sentence definition (required for new concepts)", "append_findings": "one paragraph with the paper's main result for this concept"}]`). A repeat deep read replaces the paper's earlier finding line instead of adding a second one.

Then save all prepared JSONs in **one single direct CLI command** (never wrap in a bash `for` loop, shell variable assignment, or `&&` chain, which breaks scheduled automation command-prefix allowlists):
```bash
<REPO_ROOT>/rf save-deep-reads-dir --dir /tmp/rf_dr
```
*(Or for a single paper: `<REPO_ROOT>/rf save-deep-read --slug <slug> --file /tmp/rf_dr/dr_<slug>.json`.)*
This atomically marks `deep_read_status = 'complete'`, updates FTS5 + local ONNX embeddings, and refreshes concept tiers.

## Phase 2.5 — Topic Primers (up to 2 per run)
Run `<REPO_ROOT>/rf primer-queue --limit 2`. If it lists topics and you have web access, write their primers by following `<REPO_ROOT>/skills/topic-primer/SKILL.md` (research 2–3 vetted sources, then `rf save-primer`). Without web access, leave them queued. Topics created in the app are queued here automatically, so this is how new topics get their primer for free.

## Phase 2.6 — Concept Upkeep (no web needed)
1. Run `<REPO_ROOT>/rf hygiene --if-older-than 7`. It refreshes concept tiers and near-duplicate merge suggestions about once a week (the user reviews merges in **Concepts → Concept Hygiene**; never merge or delete concepts yourself) and skips itself on other days.
2. Run `<REPO_ROOT>/rf concept-queue --limit 5`. It lists concepts whose description is missing or behind: two or more papers added or deep-read since it was written.
3. For each, run `<REPO_ROOT>/rf concept-context --slug <slug>`, follow the rules at the top of its output (80–200 words of prose, a standalone first sentence, revise rather than replace, only the listed papers and findings), write the text to `/tmp/rf_concepts/<slug>.md` with file-write tools, and save it with `<REPO_ROOT>/rf save-concept-overview --slug <slug> --file /tmp/rf_concepts/<slug>.md`. The replaced text is kept; `rf save-concept-overview --slug <slug> --revert` restores it.

## Phase 3 — Log & Backup
1. Run `rf log-run --task deep-read-sweep --status ok --updated N --summary "..."` (mention any primers and concept descriptions written).
2. Run `rf backup`.
3. Return a concise table of completed vs. deferred slugs.
