# Changelog

All notable changes to Commonplace. Versions follow [Semantic Versioning](https://semver.org/); the format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [1.3.0] — 2026-12-16

A paper's page is now yours to curate: Topics, Collections and Concepts rows you can add to and prune (agents respect what you remove), hidden concepts and collections, Back navigation, and Personal Notes that show formatted. The reader's Ask grows into a research conversation: a menu of mid-tier models, a Web toggle, follow-up questions with OpenAI's built-in compaction, and conversations kept with each paper, with Pin, Discard and a Pinned Q&A list on the paper page.

### Added
- **Ask keeps its conversations, with Pin and Discard.** Every answered question in the reader's Ask is saved with the paper, so the conversation survives switching side tabs, closing the reader and coming back later. Each Q&A has **Pin** and **Discard**; **New chat** clears unpinned ones and moves pinned ones to **Pinned** (shown, not sent with new questions); Discard, Unpin and New chat offer **Undo**. Pinned Q&As appear on the paper page under **Pinned Q&A** and are indexed for search with your notes. Nothing new is sent to a model.
- **Personal Notes show formatted.** On the paper page, notes render as Markdown (tables, math, clickable `[[paper]]` and `[[concepts/…]]` links), and **Edit** or a double-click opens the source in a box that grows with it; **Save Notes** or Cmd/Ctrl+Enter saves, **Cancel** drops the changes. Empty notes open in the editor. Stored and indexed as before.
- **A paper's labels in three rows: Topics, Collections, Concepts.** They sit under the paper's details and always show, even when empty.
- **Topics you can open, add and remove.** In the *Topics* row, a topic or plan opens Search & Library filtered to it; **×** removes it from this paper after a confirmation, and agents will not add it back to that paper; **+ Add** lists active topics and plans with their descriptions.
- **Collections → Manage** on the paper page renames, recolors, deletes or **hides** collections. A hidden collection (say *Cite in Grant*) leaves the paper page's *Collections* row, except on papers already in it, and stays in Search & Library. The same eye button is in the sidebar's **Manage**.
- **Hide a concept.** **Hide** on a concept page keeps the concept on its papers but takes it out of paper pages, **+ Add**, search, Ask My Library and connected-concept lists; agents stop adding it to papers and the daily sweep stops rewriting its description. The *hidden* filter on the Concepts page lists hidden concepts, and **Show** brings one back. For concepts you don't find useful, such as a broad hub.
- **Back.** A **←** button left of the logo, and **Back** at the top of a paper, return to where you were: the paper you opened a concept from, the concept page you came from, or the Library search you had. The browser's Back button, a mouse's back button and the trackpad swipe do the same. Tabs now stay open in the background, so switching tabs keeps your place (the digest you were reading, your search, the open concept) and refreshes their numbers when you come back.
- **A paper's concepts on its page, under your control.** Hover a concept to see why the paper has it (the agent's one-line note, or *Added by you*) and what the concept is (its description). **×** removes it from this paper, and agents will not link it to that paper again; adding it back yourself undoes that. **+ Add** lists up to 5 suggestions from the concepts of the paper's 20 most similar papers, and as you type lists **Create concept** first (Enter creates it) with your matching concepts below it, saying when a match came through an alias or a similar meaning. Create is offered only when no concept has exactly that name or alias; for an exact name, that concept comes first instead. The highlighted row's description shows under the list, so you can tell similar concepts apart. Suggestions are a shortlist and never link anything on their own: an offline test on a copy of the library found them useful to pick from but not reliable enough to link concepts automatically. A concept you create starts with a name only; the daily deep-read sweep writes its description.
- **Links to a place in the app:** `?tab=<tab>` opens a tab, `?concept=<slug>` a concept page and `?paper=<slug>` a paper, for example `/?tab=library&paper=<slug>`.
- **More models in the reader's Ask.** The **Model** menu lists each provider's models under its name: OpenAI `gpt-6-luna`, `gpt-6.1-terra` and `gpt-6.2-sol`, Anthropic `claude-sonnet-5-5`, Gemini `gemini-4-hydrogen` and `gemini-4-neon`. `RF_<PROVIDER>_MORE_MODELS` adds others (a flagship such as `gpt-6.3-astra`). Answers get room to reason (16,000 output tokens) and three minutes.
- **Web in the reader's Ask.** A **Web** toggle beside Full PDF, Notes Only and Pages lets the model search the web for what the paper does not cover (OpenAI `web_search`, Anthropic `web_search`, Gemini Google Search; not Ollama). The model answers from the paper first, marks statements from the web, and the pages it used are listed under the answer and saved with it to your notes. Off by default and remembered in this browser; each search is billed on top of tokens.
- **Follow-up questions in the reader's Ask.** Answers form a conversation (newest first, earlier ones folded, **New chat** to start over), and each question is sent with the paper and the earlier exchanges. Past the Ask budget, OpenAI compacts the earlier conversation server-side (Responses API `context_management`, threshold at the budget) while the paper stays verbatim; Anthropic, Gemini and Ollama leave out the oldest exchanges, and the answer notes it. **$0 Copy** includes the conversation. OpenAI Ask requests are now sent with `store: false`, so OpenAI does not keep them.
- **Screenshots you can capture again.** `scripts/demo/seed_demo.py` builds a demo library (published papers plus a few made up for the demo, with invented authors), `scripts/demo/serve_demo.sh` serves it on port 8767, and `node scripts/demo/screenshots.mjs` captures every screenshot listed in [`docs/assets/screenshots/README.md`](docs/assets/screenshots/README.md) with a headless Chrome or Edge. The User Guide's screenshots are new, with two more: adding a concept to a paper, and a topic primer. The guide also covers the digest filters, hiding a collection from the sidebar, opening a figure from its mention in the text, the reader's remembered **Model** choice and what primers are for, and ends with a CLI quick reference.

### Changed
- Each paper–concept link records who made it (`paper_concepts.source`: `agent` or `user`), and concepts you removed from a paper are kept in `paper_concept_removals`. Saves, deep reads and the vault import skip those links (a deep read also adds no finding line for them), and removing a concept from a paper deletes that paper's finding line from the concept page. Merging concepts carries removals over to the surviving concept.
- Topics and plans you removed from a paper are kept in `paper_topic_removals` and `paper_plan_removals`; saves, the vault import and automatic topic matching skip them, while papers you pick by hand for a topic are linked. Removing a paper's primary topic makes its next-best topic primary. Collections have `is_hidden`.
- Concepts have `is_hidden`: agent links to a hidden concept are refused, like removed ones.
- The app page is sent with `Cache-Control: no-cache`, so the browser picks up a rebuilt app on the next load instead of showing the old one until a hard reload.
- In the concept **+ Add** box, a note above the list says when the typed name is a concept already on the paper or a hidden one (it used to show only when nothing else matched).
- OpenAI's default model for Ask is now `gpt-6.1-terra` (was `gpt-6-luna`), and OpenAI is called through the Responses API, the one documented for the GPT-6 models. Anthropic requests turn on Anthropic's server-side fallback, which retries a refused request on another model. A Gemini model you pick no longer falls back to Flash when busy; the default still does.

### Fixed
- Ask reads the answer from the text blocks of a reply, so a reply that starts with a thinking block (Claude) or a thought part (Gemini) no longer fails, and an empty or refused reply says so instead of showing a blank answer.

## [1.2.0] — 2026-12-11

Imported papers get the same treatment as Quick Inbox saves; the library gets housekeeping tools (clickable topics, custom collections, archive and delete, stale-gem and retraction checks, metadata repair) and three research tools: advanced fielded search, a synthesis packet for writing, and topic primers. Concept descriptions are kept up to date for the first time since the vault migration.

### Changed
- **Every new paper gets concepts, and every new concept gets a description.** The daily feed, inbox and LinkedIn skills now attach 1–3 concepts to each paper, resolved in one `./rf resolve-concepts --file <json>` call, and pass a 1–2 sentence `overview` for any concept that does not exist yet. `upsert-papers` and `save-deep-read` report the concepts they created (`new_concepts`) and any without a description (`concepts_missing_overview`); a description passed for an existing concept that has none fills it in.
- A repeat deep read of a paper replaces that paper's finding line on the concept page instead of adding a second one.
- **Imports are starred and queued for a deep read by default**, so the next deep-read sweep writes their AI summary, key claims and assessment (Quick Inbox saves already worked this way). This covers the browser extension's **Import to Library** (new **Star** checkbox; **Star** and **Queue deep-read** start ticked), External Search (**Add & Deep-Read** is now the main button, **Add only** the alternative) and imports from the reader's References tab and citation cards.

### Added
- **Deep read queued** banner on the paper page: says the AI summary and assessment arrive with the next deep-read sweep, and when the summary is still the abstract or the confidence score is automatic.
- **Deep-read now ($0)** on that banner copies a prompt for Antigravity or Claude to deep-read the paper right away with the same skill as the sweep, or shows it for copying by hand if the browser blocks the clipboard (`GET /api/papers/{slug}/deep-read-prompt`).
- `./rf queue-imports [--dry-run]` queues deep reads for earlier imports that never got one (skips downvoted papers, non-papers and anything already queued, deferred or done; never stars).
- **Clickable topics and plans:** in **Topics & Plans**, a topic's or plan's name (or its paper count) opens **Search & Library** filtered to it. A **Filter topics & plans…** box narrows the lists there and in the Library sidebar.
- **Custom collections:** click **Manage** beside *Collections* in the Search & Library sidebar to add, rename, recolor or delete collections, or use **+ New…** on a paper page to create one with that paper in it. The built-in *Cite in Grant*, *Baselines & Benchmarks* and *Must Read* are now ordinary collections: they are only added to a new library, so renaming or deleting them sticks.
- **Archive and delete** for papers and topics. Archived papers are hidden from Library, search, Ask, exports and the deep-read queue but keep their links (find them with the **Archived** filter); archived topics are paused and hidden. **Delete permanently** (papers: from the archived banner; topics: from *Archived topics*) asks for confirmation and removes the paper with its PDFs and images, or the topic (its papers stay).
- **Unfinished Reading** in Queue & Health: deep reads you never opened, papers starred 60+ days ago and still unread, and retracted papers (Library filters **Stale Gems** and **Retracted**).
- **Retraction check:** starred, plan-linked and collected papers with a DOI are looked up in OpenAlex (`is_retracted`, from Retraction Watch / Crossref). Retracted papers get a red banner and badge. Run it from Queue & Health or with `./rf check-retractions`.
- **Advanced search** (Search & Library → **Advanced**): EndNote-style rows on Any field, Title, Author, Affiliation, Venue, Year (`2021`, `2019-2023`, `>=2020`, `<2015`), Abstract, Deep read, Notes & highlights, Dataset or DOI / arXiv / PMID, combined left to right with AND / OR / NOT. It works with the other filters, and Ask, exports and the synthesis packet follow it (`?adv=`).
- **Synthesis packet** in every Export menu (Library, collections, plans, topics, surveys, a single paper): **Copy synthesis packet** puts one Markdown block on the clipboard with citekeys that match the `.bib` export, takeaways, lemmas, key claims, limitations, plan implications, your notes and your PDF highlights with page numbers; **Download packet (.md)** adds the BibTeX (`GET /api/export/packet`, up to 300 papers).
- **Topic primers:** a ~2-minute introduction per topic (mental models, trade-offs, why it matters to your work, 3–5 papers in your library to start with, 3–5 explainers), grounded in 2–3 vetted sources. Topics created in the app are queued, and the daily deep-read sweep writes up to 2 per run with web research at no API cost (`skills/topic-primer/SKILL.md`, `./rf primer-queue`, `primer-context`, `save-primer`, `queue-primers`). **Synthesize Now** writes one right away with a heavier API model and web search (by default the newest `gpt-6.x-sol`, else the newest `gemini-x-neon`) and unlinks dead links; **Copy prompt ($0)** hands it to your desktop agent. A promoted Emerging Signal keeps its primer.
- **Concept upkeep.** Concept descriptions were written once and never revisited (1,750 of them unchanged since the vault migration). Now a description is due for a rewrite when it is missing or two or more papers were added or deep-read after it was written; the daily deep-read sweep rewrites up to 5 per run from the linked papers and their findings (Phase 2.6: `./rf concept-queue`, `concept-context`, `save-concept-overview`). The rewritten text also replaces the page's *Overview* section, and the previous text is kept (`./rf save-concept-overview --slug <slug> --revert`). The concept page says when its description was last updated and whether a rewrite is due.
- **Weekly concept hygiene:** the sweep runs `./rf hygiene --if-older-than 7`, which refreshes tiers and merge suggestions and logs a `concept-hygiene` run. Hygiene now also flags **new concepts that are close to an existing one** (created in the last 45 days, still one paper, embedding similarity ≥ 0.805), the duplicates the daily feed mints just under the 0.85 reuse threshold; the global 0.89 pass is unchanged, since lowering it would list about 400 pairs from the migrated pool. Concepts → **Concept Hygiene** shows an *Upkeep* summary and why each pair was suggested.
- `./rf prune-concepts` lists concepts with no papers and suggests which to delete (leftover files and probes, or entries with no description, notes or links); `--apply --slug <slug>` (or `--suggested`) deletes them, refusing any that have papers or notes.
- **Metadata Repair** in Queue & Health and `./rf repair-metadata`: suggests title, author, DOI, venue and date fixes from Crossref, arXiv and DBLP (exact DOI match, or title similarity ≥ 0.92). Nothing changes until you apply a suggestion; a DOI another paper already has is refused and flagged as a possible duplicate.

### Fixed
- Citation exports now cover exactly what the Library shows: they ignored the **Archived**, **Stale Gems** and **Retracted** filters.
- Paper and concept links inside Markdown (concept pages, surveys, Emerging Signal primers, deep-read text) open the paper or concept again; they had become empty links that reloaded the app.
- Creating a topic whose slug already exists now answers with a clear "already exists" error instead of a server error.
- Duplicate check on import (External Search, browser extension): a near-identical title is now found anywhere in the library, not only among the papers with the most similar abstracts, so papers that share a boilerplate abstract no longer hide a real title match.
- Concept cards and merge suggestions show descriptions as plain text instead of raw Markdown.

### Known issues
- **Chained merge suggestions lose a link.** When one suggestion folds concept A into B and another folds B into C, merging B into C first deletes the A → B suggestion with B, and a re-scan does not bring back A → C (A's similarity to the merged C can fall below the cutoff), so A stays a separate near-duplicate. Until this is fixed, merge from the start of the chain: A into B, then B into C. A stale Hygiene list (a second window) can also send a merge for a concept that is already gone; it fails with "Source or target concept not found" and the page shows no message.
- **Links to a merged concept's old page open nothing.** The old slug is kept as an alias of the surviving concept, but concept pages are looked up by their current slug only, so `[[concepts/<old-slug>|…]]` links elsewhere stop working after a merge.

### Upgrade notes
- Reload the unpacked extension so it picks up version 1.2.0 (the server also stars imports from older extension builds, but only 1.2.0 ticks **Queue deep-read** by default).
- Optional: `./rf queue-imports --dry-run`, then `./rf queue-imports`, to queue earlier imports.
- The database gains `papers.is_archived`, `starred_at`, `retraction_status`, `retraction_checked_at`, `metadata_checked_at`, `topics.is_archived` and the `metadata_suggestions`, `topic_primers` and `app_meta` tables; they are added automatically on first start (back up first, as always).
- `concepts` gains `overview_updated_at`, `overview_paper_count` and `overview_prev`. On first start, existing descriptions are dated to their concept's creation and today's paper count becomes the baseline, so only findings added since then make a description due. Concepts brought in by a vault import are left out of the new-concept duplicate check.
- Existing topics have no primer until you queue them: `./rf queue-primers --all-missing` (the daily sweep then writes 2 per run), or **Primer** on a topic card. The deep-read sweep needs web search for primers; without it they stay queued.
- Optional `.env` settings for **Synthesize Now**: `RF_PRIMER_PROVIDER` (`openai`, `gemini` or `anthropic`), `RF_PRIMER_OPENAI_MODEL` (default `gpt-6.x-sol`), `RF_PRIMER_GEMINI_MODEL` (default `gemini-x-neon`), `RF_PRIMER_ANTHROPIC_MODEL` (default `claude-opus-5-5`). An `x` in a model name means "the newest available".

## [1.1.0] — 2026-12-10

A new in-app PDF reader, accurate Key Figures, and one-click paper import from the browser. The reader and import ideas were inspired by [boyden/PaperDesk](https://github.com/boyden/PaperDesk) and written independently (no PaperDesk code is used; see [`docs/plans/paperdesk-overhaul.md`](docs/plans/paperdesk-overhaul.md)).

### Added
- **New in-app PDF reader** (Mozilla PDF.js with in-place save) with a resizable side panel:
  - **Highlights**: every highlight and note saved in the PDF, jump to page, **Append to Notes**, **Sync Notes**.
  - **Outline**: the PDF's table of contents, following your scroll position.
  - **Figures**: caption-anchored figures and tables, a floating zoomable figure window with previous/next, a pinned-figure strip, and jump-to-figure.
  - **References**: the parsed bibliography with *In Library* badges, 1-click resolve and import, and a reference card when you click an in-text citation.
  - **Ask this paper**: answers grounded in the paper's notes and page-tagged full text, with `[p. N]` citations, an optional page range, an attached passage or figure, an LLM provider menu, and a `$0` **Copy** handoff to a desktop agent.
  - Resume where you left off (per PDF), a text-selection popover (append to notes, ask), appearance that follows the app theme, and a warning with **Reload from disk** / **Overwrite with this version** when the file changed on disk after opening (e.g. edited in Preview).
- **Choose Key Figures in the reader**: ★ on any figure in the Figures tab (up to 4), with **Reset to automatic**. Your choice is never overwritten by automatic refreshes.
- **Direct browser import**: the extension's toolbar popup imports the paper you are viewing (DOI / arXiv / PubMed / bioRxiv / page metadata, or Page 1 of an open PDF tab) with a duplicate check, topic suggestions, optional deep-read queueing and the PDF attached, or attaches the PDF to an existing match. It complements **Open & Catch PDF**, which starts from inside Commonplace.
- **Reveal in Finder** and **Save As** (named `FirstAuthor_Year_slug.pdf`) in the reader header and on every attachment row.
- **Concepts**: Cross-Topic Bridges, Connected Concepts pills and a zero-CPU local ego-graph.
- API: `/api/ext/v1/resolve`, `/resolve-pdf` and `/import` (idempotent by `request_id`); per-PDF `figures`, `references`, `position`, `reveal` and `download` routes; `POST /api/papers/{slug}/ask`, `GET /api/ask/status`; `PUT /api/papers/{slug}/key-figures`; `GET /api/health`. Documented in [`docs/SCHEMAS.md`](docs/SCHEMAS.md) §6–7.
- CLI: `./rf refigure --slug <slug> | --all [--dry-run] [--include-curated]` re-detects figures and re-picks automatic Key Figures.
- Development: an offline pytest suite (128 tests, no network, temp data directory) and `scripts/test-server.sh`, an isolated test server on port 8766 that snapshots the database and clones `pdfs/`.

### Changed
- **Key Figures** (the paper page's figures, formerly "Extracted Figures") now come from the same caption-anchored detection as the reader: main-text figures by number (Figure 1 is usually the overview), then supplementary / extended-data figures, then tables. Repeated appendix labels and thin partial crops are skipped. Files are written as `pdfs/images/<slug>/key<N>_<label>.png`. Hand-curated sets (for example from deep reads) are kept.
- The extension fetches PDFs as a stream with a 150 MB cap, checks the `%PDF-` signature, and explains 401/403 responses.
- Version `1.1.0` in the backend, frontend and extension.

### Removed
- The Classic PDF reader and its reader-version toggle (the new reader is the only in-app reader; the stale `rf-reader-version` preference is cleared automatically).

### Fixed
- Key figures captured when a PDF was added were often a table, a single tile of a composite figure, or a raw embedded image.
- Author lists with parenthetical affiliation notes produced wrong first authors and fake authors, which leaked into cite keys and BibTeX / RIS / CSL-JSON exports.
- Night and sepia page filters never applied in the PDF viewer (PDF.js's CSP blocked the injected styles); night mode no longer inverts twice.
- *Ask My Library* now falls back between LLM providers correctly, uses updated default models, and shows synthesis errors.

### Security
- The local API rejects requests addressed to non-loopback hosts (DNS rebinding) and write requests from other websites (CSRF). Its own page, the Vite dev server, browser extensions and clients without an `Origin` header (curl, `./rf`, automations) are unaffected. Responses carry `nosniff`, `no-referrer` and `X-Frame-Options: SAMEORIGIN`.
- The extension's **Server** setting accepts only loopback addresses, so captured PDFs never leave your machine.

### Upgrade notes
- Database changes are additive and apply automatically on the next server start: new tables `pdf_figures`, `pdf_references`, `pdf_page_text` and `ext_import_requests`; new `paper_pdfs` columns (`content_sha256`, `last_page`, `last_position_json`, `last_opened_at`, `source_url`) and `papers.key_figures_json`.
- Rebuild the web app (`cd frontend && npm run build`) and restart the server.
- Reload the unpacked extension (`edge://extensions` or `chrome://extensions` → **Reload**) so it picks up version 1.1.0.
- Optional: re-pick older automatic Key Figures with `./rf refigure --all --dry-run`, then `./rf refigure --all` (about 1–11 s per PDF). It keeps figures chosen in the reader and hand-curated sets, and never deletes images other than its own `key<N>_*.png` files, so images embedded in notes stay intact.

## [1.0.0] — 2026-12-08

Initial public release of Commonplace: structured editorial briefings, 3-tier credibility screening, hybrid local search with an external literature split-view, an embedding-gated concept graph, emerging signals and primer pages, scheduled agent pipelines, the in-app PDF.js reader with multi-PDF attachments, the PDF Catcher browser extension, PI & lab intelligence, living surveys with scoped citation export, tracked-journal settings and an installable desktop PWA. See the [README](README.md) for details.

> Earlier `v2.x` tags belong to the private *Research Feed* history before the public restart at 1.0.0 and are not part of this changelog.

[1.3.0]: https://github.com/Shih-Yen/commonplace/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Shih-Yen/commonplace/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/Shih-Yen/commonplace/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Shih-Yen/commonplace/releases/tag/v1.0.0
