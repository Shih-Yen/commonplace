# Paper Concepts — See, Add and Remove a Paper's Concepts

| | |
|---|---|
| **Status** | Built 2026-12-12 on this branch (tests pass; tried on the 8766 test server with a copy of the library). Not merged or released. |
| **Branch** | `feat/paper-concepts` (from `main` @ `ddf0a5b`), worktree `research-feed-concepts` |
| **Evidence** | `exp/paper-graph` @ `196a7ec`: `experiments/paper_graph/suggest_test.py` (offline test of local suggestions) |
| **Target release** | `v1.3.0` (MINOR: backward-compatible feature + additive schema) |
| **Review** | Shared with Antigravity for reference (agent board, 2026-12-12): §4.3 touches `merge_concepts`, whose redesign (the chained-merge Known Issue) they own |

---

## 0. Decisions at a glance

1. **One concept bank.** The paper page edits links to the existing concepts. No second set of tags,
   and no topic-model layer in the interface.
2. **No new page, panel or tab.** The existing *Linked Concepts* chips on the paper page gain a
   remove button (×) and an add button (+). Everything else stays where it is.
3. **A removal sticks.** Agents keep assigning concepts as they do now, but never re-link a concept
   you removed from a paper. Adding it back yourself clears the removal.
4. **Suggestions are a shortlist, never automatic links.** The offline test (§1.2) found local
   suggestions useful to pick from, but not reliable enough to link concepts on their own.
5. **Typing searches the bank first; creating a concept comes last.** Matches show why they matched
   (an alias, or a similar meaning), so synonyms are found before a duplicate is made.

## 1. Where we start

### 1.1 What already exists

| Need | Today |
|---|---|
| Several concepts per paper | Yes. Agents link each paper they save or deep-read through the embedding gate (`_link_or_create_concept_gated`, `backend/ingest/writer.py`). Papers with concepts carry 4.5 on average. |
| Concepts shown on the paper page | Yes, read-only: *Linked Concepts (N)* chips (`PaperModal.tsx`, below Personal Notes). The section is hidden when a paper has none. |
| Why a paper has a concept | Stored per link (`paper_concepts.contribution_note`, filled for 4,852 of 7,616 links) and returned by `GET /api/papers/{slug}`, but never shown. |
| Synonym matching | `resolve_concept` (exact name/alias, then meaning + shared words) and `search_concepts` (keyword index over names, aliases and descriptions, plus meaning), both in the backend. |
| Add/remove/create on the paper page | Not possible. Collections already work this way on the same page (toggle chips + "+ New…"). |
| Who added a link; removals | Not recorded. Nothing removes a link except a merge or deleting the paper. |

Library numbers are from the Dec 11 copy: 3,169 real papers, 1,493 of them with no concepts (mostly
feed papers never deep-read), 1,851 concepts.

### 1.2 What the offline test found

On papers never deep-read (the kind that lack concepts), with the agents' links hidden:

- **The concepts of a paper's 20 most similar papers are the best simple signal.** The top 5 held
  40% of the agents' links (43% when combined with the paper-to-concept-description score, which is
  not worth the extra step yet). Citations added nothing.
- **Not good enough to link automatically.** No confidence level reached 80% precision against the
  agents' links, and in a hand check about one in five top suggestions was plainly wrong.
- **Good enough as a shortlist.** About half of the top suggestions fit the paper. They find what a
  paper is *about*; the agents' argument-level concepts (e.g. a recurring analytical failure mode)
  stay with the agents and with you.

## 2. What you will see

### 2.1 The concepts section

- **Placement:** directly under the Topics / Collections row, so a paper's labels sit together.
  (Today it is near the bottom, above the body. See §8, question 1.)
- **Always shown.** With no concepts it reads "No concepts yet" next to **+ Add**.
- **Chips as now** (name and paper count; click opens the concept). Each chip gets:
  - a small **×** on hover or keyboard focus: removes the concept from this paper at once, with no
    dialog; add it back with **+** if it was a slip;
  - a tooltip with the reason: the agent's one-line note if there is one, otherwise "Added by an
    agent", or "Added by you".
- No other visual difference between your links and the agents'.

### 2.2 The add box

**+ Add** turns into a small text field with a list under it (up to 8 rows, ↑/↓, Enter, Esc), styled
like the collection "+ New…" field.

- **Empty field: suggestions.** Up to 5 concepts from the paper's most similar papers, each with
  "in 7 of 20 similar papers". Nothing is linked until you pick one.
- **Typing: the bank.** The same search the Concepts page uses (names, aliases, descriptions, and
  meaning), up to 8 rows with paper counts. A row says why it matched when the name alone does not
  show it: "alias: UQ" or "similar meaning".
- **First row: Create concept "…"**, highlighted so Enter creates it, with the matching concepts
  below it; shown when no concept has exactly that name or alias. If the typed text is an exact
  name or alias, there is no Create row: that concept is the first row and Enter picks it, so the
  same concept cannot be created twice by retyping it. (Create was the last row at first; it moved
  to the top so that naming a new concept is one keystroke.)
- A concept you create starts with a name only. The daily deep-read run already writes descriptions
  for concepts that have none (`rf concept-queue`), and the weekly hygiene check flags it if it
  duplicates an existing concept.

### 2.3 What changes for agents

Nothing in their instructions. When an agent saves or deep-reads a paper, any concept you removed
from that paper is skipped, along with the finding line a deep read would have added to that
concept's page.

## 3. Data (additive)

In `init_db` (`backend/db/schema.py`), following the existing column-migration pattern:

- `paper_concepts.source TEXT DEFAULT 'agent'`: `agent` or `user`. Existing links become `agent`.
- New table:

```sql
CREATE TABLE IF NOT EXISTS paper_concept_removals (
    paper_id   INTEGER NOT NULL REFERENCES papers(id)   ON DELETE CASCADE,
    concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    removed_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (paper_id, concept_id)
);
```

A separate table rather than a status column on `paper_concepts`, so the dozen existing queries that
read links (search, bridges, upkeep, counts, the concept page) need no change.

## 4. Backend

### 4.1 Helpers (`backend/db/paper_concepts.py`)

A new module rather than `backend/db/concepts.py`, which `backend/db/search.py` would otherwise have to import in a cycle.

- `link_paper_concept(conn, paper_id, concept_id, note="", source="agent") -> bool`. Returns False
  and writes nothing if the pair is in `paper_concept_removals` and `source == "agent"`. With
  `source == "user"` it deletes the removal first, then inserts (`INSERT OR IGNORE`; a user adding a
  concept an agent already linked leaves the agent's note in place).
- `unlink_paper_concept(conn, paper_id, concept_id)`: deletes the link, records the removal, and
  deletes this paper's finding line (`- [[paper-slug]] (YYYY-MM-DD): …`) from the concept's
  `body_md`, using the pattern the deep-read writer already uses to replace it. A concept left with
  no papers drops to the Archive tier as today; nothing is deleted.
- `suggest_concepts(conn, paper_id, top=5)`: the 20 nearest real, unarchived papers
  that have concepts (cosine over the stored paper embeddings); score = similarity-weighted share of
  them carrying each concept. Excludes concepts already linked, removed for this paper, in the
  Archive tier, or with fewer than 2 other papers. No caching unless it measures over 150 ms on a
  library of live size.
- Both write helpers call `refresh_concept_counts_and_tiers` for the concept they touched.

### 4.2 Writers

Replace the three direct `INSERT OR IGNORE INTO paper_concepts` calls with `link_paper_concept`:

- `upsert_papers_batch` and the deep-read save in `backend/ingest/writer.py`. In the deep-read
  path, skip `append_findings` when the link was refused.
- `backend/migrate/import_vault.py`, for consistency.

`merge_concepts` keeps its own insert (see §4.3).

### 4.3 Merges (for Antigravity's review)

In `merge_concepts`, before the source concept is deleted (deleting it would cascade its removals
away): move each removal to the target unless that paper is linked to the target. One statement
plus a test. This is the only change in merge code, and it should fit whatever the chained-merge
redesign does.

### 4.4 API (`backend/api/main.py`)

| Route | Does |
|---|---|
| `GET /api/papers/{slug}/concept-options?q=` | Empty `q`: `{"options": [suggestions with "why"]}`. Otherwise `search_concepts` (all tiers except Archive, limit 8, leaving out concepts already on the paper) with `why` set from alias/meaning, the exact name/alias match first, and `"create": "<q>"` unless there is an exact match. |
| `POST /api/papers/{slug}/concepts` | Body `{"concept_slug": ...}` links an existing concept; body `{"name": ...}` (2–120 characters) links the exact name/alias match if there is one, otherwise creates a minor concept with that name and links it. Both as `source = 'user'`. Returns the paper's concepts and whether a concept was created. |
| `DELETE /api/papers/{slug}/concepts/{concept_slug}` | `unlink_paper_concept`; returns the paper's concepts. |

`GET /api/papers/{slug}` adds `source` to each concept. The local-only request guard
(`backend/api/security.py`) already covers new routes.

## 5. Frontend

- `types.ts`: `source: 'agent' | 'user'` on a paper's concepts.
- `api.ts`: `conceptOptions(slug, q)`, `addPaperConcept(slug, body)`, `removePaperConcept(slug, conceptSlug)`.
- `PaperModal.tsx`: move and extend the *Linked Concepts* section as in §2. Typing is debounced
  (150 ms). After add or remove, reload the paper and call `onUpdated`. Labels and `aria-label`s on
  ×, + and the field; the list is keyboard-operable.

## 6. Tests (`tests/test_paper_concepts.py`)

1. Add an existing concept: linked as `user`; paper count and tier refreshed.
2. Remove: link gone, removal recorded, the finding line gone from the concept page, tier Archive
   when it was the last paper.
3. After a removal, `upsert_papers_batch` and a deep-read save naming that concept neither re-link
   it nor append a finding. Other concepts in the same save still link.
4. Adding it back yourself clears the removal.
5. Create by name: an exact alias reuses the concept; a new name creates a minor concept with no
   description, which appears in `rf concept-queue` as missing.
6. Merge moves removals to the target, except where the paper is linked to the target.
7. Options: suggestions leave out linked, removed, Archive and single-paper concepts; typing an
   alias returns the concept with `why = "alias: …"`; an exact match suppresses `create`.
8. Schema: an older database gains the column and the table on `init_db`.

Runs under the existing `tests/conftest.py` isolation (temp DB, fake embedder, no network).

## 7. Docs and release

- `docs/USER_GUIDE.md` §4: concepts on the paper page (add, remove, create; removals stick).
- `docs/SCHEMAS.md`: a *Paper Concepts API* section; a field note in §1 and §3 that concepts the
  user removed from a paper are skipped.
- `CHANGELOG.md` (`v1.3.0`), `docs/ROADMAP.md`.
- Build and test in this worktree on port 8766 against a copy of the library; the live app on 8765
  is untouched. Merging, tagging, restarting live and pushing each wait for your OK.

**Out of scope:** editing from the concept page, bulk editing, editing an agent's note, automatic
linking of the 1,493 papers without concepts, the combined suggestion score, and any history view
of removals.

## 8. Decisions taken

1. **The concepts section moved up**, under the Topics / Collections row.
2. **Built without waiting for a review**; the plan was posted to Antigravity for reference.

## 9. Follow-ups built after the first review (2026-12-12)

From the user's first look at the paper page:

1. **Topics row.** Topic and plan chips open Search & Library filtered to them; **×** removes after a
   confirmation, with the same sticky-removal rule as concepts (`paper_topic_removals`,
   `paper_plan_removals`, `backend/db/paper_labels.py`); **+ Add** lists active topics and plans.
2. **Collections row** of its own, with **Manage** (the Library sidebar's collection manager) and a
   hide toggle (`collections.is_hidden`): hidden collections leave the paper page unless the paper is
   in them.
3. **Descriptions** in the concept add box (under the list, for the highlighted row) and in chip
   hovers (`description`, plain text, 600 characters).
4. **Back** across the app: `App.tsx` keeps a list of steps (tab, open paper, open concept, Library
   search) mirrored in the browser history; visited tabs stay mounted so going back keeps your place.
5. **Hide a concept** (asked for a broad hub the user finds unhelpful): `concepts.is_hidden` keeps the
   links but leaves the concept out of paper pages, the add box, search, related lists and the
   description queue, and refuses agent links. Chosen over unlinking it from every paper because it
   is undone with one click.

