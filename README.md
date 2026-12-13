<p align="center">
  <img src="frontend/public/icon.svg" width="96" height="96" alt="Commonplace logo" />
</p>

<h1 align="center">Commonplace</h1>

<p align="center">
  <em>A modern scientific commonplace book — local-first, anti-slop research intelligence, daily briefings, and living knowledge base.</em>
</p>

Powered by **SQLite WAL + FTS5 + local ONNX embeddings (`fastembed` / `BAAI/bge-small-en-v1.5`) + FastAPI + React/Tailwind/KaTeX + Mozilla PDF.js**.

Designed for researchers who want high-signal daily literature briefings, full-text deep-reads, semantic + hybrid library search, rigorous anti-slop credibility screening, and a clean reading UI — running 100% locally at **$0 recurring API cost** (using your existing AI coding agent for scheduled curation, with optional LLM keys only if you want in-browser synthesis).

<p align="center">
  <img src="docs/assets/screenshots/01-digest.png" alt="Commonplace Daily Research Digest" width="900" />
</p>

> 📖 **See all screens & workflows:** Browse the illustrated tab-by-tab **[User Guide (`docs/USER_GUIDE.md`)](docs/USER_GUIDE.md)** (Library, In-App PDF Reader, Key Labs, Cross-Topic Concept Bridges & Local Graph, Living Surveys, and OpenAlex Journal Settings). The screenshots show a demo library with some invented papers ([how they are made](docs/assets/screenshots/README.md)).
>
> 🆕 **New in v1.1–1.2:** a new in-app PDF reader (figures, references, *Ask this paper*), accurate Key Figures and one-click import from any browser tab (v1.1); imported papers get the same AI deep read as Quick Inbox saves, clickable topics, custom collections, archive and delete, stale-gem and retraction checks, metadata repair, advanced fielded search, a synthesis packet for writing, and topic primers (v1.2). See the **[Changelog](CHANGELOG.md)**.

---

## Key Features

- **Structured Editorial Briefings (v2):** Calm 3-tier daily digest (**Lead · Notable · Radar**) with *The Big Picture* synthesis, **Two-Track Top Picks** (Peer-Reviewed vs. Preprints), sticky section jump bar, `Editorial` / `Skim` density toggle, clear **Read / Unread** visual states with live sync, and **Light · Warm Paper (Sepia) · Dark** themes.
- **3-Tier Credibility & Anti-Slop Screening:** Deterministic venue tiering (Tier-1 flagship, Tier-2 peer-reviewed, Tier-3 caution/red-flag journals defaulting to `low`), OpenAlex senior-author provenance checks, GitHub "Potemkin repo" code verification, and hover/click screening-notes popovers on every confidence badge ([`config/quality-heuristics.md`](config/quality-heuristics.md)).
- **Hybrid Local Search + External Literature Split-View:** Instant BM25 (FTS5) + local 384-dim ONNX vector search across your library, plus a side-by-side **External Search** pane querying OpenAlex, arXiv, and PubMed with 4-way exact & semantic near-duplicate detection and 1-click import.
- **Embedding-Gated Concept Graph:** Automatic concept resolution (`CONCEPT_AUTO_REUSE_THRESHOLD = 0.85`) prevents synonym fragmentation and surfaces hub concepts + weekly merge hygiene suggestions; you add and remove a paper's concepts on its page and can hide a concept you don't need, and concept descriptions are rewritten by the daily deep-read sweep as new papers and findings arrive.
- **Emerging Signals & Topic Primers:** Detects multi-group convergence inside your scope and breakout *Horizon* trends outside your scope, generating readable blog-style Primer pages you can promote into active topics in one click. Every topic can have a ~2-minute, source-grounded primer, written by the daily agent run for free or right away with a heavier API model.
- **Modular Scheduled Agent Pipelines:** Full specs for 4 staggered automations — `rf-daily-feed`, `rf-inbox-sweep`, `rf-deep-read-sweep`, and optional `rf-linkedin-sweep` — reproducible in Google Antigravity, Claude Code / Cowork, or cron ([`automations/README.md`](automations/README.md)).
- **In-App PDF Reader & Multi-PDF Library:** Mozilla's pre-built PDF.js viewer (`scripts/install-pdfjs.sh`) with highlights, sticky notes and `Cmd+S` in-place save that indexes embedded annotations into FTS5 search. A side panel adds **Highlights**, **Outline**, **Figures** (caption-anchored figures and tables with a zoomable, pinnable figure window), **References** (bibliography entries badged *In Library* or importable) and **Ask this paper** (page-cited answers from the paper's notes and full text, or a `$0` copy-paste handoff to your agent). The reader resumes where you left off, follows the app theme, and warns before overwriting a PDF edited elsewhere. Plus **Reveal in Finder**, **Save As** with a clean `FirstAuthor_Year_slug.pdf` name, 1-click **Native App** Plan B, and multi-PDF attachments (Main Paper, Supplements, Rebuttals).
- **Accurate Key Figures:** Each paper's Key Figures come from the same caption-anchored detection as the reader (Figure 1 first, tables last, never stray embedded image tiles). Choose your own with ★ in the reader's Figures tab; hand-picked sets are never overwritten.
- **Optional Cross-Browser PDF Catcher Extension ([`extension/`](extension/README.md)):** Standard Manifest V3 extension for **Edge, Chrome, and Safari** (`scripts/build-safari-extension.sh`) that **imports the paper you are viewing in one click** (DOI / arXiv / PubMed / bioRxiv / page metadata, duplicate check and topic suggestions, PDF attached when available) and catches paywalled institutional PDFs directly into your library with zero `~/Downloads` clutter and 1-click Page-1 DOI/arXiv auto-matching. 100% optional and backward-compatible when uninstalled.
- **PI & Lab Intelligence:** Corresponding/senior author & affiliation tracking, per-topic **Key Labs** Hall of Fame with embedding-gated discovery and multi-topic pinning, buzzword-proof author polling, and **Lab Pivot Radar**.
- **Living Surveys & Scoped Citation Export:** On-demand synthesis memos (`skills/write-survey/SKILL.md` + `./rf save-survey`) tapping into your curated library + external search, plus 1-click scoped **BibTeX (`.bib`) · RIS (`.ris` for EndNote/Zotero) · CSL-JSON (`.json`)** exports on any Collection, Plan, Topic, Survey, or Search filter, and a **Synthesis packet** (citekeys, takeaways, claims, limitations, your notes and highlights in one Markdown block) for drafting.
- **Advanced Fielded Search:** EndNote-style Author / Title / Venue / Year / DOI / Notes & highlights rows with AND / OR / NOT, alongside Hybrid, Semantic and Keyword search.
- **Settings & Tracked Journals:** Domain-agnostic live OpenAlex journal search, pause/resume/edit controls, and gitignored personal `config/*.yaml` mirrored automatically on every `./rf backup`.
- **Installable Standalone Desktop PWA:** Install `http://127.0.0.1:8765` from Edge, Chrome, or Safari as a Dock/desktop app with custom icons.

> 📖 **New to Commonplace?** Read the full tab-by-tab **[User Guide (`docs/USER_GUIDE.md`)](docs/USER_GUIDE.md)** for a walkthrough of every feature.

---

## Quick Start (5 Minutes)

### Prerequisites
- **Python 3.11+**
- **Node.js 20+** and `npm`

### 1. Clone & Bootstrap

```bash
git clone https://github.com/Shih-Yen/commonplace.git
cd commonplace

# Option A: Start with minimal domain-neutral starter topics/sources (recommended for other fields)
./scripts/setup.sh --template

# Option B: Start with the curated computational pathology & clinical AI example
./scripts/setup.sh
```

`setup.sh` creates `.venv`, installs `backend/requirements.txt`, downloads the pre-built Mozilla PDF.js reader (`scripts/install-pdfjs.sh`), builds `frontend/dist`, creates `.env` from `.env.example`, copies starter `config/{topics,plans,sources}.yaml` (gitignored so your personal topics never dirty `git status`), initializes `data/research.db`, and computes initial local ONNX topic embeddings.

### 2. Configure `.env` (Optional, Recommended)
Edit `.env` and add your email for OpenAlex's polite pool (faster, higher rate limits):
```dotenv
OPENALEX_MAILTO=you@example.com
```
Everything else (OpenAlex API key, Notion inbox IDs, cloud backup folder, Gemini/Anthropic/OpenAI/Ollama keys for in-browser *Ask My Library*) is completely optional — see [`.env.example`](.env.example).

### 3. Launch the Local Web GUI

```bash
PYTHONPATH="$PWD" .venv/bin/uvicorn backend.api.main:app --host 127.0.0.1 --port 8765
```
Open **`http://127.0.0.1:8765`**.

### 4. Auto-Start on Login (Recommended, macOS `launchd` or Linux `systemd`)

Install a lightweight background service so the local server (`http://127.0.0.1:8765`) starts automatically when you log in — you won't need to keep a terminal window open:

```bash
./scripts/install-service.sh
```

### 5. Turn `http://127.0.0.1:8765` into a Standalone Desktop / Dock App (Optional)

Commonplace ships with a web app manifest (`frontend/public/manifest.webmanifest`) and custom app icons, so you can install it as a dedicated, tab-free desktop app that opens from your macOS Dock, Spotlight, Windows Taskbar, or Linux app launcher:

- **Microsoft Edge (macOS / Windows / Linux):**
  1. Open **`http://127.0.0.1:8765`** in Edge.
  2. Click the **App available** icon on the right side of the address bar (or open the **`⋯`** menu → **Apps** → **Install this site as an app**).
  3. Keep the name **Commonplace** and click **Install**.
  4. When prompted, pin it to your **Dock / Taskbar** (on macOS it is also saved under `~/Applications/Edge Apps.localized/` so you can launch it via Spotlight).
- **Google Chrome (macOS / Windows / Linux):**
  1. Open **`http://127.0.0.1:8765`** in Chrome.
  2. Click the **Install** icon on the right side of the address bar (or open the **`⋮`** menu → **Cast, save, and share** → **Install page as app…**).
  3. Click **Install** (on macOS it is saved under `~/Applications/Chrome Apps.localized/` and can be dragged to the Dock).
- **Apple Safari (macOS Sonoma 14+):**
  1. Open **`http://127.0.0.1:8765`** in Safari.
  2. In the top menu bar, choose **File → Add to Dock…** and click **Add**.

> **Tip:** Pair Step 4 (`./scripts/install-service.sh`) with Step 5 so clicking the **Commonplace** icon in your Dock/Taskbar opens your library immediately after a reboot. If you also load the optional PDF Catcher extension (Step 6) in the same browser profile, it works automatically inside the installed app window too.

### 6. Install the Optional Browser Extension (Import from Any Page, Catch Paywalled PDFs)

Commonplace works 100% cleanly without any browser extension (you can always drag-and-drop PDFs into any paper or queue row). Install it if you want to **import the paper you are viewing in one click** from its toolbar button, or 1-click **Open & Catch PDF** for paywalled journal PDFs read through your university VPN/SSO, with zero `~/Downloads` clutter:

- **Edge:** Open `edge://extensions` → enable **Developer mode** → click **Load unpacked** → select the [`extension/`](extension/) folder → refresh `http://127.0.0.1:8765`.
- **Chrome:** Open `chrome://extensions` → enable **Developer mode** → click **Load unpacked** → select [`extension/`](extension/) → refresh `http://127.0.0.1:8765`.
- **Safari:** Run `./scripts/build-safari-extension.sh` (requires Xcode) and enable **Commonplace PDF Catcher** in *Safari → Settings → Extensions*.

Full details and troubleshooting: **[`extension/README.md`](extension/README.md)**.

---

## Customizing for Your Research Domain

Your personal `config/{topics,plans,sources}.yaml` files are **gitignored** (copied once from `config/examples/pathology/` or `config/templates/` during setup, and automatically backed up alongside SQLite by `./rf backup`). Customize them anytime via the Web GUI (**Topics & Plans** tab) or by editing the YAML files and running `./rf init`:

| File / Folder | Purpose |
| :--- | :--- |
| [`config/examples/pathology/`](config/examples/pathology/) | Concise worked example for computational pathology & clinical AI (5 topics, 2 example plans, 24 curated sources) |
| [`config/templates/`](config/templates/) | Minimal domain-neutral starter configs (`./scripts/setup.sh --template`) for any discipline |
| `config/{topics,plans,sources}.yaml` *(local, gitignored)* | Your live personal topics, optional research plans, and tracked journals/blogs/researchers |
| [`config/quality-heuristics.md`](config/quality-heuristics.md) | 3-tier venue classification & preprint credibility rubric (customize Tier-1 venues for your discipline; also edit `TIER1_PATTERNS` in [`backend/ingest/provenance.py`](backend/ingest/provenance.py)) |

---

## Setting Up Scheduled AI Agent Automations

Commonplace is built to be fed automatically by an AI agent on a staggered schedule:

1. **`rf-daily-feed`** (`0 8 */2 * *`) — Runs `./rf sweep`, applies `config/quality-heuristics.md`, searches broader landscape news, and publishes a structured v2 digest.
2. **`rf-inbox-sweep`** (`15 8 * * *`) — Sweeps GUI Quick Inbox (`./rf inbox-list`) plus optional Gmail (Google Scholar alerts + LinkedIn newsletters) and optional Notion reading-list items, queuing them for deep-read.
3. **`rf-deep-read-sweep`** (`30 8 * * *`) — Pulls up to 10 queued papers (`./rf queue`), downloads open-access PDFs / extracts full text & figures, resolves concepts, saves via `./rf save-deep-reads-dir`, and defers paywalled papers honestly. It then writes up to 2 queued topic primers with web research (`skills/topic-primer/SKILL.md`).
4. **`rf-linkedin-sweep`** *(optional, `0 9 * * 1,4`)* — Bounded, read-only browser sweep of recent LinkedIn research posts.

See **[`automations/README.md`](automations/README.md)** and **[`automations/schedules.yaml`](automations/schedules.yaml)** for exact copy-paste prompts, tool requirements, and step-by-step setup guides for **Google Antigravity**, **Claude Code / Cowork**, and **cron**. Any agent can also inspect **[`docs/SCHEMAS.md`](docs/SCHEMAS.md)** for the exact JSON contracts accepted by `./rf`.

---

## CLI Reference (`./rf`)

```bash
./rf init [--template]                 # Initialize DB and seed topics/plans/sources from YAML
./rf stats                             # Library, deep-read queue, concept hub, and digest counts
./rf search "platonic representation"  # Hybrid semantic + FTS5 search (--mode hybrid|semantic|keyword)
./rf sweep --top 50 --out /tmp/s.json  # Dynamic OpenAlex + arXiv recall, dedup, ranking, provenance
./rf lookup "2405.07987"               # Resolve arXiv ID / DOI / title against OpenAlex & check dedup
./rf resolve-concept "conformal risk"  # Embedding-gated concept resolution (reuse / review / create)
./rf resolve-concepts --file c.json    # Resolve many candidate concepts in one call
./rf queue --limit 10                  # Prioritized pending deep-read queue
./rf queue-imports [--dry-run]         # Queue deep reads for imported papers that never got one
./rf check-retractions [--all]         # Check starred / plan / collection papers for retractions (OpenAlex)
./rf repair-metadata --limit 25        # Suggest title / author / DOI fixes from Crossref, arXiv, DBLP
./rf queue-primers --all-missing       # Queue topic primers for the daily agent run (or --slug X)
./rf primer-queue --limit 2            # Topics waiting for a primer (JSON)
./rf primer-context --slug X           # Primer instructions, topic and citable library papers
./rf save-primer --slug X --file p.md  # Save a primer written by the agent
./rf upsert-papers --file papers.json  # Atomic paper upsert + FTS5 + ONNX embeddings
./rf save-digest --file digest.json    # Atomic structured v2 digest save
./rf save-survey --file survey.json    # Atomic living survey upsert + cited-paper linking + FTS/ONNX
./rf surveys [--q "query"]             # List, search, or inspect existing living surveys
./rf save-deep-reads-dir --dir /tmp/dr # Batch-save dr_<slug>.json deep-reads in one command
./rf defer-paper --slug X --reason Y   # Mark paywalled paper deferred (never fabricate from abstract)
./rf inbox-list                        # List pending items dropped into GUI Quick Inbox
./rf inbox-done --id 1 --paper-slug X  # Mark GUI inbox item processed
./rf convergence --days 60             # Detect in-scope multi-group convergence clusters
./rf horizon --days 14                 # Detect out-of-scope breakout trends (HF Papers + flagships)
./rf hygiene [--if-older-than 7]       # Recompute concept hub tiers & merge suggestions
./rf concept-queue --limit 5           # Concepts whose description is missing or behind (JSON)
./rf concept-context --slug X          # Rewrite rules, findings and papers for one description
./rf save-concept-overview --slug X --file d.md  # Save a rewritten description (--revert undoes)
./rf prune-concepts                    # List concepts with no papers (--apply --slug X deletes)
./rf refigure --all [--dry-run]        # Re-detect figures & re-pick automatic Key Figures
./rf backup                            # Consistent SQLite online backup (+ optional cloud mirror)
```

---

## Architecture

```text
commonplace/
├── rf                             # Portable CLI wrapper (`./rf <command>`)
├── CHANGELOG.md                   # Release notes per version
├── backend/
│   ├── config.py                  # Auto-resolved paths & env overrides
│   ├── cli.py                     # CLI entrypoint (`rf`)
│   ├── api/                       # FastAPI server + static SPA serving + optional Ask My Library
│   ├── db/                        # SQLite schema, FTS5 sync, fastembed ONNX vectors, concept graph
│   ├── pdf/                       # PyMuPDF analysis: caption-anchored figures, key figures, bibliography, page text
│   └── ingest/                    # OpenAlex/arXiv/PubMed fetchers, ranker, provenance, atomic writer
├── frontend/                      # Vite + React + TypeScript + Tailwind + KaTeX + Mozilla PDF.js + PWA
├── extension/                     # Optional Manifest V3 import & PDF Catcher plugin (Edge, Chrome, Safari)
├── config/
│   ├── quality-heuristics.md      # 3-tier credibility & anti-slop rubric
│   ├── examples/pathology/        # Concise computational-pathology example configs
│   └── templates/                 # Minimal domain-neutral starter configs (`--template`)
├── skills/                        # Agent skill procedures for all 4 workflows
├── automations/                   # Machine-readable schedules.yaml + platform setup guide
├── docs/
│   ├── USER_GUIDE.md              # Tab-by-tab feature handbook for human readers
│   ├── SCHEMAS.md                 # Exact JSON contracts for agent/script integration
│   └── ROADMAP.md                 # Implemented milestones, mid-term plans & versioning policy
├── tests/                         # Offline pytest suite (temp data dir, no network, no model download)
└── scripts/                       # setup.sh, install-service.sh, backup.sh, test-server.sh, launchd/systemd templates
```

### Development & Tests

The local API only accepts requests addressed to `127.0.0.1`/`localhost`, and only accepts writes from its own page, the Vite dev server or a browser-extension origin. Other websites get `403`. Requests without an `Origin` header (curl, `./rf`, agent automations) are unaffected.

Run the tests (offline, against a throwaway temp directory):

```bash
.venv/bin/python -m pip install -r backend/requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

To try risky changes without touching your live library, work in a separate git worktree and start an isolated server on port 8766. It snapshots your database, clones `pdfs/` copy-on-write and refuses to run from the main checkout or on port 8765:

```bash
scripts/test-server.sh
```

Details: [`docs/plans/paperdesk-overhaul.md`](docs/plans/paperdesk-overhaul.md) §6.

---

## License

[MIT](LICENSE).

- **PyMuPDF:** Commonplace depends on [PyMuPDF](https://pymupdf.readthedocs.io/) (`pymupdf` in `backend/requirements.txt`) for PDF analysis. It is installed from PyPI under its own license (AGPL-3.0, or a commercial license from Artifex), not vendored in this repository. If you redistribute Commonplace inside a larger product, check that PyMuPDF's license fits your use. *(Not legal advice.)*
- **Acknowledgment:** the reader's side panel (figures, references, Ask this paper) and the browser import were inspired by the behavior and UX of [boyden/PaperDesk](https://github.com/boyden/PaperDesk). PaperDesk publishes no license, so **no PaperDesk code, styles, strings or assets are used here**; everything was written independently (clean-room protocol: [`docs/plans/paperdesk-overhaul.md`](docs/plans/paperdesk-overhaul.md), Appendix B). Third-party libraries come from upstream under their own licenses.
