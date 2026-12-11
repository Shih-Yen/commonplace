# PaperDesk Overhaul — Integration Design

| | |
|---|---|
| **Status** | Done. Approved (Antigravity review, 2026-12-09) with the tweaks folded in below; Phases 0–4 released as `v1.1.0` (2026-12-10). Of the deferred items, metadata repair shipped in `v1.2.0` (2026-12-11); the rest are in the ROADMAP wishlist. |
| **Branch** | Design: `feat/paperdesk-overhaul` (from `main` @ `be37b76`), merged to `main`. Each phase then gets its own short branch (§5). |
| **Audited** | [`boyden/PaperDesk`](https://github.com/boyden/PaperDesk) @ `e301d84` (2026-11-24), shallow clone, static read only (nothing from it was installed or executed) |
| **Roadmap item** | `docs/ROADMAP.md` → *Active To-Do §5 — New PDF Reader & Direct Browser Import* |
| **Target release** | `v1.1.0` (MINOR: backward-compatible features + additive schema) |

---

## 0. Decisions at a glance

1. **We do not copy PaperDesk code.** The repo has no license (GitHub reports `license: null`; no `LICENSE`/`COPYING`/`NOTICE` at the root or in `app/`; no copyright or SPDX header in any source file; `package.json` says `"private": true`; its README describes the repo as private). With no license, all rights are reserved by default, and Commonplace is MIT and public. Every item marked "adopt" below is a **clean-room re-implementation of behavior**, written from the descriptions in this document (Appendix B). If the author later grants a license for specific files, we can port those directly with attribution (§1.1).
2. **We upgrade our reader's shell and keep our PDF.js viewer.** PaperDesk's reader uses the same engine and the same version as ours (`pdfjs-dist` 6.5.438). It runs with the annotation editor **disabled**, keeps notes in its own DB tables, handles one PDF per paper, and has no native-app path. Adopting it would break in-place annotated saves, FTS5 indexing of embedded annotations, `paper_pdfs` multi-PDF support, and the Native App interop. What makes PaperDesk's reader better is the shell around the canvas: side panels, figures, references, Ask AI and resume position. **Reader v2** rebuilds that shell in Commonplace's React/Tailwind style around our existing same-origin `viewer.html` and an extended save bridge. Annotations embedded in the PDF stay the single source of truth.
3. **Direct browser import is our own design.** PaperDesk's importer only captures PDFs. It never resolves a DOI, arXiv ID or PMID, it is Chrome-only, and it never cancels downloads. We add **Import to Library** to our existing extension:
   - read identifiers from the page;
   - the server checks for duplicates and resolves metadata (`lookup_metadata`);
   - the user sees a preview;
   - the paper is written through `upsert_papers_batch`;
   - the PDF goes through the existing `POST /api/papers/{slug}/pdf`.

   From PaperDesk we take the PDF-fetch hygiene, request-ID idempotency, title-agreement rules and source-URL sanitizing.
4. **Security fix first (an existing bug, which the audit surfaced).** CORS does not block "simple" cross-site requests. Today any website the user visits can blind-POST `multipart/form-data` to `http://127.0.0.1:8765`. For example, it could overwrite a paper's PDF through `replace_pdf_id` (`backend/api/main.py:976`) or push files into `/api/pdfs/auto-attach` (`:1237`). Phase 0 adds a local-only middleware that checks Host, Origin and Sec-Fetch-Site.
5. **All development and testing happens in a separate git worktree on port 8766.** The installed launchd/systemd service (`scripts/install-service.sh`, `KeepAlive`) runs `uvicorn` from the **main checkout** and serves that checkout's `frontend/dist` on every request. So `npm run build` in the main checkout changes the live app instantly. A crash-restart would also load whatever branch is checked out there. See §6.

---

## 1. Audit summary

| | PaperDesk | Commonplace |
|---|---|---|
| Backend | FastAPI, PyMuPDF, httpx; one data directory per app instance (`PAPERDESK_DATA`) | FastAPI, PyMuPDF, SQLite WAL + FTS5, fastembed ONNX |
| Frontend | React 19, plain JSX, plain CSS (~118 KB), Chinese source strings with an English lookup table | React 18, TypeScript, Tailwind, KaTeX |
| PDF engine | `pdfjs-dist` 6.5.438 components (`PDFViewer`, `EventBus`, `PDFLinkService`, `PDFFindController`) | Mozilla pre-built `viewer.html` 6.5.438 in an iframe, plus `pdfjs-bridge.js` |
| Annotations | DB `notes` table with normalized `[x,y,w,h]` rects; the PDF is never written; export produces an annotated **copy** | Written into the PDF by PDF.js `saveDocument()`, saved in place, then extracted with PyMuPDF into `paper_pdfs.annotations_*` and `papers_fts` |
| PDFs per paper | 1 (supplements are download-only blobs) | Many (`paper_pdfs`: Main Paper + labeled supplements) |
| AI | DeepSeek / OpenAI / Claude / Ollama / OpenAI-compatible; keys in plaintext `settings.json`; no key means AI refuses | Optional keys in `.env`; no key means a `$0` handoff prompt (`synthesize_answer_optional`) |
| Extension | "PaperDesk Importer": Chrome ≥120 only, PDF capture only | "PDF Catcher": Edge/Chrome/Safari; armed capture, auto-attach, Quick Inbox |
| Size | ~70k lines and 224 docs (mostly Chinese); an extensive test suite | — |

### 1.1 License & attribution (this decides everything else)

- **Verified:**
  - GitHub API: `visibility: public`, `license: null`.
  - The repo has no project license anywhere and no license or copyright headers in any source file.
  - `app/licenses/` holds only third-party licenses: pdfjs-dist (Apache-2.0), react and react-dom (MIT), katex (MIT), marked, dompurify (MPL-2.0/Apache-2.0), lucide-react (ISC), markdown-it-py, mdurl, latex2mathml.
  - The repo's `.gitignore` and README say a third-party ("ReadPaper") extension kept under `extensions/` is "local reference only, never redistribute". That directory is not in the repo. The audit found **no copied ReadPaper code**, only design ideas that PaperDesk's own docs acknowledge.
- **Consequence:** we may read PaperDesk and learn from its behavior and UX. We may not paste its code, CSS, i18n strings or assets into an MIT repo. Third-party libraries PaperDesk uses come directly from upstream under their own licenses, the same as for any project.
- **Optional, recommended:** ask the PaperDesk author (GitHub `boyden`) whether they would license specific modules (e.g., `app/web/src/viewer/`, `app/backend/analysis/figures.py`, `app/backend/analysis/references.py`) under MIT or Apache-2.0. If they agree, we add `THIRD_PARTY_NOTICES.md` with the license text and attribution, and Phase 3 effort drops. **This plan does not depend on that answer.**
- **Related existing issue (not legal advice):** Commonplace already depends on PyMuPDF (`backend/requirements.txt`: `pymupdf>=1.24.0`), which is AGPL-3.0 or commercial. It is a pip dependency, not vendored. This plan uses more of PyMuPDF but does not change that position. It is worth one line in the README's license section in Phase 4.

### 1.2 Reader findings (PaperDesk paths relative to `app/`)

- **Engine:** official viewer components with the text layer on, `AnnotationMode.ENABLE_FORMS` and **`annotationEditorMode: AnnotationEditorType.DISABLE`** (`web/src/viewer/PdfViewerController.js:41-52`). Annotations someone already made in Preview or Acrobat are drawn but never imported as notes.
- **Annotation model:** `notes(page, kind, quote, rects, color, tags, segments, geometry, …)` with undo history. Export burns notes into a new PDF copy with PyMuPDF (`backend/notes/exports.py:242-331`). **Incompatible** with our model, in which the PDF file is the source of truth.
- **UX worth reproducing:**
  - **Resume position.** A position saved in the last 30 days opens automatically; an older one shows a resume prompt. Positions are saved only after real input (wheel, keys, touch, scrollbar drag), debounced, sent with `keepalive` on close, and rejected if the PDF's SHA changed (`backend/reading/opening_position.py`, `web/src/viewer/ReadingActivity.js`).
  - **Citation popovers.** Clicking an internal link that lands in the bibliography shows a reference card instead of jumping (`web/src/viewer/InternalLinks.js`, `web/src/shared/referenceLinks.js`).
  - **Figure catalog, cross-references, floating window, and pinning.** Open a figure from a catalog thumbnail, by clicking a detected figure region on the page, or by clicking an in-text `Fig./Figure/Table N` reference (opening the Figures tab with a notice if unmatched). The floating window is movable, resizable, and viewport-clamped with wheel/button zoom, pan, maximize, prev/next navigation, **Locate** (jump back to the figure in the PDF), **Ask** about the figure, and keyboard focus restoration on close. Users can also **Pin** one figure to dock at the top of the side panel while continuing to read down the paper.
  - **Accessible side-panel resizer.**
  - **Gray/sepia/dark appearance.**
  - **Text-layer font fix** for Times/LaTeX PDFs.
- **Privacy concern we will NOT copy:** by default, selecting more than ~8 words sends the text to a remote translation endpoint after 400 ms with no click (`web/src/reader/ReaderPage.jsx:166-169`). This conflicts with our calm, explicit-action, `$0` stance.
- **Coupling:** `reader/ReaderPage.jsx` is a 551-line / 71 KB monolith tied to their library, folders, notes, settings, translation and MCP. Even with a license, only `viewer/` (~1.2k lines) would be practical to lift.

### 1.3 Browser importer findings

- **Detection:** passive `webRequest.onHeadersReceived` and `downloads.onCreated` on hosts the user granted per site, plus an on-click "Check this page" (`scripting.executeScript`) that reads `citation_title`/`dc.title`/`og:title`, authors, venue, and `citation_pdf_url`. It reads **no** DOI, arXiv ID or PMID.
- **Fetch hygiene worth adopting:**
  - `credentials: 'include'`;
  - an 80 MB cap enforced while streaming;
  - `%PDF-` must appear in the first 1 KB, aborting early on HTML login pages;
  - 401 ("sign in first") and 403 ("forbidden") get different messages;
  - an optional per-request Referer rule via `declarativeNetRequest` session rules (Chromium-only).
- **Backend:** metadata comes from PyMuPDF parsing of the PDF, cross-checked against the page title. Dedup uses only SHA-256 of the bytes plus an exact normalized title. Ambiguous imports are staged on disk for review. A `request_id` ledger makes resubmission idempotent.
- **Security:**
  - Middleware rejects a foreign `Host` (DNS rebinding) and any foreign `Origin` or `Sec-Fetch-Site: cross-site`, except on the extension API from an extension origin (`backend/app.py:36-55`).
  - The extension pairs with an 8-character one-time code minted in Settings. The server binds the extension's origin and issues a bearer secret.
  - Caveat: its origin regex accepts only `chrome-extension://`, so Safari could never pair.
- **Browsers:** desktop Chrome only by design. Every extension item in its own status table is marked "not tested in a real browser".

### 1.4 Other subsystems

- **Figure extraction:** detects figures from their captions and renders the page region (`backend/analysis/figures.py`, `backend/reading/pdf.py:47-56`). This fixes our known "tiny raster sub-panel" bug in principle, because it renders a region instead of exporting individual image XObjects. Details are in §5 Phase 3a. Their own docs list box accuracy as unverified; they report 94% recall for figure and table *numbers* on a 200-paper sample.
- **References:** offline parsing of the bibliography section (numbered and author-year styles, DOI and arXiv regexes, PDF link annotations), matched to the library by DOI or exact long title.
- **AI plumbing:**
  - full text tagged by page;
  - an offline token estimate with a 90% window fill and an answer reserve;
  - "too long → narrow it" instead of silent truncation;
  - Ollama native `/api/chat` with an explicit `num_ctx`;
  - a minimal SSE/NDJSON stream parser;
  - an error classifier with no automatic retries;
  - a check that flags pages an answer cites but the model never saw;
  - stable-prefix ordering so provider-side caches hit.

  Compaction, per-model capability tables, web search, 14 translation engines and dictionaries are more than we need.
- **MCP server:** 36 tools with request-ID and compare-and-swap writes. Moderate value for us; deferred to the wishlist (§2).
- **Test isolation:**
  - one environment variable selects the data directory;
  - the pytest conftest refuses to run against the real data directory;
  - a socket-level network guard blocks all connections;
  - the providers are mocked with httpx `MockTransport`;
  - `/api/health` reports the data directory and pid, and the launcher refuses to treat a foreign instance as its own.

  We copy these **patterns** (§6).

---

## 2. Adopt / adapt / skip matrix

| # | Capability (PaperDesk) | Decision | Lands in Commonplace as | Phase |
|---|---|---|---|---|
| 1 | Local-only middleware (Host + Origin + Sec-Fetch-Site) | **Adopt (re-implement)** | `backend/api/security.py` | 0 |
| 2 | Isolated test instance, refusal guard, network guard, `/api/health` | **Adopt pattern** | `scripts/test-server.sh`, `tests/conftest.py`, `GET /api/health` | 0 |
| 3 | Architecture test protecting status columns | **Adopt pattern** | `tests/test_invariants.py` (no code path sets `is_read = 1`) | 0 |
| 4 | Reader side panel (outline, notes, figures, references, AI) | **Adapt** | Reader v2 shell around `viewer.html` | 1, 3 |
| 5 | Resume position (30-day rule, save only on real input, SHA guard) | **Adopt behavior** | `paper_pdfs.last_*` columns + `ResumePrompt` | 1 |
| 6 | Optimistic concurrency on PDF writes | **Adopt behavior** | `expected_sha256` on `POST /api/papers/{slug}/pdf` → 409 | 1 |
| 7 | Sepia/gray appearance | **Adapt** | Bridge `RF_SET_APPEARANCE` (normal / night / sepia) | 1 |
| 8 | Annotations stored in DB and exported as a copy | **Skip** | Keep PDF-embedded annotations + FTS5 | — |
| 9 | Swapping the engine to the `pdfjs-dist` component viewer | **Defer** | Optional Phase 5, only if iframe limits block us | 5 |
| 10 | Page reader for `citation_*` meta | **Adapt + extend** (DOI, arXiv, PMID, PMCID, JSON-LD, URL patterns) | `extension/lib/page-reader.js` | 2 |
| 11 | PDF fetch hygiene (stream cap, `%PDF-` within 1 KB, 401/403 messages) | **Adopt** | `extension/lib/fetch-pdf.js` | 2 |
| 12 | `request_id` idempotency ledger | **Adopt** | `ext_import_requests` table | 2 |
| 13 | Title agreement + boilerplate-title rejection | **Adopt** | `backend/ingest/page_meta.py` | 2 |
| 14 | Source-URL sanitizer (drop signed/token query params) | **Adopt** | `backend/ingest/page_meta.py::sanitize_source_url` | 2 |
| 15 | Passive webRequest/downloads auto-detection | **Skip** (armed capture already covers it; broad permissions; no Safari) | — | — |
| 16 | On-disk pending-import staging, 13-state task machine, OffscreenCanvas badge, byte-diff "update check" | **Skip** (preview is synchronous in the popup) | — | — |
| 17 | Per-request Referer rule via declarativeNetRequest | **Defer** (Chromium-only; add if we see publisher 403s) | — | 4+ |
| 18 | Extension pairing (one-time code + origin-bound secret) | **Adapt, optional** (Safari-aware) | `ext_connections` table + Settings "Connect extension" | 4 |
| 19 | Caption-anchored figure detection + region rendering | **Adopt algorithm (clean-room)** | `backend/pdf/figures.py`; `extract_pdf_figures()` keeps its signature | 3 |
| 20 | Bibliography parsing + library matching + citation cards | **Adopt algorithm (clean-room)** | `backend/pdf/references.py`, reader References tab | 3 |
| 21 | Ask-this-paper with page-tagged full text, budget check, page-citation check | **Adapt** (`$0` handoff kept, explicit send only) | `POST /api/papers/{slug}/ask` | 3 |
| 22 | Ollama `num_ctx`; stable-prefix ordering | **Adopt**, plus explicit Anthropic `cache_control` | `synthesize_answer_optional` (additive kwargs) | 3 |
| 23 | Analyzer-source-hash cache key (`rules_version`) | **Adopt** | `pdf_figures.rules_version` | 3 |
| 24 | Streaming answers (provider stream → client polling) | **Defer** | — | 5 |
| 25 | Conversation compaction, per-model capability tables, web search | **Skip** | — | — |
| 26 | Translation engines, auto-translate on select, dictionaries | **Skip** (privacy, `$0`, scope) | — | — |
| 27 | MCP server | **Wishlist** (read-only wrapper over `./rf` if ever built) | `docs/ROADMAP.md` | — |
| 28 | Metadata repair (Crossref/arXiv/DBLP, exact DOI + title similarity ≥ 0.92) | **Wishlist** | `docs/ROADMAP.md` | — |
| 29 | Restore preview / destructive-migration ledger | **Skip** (our migrations are additive-only) | — | — |
| 30 | DOI keywords, reading-time stats, note undo, ReadPaper importer | **Skip** | — | — |
| 31 | Floating figure window (move, resize, zoom/pan, prev/next, Locate, Ask) + docked pinned figure strip | **Adopt behavior** | `reader/FigureViewer.tsx`, `reader/PinnedFigureStrip.tsx` | 3 |
| 32 | In-text figure/table cross-reference click-to-open (PDF link annotations + optional plain-text mention hit-testing without mutating PDF.js text-layer DOM) | **Adopt behavior + extend** | `pdfjs-bridge.js`, `reader/ReaderShell.tsx` | 3 |
| 33 | Manual figure region capture/edit and hiding catalog entries | **Wishlist** | `docs/ROADMAP.md` | — |

---

## 3. Target architecture

### 3.1 Reader v2 (opt-in until Phase 4)

```text
PaperModal ── "Read PDF" ──▶ PdfReaderModal (unchanged props)
                                │ readerVersion pref: 'classic' | 'v2'
                 ┌──────────────┴───────────────┐
        ClassicPdfReader (today's code)     ReaderShell (new)
                                            ┌──────────────────────────────────────────────┐
                                            │ Toolbar: title · PDF switcher · Save (⌘S) ·  │
                                            │ Appearance · Native App · Panel · Close      │
                                            ├───────────────────────────────┬──────────────┤
                                            │ <iframe> /pdfjs/web/viewer.html│ Side panel  │
                                            │  + pdfjs-bridge.js (v2 msgs)   │ Highlights  │
                                            │  - editor ON (highlight, note, │ Outline     │
                                            │    ink) → saveDocument()       │ Figures (P3)│
                                            │  - selection / page / link     │ Refs (P3)   │
                                            │    events → parent             │ Ask (P3)    │
                                            └───────────────────────────────┴──────────────┘
Save path (unchanged): bridge → POST /api/papers/{slug}/pdf (replace_pdf_id, skip_figures=1
  [, expected_sha256]) → overwrite in place → extract_pdf_annotations → paper_pdfs.annotations_* → sync_paper_fts
```

**Bridge protocol v2.** Additive: every existing message (`RF_VIEWER_READY`, `RF_DIRTY_STATE`, `RF_SAVE_START`, `RF_SAVE_RESULT`, `RF_SAVE_PDF`, `RF_SET_NIGHT`) keeps its current meaning, and all messages stay same-origin with origin checks.

| Direction | Message | Payload |
|---|---|---|
| viewer → parent | `RF_VIEWER_READY` (extended) | `{numPages, fingerprint}` (new fields are optional) |
| viewer → parent | `RF_PAGE_CHANGED` | `{page, scale, top}` (throttled; only after real user input, per §2 #5) |
| viewer → parent | `RF_SELECTION` | `{text, page, rect}` with `rect` in iframe client coordinates (null when the selection clears) |
| viewer → parent | `RF_OUTLINE` | `{items: [{title, page, depth}]}` (resolved from `pdfDocument.getOutline()`) |
| viewer → parent | `RF_LINK_CLICK` (Phase 3) | `{page, x, y}`: an internal destination, intercepted in the capture phase |
| parent → viewer | `RF_GOTO` | `{page, top?}` or `{dest}` |
| parent → viewer | `RF_SET_APPEARANCE` | `{mode: 'normal' \| 'night' \| 'sepia'}` (`RF_SET_NIGHT` stays an alias) |
| parent → viewer | `RF_SAVE_PDF` (extended) | `{expectedSha256?, force?}` |

Before the viewer initializes, the bridge sets PDF.js `AppOptions` from the `webviewerloaded` hook:
- `enableHighlightFloatingButton: true` (verified to exist in our installed 6.5.438 `viewer.mjs`), so selecting text offers a one-click Highlight;
- disable PDF.js's own local view-history restore, so it cannot compete with server-side resume. *(Verify the exact option name in 6.5.438 during Phase 1.)*

### 3.2 Direct browser import

```text
Popup "Import to Library" (user click)
  1. scripting.executeScript(page-reader.js) → {ids:{doi,arxiv,pmid,pmcid,biorxiv}, meta:{title,authors,date,venue},
                                                pdf_candidates[], tab_is_pdf, url}
  2. POST /api/ext/v1/resolve ─▶ server: normalize ids → library dedup (doi → arxiv → pmid → title-key → semantic
                                  near-dup via _annotate_library_and_rank) → if new: lookup_metadata(id) [threadpool,
                                  10 s] → else page meta (if title passes boilerplate filter) → assess_paper_confidence
                                  → suggested_topics
                              ◀─ {status:new|exists|possible_duplicate|unresolved, match, metadata, confidence,
                                  suggested_topics, pdf_candidates}
  3. Preview card: title · authors · venue/year · status badge · [Topic ▾] [☐ Queue deep-read] [☑ Attach PDF]
  4. POST /api/ext/v1/import {request_id, metadata, topic_slugs, queue_deep_read, source_url}
       ─▶ ledger replay? → re-check dedup → exists: no upsert (curated fields preserved)
                                             new: upsert_papers_batch(source_channel="browser-import", never is_read)
       ◀─ {status:created|existing|replayed, slug, has_pdf}
  5. (if Attach) fetch-pdf.js with credentials → POST /api/papers/{slug}/pdf (existing endpoint, + source_url)
  6. notify open Commonplace tabs: RF_IMPORT_DONE {slug,title} → Library refreshes; popup offers "Open in Commonplace"
Fallback: status "unresolved" → [Save to Quick Inbox] (existing flow, unchanged)
```

The import works even when the PDF is paywalled: the metadata is imported, and the PDF can be attached later with the existing **Open & Catch PDF**.

---

## 4. Invariants: how each one is preserved and tested

| Invariant | Mechanism | Test / check |
|---|---|---|
| SQLite migrations are strictly additive and idempotent in `init_db()` | Only `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS` and guarded `ALTER TABLE … ADD COLUMN … DEFAULT …`, following the existing pattern (`backend/db/schema.py:410-481`). No drops, renames or rebuilds. **`papers_fts` keeps its columns** (no FTS rebuild migration). | `tests/test_schema.py`: load `tests/fixtures/schema_v1_0_0.sql` (a `.schema` dump of today's DB taken in Phase 0) plus seed rows, run `init_db()` **twice**, and assert the new tables/columns exist, row counts are unchanged and the second run is a no-op. |
| `paper_pdfs` multi-PDF support | Reader v2 keeps the PDF switcher. New per-PDF state is stored as columns on `paper_pdfs` or tables keyed by `pdf_id`. Browser import attaches through the existing upload endpoint, which already handles Main Paper vs Supplement. | Manual checks in §6.4. A pytest case uploads 2 PDFs, then replaces and promotes them. |
| In-place annotated PDF save | Same bridge → `replace_pdf_id` + `skip_figures=1` path. `expected_sha256` is optional; without it, behavior is identical to today. | pytest: replace without `expected_sha256` → 200 (as today); stale SHA → 409. Manual: ⌘S in v2 overwrites the file. |
| FTS5 annotation indexing | Unchanged: `extract_pdf_annotations` → `annotations_text` → `sync_paper_fts`. Its output gains an optional `rect` field per annotation (additive JSON), used by the Highlights panel to jump to the spot. | pytest: upload a fixture PDF containing a highlight, then `search_papers(quote)` hits it. |
| Native App Plan B | The button and the `open-native` / `sync-annotations` endpoints are unchanged. New: if the file changed on disk (e.g., saved in Preview), a v2 save returns 409 and offers **Reload from disk** or **Overwrite**. | Manual: edit in Preview, then save in v2 → conflict prompt; Sync Notes still works. |
| Extension 100% optional and backward-compatible | `useExtensionBridge.ts` stays silent with no extension. The new `RF_IMPORT_DONE` is just one more ignored message type. The new `/api/ext/v1/*` endpoints are only called by the extension. The middleware allows extension origins. The old popup buttons (armed capture, auto-attach, Quick Inbox) keep working against the same endpoints. | Run the v2 reader and the Library on 8766 in a browser profile **without** the extension: no console errors. Load the old 1.0.0 extension against the new server: arming still works. |
| Personal `config/*.yaml`, `.env`, `data/`, `pdfs/` stay gitignored and untouched | Nothing in this plan edits `.gitignore` entries for these or reads/writes them outside the running server's own `ROOT_DIR`. Testing uses a separate worktree whose `data/` and `pdfs/` are its own: a DB snapshot plus **copy-on-write clones**, never symlinks (§6). | `git status` stays clean of these paths. `scripts/test-server.sh` refuses to start against the main checkout's DB. |
| `is_read = 1` is never set programmatically | Browser import goes through `upsert_papers_batch`, which never sets `is_read` (`backend/ingest/writer.py:22-25`). Resume position writes only `paper_pdfs.last_*`. Ask, figures and references are read-only on `papers`. | `tests/test_invariants.py`: (a) a static scan over `backend/**/*.py` fails if any SQL literal writes `is_read` outside an allowlist: the user-driven handlers `update_paper` and `update_digest`, and the one-time legacy importer `backend/migrate/import_vault.py`, which carries over read flags the user already set in their old vault; (b) behavioral: import a paper, save a position, ask a question → `is_read` stays 0. |
| `$0` local-first operation | All new AI is behind the existing `synthesize_answer_optional` with **additive** kwargs. With no keys it returns `mode: "handoff"` and a copyable prompt. Nothing is sent without an explicit click: no auto-translate, no auto-ask. Figures and references are fully offline (PyMuPDF). Browser-import lookups use the same free OpenAlex/arXiv APIs as `rf lookup`. | pytest with no `.env` → `/api/papers/{slug}/ask` returns handoff. A socket guard asserts no outbound connections in the default test run. |
| CLI flags and `docs/SCHEMAS.md` contracts preserved | No existing `./rf` flag or JSON field changes. Additions are listed below. | `tests/test_cli_contract.py` (smoke): `rf --help` subcommands are a superset of v1.0.0's. |

The only contract additions:
- the `source_channel` values `"browser-import"` and `"reader-citation"`;
- an optional `./rf refigure` subcommand;
- `lookup_metadata` also accepting PMID/PMCID.

---

## 5. Phased plan

Each phase is independently shippable, keeps `main` runnable, and lands in a few focused commits. **Decided (review):** merge this design doc to `main` first, then run each phase on its own short branch off `main` (`feat/pd0-safety`, `feat/pd1-reader-shell`, `feat/pd2-browser-import`, `feat/pd3-paper-intel`, `feat/pd4-release`), per the GitHub-flow policy in `docs/ROADMAP.md`. All of them are worked in the `../research-feed-pd` worktree. Reader v2 stays opt-in on `main` until Phase 4, so partial merges never change the default experience.

### Phase 0 — Safety rails and test harness (no user-visible change)

**Goal:** block cross-site writes to the local server; make 8766 testing safe and repeatable; add the first automated tests.

Add:
- `backend/api/security.py`: `local_only` middleware.
  - **All methods:** reject a `Host` header outside `{127.0.0.1, localhost}` (plus optional `RF_ALLOWED_HOSTS`) with 403.
  - **Unsafe methods** (`POST/PUT/PATCH/DELETE`): reject when `Origin` is present and is none of the request's own origin, the dev origins (`http://{localhost,127.0.0.1}:{5173,5174}`) or an extension origin matching `^(chrome-extension|moz-extension|safari-web-extension)://[A-Za-z0-9-]+$`.
  - **Unsafe methods:** reject `Sec-Fetch-Site: cross-site` unless the Origin is an extension origin.
  - Requests without an Origin (curl, the agent automations) pass unchanged.
  - **Response headers:** add `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Use `X-Frame-Options: SAMEORIGIN`, **not** `DENY`, because the reader embeds `viewer.html` in a same-origin iframe.
- `GET /api/health` in `backend/api/main.py`: `{app, version, db_path, root_dir, pid}`.
- `scripts/test-server.sh`: isolated launcher (§6.2).
- `tests/conftest.py`:
  - set `RF_ROOT_DIR` to a temp directory **before** importing `backend`, which puts the DB, `pdfs/`, `config/` and `.env` lookups all in temp;
  - assert `DB_PATH` is not the main checkout's `data/research.db`;
  - stub `embed_single_*` and `lookup_metadata`;
  - install a socket guard that allows only loopback.
- Tests: `tests/test_security.py`, `tests/test_schema.py`, `tests/test_invariants.py`, `tests/test_smoke.py` (init, upload/replace PDF, FTS annotation hit, BibTeX export).
- `tests/fixtures/schema_v1_0_0.sql`: a frozen dump of today's schema, written once by `tests/fixtures/make_fixtures.py`. Test PDFs, including one with a highlight, are generated at runtime with PyMuPDF, so no binary fixtures are committed.
- `backend/requirements-dev.txt` (`pytest`).

Modify:
- `backend/api/main.py`: register `LocalOnlyMiddleware` **before** `CORSMiddleware` in code. Starlette makes the last-added middleware the outermost, so this keeps CORS outermost and the 403s from `local_only` still carry CORS headers for allowed extension origins. Otherwise they would show up as opaque network errors when debugging the extension. Keep `allow_origin_regex` for extensions as is.
- `frontend/vite.config.ts`: proxy target `http://127.0.0.1:${process.env.RF_API_PORT || 8765}` for `/api` and `/pdfs`.
- `extension/manifest.json`: add `http://127.0.0.1:8766/*` and `http://localhost:8766/*` to `host_permissions` and the `content_scripts.matches` (dev/test port).
- `extension/popup.js`: read `rfApiBase` from `storage.local` instead of the hardcoded `API_BASE` (`popup.js:2`); add a small "Server" field, defaulting to `http://127.0.0.1:8765`.
- `extension/background.js`: build the Commonplace-tab URL patterns (`:79`) and the self-exclusion regexes (`:91`, `:313`) from the configured base instead of hardcoding `8765`.
- **Both extension files** validate `rfApiBase` against `^http://(127\.0\.0\.1|localhost):\d+$` and fall back to the default otherwise, so PDF bytes and requests can never be sent off loopback.

**Acceptance:**
- A cross-site `fetch(…, {method:'POST', body: FormData})` from another origin gets 403.
- The app, the PDF.js save bridge, the extension (all three flows) and `./rf` work unchanged.
- `pytest` passes offline.

**Rollback:** revert the commit. Nothing persistent changes.

### Phase 1 — Reader v2 shell (opt-in)

**Goal:** a PaperDesk-class reading layout around our proven save path, with Highlights, Outline, resume position, a selection popover, appearance modes and safe concurrent saves.

Add (frontend, all in `frontend/src/components/reader/`):
- `ReaderShell.tsx`: full-screen layout. Toolbar: PDF switcher, Save, Appearance (Normal / Night / Sepia), Native App, panel toggle, Classic ↔ v2 switch. The panel is resizable, keyboard accessible, double-click resets it, and its width is kept in `localStorage`.
- `useViewerBridge.ts`: typed postMessage RPC (§3.1) with an origin check.
- `HighlightsPanel.tsx`: lists `pdf.annotations` (page, quote, note); click jumps to the page. Includes **Sync Notes** and **Append to Personal Notes**, reusing PaperModal's logic after moving it to `frontend/src/lib/annotations.ts`.
- `OutlinePanel.tsx`: built from `RF_OUTLINE`; needs no backend.
- `SelectionPopover.tsx`, anchored over the iframe:
  - **Copy quote**: copies `"…" (p. N)`;
  - **Add to Personal Notes**: appends via `PATCH /api/papers/{slug}`, explicit click only;
  - **Ask**: disabled until Phase 3.

  Highlighting stays PDF.js's own floating button, so the annotation is written into the PDF.
- `ResumePrompt.tsx`: a position saved in the last 30 days auto-restores; an older one shows "Resume at p. N?".
- `frontend/src/components/ClassicPdfReader.tsx`: today's `PdfReaderModal` body, moved verbatim.

Modify:
- `frontend/src/components/PdfReaderModal.tsx`: becomes a thin switch on the `readerVersion` pref (default `'classic'` until Phase 4), with **identical props**, so `PaperModal.tsx` call sites do not change (`PaperModal.tsx:1098-1104`).
- `frontend/public/pdfjs-bridge.js`: add the v2 messages; existing behavior untouched. Selection and page events go out only after real user input.
- `frontend/src/api.ts` and `frontend/src/types.ts`: `savePdfPosition`; `PaperPdfAttachment` gains `last_page?`, `last_opened_at?`, `content_sha256?`.
- `backend/db/schema.py` `init_db()`: add guarded columns on `paper_pdfs`:
  - `content_sha256 TEXT DEFAULT ''`
  - `last_page INTEGER DEFAULT 0`
  - `last_position_json TEXT DEFAULT ''`
  - `last_opened_at TEXT DEFAULT ''`
- `backend/api/main.py`:
  - `PUT /api/papers/{slug}/pdfs/{pdf_id}/position` `{page, top, sha256?}`. It writes only the `paper_pdfs.last_*` columns and ignores a stale SHA.
  - `get_paper` returns the new fields.
  - `upload_paper_pdf` computes and stores `content_sha256` on every write.
  - **Lazy backfill:** rows that existed before the migration start with `content_sha256 = ''`. `get_paper` (and reader open) computes and persists the hash for any such row whose file exists, so the Preview-edit 409 check works on the *first* edit instead of only after a later save.
  - `upload_paper_pdf` accepts an optional `expected_sha256` Form field and returns 409 `{conflict:"modified_on_disk", current_sha256}` on a mismatch.
  - `sync_paper_pdf_annotations` refreshes `content_sha256`.
- `backend/api/helpers.py`: `extract_pdf_annotations` adds `rect: [x0,y0,x1,y1]` per item (additive).

**Reveal in Finder & Save As** (ROADMAP wishlist item, which you asked for; included in this phase):
- `POST /api/papers/{slug}/pdfs/{pdf_id}/reveal` (`open -R` on macOS; `xdg-open` on the parent directory on Linux);
- `GET …/download` with a clean `FirstAuthor_Year_Slug.pdf` `Content-Disposition`;
- buttons in the v2 toolbar, the Classic toolbar and PaperModal's attachment rows.

**Acceptance (in the 8766 instance):**
- Every PDF that opens in Classic also opens in v2.
- ⌘S and the Save button write in place, `annotations_count` updates, and Library search finds the highlighted text.
- Switching PDFs warns about unsaved changes.
- Native App works and the conflict flow appears after a Preview edit.
- Position resumes after reopening (and after a browser restart).
- Classic stays the default and is unchanged.
- `is_read` never changes.

**Rollback:** set the pref back to Classic. The new columns are inert.

### Phase 2 — Direct browser paper import

**Goal:** one click from any article page, DOI page, arXiv/PubMed page or open PDF tab → a paper in the library (metadata, plus the PDF when reachable), with no Inbox and no switching to External Search.

Add (extension):
- `extension/lib/page-reader.js`: injected with `scripting.executeScript({files})` and returns a plain object. It reads:
  - **DOI:** `citation_doi`, `dc.identifier` (doi:…), `prism.doi`;
  - **arXiv / PubMed / PMC IDs:** `citation_arxiv_id`, `citation_pmid`;
  - **title:** `citation_title` → `dc.title` → `og:title`;
  - **authors:** `citation_author[]` → `dc.creator`;
  - **date:** `citation_publication_date` / `citation_date`;
  - **venue:** `citation_journal_title` / `citation_conference_title` / `prism.publicationName`;
  - **PDF link:** `citation_pdf_url`, or `<link rel=alternate type=application/pdf>`;
  - **JSON-LD:** `ScholarlyArticle` identifiers;
  - **URL patterns:** `doi.org/10.…`, `arxiv.org/(abs|pdf)/<id>`, `pubmed.ncbi.nlm.nih.gov/<pmid>`, `…/pmc/articles/PMC<id>`, `biorxiv/medrxiv …/10.1101/…`;
  - **PDF tab:** `document.contentType === 'application/pdf'` means the tab is the PDF.

  If no PDF link is declared, it falls back to same-site anchors: links labelled "PDF" / "Download PDF" first, then path patterns. It skips `/epdf/` and supplements and keeps at most 3 candidates. If `scripting` is unavailable or injection fails, it falls back to the tab URL and title.
- `extension/lib/fetch-pdf.js`, reused by the existing armed-capture and popup attach paths in place of `fetchPdfBytesWithSession` (`background.js:118-126`):
  - `credentials:'include'`;
  - a 150 MB cap enforced while streaming;
  - `%PDF-` must appear within the first 1 KB, aborting early otherwise;
  - 401 → "Sign in on the publisher page, then retry";
  - 403 → "Publisher refused — open the PDF tab and use Attach".

Modify (extension):
- `extension/manifest.json`: add the `"scripting"` permission (additive); version `1.1.0`.
- `extension/background.js`:
  - new messages `POPUP_RESOLVE_PAGE` and `POPUP_IMPORT_PAPER`;
  - `request_id = crypto.randomUUID()` per Import click, reused on retry;
  - after an import with "Attach PDF" checked, fetch the PDF and POST it to `/api/papers/{slug}/pdf` with `source_url`;
  - send `RF_IMPORT_DONE` to Commonplace tabs.
- `extension/popup.html` and `extension/popup.js`: a new top card, **Import to Library**, with the preview and status badge (New / Already in library → "Attach PDF to it?" / Possible duplicate → choose / Unresolved → "Save to Quick Inbox"), a Topic select (`GET /api/topics`, active topics, pre-selecting `suggested_topics`), ☐ Queue deep-read, ☑ Attach PDF, and an **Open in Commonplace** link. The existing cards stay below it, unchanged.
- `extension/rf-bridge.js`: forward `RF_IMPORT_DONE` to the page.
- `extension/README.md`: document the new flow and the permission.

Add (backend):
- `backend/api/routes_ext.py`: an `APIRouter` with prefix `/api/ext/v1`, included from `main.py` **before** the SPA catch-all:
  - `POST /resolve` and `POST /import` (contracts in Appendix A);
  - `POST /resolve-pdf` (multipart: `file` + `page` JSON) for **raw PDF tabs with no identifiers**, such as ScienceDirect, Wiley or other publisher PDF tabs with no DOI/arXiv ID in the URL:
    - The extension fetches the bytes with `fetch-pdf.js`.
    - The server reads Page-1 DOI, arXiv ID and title with the same extractor `/api/pdfs/auto-attach` uses, then continues through the normal resolve pipeline.
    - The DOI is taken from Page 1 only, so a DOI from the reference list can't be picked by mistake.
    - The extension keeps the bytes and attaches them after import, with no second download.
    - `blob:` PDF tabs can't be fetched from the service worker. For those, the popup says so and points to **Auto-Match & Attach**.
  - `lookup_metadata` runs in `run_in_threadpool` with a timeout;
  - candidates are ranked with the existing `_annotate_library_and_rank()` (`backend/ingest/external_search.py:469`), which already provides exact match, semantic near-duplicates and `suggested_topics`.
- `backend/ingest/page_meta.py`:
  - `normalize_identifiers()`: the server re-validates every ID with its own regexes and trusts nothing from the page;
  - `title_key()`: NFKC + casefold + whitespace collapse;
  - `is_boilerplate_title()`: rejects "Sign in", "Author information", file-like names, URLs and DOIs;
  - `titles_agree()`;
  - `sanitize_source_url()`: drops query params like `token|sig|signature|key|session|expires|X-Amz-*|Policy|Key-Pair-Id`, and drops the whole URL when it is a pre-signed link.
- `backend/ingest/import_prep.py`: `prepare_import_item(raw, *, topics, queue_deep_read, source_channel, tracked_researchers)`, moved verbatim out of `external_import` (`backend/api/main.py:1404-1487`). `external_import` then calls it with `"external-search"`, and its behavior stays byte-identical (pytest snapshot).
- `backend/ingest/pdf_identify.py`: `identify_pdf(content) -> {doi, arxiv_id, meta_title, title_probe, page1_text}`, moved out of `auto_attach_pdf` (`backend/api/main.py:1251-1301`). Both `/api/pdfs/auto-attach` (behavior unchanged) and `/api/ext/v1/resolve-pdf` use it.

Modify (backend):
- `backend/ingest/sources.py::lookup_metadata`: add a PMID/PMCID branch through OpenAlex (`/works/pmid:<id>`, `/works/pmcid:<id>`). This is additive; `rf lookup` gains the capability and its CLI is unchanged.
- `backend/db/schema.py` `init_db()`:
  - `CREATE TABLE IF NOT EXISTS ext_import_requests(request_id TEXT PRIMARY KEY, paper_id INTEGER, slug TEXT, status TEXT, created_at TEXT DEFAULT (datetime('now')))`;
  - guarded `paper_pdfs.source_url TEXT DEFAULT ''`.
- `backend/api/main.py::upload_paper_pdf`:
  - optional Form `source_url`, stored sanitized;
  - a size guard (413 above `RF_MAX_PDF_MB`, default 200).
- `frontend/src/App.tsx`: deep link `/?paper=<slug>` opens `PaperModal` (needed for **Open in Commonplace**; additive).
- `frontend/src/hooks/useExtensionBridge.ts`: optional `onImportDone` callback; the Library view refreshes on it.
- `docs/SCHEMAS.md`: add `"browser-import"` to `source_channel`; add a short "Local extension API" section.

Import rules (server):
- If a request ID is replayed, return the stored result.
- Dedup is re-checked at import time.
- **If the paper already exists, do not call `upsert_papers_batch`.** Its update path would `COALESCE`-overwrite curated `confidence`, `summary` and other fields (`backend/ingest/writer.py:86-113`). Return `existing` instead and let the extension attach the PDF.
- New papers get `deep_read_status = pending` only if the user ticks the box, and `is_starred = 0`.
- `upsert_papers_batch` commits internally, so the ledger row is written right after it. If the process crashes in between, a retry is still safe because the dedup re-check returns `existing`.

**Acceptance:**
- Import works and dedups correctly from: a Nature/Cell-style article page, an arXiv abs page, an arXiv PDF tab, a raw publisher PDF tab with no identifiers in its URL (resolved from Page 1), a PubMed page, a `doi.org` redirect, a paywalled page without access (metadata only, with a clear PDF message) and an existing paper (no field overwrite).
- Double-clicking Import or retrying never creates duplicates.
- The old Arm / Auto-attach / Inbox flows still work.
- Commonplace without the extension is unaffected.

**Rollback:** revert. The new table and column are inert.

### Phase 3 — Paper intelligence: figures, references, Ask this paper

**3a. Caption-anchored figures (fixes the ROADMAP "Known Bug").** Add `backend/pdf/figures.py`, written clean-room from this description:
1. **Document layout pass:**
   - typical body font size;
   - running headers/footers: text repeated on at least 25% of pages within the top or bottom ~12%;
   - one- vs two-column layout.
2. **Captions:** text blocks that *start* with `Fig.`, `Figure`, `Table` or `Supplementary Figure` plus a number. In-prose mentions are rejected.
3. **Graphics:**
   - raster placement bboxes from `page.get_image_info()`, keeping those at least ~8 pt;
   - vector paths from `page.get_drawings()`, minus page-wide hairlines, grouped with `page.cluster_drawings()`.

   (All three APIs verified present in our installed PyMuPDF.)
4. **Growing the region:** for each caption, grow a region away from the caption within its column, chaining graphics separated by gaps up to ~45 pt and absorbing panel letters and axis text. Stop at body prose, another caption or page furniture.
5. **Rendering:** render the region with `page.get_pixmap(clip=rect, dpi≈144)`, capped at ~2400 px.

`helpers.extract_pdf_figures(pdf_path, slug, max_figs=2)` keeps its exact signature and output paths (`pdfs/images/<slug>/figN.png`) and delegates to the new detector; the old XObject path stays as a fallback when nothing is found. A full catalog is stored in a new `pdf_figures(pdf_id, page, label, caption, bbox_json, image_path, rules_version, PRIMARY KEY(pdf_id, label, page))`. `rules_version` is a hash of `figures.py`'s source, so changing the detector re-analyzes automatically. The catalog is dropped only on a content replace (`skip_figures=0`), not on annotation saves.

The detector runs in a single-worker `ProcessPoolExecutor` so CPU-heavy PDFs never stall the API (PaperDesk measured a 211 s scan on a 30 MB PDF before isolating its worker), with a per-PDF time budget. Existing papers are untouched unless the user runs the new opt-in `./rf refigure --slug X | --all`.

**Worker import discipline:** macOS starts pool workers with `spawn`, which re-imports the target module in a fresh interpreter. `backend/pdf/figures.py` therefore imports **only the standard library and `pymupdf`**: never `backend.db.embeddings`, `fastembed`, FastAPI or `backend.api.*`. Otherwise every worker would pay the ~300 MB ONNX/FastAPI import cost. The DB writes (`pdf_figures`) happen back in the API process. A test asserts that importing `backend.pdf.figures` in a fresh interpreter does not load `fastembed` or `fastapi` into `sys.modules`.

**3b. References + citation cards.** Add `backend/pdf/references.py`:
- find the References/Bibliography heading and stop at Appendix/Acknowledgments;
- order lines by column and split entries (numbered `[n]`/`n.` or author-year, using hanging indents);
- pull out DOI and arXiv IDs by regex, plus link annotations that intersect each entry;
- match each entry to the library by DOI or exact title-key (≥ 25 characters).

Results go into a new `pdf_references(pdf_id, idx, label, text, doi, arxiv_id, page, bbox_json, paper_id)` table.

The reader's References tab lists the entries with **In library** (opens it) or **Import**. Import reuses `/api/ext/v1/resolve` + `/import` with `source_channel="reader-citation"`.

The bridge's `RF_LINK_CLICK` resolves an internal destination to `{page, x, y}`. If that point lands within ~3% of page height of an entry's start in the same column, the parent shows a card instead of letting PDF.js jump; the card has a "Go to reference" button.

**3c. Ask this paper (`$0` by default).**
- `POST /api/papers/{slug}/ask` `{question, pdf_id?, pages?: [start,end], selection?: {page,text}, provider?: "auto", mode?: "auto"|"handoff"}` builds its context from:
  - the structured notes (summary, key claims, methods, results, limitations, Personal Notes, synced highlights);
  - page-tagged full text `[p. N] …` from a new cache table `pdf_page_text(pdf_id, page, text, PRIMARY KEY(pdf_id,page))`, keyed by `paper_pdfs.content_sha256`.
- **Budget:** an offline token estimate (~0.3 tokens per ASCII character, ~0.6 per CJK character, 1 for anything else, ×1.2 safety) against `RF_ASK_CONTEXT_TOKENS` (default 100k; for Ollama, `RF_OLLAMA_NUM_CTX`), keeping 90% fill plus an answer reserve. If the context does not fit, the endpoint returns `{mode:"too_long", estimate, limit, suggestions}` and never truncates silently. The UI then offers "Notes only", "Pages X–Y" or "Copy full context for my agent".
- **Answer check:** `[p. N]` citations in the answer are parsed, and any page that was not in the context is flagged as **unverifiable**.
- **Response:** with no keys, `mode:"handoff"` plus `handoff_prompt`, shown with a **Copy for agent** button.
- **Sending:** only on an explicit **Ask** click. Before sending to a remote provider, the panel shows one line: *"Sends ~N pages to <provider>"*. Answers are not persisted in v1; **Save to Personal Notes** appends one on click.
- The selection popover's **Ask** pre-fills `selection` and the question box; it never auto-sends.

Modify `backend/api/helpers.py::synthesize_answer_optional` with **additive keyword arguments**, leaving the current defaults and `/api/ask` behavior unchanged. Build on the multi-provider fallback loop already on `main` (`07d61e5`: `RF_ASK_PROVIDER` ordering, per-provider error collection, `RF_*_MODEL` overrides) rather than adding a second loop:
- `system_prompt: str | None = None`;
- `max_tokens: int = 1400`;
- `cacheable_context: bool = False`. For Anthropic this sends the context as its own content block with `cache_control: {"type":"ephemeral"}` before the question.
- Ollama: pass `options.num_ctx` when `RF_OLLAMA_NUM_CTX` is set.

**3d. Figure window, pinning, in-text figure references.**
- **API:** `GET /api/papers/{slug}/pdfs/{pdf_id}/figures`, returning the `pdf_figures` catalog with image URLs; resolve labels across all `paper_pdfs` rows for the paper so supplemental references such as `Fig. S3` resolve seamlessly.
- **Links:** reuse 3b's `RF_LINK_CLICK`. If the destination lands in or just above a `pdf_figures` box, or the link text matches `Fig./Figure/Table N` (respecting figure vs. table), open the floating figure window instead of jumping; Alt-click or **Locate** preserves jumping; unmatched labels open the Figures tab with a brief notice.
- **Plain-text mentions (optional extension):** bridge hit-tests clicked words via caret range from point against `(Fig\.?|Figure|Table|Supplementary Fig\.?)\s*S?\d+[a-z]?` without modifying PDF.js text-layer DOM (preserving text selection and `⌘F`), reacting only to labels known in the paper's catalog.
- **Floating Window:** non-modal React dialog (`role="dialog"`, `aria-modal="false"`) layered over the iframe in the parent app (movable, resizable, viewport-clamped, zoom/pan/maximize, prev/next, **Locate**, **Ask** pre-filling 3c's Ask panel without auto-sending, geometry persisted in `localStorage`, Esc closes unless pinned, keyboard-accessible focus restore).
- **Pin:** docked figure strip at the top of the v2 side panel, saved per PDF in `localStorage` (no schema change; cleared automatically if the figure leaves the catalog).

**Frontend:** `reader/FiguresPanel.tsx` (thumbnail grid → click jumps or opens the floating zoomable figure window), `reader/FigureViewer.tsx`, `reader/PinnedFigureStrip.tsx`, `reader/ReferencesPanel.tsx`, `reader/CitationCard.tsx`, `reader/AskPanel.tsx`. The **Ask This Topic** shortcut from the ROADMAP wishlist can reuse `/api/ask` with a topic filter (small, optional).

**Acceptance:**
- On a 20-PDF sample covering 1- and 2-column layouts, a vector-heavy ML paper and a multi-panel biology paper, `figN.png` shows **whole** composite figures and is never a lone sub-panel.
- Citation cards resolve for numbered and author-year papers.
- Ask returns handoff with no `.env`, synthesizes with a key, flags unverifiable pages, and never runs without a click.
- A linked `Figure 2` in a hyperref paper opens the figure; an unmatched label opens the Figures tab with a notice; a pinned figure stays visible through 5+ pages of scrolling and after reopen; text selection and `⌘F` still work over mentions; everything is reachable by keyboard.
- All of it works offline except the optional LLM call.

### Phase 4 — Hardening, default flip, docs, release

> **Status (2026-12-10):** done on `feat/pd4-retire-classic-key-figures`, merged to `main` and released as `v1.1.0` (see `CHANGELOG.md`). Classic retired; docs updated (README features + license notes, USER_GUIDE §3, extension README, SCHEMAS §7, ROADMAP); version `1.1.0`. The two optional items (extension pairing, CSP header) stay deferred and are listed in the ROADMAP wishlist with the other leftovers. The figure-capture bug from the ROADMAP was fixed in the same branch (`backend/pdf/key_figures.py`).

- ~~**Flip `readerVersion` to `'v2'`** once the parity checklist (Phase 1 acceptance plus a week of daily use) passes. Keep the **Classic** toggle for at least one minor release.~~
  **Done differently (2026-12-10, user decision):** after testing Reader v2 on the test server, the user retired the Classic reader outright instead of keeping a toggle. `ClassicPdfReader.tsx` and the `rf-reader-version` preference are gone (the stale key is removed on first open), the bridge's Classic-only `RF_SET_NIGHT` message is dropped, and Reader v2 is the only in-app reader.
- **Optional, deferred (review decision): extension pairing.** Phase 0's Host + Origin + Sec-Fetch-Site checks already stop web CSRF for a single-user local app, so pairing is only worth doing if other installed extensions become a concern.
  - Settings → **Connect browser extension** shows an 8-character code (10-minute TTL, 5 attempts).
  - The extension redeems it from its origin; the server stores `{origin, sha256(secret)}` in `ext_connections` and returns the secret once.
  - `/api/ext/v1/*` then requires `Authorization: Bearer` from the bound origin.
  - Safari's `safari-web-extension://` origin is supported from day one.
  - The legacy endpoints (`/api/papers/{slug}/pdf`, `/api/pdfs/auto-attach`, `/api/inbox`) stay reachable from any extension origin, for backward compatibility.
- **Optional:** a CSP header. Test KaTeX, the PDF.js worker/wasm and Vite chunks first.
- **Docs:**
  - `README.md` Key Features and the license note (§1.1);
  - `docs/USER_GUIDE.md` §3 (Reader v2, Import to Library);
  - `extension/README.md`;
  - `docs/SCHEMAS.md`;
  - `docs/ROADMAP.md`: mark the initiative ✅, move the leftovers (streaming, MCP, metadata repair, Referer rule) to the wishlist.
- **Versioning:** set `v1.1.0` in `backend/api/main.py` (`FastAPI(version=…)`), `frontend/package.json` and `extension/manifest.json`. Tag after merging to `main`.

### Phase 5 — Optional, unscheduled: component-based reader

Only if the iframe blocks something we want, such as card overlays inside the page layer or deep theming. Rebuild on the `pdfjs-dist` `PDFViewer`/`EventBus`/`PDFLinkService` components **with the editor enabled**, which means building our own toolbar for the highlight, free-text and ink tools. Same save bridge semantics. Decide after Phase 3 ships.

---

## 6. Safe testing on port 8766 (never touch 8765 or `data/research.db`)

### 6.1 One-time setup: a separate worktree

The live service runs from the main checkout, so keep that checkout on `main`. Create the worktree on the phase branch:

```bash
git worktree add -b feat/pd0-safety ../research-feed-pd main
```

Later phases switch the same worktree to a new branch off `main` (`git switch -c feat/pd1-reader-shell main`).

Each worktree has its own `node_modules`, `public/pdfjs` and `dist`. On APFS, cloning them from the main checkout avoids a network install and uses no extra disk up front (same lockfile and PDF.js version):

```bash
cp -cR ../research-feed/frontend/node_modules frontend/node_modules
```

```bash
cp -cR ../research-feed/frontend/public/pdfjs frontend/public/pdfjs
```

```bash
cd frontend && npm run build
```

The alternative is `npm ci && ../scripts/install-pdfjs.sh` in `frontend/`.

Python: the worktree gets its own small `.venv` that reuses the main checkout's packages through a `.pth` file and adds the dev-only `pytest`, so the live server's `.venv` is never modified:

```bash
"$(../research-feed/.venv/bin/python -c 'import sys; print(sys.base_prefix)')/bin/python3" -m venv .venv
```

```bash
.venv/bin/python -c 'import site; print(site.getsitepackages()[0])'
```

Write the main checkout's `site-packages` path (from `../research-feed/.venv/bin/python -c 'import site; print(site.getsitepackages()[0])'`) into a file named `main-venv.pth` inside the new venv's `site-packages`, then:

```bash
.venv/bin/python -m pip install -r backend/requirements-dev.txt
```

If a phase adds runtime dependencies, install them into this worktree `.venv` the same way. The main `.venv` only changes when the phase merges.

### 6.2 Launch: `scripts/test-server.sh` (added in Phase 0)

What the script does, in order:

1. Refuse if the port is `8765`, or if the port is already in use.
2. Refuse if `git rev-parse --show-toplevel` is the **first entry** of `git worktree list` (the main checkout). There is no override, because in the main checkout the test server would share the live `pdfs/`.
3. `DB=${RF_DB_PATH:-<worktree>/data/test.db}`. Refuse if `realpath $DB` equals `<main>/data/research.db`.
4. If the DB is missing, take a consistent read-only snapshot with SQLite's online backup API: `sqlite3 <main>/data/research.db ".backup '<worktree>/data/test.db'"`. Our DB is about 108 MB; the source is only read.
5. If `<worktree>/pdfs` is missing, run `cp -cR <main>/pdfs <worktree>/pdfs`. On APFS this makes copy-on-write clones: instant, with no extra disk used up front for ~3.7 GB. Saves in the test reader then modify only the clone. On Linux use `cp -R --reflink=auto`. If cloning is unavailable, copy a sample of about 20 PDFs. **Never symlink `pdfs/`**: an in-place annotated save would write through the link to your real files.
6. Export `RF_DB_PATH="$DB"` and `RF_CLOUD_BACKUP_DIR="<worktree>/data/cloud-backup-test"`. **Required:** by default, `./rf backup` and the GUI **Backup** button write `research-latest.db` into the real iCloud backup folder (`backend/config.py` `ICLOUD_BACKUP_DIR`), so a test-instance backup would overwrite your real cloud snapshot.
7. Do not copy `.env`, and unset `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_URL` and `RF_ASK_PROVIDER` from the shell, so the instance runs in `$0` handoff mode. `--keep-llm-env` keeps them. To test the optional LLM path, create `<worktree>/.env` containing only a test key; it is gitignored. The script also pins `RF_ROOT_DIR` to the worktree, so an inherited value can't point it at the main checkout.
8. Start the server:

   ```bash
   PYTHONPATH="<worktree>" <venv>/bin/uvicorn backend.api.main:app --host 127.0.0.1 --port 8766
   ```

   Run it in a terminal, never as a launchd/systemd service.
9. Call `curl -s http://127.0.0.1:8766/api/health` and print `db_path`/`root_dir`, so you can confirm the isolation at a glance.

`config/*.yaml` writes, `data/backups/` and the figure images all land under the worktree's own `ROOT_DIR`. They are gitignored there too, and the main checkout is never touched.

### 6.3 Frontend dev with hot reload (optional)

```bash
cd ../research-feed-pd/frontend && RF_API_PORT=8766 npm run dev -- --port 5174
```

### 6.4 Extension testing

- Use a **separate browser profile**. That way the production extension, loaded from the main checkout, is not installed twice and doesn't react to the same downloads.
- In that profile, **Load unpacked** → `../research-feed-pd/extension`. In the popup, set **Server** to `http://127.0.0.1:8766`.
- Backward-compatibility check: also load the **old** `1.0.0` extension (`git worktree add ../rf-ext-1.0 v1.0.0`, or `main` before Phase 0) against the 8766 server. Arming, auto-attach and Inbox must still work.
- "Uninstalled" check: open `http://127.0.0.1:8766` in a profile with no extension. No console errors, and no extension-only buttons appear.

### 6.5 Automated tests

```bash
.venv/bin/python -m pytest -q tests/
```

Run it from the worktree root.

What `tests/conftest.py` enforces:
- **Temp root:** `RF_ROOT_DIR` points to a temp directory, so `.env`, the DB, `pdfs/` and `config/` are all temporary.
- **Live-DB refusal:** it refuses to run if `DB_PATH` resolves to the main checkout's DB.
- **Loopback only:** a socket guard blocks every non-loopback connection.
- **Stubs:** embeddings and `lookup_metadata` are stubbed for speed and determinism.
- **Mocked providers:** the provider tests use `httpx.MockTransport`.

### 6.6 Per-phase manual checklist (8766)

Re-run the Phase acceptance list. Then confirm the main checkout is untouched:

```bash
git -C <main> status --short
```

It should show nothing new.

```bash
curl -s http://127.0.0.1:8765/api/health
```

Phase 0 adds this endpoint to `main`. Before that, check `/api/stats`. Either way, confirm that 8765 still answers from the main checkout.

---

## 7. Risks & open questions

**Decided in review (2026-12-09):**
- **Branching:** merge this doc to `main`, then one short branch per phase off `main`, worked in `../research-feed-pd`.
- **Skipped scope:** translation/dictionary, conversation compaction, web search, streaming and MCP are out.
- **Extension pairing:** optional and deferred (Phase 4); the Phase 0 middleware covers web CSRF.
- **Main checkout:** back on `main`; the live 8765 service runs from it.

**Still open:**
1. **License ask:** should we contact the PaperDesk author for an MIT/Apache grant on `viewer/`, `figures.py` and `references.py`? Recommended, but not blocking; the plan assumes "no".
2. **PDF.js internals:** Reader v2 relies on `viewer.html` internals (`PDFViewerApplication`, `AppOptions`, `webviewerloaded`), which can change between PDF.js versions. Mitigations:
   - `scripts/install-pdfjs.sh` pins `RF_PDFJS_VERSION`;
   - every bridge hook feature-detects and fails soft to Classic behavior.
3. **Figure-detector tuning:** the heuristics are layout-dependent. Mitigations:
   - keep the XObject fallback;
   - `./rf refigure` is opt-in;
   - the 20-PDF acceptance set is committed as a list of slugs or DOIs, not as PDFs.
4. **Security middleware vs. existing callers:** curl and agent automations send no `Origin` and pass. Browser bookmarklets or other local tools that POST cross-origin would now get 403, which is intended. Flag in release notes.
5. **Full-text search:** should PDF page text ever join `papers_fts`? **Not in this plan.** It would change ranking and require an FTS schema change. If we want it later, it should be a separate `pdf_text_fts` table.

---

## Appendix A — Local extension API contracts (`/api/ext/v1`)

`POST /api/ext/v1/resolve`

```json
{
  "page": {
    "url": "https://www.nature.com/articles/s41586-0XX-XXXXX-X",
    "title": "…",
    "meta": {"citation_title": "…", "citation_author": ["…"], "citation_publication_date": "2026/11/02",
             "citation_journal_title": "Nature", "citation_pdf_url": "https://…/s41586-….pdf"},
    "tab_is_pdf": false
  },
  "ids": {"doi": "10.1038/…", "arxiv_id": "", "pmid": "", "pmcid": "", "biorxiv_id": ""},
  "pdf_candidates": ["https://…/s41586-….pdf"]
}
```

```json
{
  "status": "new",
  "match": null,
  "near_duplicates": [{"slug": "…", "title": "…", "similarity": 0.93}],
  "metadata": {"title": "…", "authors": "A, B, …, Z", "senior_author": "Z", "venue": "Nature", "pub_date": "2026-11-02",
               "doi": "10.1038/…", "arxiv_id": "", "pmid": "", "abstract": "…", "url": "https://doi.org/10.1038/…",
               "oa_pdf_url": "", "resolved_via": "lookup-doi"},
  "confidence": {"level": "high", "reason": "Tier-1 venue …"},
  "suggested_topics": [{"slug": "…", "name": "…", "score": 0.81}],
  "pdf_candidates": ["https://…/s41586-….pdf"]
}
```

`status` is `new`, `exists`, `possible_duplicate` or `unresolved`. For `exists`, `match = {slug, title, has_pdf, pdf_count, matched_on: "doi"|"arxiv"|"pmid"|"title"}`.

`POST /api/ext/v1/import`

```json
{
  "request_id": "6f1c…-uuid",
  "metadata": {"…": "as returned by /resolve, optionally user-edited title"},
  "topic_slugs": ["…"],
  "queue_deep_read": false,
  "source_url": "https://www.nature.com/articles/…"
}
```

```json
{"status": "created", "slug": "…", "title": "…", "has_pdf": false, "pdf_upload": "/api/papers/<slug>/pdf"}
```

`status` is `created`, `existing` or `replayed`.

Server rules:
- `request_id` must match `^[A-Za-z0-9._:-]{8,128}$`.
- The server re-validates all IDs.
- `source_channel` is always `"browser-import"`; `is_read` is never written.
- `existing` never re-upserts.

PDF attach (existing endpoint, additive fields):

```text
POST /api/papers/{slug}/pdf  (multipart)  file, label?, replace_pdf_id?, skip_figures?, expected_sha256?, source_url?
```

## Appendix B — Clean-room protocol

- **No copying:** implementers do not copy, paste or machine-translate PaperDesk source, CSS, strings or assets. The behavioral descriptions in this document are the spec.
- **No side-by-side reading:** don't keep the PaperDesk source open while writing the matching Commonplace module. If a detail is unclear, write a behavioral question into this doc, answer it from observed behavior, and implement from that answer.
- **Our own tests:** write tests from our acceptance criteria and our own fixtures; PaperDesk's test fixtures stay in its repo.
- **If a license is granted:** port only the licensed files, keep their headers, and add `THIRD_PARTY_NOTICES.md`.

## Appendix C — PaperDesk files consulted (traceability only)

- `app/backend/app.py` (middleware)
- `app/backend/integrations/extension/{access,routes}.py`
- `app/backend/library/{pdf_import,pending_imports,records,rules,metadata_repair}.py`
- `app/backend/analysis/{figures,references,jobs,worker}.py`
- `app/backend/translation/{budget,compaction,streaming,transports,assistant}.py`
- `app/backend/reading/{opening_position,service,pdf}.py`
- `app/backend/notes/exports.py`
- `app/web/src/viewer/*` (including `OverlayManager.jsx`)
- `app/web/src/reader/{ReaderPage,FigureViewer,FigureCatalog,figureContext.js,aiPendingAsk.js,ResumePrompt,ReaderPanelResizer}.jsx`
- `app/web/src/shared/referenceLinks.js`
- `app/extension/{manifest.json,background.js,popup.js,lib/*}`
- `app/scripts/qa/{run_qa,qa_network_guard}.py`
- `app/tests/backend/conftest.py`
- `docs/architecture/06-pdf-opening-performance.md`
- `docs/FEATURE_STATUS.md`
