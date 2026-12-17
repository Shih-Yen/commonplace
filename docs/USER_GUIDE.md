# Commonplace — User Guide

A tab-by-tab handbook for every feature in the **Commonplace** Web GUI (`http://127.0.0.1:8765`), CLI (`./rf`), and optional browser extension.

> The screenshots show a demo library, not a real one: 18 pathology papers, 11 of them published and 7 made up for the demo (invented authors and institutions, no DOI). Summaries, takeaways and numbers are illustrative throughout. [`assets/screenshots/README.md`](assets/screenshots/README.md) lists the address of every screenshot and how to capture them again.

---

## Navigation & Reading Themes

The top bar contains six primary workspaces, a **Settings** gear icon, and a 3-way reading theme switcher (**Light · Warm Paper (Sepia) · Dark**) that persists locally without flash on reload. The **←** button left of the logo goes back to where you were (the paper you opened a concept from, the previous concept page, your Library search); a paper has its own **Back** at the top. The browser's Back button and the trackpad swipe work too. Tabs stay open in the background, so switching between them keeps your place.

Links open a place directly: `?tab=library` (or `digests`, `concepts`, `topics`, `surveys`, `queue`, `settings`) opens a tab, `?concept=<slug>` a concept page, and `?paper=<slug>` a paper on top of the tab, for example `http://127.0.0.1:8765/?tab=library&paper=chen2024uni`.

| Tab | What It Is For |
| :--- | :--- |
| **Digests** | Calm 3-tier periodic literature briefings (*The Big Picture*, Two-Track Top Picks, Lead / Notable / Radar, Broader Landscape) |
| **Search & Library** | Hybrid local search (BM25 + ONNX vectors), *Ask My Library*, External Search split-view, and scoped citation export |
| **Concepts** | Embedding-gated concept wiki (Hubs, Bridges, Minor, Archive) + Merge Hygiene suggestions |
| **Topics & Plans** | Manage active topics, semantic backfill, **Key Labs (Hall of Fame)**, Lab Pivot Radar, optional Research Plans, and Emerging Signals |
| **Surveys** | On-demand Living Surveys synthesized from your library + external literature, with full edit/pin/export controls |
| **Queue & Health** | Quick Inbox capture, Deferred paywalled PDF unblocking, Pending deep-read queue, Run Health log, and 1-click backups |
| **Settings (⚙)** | Audit, pause, edit, and add **Tracked Journals** across any academic discipline via live OpenAlex search |

---

## 1. Digests (Periodic Editorial Briefings)

![Daily Research Digest v2](assets/screenshots/01-digest.png)

Each digest is structured for a 6–10 minute high-signal scan rather than an endless paper dump:

- **The Big Picture:** Cross-cutting synthesis of the issue's dominant themes (never anchored on `low`-confidence preprints).
- **Two-Track Top Picks:** Separates **Peer-Reviewed** breakthroughs (Tier-1/Tier-2 `high`-confidence venues only) from verified **Preprints**.
- **3-Tier Coverage (`Lead` · `Notable` · `Radar`):** Sticky section jump bar at the top lets you jump directly to any tier or to *Broader Landscape* news.
- **Filters:** **All**, **⭐ Lead** (Lead-tier and starred papers) and **Unread** at the top, and one chip per topic (**All Topics** clears it). While a filter is on, the issue lists only the matching papers; *The Big Picture*, Top Picks, *Broader Landscape* and Emerging Signals come back with **All** and **All Topics**.
- **Density Toggle (`Editorial` / `Skim`):** Switch between full takeaways + lemmas + plan connections (`Editorial`) and ultra-compact one-liners (`Skim`).
- **Read / Unread Sync:** Unread papers display an indigo indicator and left stripe; marking read (`✓ Read`) syncs live between cards and the Paper Detail modal. **Commonplace never sets `is_read = true` automatically** — read state belongs strictly to you.
- **PI & Lab Bylines:** Displays corresponding/senior author and affiliation concisely on cards, subtly highlighting researchers tracked in your **Key Labs**.
- **Confidence Badges (`High` / `Medium` / `Low`):** Hover or click any confidence pill to inspect the deterministic screening basis (venue tier, OpenAlex provenance, GitHub repo code check).

---

## 2. Search & Library

![Search & Library — Hybrid Local Search, Facet Filters & Scoped Citation Export](assets/screenshots/02-search-library.png)

### Local Hybrid Search & Facet Filters
- Combines **SQLite FTS5 (BM25)** and **local 384-dim ONNX vector search** (`BAAI/bge-small-en-v1.5`) across titles, abstracts, deep-read syntheses, personal notes, pinned Ask Q&As, and synced PDF highlights.
- Switch search modes (**Hybrid · Semantic · Keyword**) and filter by Status (`Unread`, `Starred`, `Deep-Read`, `Has Code`, `Has PDF`, `Stale Gems`, `Retracted`, `Archived`), Confidence, Topic, Research Plan, Collection, Modality, Dataset, Venue, or Year range.
- Once you have more than 8 topics and plans, a **Filter topics & plans…** box above the sidebar list narrows it by name.
- **Archived** papers are hidden from results, search, Ask and exports until you tick the **Archived** filter.
- **Advanced search:** click **Advanced** for EndNote-style rows. Pick a field (Any field, Title, Author, Affiliation, Venue, Year, Abstract, Deep read, Notes & highlights, Dataset, DOI / arXiv / PMID), type a value, and combine rows with **AND**, **OR** or **NOT** (read left to right; start the first row with **Not** to exclude). Words in a row must all appear; put a phrase in "double quotes". Years take `2021`, `2019-2023`, `>=2020` or `<2015`. The query shows as an *advanced:* chip (click it to edit) and works together with the keyword box and the other filters; Ask, exports and the synthesis packet use it too.
- **Collections** work like tags: a paper can be in any number of them. Click **Manage** beside the sidebar's *Collections* heading to add a collection, rename one (click its name), change its color (click the dot), hide it from paper pages (the eye button; it stays in Search & Library) or delete it (its papers stay in your library). *Cite in Grant*, *Baselines & Benchmarks* and *Must Read* are only starting points; rename or delete them like any other.

### Ask My Library (`$0` Local Handoff or Optional LLM)
- Enter a research question and click **Ask My Library**.
- Retrieves the top matching papers and concept hubs locally.
- With no API key configured (`$0`), click **Copy Context for Antigravity / Agent** to paste a grounded 14-paper evidence packet into your coding agent. If you configure an optional key in `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, or local `OLLAMA_URL`), it synthesizes inline.

### External Literature Split-View
- Click **External Search** to open a side-by-side pane querying **OpenAlex**, **arXiv**, and **PubMed** simultaneously.
- Every external result runs through **4-way duplicate detection** (DOI, arXiv ID, normalized title, and ONNX semantic near-duplicate) and **deterministic credibility screening** before 1-click import into your library (optionally assigning a Topic).
- **Add & Deep-Read** (the main button) stars the paper and queues a full deep read, like a Quick Inbox save, so it gets the AI summary and assessment. **Add only** just adds it.

### Scoped Citation Export (`.bib` · `.ris` · `.json`)
- Click **`Export Citations (N) ▾`** in the results bar to export **only the papers matching your active filter** (e.g., one Collection, Starred papers, a Topic, a Research Plan, a Search query, or the full library):
  - **BibTeX (`.bib`)** — LaTeX, Overleaf, Typst, Zotero (deterministic collision-free citekeys like `huh2024platonic`, `@article` / `@inproceedings` / `@misc` typing).
  - **RIS (`.ris`)** — EndNote (double-click imports directly on macOS), Zotero, Paperpile, Mendeley.
  - **CSL-JSON (`.json`)** — Pandoc, Quarto, Zotero, Obsidian.
- Export buttons are also available on every **Topic**, **Research Plan**, **Living Survey**, and individual **Paper Detail** modal.
- **Synthesis packet** (same menu): **Copy synthesis packet** puts one Markdown block on the clipboard for drafting a related-work section or grant: an *At a glance* list, then per paper its citekey, authors, venue and link, takeaway, lemma, key claims, limitations, plan implication, your notes and your PDF highlights with page numbers (or the abstract when there is no deep read yet). Citekeys match the BibTeX export of the same selection, so `[@key]` (Pandoc / Quarto) or `\cite{key}` (LaTeX) just works. **Download packet (.md)** saves it with the BibTeX appended. Up to 300 papers, oldest first.

---

## 3. Paper Detail, Multi-PDF Reader & Highlights

![Search & Library with Paper Detail Drawer](assets/screenshots/02-library-modal.png)

Click any paper anywhere in the app to open the slide-over **Paper Detail** drawer:

- **Quick Actions:** `Mark Read`, `Star`, `Queue Deep-Read` / `Deferred · Cancel`, `Not Relevant` (feeds negative taste penalty in future sweeps), `BibTeX` (1-click copy), and `Cite ▾` (download `.bib` / `.ris` / `.json`).
- **Topics:** a topic or plan opens Search & Library filtered to it. **×** (on hover) removes it from this paper after you confirm; agents will not add it back to that paper. **+ Add** lists your active topics and plans; the highlighted one's description shows under the list.
- **Collections:** a button adds the paper to a collection or takes it out; **+ New…** creates a collection and adds the paper to it. **Manage** renames, recolors, deletes or hides collections: a hidden one (the eye button) no longer shows on paper pages, except on papers already in it, and stays in Search & Library.
- **Concepts:** see [§4](#4-concepts--hygiene).
- **Personal Notes & Marginalia:** your notes show formatted as Markdown: headings, bold, lists, tables, math and `[[paper-slug]]` / `[[concepts/slug]]` links you can click, so answers saved from Ask and appended highlights read cleanly. **Edit** (or a double-click on the notes) opens the Markdown in a box that grows with it; **Save Notes** (or Cmd/Ctrl+Enter) saves and shows it formatted again, and **Cancel** drops the changes. A paper without notes opens straight in the editor. Notes are stored and searched as plain Markdown, as before.
- **Pinned Q&A:** Q&As you pin in the reader's **Ask** are listed under Personal Notes, folded to one line; open it and click a question to read its answer. They are searched with your notes. Unpin or discard them in the reader.
- **Inline Confidence Editing:** Click the pencil icon beside the Confidence badge to adjust `High / Medium / Low` and your rationale anytime.
- **Pin PI to Key Labs:** Click **Pin to Key Labs** beside the senior/corresponding author to pin (or unpin) that PI across one or more active topics in one multi-select picker.
- **Multi-PDF Management:** Attach a primary PDF (`Main Paper`) plus any number of labeled supplemental PDFs (`Supplement`, `Rebuttal`, `Appendix`). Inline-rename labels, replace files in-place, promote any attachment to primary, or delete from disk.
- **Reveal & Save As:** Each attachment row has **Reveal** (shows the file in Finder) and **Save As** (downloads a copy named `FirstAuthor_Year_slug.pdf`, handy for colleagues or an external LLM).
- **Key Figures:** The paper page shows up to 4 **Key Figures**. They are picked automatically when a PDF is added, from the same caption-anchored detection the reader uses: main-text figures by number (Figure 1 is usually the overview), then supplementary figures, then tables. Partial crops and repeated appendix labels are skipped. To choose different ones, star them in the reader's **Figures** tab (see below); your choice is never overwritten by automatic refreshes, and hand-picked sets from deep reads are kept too.
- **Deep read queued:** While a paper waits for the deep-read sweep, a banner says what is still to come. Papers you import yourself (browser extension, External Search, reader references) start with the abstract as their summary and an automatic confidence score; the deep read replaces both. **Deep-read now ($0)** copies a prompt for Antigravity or Claude to deep-read the paper right away with the same skill as the sweep.
- **Archive & Delete:** The archive button (next to *Not Relevant*) hides a paper from Library, search, Ask and the deep-read queue while keeping its digest, concept and collection links; **Unarchive** brings it back. An archived paper's banner also offers **Delete permanently**, which removes the paper, its notes, its PDFs and its images after a confirmation (digests keep their text). Only a backup can bring it back.
- **Retracted:** If the retraction check (Queue & Health) finds that OpenAlex marks the paper retracted, the page shows a red **Retracted** banner and Library cards a **Retracted** badge.
- **Native App Plan B:** Click **Native App** to open the actual file on disk in macOS Preview (or your OS default PDF app). After saving in Preview, click **Sync Notes** to extract highlights via PyMuPDF and optionally append them to **Personal Notes**.
- **Optional browser extension:** If the [`extension/`](../extension/README.md) plugin is installed:
  - **Import to Library** from its toolbar popup on any article, DOI, arXiv, bioRxiv or PubMed page (or an open PDF tab). It resolves the metadata, checks your library for duplicates, suggests topics and attaches the PDF when it can, without going through the Inbox. **Star** and **Queue deep-read** are on by default, so the paper gets the same AI summary and assessment as a Quick Inbox save.
  - **`Open & Catch PDF`** buttons appear on papers without a PDF. They open the publisher page in a side-by-side window with your institutional SSO/VPN session, upload the PDF straight into Commonplace, delete the redundant `~/Downloads` copy *only after the upload succeeds*, and bring Commonplace back to the front.

### In-App Reader

Click **Read PDF** to open Mozilla's full PDF.js viewer inside Commonplace (highlights, FreeText notes, drawing, search, thumbnails), with a resizable side panel:

- **Saving:** **`Cmd+S`** (or **Save**) writes your annotated PDF back in place and indexes its highlights and sticky notes for search. If the file changed on disk after you opened it (for example, edited in Preview), the reader says so and offers **Reload from disk** or **Overwrite with this version**, so nothing is lost silently.
- **Resume:** The reader remembers your page per PDF and offers to resume there next time. Opening a paper never marks it as read.
- **Appearance:** The reader follows the app theme (**Light · Warm Paper · Dark**); the header switches it for the whole app.
- **Highlights:** Every highlight and note saved in the PDF, with jump-to-page and **Append to Notes** (copies them into **Personal Notes**). **Sync Notes** re-reads notes added in another app.
- **Outline:** The PDF's table of contents, with the current section highlighted as you scroll.
- **Figures:** Caption-anchored figures and tables (**Rescan** re-detects them).
  - Click a card to open a floating, zoomable figure window with previous/next and **Ask about this figure**. Clicking *Figure 2*, *Fig. 3a*, *Table 1* or *Supplementary Fig. S2* in the text opens the same window, whether it is a link or plain text, as long as the figure is in the list; a link that matches none opens this tab with a note.
  - **Pin** keeps one figure in a strip while you read the text about it; the crosshair jumps to it in the PDF.
  - **★** marks a figure as a Key Figure on the paper page (up to 4). The line above the list says where the current Key Figures came from, with **Reset to automatic** after you choose your own.
- **References:** The paper's bibliography. Entries already in your library are badged *In Library*; others can be resolved and imported in one click (starred and queued for a deep read). Clicking an in-text citation shows its reference card.
- **Ask this paper:** Ask about methods, proofs or assumptions. Answers are grounded in the paper's notes and page-tagged full text and cite pages as `[p. N]`; you can limit the page range or attach a selected passage or figure. The **Model** menu starts on **Auto** (your configured LLM, or the $0 handoff when there is none) and remembers your choice in this browser; if that provider's key is removed, it goes back to **Auto**. It lists each provider's models and marks its default: OpenAI `gpt-6-luna`, `gpt-6.1-terra` (default) and `gpt-6.2-sol`; Anthropic `claude-sonnet-5-5`; Gemini `gemini-4-hydrogen` (default) and `gemini-4-neon`. Auto uses the default of your preferred provider (`RF_ASK_PROVIDER`). `RF_<PROVIDER>_MODEL` in `.env` changes a default and `RF_<PROVIDER>_MORE_MODELS` adds models, such as a provider's flagship. **Web**, beside the Full PDF, Notes Only and Pages tabs, lets the model also search the web for what the paper does not cover, such as other methods or later results: it answers from the paper first with `[p. N]`, marks each statement that comes from the web, and lists the pages it used under the answer. With Web off (the default) the models answer from the paper only. Web is remembered like the model, and is off with Ollama or the $0 handoff. Searches cost extra on top of tokens: about $10 per 1,000 searches on OpenAI and on Anthropic (at most 5 per question), and on Gemini 5,000 free Google searches a month on a paid key, then $14 per 1,000; the search results also count as input tokens. If Anthropic answers that web search is turned off for your organization, an admin turns it on in the Claude Console. **Follow-ups:** each answer joins a conversation under the question box (newest first, earlier ones folded), and the next question is sent with the paper and the earlier questions and answers, so you can ask "and how does that compare with Table 3?". When the paper and the conversation outgrow the Ask budget (`RF_ASK_CONTEXT_TOKENS`), OpenAI compacts the earlier conversation itself while the paper is still sent in full; with Anthropic, Gemini or Ollama the oldest exchanges are left out, and the answer says so. **History, Pin and Discard:** every answered question is kept with the paper, so the conversation is still there when you switch side tabs, close the reader or come back another day. Each Q&A has **Pin** and **Discard**. **Discard** deletes it, and it is no longer sent with follow-ups. **New chat** clears every unpinned Q&A and starts over; pinned ones move to **Pinned** above the conversation, where they are shown but not sent with new questions (**Unpin** there removes one). Discard, Unpin and New chat each offer **Undo** for a few seconds. Pinned Q&As also appear on the paper page under **Pinned Q&A** and are searched with your notes; unpinned ones are not searched. **Save Answer to Personal Notes** still copies an answer into your notes, for rewriting in your own words. Without an LLM key (or by choice), **$0 Copy** puts the grounded context and your question on the clipboard for Antigravity or Claude.
- **Selecting text** shows a small popover to append the passage to Personal Notes or ask about it.
- The header also has **Reveal in Finder**, **Save As** (downloads the last saved version, so save first to include new highlights), **Native App** and a PDF switcher for papers with several attachments.

![In-App Mozilla PDF.js Reader with Highlight Sync](assets/screenshots/03-pdf-reader.png)

---

## 4. Concepts & Hygiene

![Cross-Topic Bridges & Static 1-Hop Local Graph](assets/screenshots/05-concepts-graph.png)

Commonplace automatically links papers to canonical concepts using an **embedding gate** (`cosine >= 0.85` reuses an existing concept instead of spawning synonyms):

- **On a paper's page:** the *Concepts* row under the topic and collection labels lists the paper's concepts. Hover one to see why the paper has it (the agent's note, or *Added by you*) and the concept's description. **×** removes it from this paper; agents will not add it back to that paper, and its finding line leaves the concept page. **+ Add** suggests up to 5 concepts carried by the paper's most similar papers, and, as you type, puts **Create concept "…"** first (highlighted, so Enter creates it) with your matching concepts below it (an alias or a similar meaning is named, so you can see an existing concept before making a duplicate). If you type a concept's exact name or alias, there is no Create row and Enter picks that concept. The highlighted concept's description shows under the list. Nothing is linked until you pick it. A new concept starts with a name only; the daily deep-read sweep writes its description, and weekly hygiene flags it if it duplicates another.

  ![+ Add on a paper's Concepts row, with suggestions from similar papers](assets/screenshots/09-add-concept.png)
- **Tiers & Cross-Topic Bridges:** Concepts are organized into **Hubs** (high-connectivity core ideas), **Cross-Topic Bridges** (concepts spanning `≥ 2` active topics), **Minor**, and **Archive**.
- **Connected Concepts & Static 1-Hop Local Graph:** Every concept page lists its **Topics Spanned** and top co-occurring concepts ranked by shared papers. Toggle **Local Graph** for an opt-in static SVG 1-hop ego-graph (zero idle CPU, hover highlighting, click any neighbor node to jump).
- **Merge Hygiene:** Review near-duplicate concept pairs suggested by local ONNX similarity, merge them in one click (preserving all paper links and aliases), or dismiss false positives. Each pair says why it was suggested; *new concept close to an existing one* flags concepts the daily feed created in the last 45 days that probably duplicate an older one. The daily deep-read sweep refreshes this list once a week (**Re-scan Duplicates** does it now).
  - *Chains:* if one pair folds A into B and another folds B into C, merge A into B first. Merging B into C first drops the A → B suggestion, and A stays a separate concept (a known issue, see the ROADMAP). Links to a merged concept's old name also stop opening for now.
- **Descriptions that keep up:** every new concept arrives with a short description, and the concept page says when its description was last updated. Once two or more papers have been added or deep-read since, the daily deep-read sweep rewrites it from the linked papers and their findings (up to 5 a day; the previous text is kept, and `./rf save-concept-overview --slug <slug> --revert` restores it). The **Upkeep** box at the top of Concept Hygiene shows the last weekly check, how many descriptions are due and how many concepts have no papers.
- **Hide a concept** you don't find useful: **Hide** at the top of its page keeps it on its papers but takes it out of paper pages, **+ Add**, search, Ask My Library and other concepts' connected lists, and agents stop adding it to papers. The **hidden** filter in the Concept Index lists hidden concepts; open one and click **Show** to bring everything back.
- **Concepts without papers** sit in the **Archive** tier, where a matching new paper can pick them up again. `./rf prune-concepts` lists them with a keep/delete suggestion; `./rf prune-concepts --apply --slug <slug>` deletes one (never one with papers or your notes).

---

## 5. Topics, Key Labs (Hall of Fame) & Emerging Signals

![Topics & Key Labs Hall of Fame](assets/screenshots/04-topics-labs.png)

- **Open a topic's papers:** Click a topic's or plan's name (or its *N papers →* link) to open **Search & Library** filtered to it. The **Filter topics & plans…** box at the top narrows both lists by name or description.
- **Archive / Delete topics:** The archive button on a topic card pauses the topic and hides it here and in the Library sidebar; its papers keep the topic. **Archived topics (N)** at the bottom lists them with **Unarchive** and **Delete** (permanent, after a confirmation; the papers stay in your library and only lose the topic).
- **Active Topics:** Each topic carries a natural-language description (embedded into ONNX vectors to score daily candidates), explicit `scope_guards`, and OpenAlex/arXiv `seed_queries`. Edit any topic inline to re-embed immediately.
- **Backfill Local:** Click **Backfill Local** on a new or edited topic to semantically rank your existing library with an interactive similarity slider and bulk-assign matching papers.
- **Key Labs (Hall of Fame):** Click **Key Labs** on any topic to:
  - Run **Auto-Discover Labs** (embedding-gated OpenAlex discovery separating Senior Lab PIs from Rising First Authors).
  - **Pin**, **Unpin**, **Mute** (with collapsible **Muted (N)** restore), or **Add by Name / OpenAlex ID**.
  - Inspect **In Our Library (N)** papers by each PI and pull their **180-day Recent Papers** from OpenAlex with 1-click import.
  - Pinned PIs are polled directly via `--sources authors` (buzzword-proof recall) and tracked by **Lab Pivot Radar** when a lab shifts into a new direction.
- **Research Plans (Optional Overlay):** Tie papers to active manuscripts, grants, or thesis aims without cluttering your general knowledge base. Leave empty if you only want topic-based tracking.
- **Topic primers:** the **Primer** button on a topic card opens a ~2-minute introduction: *In two minutes*, mental models, core trade-offs, why it matters to your work, 3–5 papers in your library to start with (clickable) and 3–5 explainers worth your time, grounded in 2–3 vetted sources. A topic without one shows **Add primer** (or **Primer queued**). Three ways to get it:
  - **Queue for daily agent run** (default, no API cost): topics you create here are queued automatically, and the scheduled deep-read sweep writes up to 2 queued primers per run with web research. **Refresh in daily agent run** asks for a new version; the current one stays until then.
  - **Synthesize Now**: writes it right away with a heavier API model and web search (by default the newest `gpt-6.x-sol` on OpenAI, else the newest `gemini-x-neon` on Gemini; needs a key in `.env`). It asks first, because these models cost more; dead links are unlinked before saving.
  - **Copy prompt ($0)**: paste it into Antigravity or Claude Code to write it now with the same instructions.
  Papers cited as `[[slug]]` that are not in your library are unlinked. Promoting an Emerging Signal keeps its primer.
  Primers are meant for coherent research subfields. The daily agent run skips broad watchlists of news, policy or funding (a *Broader AI* or *Science Policy & Funding* topic, say) unless you queue that topic's primer yourself.

  ![A topic primer](assets/screenshots/10-topic-primer.png)
- **Emerging Signals & Primers:** Surfaces **Convergence** clusters (multi-group momentum inside your scope) and **Horizon** signals (breakout trends outside your scope) with readable blog-style Primer pages you can **Promote to Active Topic**, **Watch**, or **Dismiss**.

---

## 6. Living Surveys (On-Demand Synthesis)

![Living Surveys with Cited Library Papers and Export](assets/screenshots/06-surveys.png)

Surveys turn your curated corpus into long-form synthesis memos, gap analyses, or grant background reviews:

- **Consistent Agent Skill (`skills/write-survey/SKILL.md`):** Ask your AI agent to synthesize a Living Survey on any question — it mines your local library (`./rf search`, deep-reads, notes, PDF highlights) first, supplements with external search using `config/quality-heuristics.md`, upserts key new papers, and saves atomically via `./rf save-survey`.
- **Daily-Feed Integration:** The `daily-feed` agent can check `./rf surveys` so daily briefings note when a new paper directly updates or challenges a pinned Living Survey.
- **Full Management Controls:** **Pin** key surveys to the top, set lifecycle status (**Living · Draft · Archived**), **Edit / Rename** title/category/question/Markdown inline, copy a **`$0` Refresh Prompt** for your agent, download as **`.md`**, **`Export Cited ▾`** (`.bib`/`.ris`/`.json`), create blank surveys (`+ New`), or delete (leaving cited library papers untouched).

---

## 7. Queue & Health + Settings

### Queue & Health

![Queue & Health — Inbox Capture, Safe Backups, Deferred & Pending Deep-Reads, Run Log](assets/screenshots/08-queue-health.png)

- **Quick Inbox Capture:** Paste any paper, blog, or LinkedIn URL (or clip from the browser extension) for ingestion on the next `rf-inbox-sweep`.
- **Safe SQLite & Config Backup:** Runs SQLite's online `.backup()` API (safe while live), mirrors your personal gitignored `config/{topics,plans,sources}.yaml`, and syncs snapshots + PDFs to your optional cloud backup directory (`RF_CLOUD_BACKUP_DIR`).
- **Deferred Deep-Reads:** Papers that the automated sweep couldn't fetch full text for (paywalls / HTTP 403) — never fabricated from abstracts. Unblock any row via **Open & Catch PDF** (with extension) or **drag-and-drop PDF**, or click **`×`** to cancel the deep-read while keeping the paper in your library.
- **Unfinished Reading:** three short lists with counts: **deep reads you haven't opened** (the notes are done, the paper is still unread), **papers starred 60+ days ago and still unread**, and **retracted papers**. *See all in Search & Library* opens the full list (the **Stale Gems** filter).
- **Check for retractions:** looks up starred, plan-linked and collected papers that have a DOI in OpenAlex (its `is_retracted` flag comes from Retraction Watch and Crossref), up to 400 per click, never-checked papers first. From the terminal: `./rf check-retractions` (add `--all` for every paper with a DOI).
- **Metadata Repair:** **Check 10 more papers** compares titles, authors, DOIs, venues and dates with Crossref (by DOI), arXiv (by ID, including the published DOI an arXiv preprint lists) or a Crossref + DBLP title search (accepted at title similarity of 0.92 or more). Each suggestion shows the old and new value and where it came from; **✓** applies it, **✕** dismisses it. Nothing changes until you apply. A DOI that another paper already has is refused and flagged as a possible duplicate. From the terminal: `./rf repair-metadata --limit 25` (or `--slug <slug>` for one paper).
- **Pending Deep-Read Queue & Run Health Log:** Inspect upcoming deep-read priority order and recent automation run status/summaries.

### Settings & Tracked Journals (⚙)

![Settings & Domain-Agnostic OpenAlex Journal Search](assets/screenshots/07-settings-sources.png)

- **Tracked Journals:** Polled without keyword filters via OpenAlex (`--sources journals`) and ranked semantically against your topics — catching flagship papers whose wording doesn't match seed keywords.
- **Domain-Agnostic OpenAlex Search:** Search OpenAlex's global journal index across **any discipline** (medicine, biology, mathematics, sociology, physics, economics, CS) and add verified OpenAlex IDs in one click.
- **Audit Controls:** Filter by category or `No ID` status, pause/resume individual journals, inline-edit OpenAlex IDs/notes, or remove journals. Every change syncs automatically to your local gitignored `config/sources.yaml`.

---

## 8. CLI Quick Reference

Run these from the repository folder; most print JSON.

| Command | What it does |
| :--- | :--- |
| `./rf stats` | Counts of papers, deep reads, concepts and digests |
| `./rf search "query"` | Searches your library (`--mode hybrid\|semantic\|keyword`, `--topic`, `--limit`) |
| `./rf lookup <DOI, arXiv ID or title>` | Finds a paper in OpenAlex and says whether it is already in your library |
| `./rf backup` | Same as **Run Backup** in Queue & Health: an online SQLite backup, your `config/*.yaml`, and the cloud mirror if set |
| `./rf queue --limit 10` | The pending deep-read queue, in the order the sweep takes it |
| `./rf queue-imports` | Queues deep reads for imported papers that never got one (`--dry-run` only lists them) |
| `./rf check-retractions` | Checks starred, plan-linked and collected papers for retractions (`--all` for every paper with a DOI, `--limit N`) |
| `./rf repair-metadata` | Suggests title, author, DOI, venue and date fixes (`--limit 25`, `--slug X`); nothing changes until you apply one in Queue & Health |
| `./rf refigure --slug X` | Detects a paper's figures again and re-picks its automatic Key Figures (`--all`, `--dry-run`); figures you starred in the reader are kept |
| `./rf hygiene` | Refreshes concept tiers and merge suggestions (`--if-older-than 7` skips a recent run) |
| `./rf prune-concepts` | Lists concepts with no papers; `--apply --slug X` deletes one |
| `./rf save-concept-overview --slug X --revert` | Restores a concept's previous description |
| `./rf queue-primers --slug X` | Queues (or refreshes) a topic's primer for the daily agent run (`--all-missing` for every topic without one) |
| `./rf discover-labs --topic X` | Same as **Auto-Discover Labs** for a topic (`--query` narrows it) |
| `./rf surveys` | Lists your Living Surveys (`--q "words"` searches them, `--slug X` shows one) |

The commands the scheduled agents use (`sweep`, `upsert-papers`, `save-digest`, `save-deep-read`, `resolve-concepts` and others) are listed in the README's [CLI Reference](../README.md#cli-reference-rf), and their JSON formats in [`SCHEMAS.md`](SCHEMAS.md).
