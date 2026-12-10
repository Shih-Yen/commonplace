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

---

## Mid-Term Roadmap — Cross-Domain Generalization

### 5. Domain-Agnostic Source Discovery & AI-Curated Onboarding *(Planned)*
Currently, the default worked example (`config/examples/pathology/`) and `TIER1_PATTERNS` in `backend/ingest/provenance.py` are tuned for biomedical/computational-pathology & ML venues. To make Commonplace effortless out of the box for **mathematics, sociology, biology, physics, economics, law, and humanities**:
- **Embedding-Gated Journal Auto-Discovery (Zero-LLM):** Analogous to Key Labs discovery, add an **Auto-Discover Journals for My Topics** button in Settings that runs OpenAlex `works?search=<topic_query>&group_by=primary_location.source.id` gated by topic embeddings (`>= 0.72`), proposing top field journals with verified OpenAlex IDs, h-index/2yr-mean-citedness, and OA status for 1-click approval.
- **AI-Curated Domain Setup Wizard (`./rf onboard "<your field>"` or agent skill):** Given a 2-sentence description of a researcher's discipline (e.g., *"algebraic geometry and homotopy type theory"* or *"computational sociology and labor economics"*), an AI agent drafts a tailored `config/topics.yaml`, verifies recommended journals against OpenAlex (`sources.yaml`), and generates a domain-appropriate Tier-1 / Tier-2 / Tier-3 venue credibility table in `config/quality-heuristics.md`.
- **Data-Driven Venue Tiering:** Move `TIER1_PATTERNS` / `TIER3_CAUTION_PATTERNS` out of hardcoded Python constants in `backend/ingest/provenance.py` into a user-editable YAML/table (`config/venue-tiers.yaml` or `sources.tier`) so every discipline controls its own credibility baseline without touching Python code.

---

## Wishlist & Future Backlog *(Deferred — Ready When Needed)*

Ideas logged for future iterations, prioritized to preserve Commonplace's calm, local-first design:

### Major Initiative — AI-Powered PDF Reader & Browser Clipper Overhaul (`boyden/PaperDesk`)
- **Audit & Adopt Capabilities from [`boyden/PaperDesk`](https://github.com/boyden/PaperDesk):** Review architecture, license/attribution, and UX of `boyden/PaperDesk` (a colleague's overlapping research tool with a much more refined, AI-powered PDF viewer and direct browser import).
  - **Primary Goal 1 — Replace PDF Viewer:** Replace Commonplace's current basic `PdfReaderModal` / PDF.js wrapper with PaperDesk's full-featured, AI-powered PDF viewer (preserving Commonplace's in-place PDF save, `paper_pdfs` multi-PDF attachments, FTS5 annotation sync, and Native App Plan B).
  - **Primary Goal 2 — Direct Browser Paper Import:** Upgrade our `extension/` plugin so users can **import a paper directly into the library from any browser tab** (resolving DOI / arXiv / PubMed / page metadata + attaching the PDF in one click, without routing through Inbox or switching to External Search in the app).
  - **Secondary Goal:** Identify any additional complementary workflows from PaperDesk worth borrowing once we inspect the repo in detail.

### Discovery & Reading Workflow
- **Paper & Topic Q&A Reading Assist (Hybrid In-App + `$0` Agent Handoff):** Add a lightweight **"Ask This Paper"** Q&A panel inside `PaperModal` / `PdfReaderModal` grounded in the paper's structured notes + locally extracted full PDF text (via PyMuPDF), plus a 1-click **"Ask This Topic"** shortcut on Topic cards (reusing existing topic-filtered `/api/ask`). Always paired with a `$0` **"Copy Paper/Topic Context for Agent"** button so quick 1–2 turn clarifications run inline via optional API/Ollama while deep multi-turn or repo/equation dives stay in desktop agent chat.
- **Topic Primers (Source-Grounded Synthesis + Curated Explainers):** Optional gentle onboarding card per Topic (`primer_md`, kept separate from the ONNX topic-matching centroid). Combines a **concise 2-minute written primer grounded in 2–3 vetted sources** (distilling mental models, core trade-offs, and *"why it matters to your work"* from authoritative author/lab blogs, lecture transcripts, and landmark papers — never ungrounded LLM boilerplate) with **3–5 direct links to the best external explainers/videos** for visual depth and **3–5 foundational `[[slug]]` papers in your library**. Carries over automatically when promoting an Emerging Signal Primer.
- **PDF Viewer "Reveal in Finder" & "Save As…" Actions:** Add quick **Reveal in Finder** (`open -R` on macOS / file-manager reveal on Linux/Windows) and **Save As / Download** (with clean human-readable filename, e.g. `FirstAuthor_Year_Slug.pdf`) buttons to both `PdfReaderModal` and `PaperModal`'s PDF attachment rows for effortless sharing with colleagues or external LLMs.
- ~~**Fix Automated PDF Figure Capture *(Known Bug)*:**~~ **Fixed (2026-12-10).** Key figures now come from the reader's caption-anchored figure catalog (`backend/pdf/key_figures.py`): numbered figures first (Figure 1 is usually the overview), then supplementary figures, then tables; thin partial crops and repeated appendix labels are skipped, and raw embedded images are never used. Choose different ones with ★ in the reader's Figures tab; `cli refigure --all [--dry-run]` re-picks older captures and keeps hand-curated sets and reader choices.
- **Citation-Graph Explorer in Paper Detail (`$0` via OpenAlex):** Show **Cited By** (newer follow-ups, replications, critiques) and **Key References** inside `PaperModal`, badged `In Library` vs. 1-click **Import**.
- **Unfinished Reading / "Stale Gems" & Retraction Audit:** Surface **completed deep-reads that are still unread**, *"Starred >60 days ago, still unread"*, and an optional OpenAlex/CrossRef `is_retracted` check on starred or grant-cited papers.
- **"Related-Work Brief" Synthesis Export:** Alongside `.bib` / `.ris` / `.json`, add a 1-click **"Copy Synthesis Packet"** on any Collection or Research Plan bundling citekeys, takeaways, lemmas, limitations, and synced PDF highlights into one clean Markdown block for manuscript/grant drafting.

### Search, Organization & Customization
- **Traditional Fielded Advanced Search (EndNote-style):** Complement Hybrid/Semantic search with structured field queries (`Author`, `Title`, `Venue`, `Year range`, `DOI / arXiv`, `Dataset`, `Notes/Highlights`, boolean `AND / OR / NOT`) in **Search & Library**.
- **Topic Search Bar:** Quick filter/search input in **Topics & Plans** (and Library's Topics sidebar) to navigate smoothly as the topic list grows.
- **Archive / Delete Papers & Topics:** Clean archive (soft-hide from active views while preserving history/links) and permanent delete options with confirmation for both papers and topics.
- **Customizable Workflow Collections / Tags *(Needs Design Check)*:** Replace or generalize hardcoded default workflow collections (like `"Cite in Grant"`, which may not fit every researcher) with user-editable, creatable, renamable, and deletable custom collections/tag sets in the UI.

### Repo Health & Public Adoption
- **Safe Updater (`scripts/update.sh`) + Smoke Test Suite (`tests/test_smoke.py`):** 1-command safe pull/rebuild/migrate/restart script for external users plus a fast CI smoke test covering schema init, search, citation export, concept bridges, and backup.
- **AI-Assisted Domain Onboarding (`skills/onboard-field/`):** Generate tailored `topics.yaml`, OpenAlex-verified `sources.yaml`, and starter Key Labs for any discipline (see Mid-Term Roadmap §5 above).

---

## Maintenance, Branching & Versioning Policy

Now that **Commonplace** is published publicly (`Shih-Yen/commonplace`), all future development follows these rules:

1. **Trunk + Short Feature Branches (GitHub Flow):**
   - `main` is always runnable and green (typecheck + build + server startup verified). **Never force-push or rewrite history on `main`.**
   - Build new features or multi-step refactors on a short-lived branch (`feat/<name>`, `fix/<name>`), test locally (using `./rf backup` or an isolated port `8766` + temporary `RF_DB_PATH` for risky DB changes), then merge cleanly into `main` and delete the branch.
2. **Semantic Versioning (`vMAJOR.MINOR.PATCH`) via Git Tags & Releases:**
   - `vX.Y.Z` tags on `main` mark stable releases (`PATCH` = bug fixes, `MINOR` = backward-compatible features, `MAJOR` = breaking CLI/API/schema changes; optional `vX.Y.0-beta.1` tags for pre-releases).
   - Keep versions synced in `backend/api/main.py` and `frontend/package.json`.
3. **Backward Compatibility & Additive Migrations:**
   - SQLite schema updates in `init_db()` must be additive and idempotent (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ... ADD COLUMN ... DEFAULT ...`) so existing users' `data/research.db` upgrades cleanly on restart.
   - Preserve `./rf` CLI flags and `docs/SCHEMAS.md` JSON contracts for external agent automations, and keep optional integrations (browser extension, Gmail/Notion, LLM keys) gracefully degrading when absent.
   - Keep experimental UI additions opt-in (sub-tab or toggle) while iterating.
