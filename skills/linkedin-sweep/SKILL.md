---
name: rf-linkedin-sweep
description: Bounded, semi-automated LinkedIn home-feed sweep via Antigravity browser agent + newsletter setup guide for Commonplace.
---

# Commonplace — LinkedIn Feed Sweep Skill

**Project root:** `<REPO_ROOT>` (the cloned `commonplace` repository)
**CLI wrapper:** `<REPO_ROOT>/rf`
**JSON payload schemas:** See `docs/SCHEMAS.md`.

## Safety & Rate-Discipline Rules
1. **Bounded scroll only:** Inspect at most **25–30 recent posts** per run (recommended cadence: 2–3×/week, not aggressive hourly scraping).
2. **Respect checkpoints & login:** If LinkedIn displays a login screen, 2FA prompt, or anti-bot verification challenge, **pause immediately** and ask the user to complete it in the browser pane. Never attempt to bypass CAPTCHAs or bot checks.
3. **Never interact with posts** (no automated likes, comments, reposts, or follows). Read-only extraction only.

## Procedure

### 1. Launch Browser Subagent on Authenticated LinkedIn Feed
Delegate to the `browser` subagent (`Model: "flash"`):
- Navigate to `https://www.linkedin.com/feed/` (or `https://www.linkedin.com/feed/?sortBy=recent` if available).
- If not signed in, pause and ask the user to log in inside the browser pane.
- Scroll slowly down through the top **25–30 posts**, clicking `...more` only on posts that appear to be about AI, medicine, pathology, neuroimaging, spatial biology, genomics, clinical trials, or scientific tooling.
- Extract a JSON array of relevant posts:
  ```json
  [
    {
      "author": "Name",
      "author_headline": "Affiliation / Role",
      "post_url": "https://www.linkedin.com/feed/update/...",
      "text_excerpt": "Core claim / findings (<=600 chars)",
      "external_links": ["https://arxiv.org/abs/...", "https://doi.org/..."]
    }
  ]
  ```

### 2. Resolve & Deduplicate Extracted Papers / Insights
For each extracted post:
1. **If it links to a paper** (arXiv, bioRxiv, medRxiv, DOI, Nature/Science/Cell/NEJM/Lancet):
   - Resolve full bibliographic metadata via `rf lookup "<url or doi>"`.
   - If `already_in_db: true`: skip (or note LinkedIn buzz in summary).
   - If new: include author's LinkedIn commentary as context, assign matching active topics from `config/topics.yaml`, attach 1–3 concepts (resolved with `rf resolve-concepts`, with an `overview` for any new concept; see "Concepts on every paper" in `skills/daily-feed/SKILL.md`), and upsert via `rf upsert-papers` with `source_channel: "linkedin"`.
2. **If it is a high-signal non-paper research insight** (e.g. lab benchmark release, FDA/NIH policy update, dataset launch, substantive methodology thread by a tracked researcher):
   - Upsert as `is_non_paper: true, source_channel: "linkedin"` with `url: post_url`, `key_takeaway`, and matching active topics.

### 3. Log & Report
1. Run `rf log-run --task linkedin-sweep --status ok --added N --summary "..."`.
2. Return a concise 5–8 line summary of new items captured from LinkedIn.

---

## Companion Passive Route (Zero-Ban-Risk Setup)
To capture ~70% of LinkedIn research signal passively via Gmail (ingested daily by `rf-inbox-sweep`):
1. Subscribe to key researchers' **LinkedIn Newsletters** (LinkedIn Settings → Notifications → Network/Newsletters → Email ON).
2. Enable bell notifications (`🔔 All posts`) on top 10–15 researchers whose posts aren't mirrored on arXiv/blogs.
3. For ad-hoc browsing, drop any LinkedIn post URL into the GUI's **Queue & Health → Quick Inbox Capture** box.
