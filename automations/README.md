# Reproducing & Customizing Scheduled Automations

Commonplace separates **deterministic local infrastructure** (`./rf` CLI, SQLite + FTS5 + local ONNX embeddings, FastAPI + React UI) from **LLM agent curation** (4 modular scheduled tasks).

Because all state lives in local SQLite and every write contract is documented, **any AI coding agent** — Google Antigravity, Claude Code / Cowork, Codex, Cursor, or a headless cron runner — can run the exact same automated research pipeline by reading [`schedules.yaml`](schedules.yaml), [`skills/*/SKILL.md`](../skills/), and [`docs/SCHEMAS.md`](../docs/SCHEMAS.md).

---

## Pipeline Overview & Staggering

```mermaid
flowchart LR
    A["08:00 (every 2d)<br/>rf-daily-feed"] -->|"Discovers & ranks papers<br/>Writes v2 Digest"| DB[(SQLite + ONNX)]
    B["08:15 (daily)<br/>rf-inbox-sweep"] -->|"Gmail / Notion / GUI Inbox<br/>Queues deep-reads"| DB
    DB --> C["08:30 (daily)<br/>rf-deep-read-sweep"]
    C -->|"Full-text PDF reading<br/>Concept linking, descriptions,<br/>weekly hygiene + backup"| DB
    D["09:00 (Mon/Thu, optional)<br/>rf-linkedin-sweep"] -->|"Bounded read-only scan"| DB
```

| Automation ID | Default Schedule | Required Tools | Optional Plugins | Skill Spec |
| :--- | :--- | :--- | :--- | :--- |
| **`rf-daily-feed`** | `0 8 */2 * *` *(08:00 every 2 days)* | Shell, File R/W, Web Search | — | [`skills/daily-feed/SKILL.md`](../skills/daily-feed/SKILL.md) |
| **`rf-inbox-sweep`** | `15 8 * * *` *(08:15 daily)* | Shell, File R/W | Gmail (`readonly`), Notion MCP, Web Search | [`skills/inbox-sweep/SKILL.md`](../skills/inbox-sweep/SKILL.md) |
| **`rf-deep-read-sweep`** | `30 8 * * *` *(08:30 daily; concept hygiene inside it runs weekly)* | Shell, File R/W, Web Search *(for topic primers)* | `paperclip` CLI, Subagents | [`skills/deep-read-sweep/SKILL.md`](../skills/deep-read-sweep/SKILL.md) + [`skills/topic-primer/SKILL.md`](../skills/topic-primer/SKILL.md) |
| **`rf-linkedin-sweep`** *(optional)* | `0 9 * * 1,4` *(09:00 Mon/Thu)* | Browser subagent, Shell, File R/W | — | [`skills/linkedin-sweep/SKILL.md`](../skills/linkedin-sweep/SKILL.md) |

> **Why stagger by 15 minutes?** `rf-daily-feed` and `rf-inbox-sweep` both enqueue starred/high-priority papers into SQLite; running `rf-deep-read-sweep` 15 minutes later lets it pick up that morning's newly queued items in one pass without write contention.

---

## Customizing Your Schedule (Daily, Weekdays, Weekly, etc.)

The defaults in [`schedules.yaml`](schedules.yaml) are just starting points — you can change any task's cadence or time of day freely.

**No missed or duplicate papers when you change cadence:** `./rf sweep` automatically computes its lookback window from the timestamp of the last successful `daily-feed` run in SQLite and deduplicates against your library. Whether you run briefings daily, every 2 days, or once a week, it picks up cleanly where the previous run left off *(and you can always backfill a custom window manually with `./rf sweep --since YYYY-MM-DD`)*.

### Common Cadence Presets for `rf-daily-feed`

| Desired Cadence | Cron Expression | Recommended Pairings & Notes |
| :--- | :--- | :--- |
| **Daily** *(every morning at 08:00)* | `0 8 * * *` | Keep `rf-inbox-sweep` at `15 8 * * *` and `rf-deep-read-sweep` at `30 8 * * *`. Best for fast-moving fields like frontier AI/ML. |
| **Weekdays only** *(Mon–Fri at 08:00)* | `0 8 * * 1-5` | Optional: move `rf-inbox-sweep` (`15 8 * * 1-5`) and `rf-deep-read-sweep` (`30 8 * * 1-5`) to weekdays too so Monday's run catches weekend arXiv postings. |
| **Every 2 days** *(default)* | `0 8 */2 * *` | Good balance of freshness and token usage; pair with daily inbox + deep-read sweeps. |
| **Twice weekly** *(Mon & Thu at 08:00)* | `0 8 * * 1,4` | Increase `--top 50` to `--top 65` in the prompt if your topics are high-volume. |
| **Weekly digest** *(Mondays at 08:00)* | `0 8 * * 1` | If you also switch `rf-inbox-sweep` to weekly (`15 8 * * 1`), update the Gmail Scholar lookback in its prompt from `"last 2 days"` to `"last 8 days"`, and optionally bump `rf-deep-read-sweep` to `--limit 15`. |

### Shifting the Time of Day
To run the pipeline at a different hour (e.g., **06:30** before work or **22:00** overnight), shift all three morning tasks together while preserving the **15-minute stagger**:

```text
06:30  ->  30 6 * * *   (rf-daily-feed)
06:45  ->  45 6 * * *   (rf-inbox-sweep)
07:00  ->   0 7 * * *   (rf-deep-read-sweep)
```

### How to Apply a Custom Schedule
- **With an AI agent (easiest):** Just state your preferred cadence when asking the agent to register the automations — e.g., *"Set up the automations from `automations/schedules.yaml`, but run `rf-daily-feed` daily at 07:00 America/Los_Angeles and keep the 15-minute stagger."*
- **In Google Antigravity / Claude Code / Cowork:** Edit the `cron` expression and timezone directly when creating (or editing) the scheduled automation.
- **Keep your team/backup in sync:** Optionally edit the `cron` and `default_timezone` fields in [`schedules.yaml`](schedules.yaml) if you want your preferred cadence saved in version control.

---

## Setup Recipes by Platform

### Option 1 — Ask Your AI Agent to Set Everything Up Automatically (Fastest)
Open this cloned repository in **Google Antigravity**, **Claude Code / Cowork**, or another agent supporting scheduled tasks, and send:

> *"Read `automations/schedules.yaml` and `automations/README.md` in this repo, substitute `<REPO_ROOT>` with the actual absolute path of this repository and my local timezone, and create the `rf-daily-feed`, `rf-inbox-sweep`, and `rf-deep-read-sweep` scheduled automations for me (adjusting `rf-daily-feed` to daily if I prefer daily briefings, plus `rf-linkedin-sweep` if I want browser sweeps)."*

### Option 2 — Google Antigravity (`/automation`)
1. *(Optional)* Symlink the 4 skills into your Antigravity skills directory — the prompts also reference them directly by absolute path:
   ```bash
   mkdir -p ~/.agents/skills
   ln -s "$PWD/skills/daily-feed" ~/.agents/skills/rf-daily-feed
   ln -s "$PWD/skills/inbox-sweep" ~/.agents/skills/rf-inbox-sweep
   ln -s "$PWD/skills/deep-read-sweep" ~/.agents/skills/rf-deep-read-sweep
   ln -s "$PWD/skills/linkedin-sweep" ~/.agents/skills/rf-linkedin-sweep
   ln -s "$PWD/skills/topic-primer" ~/.agents/skills/rf-topic-primer
   ```
2. Invoke `/automation` for each entry in [`schedules.yaml`](schedules.yaml), pasting its `cron` (or your custom cadence from the table above), your local timezone, and its `prompt` (with `<REPO_ROOT>` replaced by your actual clone path).
3. **Optional plugins:**
   - Connect the **Gmail** plugin (`readonly`) for Google Scholar & LinkedIn newsletter emails.
   - Connect the **Notion** MCP server and set `NOTION_LINKS_DATA_SOURCE`, `NOTION_PROCESSED_PAGE_ID`, and `NOTION_SKIPPED_PAGE_ID` in `.env` if you use a Notion reading list.
   - Install `paperclip` (`pip` / skill) for fast biomedical & arXiv full-text lookup during deep-reads.
4. **Command allowlisting tip:** Approve `<REPO_ROOT>/rf` and `<REPO_ROOT>/.venv/bin/python` as allowed command prefixes. All skills intentionally avoid bash `for` loops, variable assignments, and `cat << EOF` heredocs so prefix-based approval works unattended.

### Option 3 — Claude Code / Claude Cowork (Scheduled Tasks)
1. Register each task from [`schedules.yaml`](schedules.yaml) as a scheduled task with your chosen `cron` and `prompt` (substituting `<REPO_ROOT>`).
2. Grant bash allowlist prefixes for `<REPO_ROOT>/rf`, `<REPO_ROOT>/.venv/bin/python`, and `curl` (for open-access PDF downloads in `rf-deep-read-sweep`).
3. If you don't use Gmail or Notion MCP, `rf-inbox-sweep` gracefully skips those sources and still sweeps items dropped into the Web GUI's **Queue & Health → Quick Inbox** (or clipped via the optional browser extension).

### Option 4 — DIY System `cron` / `launchd` + Headless CLI Agent
If you run a headless CLI agent (e.g., `claude -p`, `gemini -p`, or a custom runner), invoke it on your chosen cron schedule. For non-AI maintenance (backups & concept hygiene), you can also schedule plain shell cron jobs:
```cron
# Daily consistent SQLite online backup (+ optional cloud mirror) at 23:30
30 23 * * * /path/to/commonplace/scripts/backup.sh >> /path/to/commonplace/data/backup.log 2>&1
# Concept hygiene (tiers + merge suggestions); the deep-read sweep already runs it weekly, so this is
# only needed if you don't schedule that sweep
0 9 * * 0 /path/to/commonplace/rf hygiene --if-older-than 6 >> /path/to/commonplace/data/hygiene.log 2>&1
```

---

## Operational Invariants (Preserve When Customizing Prompts)

Every agent running against Commonplace **must** preserve these 6 invariants:

1. **Never set `is_read = true`:** Read state belongs strictly to the human reader. `upsert_papers_batch` and `save_digest` enforce `is_read = 0` on inserts.
2. **Never fabricate a deep-read from an abstract:** If a paywalled paper has no local PDF and cannot be fetched via `paperclip` or open access, call `./rf defer-paper --slug <slug> --reason "..."`. The paper appears in **Queue & Health → Deferred** where you can unblock it via drag-and-drop or the optional [Commonplace PDF Catcher](../extension/README.md) browser extension.
3. **Never scan for pending deep-reads by grepping files:** Always use `./rf queue --limit 10` (SQLite orders by starred → local PDF ready → confidence → oldest).
4. **Always resolve concepts before creating new ones, and describe new ones:** Call `./rf resolve-concepts --file <json>` (or `./rf resolve-concept "<name>" --desc "<1-sentence>"`, or rely on the built-in embedding gate in `writer.py`) so synonyms merge into existing hubs instead of fragmenting the concept graph, and pass an `overview` with every concept that does not exist yet.
5. **Always apply `config/quality-heuristics.md` before picking Top Picks / Big Picture themes:** Tier-3 caution venues (*Scientific Reports*, *Cureus*, *Heliyon*, *PLOS ONE*, *MDPI*, *Frontiers*) default to `low` and are barred from Peer-Reviewed Top Picks; empty "Potemkin" GitHub repos incur `-1.5`; every paper carries a crisp `confidence_reason` (`<= 160` chars) for the UI screening popover.
6. **Use prefix-matchable single CLI commands in unattended runs:** Write JSON files via file-write tools (never bash heredocs) and call `./rf save-deep-reads-dir --dir /tmp/rf_dr` in one command (never a bash `for` loop).

---

## Smoke-Testing Before Turning on Schedules

Run these 4 read-only / safe commands once to verify your environment before enabling unattended runs:

```bash
# 1. Verify DB, topics, sources, and embeddings
./rf stats

# 2. Test candidate discovery + embedding ranking + provenance enrichment (dry run)
./rf sweep --sources journals,topics,arxiv,authors --top 25 --out /tmp/rf_shortlist.json

# 3. Verify deep-read queue & inbox endpoints
./rf queue --limit 5
./rf inbox-list

# 4. Verify safe online SQLite backup
./rf backup
```
