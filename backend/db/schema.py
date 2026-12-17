"""SQLite schema, connection management, and FTS5 sync helpers."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from backend.config import DB_PATH

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    authors TEXT DEFAULT '',
    senior_author TEXT DEFAULT '',
    senior_author_role TEXT DEFAULT '',
    affiliation TEXT DEFAULT '',
    venue TEXT DEFAULT '',
    pub_date TEXT DEFAULT '',
    date_added TEXT DEFAULT '',
    doi TEXT DEFAULT '',
    arxiv_id TEXT DEFAULT '',
    biorxiv_id TEXT DEFAULT '',
    pmid TEXT DEFAULT '',
    pmcid TEXT DEFAULT '',
    url TEXT DEFAULT '',
    code_url TEXT DEFAULT '',
    has_code INTEGER DEFAULT 0,
    pdf_path TEXT DEFAULT '',
    figures_json TEXT DEFAULT '[]',
    confidence TEXT DEFAULT '',
    confidence_reason TEXT DEFAULT '',
    abstract TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    key_claims_json TEXT DEFAULT '[]',
    methods TEXT DEFAULT '',
    results TEXT DEFAULT '',
    limitations TEXT DEFAULT '',
    key_takeaway TEXT DEFAULT '',
    lemma TEXT DEFAULT '',
    plan_implication TEXT DEFAULT '',
    body_md TEXT DEFAULT '',
    user_notes TEXT DEFAULT '',
    modality TEXT DEFAULT '',
    datasets_json TEXT DEFAULT '[]',
    tags_json TEXT DEFAULT '[]',
    is_read INTEGER DEFAULT 0,
    is_starred INTEGER DEFAULT 0,
    user_feedback INTEGER DEFAULT 0,
    deep_read_status TEXT DEFAULT 'none',
    deep_read_date TEXT DEFAULT '',
    deferred_reason TEXT DEFAULT '',
    source_channel TEXT DEFAULT 'feed',
    is_non_paper INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi) WHERE doi != '';
CREATE INDEX IF NOT EXISTS idx_papers_arxiv ON papers(arxiv_id) WHERE arxiv_id != '';
CREATE INDEX IF NOT EXISTS idx_papers_date_added ON papers(date_added DESC);
CREATE INDEX IF NOT EXISTS idx_papers_pub_date ON papers(pub_date DESC);
CREATE INDEX IF NOT EXISTS idx_papers_deep_read ON papers(deep_read_status);
CREATE INDEX IF NOT EXISTS idx_papers_read ON papers(is_read);
CREATE INDEX IF NOT EXISTS idx_papers_starred ON papers(is_starred);
CREATE INDEX IF NOT EXISTS idx_papers_confidence ON papers(confidence);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    tier TEXT DEFAULT 'active',
    description TEXT DEFAULT '',
    scope_guards TEXT DEFAULT '',
    seed_queries_json TEXT DEFAULT '[]',
    color TEXT DEFAULT '#3b82f6',
    sort_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS paper_topics (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    is_primary INTEGER DEFAULT 0,
    score REAL DEFAULT 1.0,
    PRIMARY KEY (paper_id, topic_id)
);
CREATE INDEX IF NOT EXISTS idx_paper_topics_topic ON paper_topics(topic_id);

CREATE TABLE IF NOT EXISTS research_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    color TEXT DEFAULT '#6366f1',
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS paper_plans (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    plan_id INTEGER NOT NULL REFERENCES research_plans(id) ON DELETE CASCADE,
    relevance_note TEXT DEFAULT '',
    PRIMARY KEY (paper_id, plan_id)
);
CREATE INDEX IF NOT EXISTS idx_paper_plans_plan ON paper_plans(plan_id);

CREATE TABLE IF NOT EXISTS concepts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    canonical_name TEXT NOT NULL,
    aliases_json TEXT DEFAULT '[]',
    tier TEXT DEFAULT 'minor',
    overview TEXT DEFAULT '',
    key_papers_md TEXT DEFAULT '',
    open_questions TEXT DEFAULT '',
    connections_md TEXT DEFAULT '',
    body_md TEXT DEFAULT '',
    user_notes TEXT DEFAULT '',
    parent_id INTEGER REFERENCES concepts(id) ON DELETE SET NULL,
    paper_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_concepts_tier ON concepts(tier);
CREATE INDEX IF NOT EXISTS idx_concepts_paper_count ON concepts(paper_count DESC);

CREATE TABLE IF NOT EXISTS paper_concepts (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    contribution_note TEXT DEFAULT '',
    source TEXT DEFAULT 'agent',
    PRIMARY KEY (paper_id, concept_id)
);
CREATE INDEX IF NOT EXISTS idx_paper_concepts_concept ON paper_concepts(concept_id);

-- Concepts, topics and plans the user removed from a paper. Agents never re-link these
-- (backend/db/paper_concepts.py, backend/db/paper_labels.py); the user adding one back clears the row.
CREATE TABLE IF NOT EXISTS paper_concept_removals (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    removed_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (paper_id, concept_id)
);

CREATE TABLE IF NOT EXISTS paper_topic_removals (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    removed_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (paper_id, topic_id)
);

CREATE TABLE IF NOT EXISTS paper_plan_removals (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    plan_id INTEGER NOT NULL REFERENCES research_plans(id) ON DELETE CASCADE,
    removed_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (paper_id, plan_id)
);

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    color TEXT DEFAULT '#10b981',
    is_hidden INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS paper_collections (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    added_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (paper_id, collection_id)
);

CREATE TABLE IF NOT EXISTS paper_pdfs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    label TEXT DEFAULT 'Main Paper',
    file_path TEXT NOT NULL,
    orig_filename TEXT DEFAULT '',
    size_bytes INTEGER DEFAULT 0,
    is_primary INTEGER DEFAULT 0,
    annotations_json TEXT DEFAULT '[]',
    annotations_text TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now')),
    UNIQUE(paper_id, file_path)
);
CREATE INDEX IF NOT EXISTS idx_paper_pdfs_paper ON paper_pdfs(paper_id, is_primary DESC);

CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    date TEXT NOT NULL,
    title TEXT NOT NULL,
    covers TEXT DEFAULT '',
    is_read INTEGER DEFAULT 0,
    schema_version INTEGER DEFAULT 1,
    counts_line TEXT DEFAULT '',
    read_first_md TEXT DEFAULT '',
    run_character_md TEXT DEFAULT '',
    part_b_md TEXT DEFAULT '',
    emerging_md TEXT DEFAULT '',
    cross_run_md TEXT DEFAULT '',
    big_picture_json TEXT DEFAULT '[]',
    spotlights_json TEXT DEFAULT '[]',
    landscape_json TEXT DEFAULT '[]',
    emerging_links_json TEXT DEFAULT '[]',
    body_md TEXT DEFAULT '',
    paper_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_digests_date ON digests(date DESC);

CREATE TABLE IF NOT EXISTS digest_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    digest_id INTEGER NOT NULL REFERENCES digests(id) ON DELETE CASCADE,
    paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    paper_slug TEXT DEFAULT '',
    item_number INTEGER DEFAULT 0,
    is_starred INTEGER DEFAULT 0,
    tier TEXT DEFAULT 'notable',
    topic_slug TEXT DEFAULT '',
    plan_slug TEXT DEFAULT '',
    section_name TEXT DEFAULT '',
    headline TEXT DEFAULT '',
    tldr TEXT DEFAULT '',
    key_findings_json TEXT DEFAULT '[]',
    limitation TEXT DEFAULT '',
    lemma TEXT DEFAULT '',
    plan_connection TEXT DEFAULT '',
    carry_for_work TEXT DEFAULT '',
    excerpt_md TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_digest_items_digest ON digest_items(digest_id);
CREATE INDEX IF NOT EXISTS idx_digest_items_paper ON digest_items(paper_id);

CREATE TABLE IF NOT EXISTS surveys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    date TEXT DEFAULT '',
    question TEXT DEFAULT '',
    category TEXT DEFAULT '',
    survey_method TEXT DEFAULT '',
    body_md TEXT DEFAULT '',
    user_notes TEXT DEFAULT '',
    is_pinned INTEGER DEFAULT 0,
    status TEXT DEFAULT 'living',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS survey_papers (
    survey_id INTEGER NOT NULL REFERENCES surveys(id) ON DELETE CASCADE,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    PRIMARY KEY (survey_id, paper_id)
);

CREATE TABLE IF NOT EXISTS topic_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    track TEXT DEFAULT 'convergence',
    proposed_date TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    brief_md TEXT DEFAULT '',
    suggested_topic_slug TEXT DEFAULT '',
    supporting_paper_slugs_json TEXT DEFAULT '[]',
    independent_group_count INTEGER DEFAULT 1,
    status TEXT DEFAULT 'pending',
    notes TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS concept_merge_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    target_concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    similarity REAL NOT NULL,
    reason TEXT DEFAULT 'embedding_similarity',
    status TEXT DEFAULT 'pending',
    created_at TEXT DEFAULT (datetime('now')),
    UNIQUE(source_concept_id, target_concept_id)
);
CREATE INDEX IF NOT EXISTS idx_merge_status ON concept_merge_suggestions(status, similarity DESC);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    category TEXT DEFAULT '',
    url TEXT DEFAULT '',
    openalex_id TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    UNIQUE(name, kind)
);

CREATE TABLE IF NOT EXISTS researchers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    openalex_author_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    affiliation TEXT DEFAULT '',
    h_index INTEGER DEFAULT 0,
    works_count INTEGER DEFAULT 0,
    notes TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_researchers_name ON researchers(name);

CREATE TABLE IF NOT EXISTS topic_researchers (
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    researcher_id INTEGER NOT NULL REFERENCES researchers(id) ON DELETE CASCADE,
    role TEXT DEFAULT 'pi',
    status TEXT DEFAULT 'suggested',
    pi_score REAL DEFAULT 0.0,
    field_works REAL DEFAULT 0.0,
    field_cites INTEGER DEFAULT 0,
    recent_works REAL DEFAULT 0.0,
    local_count INTEGER DEFAULT 0,
    local_starred INTEGER DEFAULT 0,
    signature_papers_json TEXT DEFAULT '[]',
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (topic_id, researcher_id)
);
CREATE INDEX IF NOT EXISTS idx_topic_researchers_status ON topic_researchers(topic_id, status);

CREATE TABLE IF NOT EXISTS inbox_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT DEFAULT '',
    title TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    source TEXT DEFAULT 'manual',
    status TEXT DEFAULT 'pending',
    paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    created_at TEXT DEFAULT (datetime('now')),
    processed_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    status TEXT DEFAULT 'ok',
    window_start TEXT DEFAULT '',
    window_end TEXT DEFAULT '',
    papers_added INTEGER DEFAULT 0,
    papers_updated INTEGER DEFAULT 0,
    summary TEXT DEFAULT '',
    details_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);

CREATE TABLE IF NOT EXISTS ext_import_requests (
    request_id TEXT PRIMARY KEY,
    paper_id INTEGER,
    slug TEXT DEFAULT '',
    status TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS pdf_figures (
    pdf_id INTEGER NOT NULL REFERENCES paper_pdfs(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    label TEXT NOT NULL,
    kind TEXT DEFAULT 'figure',
    caption TEXT DEFAULT '',
    bbox_json TEXT DEFAULT '[]',
    image_path TEXT DEFAULT '',
    rules_version TEXT DEFAULT '',
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (pdf_id, label, page)
);

CREATE TABLE IF NOT EXISTS pdf_references (
    pdf_id INTEGER NOT NULL REFERENCES paper_pdfs(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    label TEXT DEFAULT '',
    text TEXT DEFAULT '',
    doi TEXT DEFAULT '',
    arxiv_id TEXT DEFAULT '',
    page INTEGER DEFAULT 0,
    bbox_json TEXT DEFAULT '[]',
    paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    PRIMARY KEY (pdf_id, idx)
);

CREATE TABLE IF NOT EXISTS pdf_page_text (
    pdf_id INTEGER NOT NULL REFERENCES paper_pdfs(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    content_sha256 TEXT DEFAULT '',
    text TEXT DEFAULT '',
    PRIMARY KEY (pdf_id, page)
);

CREATE TABLE IF NOT EXISTS embeddings (
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    text_hash TEXT NOT NULL,
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (entity_type, entity_id, field)
);
CREATE INDEX IF NOT EXISTS idx_embeddings_type ON embeddings(entity_type, field);

-- Metadata repair (backend/ingest/metadata_repair.py): proposed fixes from Crossref / arXiv /
-- DBLP that you apply or dismiss. Nothing is changed on papers until a suggestion is applied.
CREATE TABLE IF NOT EXISTS metadata_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    current_value TEXT DEFAULT '',
    proposed_value TEXT NOT NULL,
    source TEXT DEFAULT '',
    basis TEXT DEFAULT '',
    similarity REAL DEFAULT 0,
    note TEXT DEFAULT '',
    status TEXT DEFAULT 'pending',
    created_at TEXT DEFAULT (datetime('now')),
    decided_at TEXT DEFAULT '',
    UNIQUE(paper_id, field, proposed_value)
);
CREATE INDEX IF NOT EXISTS idx_metadata_suggestions_status ON metadata_suggestions(status, paper_id);

-- Topic primers (backend/ingest/primers.py): a ~2-minute, source-grounded intro per topic.
-- status 'queued' = waiting for the daily agent run (a queued topic may already have an older primer).
CREATE TABLE IF NOT EXISTS topic_primers (
    topic_id INTEGER PRIMARY KEY REFERENCES topics(id) ON DELETE CASCADE,
    status TEXT DEFAULT 'queued',
    primer_md TEXT DEFAULT '',
    source TEXT DEFAULT '',
    model TEXT DEFAULT '',
    queued_at TEXT DEFAULT '',
    generated_at TEXT DEFAULT '',
    last_error TEXT DEFAULT '',
    updated_at TEXT DEFAULT (datetime('now'))
);

-- One-off app state (e.g. whether the default collections were seeded, so a default you delete stays deleted).
CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);

-- The reader's Ask: each answered question, kept with its paper until discarded. `in_chat` marks the
-- current conversation (sent with follow-ups); New chat clears unpinned ones and keeps pinned ones.
-- Pinned Q&As show on the paper page and are indexed with its notes.
CREATE TABLE IF NOT EXISTS paper_ask_exchanges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    meta_json TEXT DEFAULT '{}',
    compaction_json TEXT DEFAULT '',
    is_pinned INTEGER DEFAULT 0,
    in_chat INTEGER DEFAULT 1,
    is_discarded INTEGER DEFAULT 0,
    discarded_at TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_paper_ask_exchanges_paper ON paper_ask_exchanges(paper_id, in_chat);

-- FTS5 virtual tables (standalone; synchronized via Python helpers)
CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
    paper_id UNINDEXED,
    slug UNINDEXED,
    title,
    authors,
    venue,
    abstract,
    summary,
    key_claims,
    key_takeaway,
    lemma,
    plan_implication,
    limitations,
    user_notes,
    tags,
    datasets,
    tokenize = 'porter unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS concepts_fts USING fts5(
    concept_id UNINDEXED,
    slug UNINDEXED,
    canonical_name,
    aliases,
    overview,
    open_questions,
    body_md,
    user_notes,
    tokenize = 'porter unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS surveys_fts USING fts5(
    survey_id UNINDEXED,
    slug UNINDEXED,
    title,
    question,
    body_md,
    user_notes,
    tokenize = 'porter unicode61'
);
"""


def get_conn(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    conn = get_conn(db_path)
    conn.executescript(SCHEMA_SQL)
    # Lightweight additive schema migrations for existing DBs
    cols = {r[1] for r in conn.execute("PRAGMA table_info(topic_proposals)").fetchall()}
    if "track" not in cols:
        conn.execute("ALTER TABLE topic_proposals ADD COLUMN track TEXT DEFAULT 'convergence'")
    if "brief_md" not in cols:
        conn.execute("ALTER TABLE topic_proposals ADD COLUMN brief_md TEXT DEFAULT ''")

    pcols = {r[1] for r in conn.execute("PRAGMA table_info(papers)").fetchall()}
    for col, ddl in [
        ("senior_author", "TEXT DEFAULT ''"),
        ("senior_author_role", "TEXT DEFAULT ''"),
        ("affiliation", "TEXT DEFAULT ''"),
        # Where papers.figures_json came from: '' legacy, else {"source": "auto"|"user", "items": [...]}
        # (backend/pdf/key_figures.py).
        ("key_figures_json", "TEXT DEFAULT ''"),
        # Archived papers are hidden from Library, search, Ask and the deep-read queue, but keep
        # their links (digests, concepts, collections) and can be unarchived.
        ("is_archived", "INTEGER DEFAULT 0"),
        # When the paper was starred ('' = before v1.2.0; date_added stands in), for "Stale gems".
        ("starred_at", "TEXT DEFAULT ''"),
        # backend/ingest/retractions.py: '' unchecked, 'ok', 'retracted'.
        ("retraction_status", "TEXT DEFAULT ''"),
        ("retraction_checked_at", "TEXT DEFAULT ''"),
        # Last metadata-repair lookup ('' = never), so each scan moves on to unchecked papers.
        ("metadata_checked_at", "TEXT DEFAULT ''"),
    ]:
        if col not in pcols:
            conn.execute(f"ALTER TABLE papers ADD COLUMN {col} {ddl}")

    tcols = {r[1] for r in conn.execute("PRAGMA table_info(topics)").fetchall()}
    for col, ddl in [
        # Archived topics are paused (is_active = 0) and hidden from Topics & Plans and the
        # Library sidebar; papers keep their topic links.
        ("is_archived", "INTEGER DEFAULT 0"),
    ]:
        if col not in tcols:
            conn.execute(f"ALTER TABLE topics ADD COLUMN {col} {ddl}")

    dcols = {r[1] for r in conn.execute("PRAGMA table_info(digests)").fetchall()}
    for col, ddl in [
        ("schema_version", "INTEGER DEFAULT 1"),
        ("big_picture_json", "TEXT DEFAULT '[]'"),
        ("spotlights_json", "TEXT DEFAULT '[]'"),
        ("landscape_json", "TEXT DEFAULT '[]'"),
        ("emerging_links_json", "TEXT DEFAULT '[]'"),
    ]:
        if col not in dcols:
            conn.execute(f"ALTER TABLE digests ADD COLUMN {col} {ddl}")

    dicols = {r[1] for r in conn.execute("PRAGMA table_info(digest_items)").fetchall()}
    for col, ddl in [
        ("tier", "TEXT DEFAULT 'notable'"),
        ("topic_slug", "TEXT DEFAULT ''"),
        ("plan_slug", "TEXT DEFAULT ''"),
        ("tldr", "TEXT DEFAULT ''"),
        ("key_findings_json", "TEXT DEFAULT '[]'"),
        ("limitation", "TEXT DEFAULT ''"),
        ("lemma", "TEXT DEFAULT ''"),
        ("plan_connection", "TEXT DEFAULT ''"),
    ]:
        if col not in dicols:
            conn.execute(f"ALTER TABLE digest_items ADD COLUMN {col} {ddl}")

    # Reader v2 (docs/plans/paperdesk-overhaul.md, Phase 1): content hash for save-conflict
    # detection and server-side resume position. Written only by the reader endpoints.
    ppcols = {r[1] for r in conn.execute("PRAGMA table_info(paper_pdfs)").fetchall()}
    for col, ddl in [
        ("content_sha256", "TEXT DEFAULT ''"),
        ("last_page", "INTEGER DEFAULT 0"),
        ("last_position_json", "TEXT DEFAULT ''"),
        ("last_opened_at", "TEXT DEFAULT ''"),
        ("source_url", "TEXT DEFAULT ''"),
    ]:
        if col not in ppcols:
            conn.execute(f"ALTER TABLE paper_pdfs ADD COLUMN {col} {ddl}")

    ccols = {r[1] for r in conn.execute("PRAGMA table_info(concepts)").fetchall()}
    for col, ddl in [
        # Concept descriptions (backend/ingest/concept_upkeep.py): when `overview` was last written,
        # how many papers the concept had then, and the text it replaced (for a one-step revert).
        ("overview_updated_at", "TEXT DEFAULT ''"),
        ("overview_paper_count", "INTEGER DEFAULT 0"),
        ("overview_prev", "TEXT DEFAULT ''"),
        # Hidden by the user (backend/db/paper_concepts.py): links kept, but left out of paper pages,
        # the add box, search and related-concept lists, and agents stop linking it.
        ("is_hidden", "INTEGER DEFAULT 0"),
    ]:
        if col not in ccols:
            conn.execute(f"ALTER TABLE concepts ADD COLUMN {col} {ddl}")
    # Once per library: existing descriptions count as written when the concept was created, with
    # today's paper count as the baseline, so only findings added after creation make them due.
    if not conn.execute("SELECT 1 FROM app_meta WHERE key = 'concept_overview_baseline'").fetchone():
        conn.execute(
            "UPDATE concepts SET overview_updated_at = created_at, overview_paper_count = paper_count "
            "WHERE COALESCE(overview_updated_at, '') = ''"
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('concept_overview_baseline', datetime('now'))"
        )

    # Who linked a paper to a concept: 'agent' (saves and deep reads) or 'user' (the paper page).
    lcols = {r[1] for r in conn.execute("PRAGMA table_info(paper_concepts)").fetchall()}
    if "source" not in lcols:
        conn.execute("ALTER TABLE paper_concepts ADD COLUMN source TEXT DEFAULT 'agent'")

    # Collections hidden from the paper page's Collections row (still listed in Search & Library).
    colcols = {r[1] for r in conn.execute("PRAGMA table_info(collections)").fetchall()}
    if "is_hidden" not in colcols:
        conn.execute("ALTER TABLE collections ADD COLUMN is_hidden INTEGER DEFAULT 0")

    scols = {r[1] for r in conn.execute("PRAGMA table_info(surveys)").fetchall()}
    for col, ddl in [
        ("is_pinned", "INTEGER DEFAULT 0"),
        ("status", "TEXT DEFAULT 'living'"),
    ]:
        if col not in scols:
            conn.execute(f"ALTER TABLE surveys ADD COLUMN {col} {ddl}")
    # Seed the default workflow collections once per library. They are ordinary collections after
    # that: rename, recolor or delete them in Search & Library, and a deleted one stays deleted.
    if not conn.execute("SELECT 1 FROM app_meta WHERE key = 'default_collections_seeded'").fetchone():
        defaults = [
            ("cite-in-grant", "Cite in Grant", "Papers flagged for grant proposals", "#f59e0b"),
            ("baseline", "Baselines & Benchmarks", "Key baselines and benchmark studies", "#3b82f6"),
            ("must-read", "Must Read", "High-priority reading list", "#ef4444"),
        ]
        conn.executemany(
            "INSERT OR IGNORE INTO collections (slug, name, description, color) VALUES (?, ?, ?, ?)",
            defaults,
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('default_collections_seeded', datetime('now'))"
        )
    # Seed paper_pdfs from existing papers.pdf_path (idempotent)
    conn.execute(
        """
        INSERT OR IGNORE INTO paper_pdfs (paper_id, label, file_path, orig_filename, is_primary)
        SELECT id, 'Main Paper', pdf_path, pdf_path, 1
        FROM papers
        WHERE pdf_path IS NOT NULL AND pdf_path != ''
        """
    )
    conn.commit()
    return conn


def sync_paper_fts(conn: sqlite3.Connection, paper_id: int) -> None:
    row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    conn.execute("DELETE FROM papers_fts WHERE paper_id = ?", (paper_id,))
    if not row:
        return
    claims = " ".join(json.loads(row["key_claims_json"] or "[]"))
    tags = " ".join(json.loads(row["tags_json"] or "[]"))
    datasets = " ".join(json.loads(row["datasets_json"] or "[]"))
    ann_rows = conn.execute(
        "SELECT annotations_text FROM paper_pdfs WHERE paper_id = ? AND annotations_text != ''",
        (paper_id,),
    ).fetchall()
    ann_blob = "\n".join(r[0] for r in ann_rows if r[0])
    try:
        qa_rows = conn.execute(
            "SELECT question, answer FROM paper_ask_exchanges WHERE paper_id = ? AND is_pinned = 1 AND is_discarded = 0 ORDER BY id",
            (paper_id,),
        ).fetchall()
    except sqlite3.OperationalError:  # a database that predates Ask history
        qa_rows = []
    qa_blob = "\n".join(f"Q: {q['question']}\nA: {q['answer']}" for q in qa_rows)
    notes_combined = "\n".join(x for x in (row["user_notes"] or "", ann_blob, qa_blob) if x)
    conn.execute(
        """
        INSERT INTO papers_fts (
            paper_id, slug, title, authors, venue, abstract, summary,
            key_claims, key_takeaway, lemma, plan_implication, limitations,
            user_notes, tags, datasets
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            row["slug"],
            row["title"] or "",
            " ".join(
                x for x in (
                    row["authors"] or "",
                    row["senior_author"] if "senior_author" in row.keys() else "",
                    row["affiliation"] if "affiliation" in row.keys() else "",
                ) if x
            ),
            row["venue"] or "",
            row["abstract"] or "",
            row["summary"] or "",
            claims,
            row["key_takeaway"] or "",
            row["lemma"] or "",
            row["plan_implication"] or "",
            row["limitations"] or "",
            notes_combined,
            tags,
            datasets,
        ),
    )


def sync_concept_fts(conn: sqlite3.Connection, concept_id: int) -> None:
    row = conn.execute("SELECT * FROM concepts WHERE id = ?", (concept_id,)).fetchone()
    conn.execute("DELETE FROM concepts_fts WHERE concept_id = ?", (concept_id,))
    if not row:
        return
    aliases = " ".join(json.loads(row["aliases_json"] or "[]"))
    conn.execute(
        """
        INSERT INTO concepts_fts (
            concept_id, slug, canonical_name, aliases, overview, open_questions, body_md, user_notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            row["slug"],
            row["canonical_name"] or "",
            aliases,
            row["overview"] or "",
            row["open_questions"] or "",
            (row["body_md"] or "")[:20000],
            row["user_notes"] or "",
        ),
    )


def sync_survey_fts(conn: sqlite3.Connection, survey_id: int) -> None:
    row = conn.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    conn.execute("DELETE FROM surveys_fts WHERE survey_id = ?", (survey_id,))
    if not row:
        return
    conn.execute(
        """
        INSERT INTO surveys_fts (survey_id, slug, title, question, body_md, user_notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            row["slug"],
            row["title"] or "",
            row["question"] or "",
            (row["body_md"] or "")[:40000],
            row["user_notes"] or "",
        ),
    )


def rebuild_all_fts(conn: sqlite3.Connection) -> dict[str, int]:
    conn.execute("DELETE FROM papers_fts")
    conn.execute("DELETE FROM concepts_fts")
    conn.execute("DELETE FROM surveys_fts")

    p_ids = [r[0] for r in conn.execute("SELECT id FROM papers").fetchall()]
    for pid in p_ids:
        sync_paper_fts(conn, pid)

    c_ids = [r[0] for r in conn.execute("SELECT id FROM concepts").fetchall()]
    for cid in c_ids:
        sync_concept_fts(conn, cid)

    s_ids = [r[0] for r in conn.execute("SELECT id FROM surveys").fetchall()]
    for sid in s_ids:
        sync_survey_fts(conn, sid)

    conn.commit()
    return {"papers": len(p_ids), "concepts": len(c_ids), "surveys": len(s_ids)}
