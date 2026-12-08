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
