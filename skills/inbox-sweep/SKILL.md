---
name: rf-inbox-sweep
description: Sweep optional Gmail (Google Scholar alerts + LinkedIn newsletters), optional Notion inbox database, and Web GUI Quick Inbox items into Commonplace SQLite.
---

# Commonplace — Inbox Sweep Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository)
**CLI wrapper:** `<REPO_ROOT>/rf`
**JSON payload schemas:** See `docs/SCHEMAS.md`.

> Each source below (Gmail, Notion, GUI Inbox) is independent. If a user has not connected Gmail or Notion, skip that part cleanly and process the remaining sources.

## Rules
- Never set `is_read = true`.
- Ingested inbox items default to `is_starred: true` and `queue_deep_read: true` so they enter the prioritized deep-read queue.
- Read `config/topics.yaml` before relevance filtering. When in doubt on user-saved links, keep them.

## Part 1 — Gmail: Google Scholar Alerts & LinkedIn Newsletters
Use the installed `gmail` CLI (`readonly` commands only — never send/trash):

1. **Google Scholar "new articles" alerts** (skip `"new related research"`):
   ```bash
   gmail readonly search 'from:scholaralerts-noreply@google.com newer_than:2d subject:"new articles"' --max 20 --json
   ```
   Read matching messages (`gmail readonly read <query_or_id> --max 5`), extract titles/authors/URLs, filter for relevance against `config/topics.yaml`, resolve each via `rf lookup "<title or url>"`, skip if `already_in_db: true`, and prepare for upsert (`source_channel: "scholar-alert"`).

2. **LinkedIn Newsletters & Researcher Post Notifications** (explicitly excluding job alerts):
   ```bash
   gmail readonly search 'newer_than:2d (from:newsletters-noreply@linkedin.com OR (from:linkedin.com -from:jobalerts-noreply@linkedin.com ("new post" OR "shared a post" OR "published")))' --max 20 --json
   ```
   Extract any shared paper URLs (arXiv, DOI, journal, bioRxiv/medRxiv) or substantive research essays, resolve via `rf lookup`, and prepare for upsert (`source_channel: "linkedin-email"`).

## Part 2 — Notion Reading-List Database (Optional)
Read these IDs from `<REPO_ROOT>/.env` (skip Part 2 if unset or Notion MCP is not connected):
- `NOTION_LINKS_DATA_SOURCE` — Notion database data source URI (`collection://<uuid>`)
- `NOTION_PROCESSED_PAGE_ID` — Archive page UUID for processed items
- `NOTION_SKIPPED_PAGE_ID` — Page UUID for non-research links (appended as plain bullets)

1. Query via `notion-search` (`data_source_url: "<NOTION_LINKS_DATA_SOURCE>"`, `query: "links"`, `page_size: 25`, `max_highlight_length: 0`).
2. For each result, call `notion-fetch` to extract the URL (`userDefined:URL` or first URL in body).
3. Classify: research paper/preprint/technical review → resolve via `<REPO_ROOT>/rf lookup` and prepare for upsert (`source_channel: "notion"`), then move the Notion page to `<NOTION_PROCESSED_PAGE_ID>`.
4. Non-research link → append `- [Title](URL)` as plain text to `<NOTION_SKIPPED_PAGE_ID>` via `notion-update-page`, then move page to `<NOTION_PROCESSED_PAGE_ID>`.

## Part 3 — GUI Quick Inbox (`rf inbox-list`)
1. Run `<REPO_ROOT>/rf inbox-list` to get pending items dropped via the Web GUI.
2. Resolve each via `<REPO_ROOT>/rf lookup` (or `search_web` for blog/news URLs), upsert into `papers` (`source_channel: "inbox"`), and mark processed via `<REPO_ROOT>/rf inbox-done --id <id> --paper-slug <slug>`.

## Part 4 — Persist, Log & Backup
1. Run `<REPO_ROOT>/rf upsert-papers --file /tmp/rf_inbox_papers.json`.
2. Run `<REPO_ROOT>/rf log-run --task inbox-sweep --status ok --added N --summary "..."`.
3. Run `<REPO_ROOT>/rf backup` if any papers were added.
4. Return a 4–8 line concise summary (counts per source + any blocked/unresolvable items).
