# Commonplace — Feature Roadmap

Recorded design notes for completed and upcoming phases.

---

## PI & Lab Intelligence (Multi-Phase)

### Phase 1 — Corresponding / Senior PI & Affiliation Signals ✅ *Implemented*
- Preserve last/senior authors in all ingest fetchers (`First, Second, …, Last` instead of truncating `names[:8] + " et al."`).
- Store `senior_author`, `senior_author_role` (`"corresponding"` when verified via OpenAlex `is_corresponding: true`, else `"last"`), and `affiliation` on `papers` and index them in `papers_fts`.
- Render compact, low-clutter PI/Lab bylines on Digest Top Picks, Lead, Notable, Radar, Legacy cards, and `PaperModal`, highlighting tracked researchers subtly while leaving pedigree vs. peer-review judgment strictly to the reader.

### Phase 2 — Per-Topic "Hall of Fame" (Key PIs & Labs), Author Recall & Lab Pivot Radar ✅ *Implemented*
- **Schema:** `researchers` (`openalex_author_id UNIQUE`, `name`, `affiliation`, `h_index`, `works_count`) + `topic_researchers` (`role`, `status: suggested|pinned|muted`, `pi_score`, `field_works`, `field_cites`, `recent_works`, `local_count`, `signature_papers_json`).
- **Embedding-Gated Hybrid Discovery (`backend/ingest/lab_discovery.py`):** Combines local library taste + OpenAlex field citations gated by topic embedding similarity (`>= 0.72` to eliminate off-domain mega-cited drift), cleanly separating **Lab PIs** from **Rising / Key First Authors**.
- **Web GUI (`Topics & Plans → Key Labs`):** Per-topic **Key PIs & Labs** modal with **Auto-Discover Labs** (optional sub-focus query), **Pin / Unpin / Mute / Add by Name or OpenAlex ID**, and inline **Recent Papers** drawer with 1-click import.
- **Buzzword-Proof Recall (`rf sweep --sources journals,topics,arxiv,authors`):** Polls pinned OpenAlex Author IDs directly (senior/corresponding positions only, active-topic envelope `>= 0.68`) so breakthrough papers coining new terminology are never missed.
- **Lab Pivot Radar (`horizon.py` + `rf lab-pivots` + `/api/researchers/pivots`):** Compares each pinned PI's 2024+ baseline centroid against their newest 90-day senior papers, with PoC-validated conference-abstract and active-topic envelope (`>= 0.65`) guards.

### Phase 3 — Lab-Centered Surveys & Rising-PI Alumni Tracking *(Planned)*
- **Lab Trajectory Survey (Surveys tab):** On-demand synthesis of a single PI/Lab's last 2–3 years — unifying thesis, methodological toolbox, recurring blind spots, and open gaps.
- **Competing Schools Survey:** Side-by-side comparison of 2–3 labs within one Topic (assumptions, benchmarks, contradictions, and decisive separating experiments).
- **Rising-PI / Alumni Detector:** Track repeated first authors on Hall-of-Fame PIs' `high`-confidence papers who transition to last/corresponding author at a new institution (countering the h-index pedigree blind spot).

---

## Active To-Do List (User Requests)

### 1. Multi-PDF Management & Native App Plan B ✅ *Implemented*
- `paper_pdfs` table supporting primary PDF (`pdfs/<slug>.pdf`) + multiple labeled supplemental PDFs (`pdfs/attachments/<slug>/`), inline rename, replace in-place, promote to primary, and delete from disk.
- 1-click **Open in App** (native macOS Preview / default PDF app, Plan B) + **Sync Notes** (PyMuPDF extraction of embedded PDF highlights/notes into `papers_fts` + 1-click copy into Personal Notes).

### 2. Primary In-App PDF Viewer — Pre-Built Mozilla PDF.js (`viewer.html`) with In-Place Save ✅ *Implemented*
- Hosts Mozilla's complete pre-built PDF.js viewer (`scripts/install-pdfjs.sh` → `frontend/public/pdfjs/`, cross-browser across Edge, Chrome, Safari, Firefox; built-in Highlight, FreeText Notes, Drawing, Search, Thumbnails, Outline) inside `PdfReaderModal.tsx` with PDF switcher & Night Page toggle.
- Thin save bridge (`frontend/public/pdfjs-bridge.js`) intercepts `Cmd+S` and **Save to Library** → calls `pdfDocument.saveDocument()` → `POST /api/papers/{slug}/pdf` (`replace_pdf_id`, `skip_figures=1`) so annotated PDFs overwrite directly in-place and auto-index all highlights/notes into `papers_fts` (keeping **Native App** as Plan B).

### 3. Zero-Drag Paywalled PDF Capture Browser Plugin ✅ *Implemented*
- Standard Manifest V3 WebExtension in [`extension/`](../extension/) (`manifest.json`, `background.js`, `rf-bridge.js`, `popup.html`, `popup.js`, `README.md`) + [`scripts/build-safari-extension.sh`](../scripts/build-safari-extension.sh) for **Microsoft Edge, Google Chrome, and Apple Safari**.
- **100% backward-compatible:** `useExtensionBridge.ts` stays completely silent when no extension is installed. When installed, **`Open & Catch PDF`** buttons appear progressively in `PaperModal` and `QueueHealthView`.
- **Fail-safe capture + Auto-Match:** Opens the publisher page with institutional SSO/VPN cookies, intercepts downloaded or inline PDFs directly into `POST /api/papers/{slug}/pdf` (canceling/erasing the redundant `~/Downloads` copy *only after* upload returns `200 OK`), and offers a 1-click toolbar popup with `POST /api/pdfs/auto-attach` (Page-1 DOI / arXiv ID / title fuzzy matching) + Quick Inbox clipping.

### 4. Auditable & Editable Settings / Tracked Sources UI ✅ *Implemented*
- Retired redundant legacy `sources` rows (migrated legacy researchers into per-topic **Key Labs** with OpenAlex Author IDs; backfilled verified OpenAlex Source IDs across tracked journals).
- Added a dedicated **Settings & Tracked Sources** view (`SettingsView.tsx` + `/api/sources` CRUD + live `/api/sources/search-openalex`) so users in any academic discipline can search OpenAlex's global journal index, add/pause/edit/delete tracked journals, and keep their gitignored `config/sources.yaml` automatically synchronized.

### 5. New PDF Reader & Direct Browser Import (PaperDesk-Inspired Overhaul) ✅ *Implemented (v1.1.0)*
A clean-room adoption of [`boyden/PaperDesk`](https://github.com/boyden/PaperDesk)'s reader and import ideas (no PaperDesk code is used; audit, design and phase log: [`docs/plans/paperdesk-overhaul.md`](plans/paperdesk-overhaul.md)).
- **New in-app reader:** Mozilla PDF.js with in-place save and a side panel (**Highlights**, **Outline**, **Figures**, **References**, **Ask this paper**), plus resume-where-you-left-off, a selection popover, app-theme appearance and save-conflict detection. The Classic reader was retired on 2026-12-10.
- **Direct browser paper import:** the extension's toolbar popup imports the paper you are viewing (DOI / arXiv / PubMed / bioRxiv / page metadata, or Page 1 of an open PDF tab) with a duplicate check, topic suggestions, optional deep-read queueing and the PDF attached, without going through the Inbox (`/api/ext/v1/resolve`, `resolve-pdf`, `import`). It complements **Open & Catch PDF**, which starts from inside Commonplace.
- **Paper intelligence:** caption-anchored figures and tables with a floating, pinnable figure window; the parsed bibliography with *In Library* badges and 1-click import; **Ask this paper** grounded in the paper's notes and page-tagged full text, with page citations, an LLM provider menu and a `$0` agent handoff.
- **Accurate Key Figures** (fixes the old figure-capture bug, see below), choosable with ★ in the reader's Figures tab.
- **Safety rails:** local-only API guard (Host + Origin + Sec-Fetch-Site), offline pytest suite, and an isolated test server (`scripts/test-server.sh`).

### 6. Import Parity & Library Housekeeping ✅ *Implemented (v1.2.0)*
- **Imports get the Quick Inbox treatment:** papers added from the browser extension, External Search or the reader's references are starred and queued for a deep read by default; a *Deep read queued* banner with a `$0` **Deep-read now** prompt; `./rf queue-imports` for earlier imports.
- **Clickable topics and plans** with a topic filter box, **archive and delete** for papers and topics, **Unfinished Reading** (stale gems) with an OpenAlex **retraction check**, **Metadata Repair** suggestions from Crossref, arXiv and DBLP, and **custom collections**.
- **Research tools:** **Advanced** fielded search (AND / OR / NOT), a **Synthesis packet** for drafting, and **Topic primers** written by the daily agent run or on demand (see the Wishlist items marked *Done (v1.2.0)*).
- **Concept upkeep:** every new paper gets 1–3 concepts and every new concept a description; the daily deep-read sweep rewrites descriptions that fell behind their papers (up to 5 per run, previous text kept); weekly hygiene also flags new concepts that duplicate an existing one; `./rf prune-concepts` for concepts with no papers. Open problems with merging are under *Known Issues* below.

---

### 7. A Paper's Labels on Its Page, and Back ✅ *Implemented (unreleased)*
- See, add and remove a paper's concepts on the paper page; removals stick against agents; **+ Add** suggests concepts from similar papers and searches your concepts (with alias, meaning and description hints) before offering **Create concept**. No automatic linking: suggestions are a shortlist. Design: `docs/plans/paper-concepts.md`.
- Topics and plans get the same controls (open in Library, × with a confirmation, + Add); collections get **Manage** and **hide** on the paper page; a concept can be **hidden** everywhere from its page.
- An app-wide **Back** (header arrow, a paper's Back button and the browser's Back); tabs stay open in the background.

---

## Mid-Term Roadmap — Cross-Domain Generalization

### 8. Domain-Agnostic Source Discovery & AI-Curated Onboarding *(Planned)*
Currently, the default worked example (`config/examples/pathology/`) and `TIER1_PATTERNS` in `backend/ingest/provenance.py` are tuned for biomedical/computational-pathology & ML venues. To make Commonplace effortless out of the box for **mathematics, sociology, biology, physics, economics, law, and humanities**:
- **Embedding-Gated Journal Auto-Discovery (Zero-LLM):** Analogous to Key Labs discovery, add an **Auto-Discover Journals for My Topics** button in Settings that runs OpenAlex `works?search=<topic_query>&group_by=primary_location.source.id` gated by topic embeddings (`>= 0.72`), proposing top field journals with verified OpenAlex IDs, h-index/2yr-mean-citedness, and OA status for 1-click approval.
- **AI-Curated Domain Setup Wizard (`./rf onboard "<your field>"` or agent skill):** Given a 2-sentence description of a researcher's discipline (e.g., *"algebraic geometry and homotopy type theory"* or *"computational sociology and labor economics"*), an AI agent drafts a tailored `config/topics.yaml`, verifies recommended journals against OpenAlex (`sources.yaml`), and generates a domain-appropriate Tier-1 / Tier-2 / Tier-3 venue credibility table in `config/quality-heuristics.md`.
- **Data-Driven Venue Tiering:** Move `TIER1_PATTERNS` / `TIER3_CAUTION_PATTERNS` out of hardcoded Python constants in `backend/ingest/provenance.py` into a user-editable YAML/table (`config/venue-tiers.yaml` or `sources.tier`) so every discipline controls its own credibility baseline without touching Python code.

---

## Wishlist & Future Backlog *(Deferred — Ready When Needed)*

Ideas logged for future iterations, prioritized to preserve Commonplace's calm, local-first design:

### Known Issues *(Open)*
- **Chained concept merges *(Known Issue, logged 2026-12-11; design pending in Antigravity)*:** merge suggestions can form a chain, A → B and B → C (the near-match pass makes these common: each young concept points at its nearest neighbour). Merging B into C first deletes B, and `ON DELETE CASCADE` on `concept_merge_suggestions` silently drops the pending A → B row; a re-scan does not restore it as A → C, because A's similarity to the merged C (0.765 in the case found) can fall below the 0.805 near-match cutoff. A then stays a separate near-duplicate. Merging A into B first works. Related: `merge_concepts` (`backend/db/concepts.py`) also loses its own `merged` row to the same cascade, so there is no merge history; a stale Hygiene list can POST a merge for a concept that is gone (400, no message in `ConceptsView`, and the Merge buttons are not disabled while a merge runs); and `[[concepts/<old-slug>]]` links break after a merge, because `GET /api/concepts/{slug}` matches the current slug only even though the old slug is kept in the target's `aliases_json`. One possible direction, not yet chosen: on merge, re-point the source's pending (and dismissed) suggestions to the target, dropping self-pairs and re-deciding direction by paper count; resolve old slugs through aliases; disable Merge while one runs and show errors.

### Deferred from the PDF Reader & Browser Import Overhaul
The overhaul (Active To-Do §5) shipped in v1.1.0. Left for later, each only if a real need shows up:
- **Streaming Ask answers:** stream LLM tokens into the reader's Ask panel instead of waiting for the full answer.
- ~~**Metadata repair:**~~ **Done (v1.2.0).** **Metadata Repair** in Queue & Health (and `./rf repair-metadata`) suggests title, author, DOI, venue and date fixes from Crossref, arXiv and DBLP (exact DOI match, or title similarity ≥ 0.92); nothing changes until you apply a suggestion.
- **Referer rule for publisher PDFs:** a per-request `declarativeNetRequest` rule (Chromium only) for publishers that refuse PDF fetches without a Referer. Add it if captures start failing with 403.
- **Extension pairing:** a one-time code in Settings that binds the extension to the server with a bearer token. The current Host + Origin checks already block web CSRF, so this matters only if other installed extensions become a concern.
- **Content-Security-Policy header** for the web app (test KaTeX, the PDF.js worker/wasm and Vite chunks first).
- **MCP server:** a read-only wrapper over `./rf` so other agents can query the library.
- **Search inside PDF text:** a separate `pdf_text_fts` table over `pdf_page_text`, kept apart from `papers_fts` ranking.
- **Component-based reader:** rebuild on `pdfjs-dist` components instead of the iframe, only if the iframe blocks something we want (e.g. overlays inside the page layer).

### Discovery & Reading Workflow
- **Paper & Topic Q&A Reading Assist (Hybrid In-App + `$0` Agent Handoff):** *Partly done.* ✅ **Ask this paper** shipped in the reader (v1.1.0): grounded in the paper's notes and page-tagged PDF text, with page citations, a provider menu and a `$0` **Copy** handoff for desktop agents. **Still open:** a 1-click **Ask This Topic** shortcut on Topic cards (reusing the topic-filtered `/api/ask`) with its own `$0` **Copy Topic Context** button, and asking from `PaperModal` without opening the reader.
- ~~**Topic Primers (Source-Grounded Synthesis + Curated Explainers):**~~ **Done (v1.2.0).** A **Primer** page per topic. New topics are queued and the daily deep-read sweep writes up to 2 per run with web research (`skills/topic-primer/SKILL.md`, $0); **Synthesize Now** uses a heavier API model (`gpt-6.x-sol`, else `gemini-x-neon`) with web search and a dead-link check; promoted Emerging Signals keep theirs. *Original request:* Optional gentle onboarding card per Topic (`primer_md`, kept separate from the ONNX topic-matching centroid). Combines a **concise 2-minute written primer grounded in 2–3 vetted sources** (distilling mental models, core trade-offs, and *"why it matters to your work"* from authoritative author/lab blogs, lecture transcripts, and landmark papers — never ungrounded LLM boilerplate) with **3–5 direct links to the best external explainers/videos** for visual depth and **3–5 foundational `[[slug]]` papers in your library**. Carries over automatically when promoting an Emerging Signal Primer.
- ~~**PDF Viewer "Reveal in Finder" & "Save As…" Actions:**~~ **Done (v1.1.0).** **Reveal** and **Save As** (named `FirstAuthor_Year_slug.pdf`) are in the reader's header and on every attachment row in `PaperModal`.
- ~~**Fix Automated PDF Figure Capture *(Known Bug)*:**~~ **Fixed (2026-12-10).** Key figures now come from the reader's caption-anchored figure catalog (`backend/pdf/key_figures.py`): numbered figures first (Figure 1 is usually the overview), then supplementary figures, then tables; thin partial crops and repeated appendix labels are skipped, and raw embedded images are never used. Choose different ones with ★ in the reader's Figures tab; `cli refigure --all [--dry-run]` re-picks older captures and keeps hand-curated sets and reader choices.
- **Citation-Graph Explorer in Paper Detail (`$0` via OpenAlex):** *Partly done.* ✅ **Key References**: the reader's References tab lists the PDF's bibliography, badged *In Library* or importable in 1 click (v1.1.0). **Still open:** **Cited By** (newer follow-ups, replications, critiques) from OpenAlex inside `PaperModal`, with the same *In Library* / **Import** badges, and references for papers without a PDF.
- ~~**Unfinished Reading / "Stale Gems" & Retraction Audit:**~~ **Done (v1.2.0).** **Unfinished Reading** in Queue & Health lists unread finished deep reads and papers starred 60+ days ago (also the **Stale Gems** Library filter), plus an OpenAlex `is_retracted` check of starred, plan-linked and collected papers (`./rf check-retractions`).
- ~~**"Related-Work Brief" Synthesis Export:**~~ **Done (v1.2.0).** **Copy synthesis packet** / **Download packet (.md)** in every Export menu (also topics, surveys and single papers), with your notes and PDF highlights. *Original request:* Alongside `.bib` / `.ris` / `.json`, add a 1-click **"Copy Synthesis Packet"** on any Collection or Research Plan bundling citekeys, takeaways, lemmas, limitations, and synced PDF highlights into one clean Markdown block for manuscript/grant drafting.

### Search, Organization & Customization
- ~~**Traditional Fielded Advanced Search (EndNote-style):**~~ **Done (v1.2.0).** **Advanced** in Search & Library; exports, Ask and the packet follow it. *Original request:* Complement Hybrid/Semantic search with structured field queries (`Author`, `Title`, `Venue`, `Year range`, `DOI / arXiv`, `Dataset`, `Notes/Highlights`, boolean `AND / OR / NOT`) in **Search & Library**.
- ~~**Topic Search Bar:**~~ **Done (v1.2.0).** A **Filter topics & plans…** box in Topics & Plans and in the Library sidebar.
- ~~**Clickable Topics & Plans (Open Their Papers):**~~ **Done (v1.2.0).** Topic and plan names (and their paper counts) open Search & Library filtered to them.
- ~~**Archive / Delete Papers & Topics:**~~ **Done (v1.2.0).** Archive (hide from active views, keep links) and permanent delete with confirmation, for papers and topics.
- ~~**Customizable Workflow Collections / Tags:**~~ **Done (v1.2.0).** Create, rename, recolor and delete collections from **Manage** in the Search & Library sidebar, or **+ New…** on a paper page; the three defaults are only seeded once, so they can be renamed or deleted for good.

### Repo Health & Public Adoption
- **Safe Updater (`scripts/update.sh`) + Smoke Test Suite (`tests/test_smoke.py`):** 1-command safe pull/rebuild/migrate/restart script for external users plus a fast CI smoke test covering schema init, search, citation export, concept bridges, and backup.
- **AI-Assisted Domain Onboarding (`skills/onboard-field/`):** Generate tailored `topics.yaml`, OpenAlex-verified `sources.yaml`, and starter Key Labs for any discipline (see Mid-Term Roadmap §7 above).

---

## Maintenance, Branching & Versioning Policy

Now that **Commonplace** is published publicly (`Shih-Yen/commonplace`), all future development follows these rules:

1. **Trunk + Short Feature Branches (GitHub Flow):**
   - `main` is always runnable and green (typecheck + build + server startup verified). **Never force-push or rewrite history on `main`.**
   - Build new features or multi-step refactors on a short-lived branch (`feat/<name>`, `fix/<name>`), test locally (using `./rf backup` or an isolated port `8766` + temporary `RF_DB_PATH` for risky DB changes), then merge cleanly into `main` and delete the branch.
2. **Semantic Versioning (`vMAJOR.MINOR.PATCH`) via Git Tags & Releases:**
   - `vX.Y.Z` tags on `main` mark stable releases (`PATCH` = bug fixes, `MINOR` = backward-compatible features, `MAJOR` = breaking CLI/API/schema changes; optional `vX.Y.0-beta.1` tags for pre-releases).
   - Keep versions synced in `backend/api/main.py`, `frontend/package.json` and `extension/manifest.json` (currently `1.2.0`), and record each release in [`CHANGELOG.md`](../CHANGELOG.md).
3. **Backward Compatibility & Additive Migrations:**
   - SQLite schema updates in `init_db()` must be additive and idempotent (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ... ADD COLUMN ... DEFAULT ...`) so existing users' `data/research.db` upgrades cleanly on restart.
   - Preserve `./rf` CLI flags and `docs/SCHEMAS.md` JSON contracts for external agent automations, and keep optional integrations (browser extension, Gmail/Notion, LLM keys) gracefully degrading when absent.
   - Keep experimental UI additions opt-in (sub-tab or toggle) while iterating.
