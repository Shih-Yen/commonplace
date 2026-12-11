---
name: rf-topic-primer
description: Write source-grounded ~2-minute topic primers for Commonplace topics that are queued for one (up to 2 per run), as part of the daily deep-read sweep or on request.
---

# Commonplace — Topic Primer Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository)
**CLI wrapper:** `<REPO_ROOT>/rf`
**Runs:** at the end of the daily Deep-Read Sweep (`skills/deep-read-sweep/SKILL.md`, Phase 2.5), or when the user pastes a "write the primer now" prompt from the app.

A primer is a calm, ~2-minute introduction (400–650 words) to one research topic: what it is about, the mental models and trade-offs that matter, why it matters to the user's work, 3–5 papers in their library to start with, and 3–5 explainers worth their time. It must be grounded in 2–3 vetted sources and the user's library papers, never generic filler.

## Step 1 — What is queued
```bash
<REPO_ROOT>/rf primer-queue --limit 2
```
Returns `[{"slug", "name", "queued_at", "refresh"}]`, oldest request first (`refresh: true` = an older primer exists and the user asked for a new one). Write at most 2 primers per run. If the list is empty, stop.

**Web access is required.** If you cannot search and open web pages in this run, stop here and leave the topics queued (say so in the run summary). Never write a primer from memory alone.

## Step 2 — Instructions and context for one topic
```bash
<REPO_ROOT>/rf primer-context --slug <topic-slug>
```
Prints the exact structure and rules (the same ones the app's *Synthesize Primer Now* uses), the topic's description, scope guards and search queries, the user's research plans, and up to 25 library papers in the topic as `[[slug]]` lines with their takeaways.

## Step 3 — Research 2–3 vetted sources
- Prefer, in order: the authors' or labs' own explainer posts and project pages; university lecture notes, course pages or recorded talks; well-regarded tutorials or review articles; the landmark paper itself.
- Avoid SEO content farms, AI-generated listicles, vendor marketing and pages that need a login.
- **Open every link you will include** and make sure it loads and says what you claim. Use the canonical URL (no tracking parameters).
- Pick the 3–5 "Start here" papers only from the `[[slug]]` list printed in Step 2 (favor deep-read, high-confidence, foundational ones). Never invent a slug; unknown slugs are unlinked on save.

## Step 4 — Write and save
Write the Markdown with file-write tools (never `cat << EOF` heredocs) to `/tmp/rf_primer/<topic-slug>.md`, following the structure from Step 2 exactly (no top-level `#` title). Then save it in one direct command:
```bash
<REPO_ROOT>/rf save-primer --slug <topic-slug> --file /tmp/rf_primer/<topic-slug>.md
```
The answer reports `unlinked_slugs` (fix and save again if any of them were meant to be library papers). A saved primer leaves the queue and shows on the topic's card in **Topics & Plans → Primer**.

## Step 5 — Report
Mention the primers written (and any topics left queued, with the reason) in the sweep's `rf log-run --summary`.
