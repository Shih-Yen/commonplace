export interface TagChip {
  slug: string
  name: string
  color: string
  is_primary?: boolean | number
  /** Topics and plans on the paper page carry their description (hover text). */
  description?: string
}

export interface PaperSummary {
  id: number
  slug: string
  is_archived?: boolean
  // '' never checked (or no OpenAlex record), 'ok', 'retracted'
  retraction_status?: string
  retraction_checked_at?: string
  title: string
  authors: string
  senior_author?: string
  senior_author_role?: 'corresponding' | 'last' | string
  affiliation?: string
  venue: string
  source_type?: 'peer_reviewed' | 'preprint' | 'caution_venue' | 'news' | string
  venue_tier?: number
  pub_date: string
  date_added: string
  doi: string
  arxiv_id: string
  url: string
  code_url: string
  has_code: boolean
  pdf_path: string
  figures: string[]
  confidence: string
  confidence_reason: string
  summary: string
  key_takeaway: string
  lemma: string
  plan_implication: string
  modality: string
  datasets: string[]
  tags: string[]
  is_read: boolean
  is_starred: boolean
  user_feedback: number
  deep_read_status: 'none' | 'pending' | 'complete' | 'deferred'
  deep_read_date: string
  deferred_reason: string
  source_channel: string
  has_notes: boolean
  topics: TagChip[]
  plans: TagChip[]
  collections: TagChip[]
  concept_count: number
  search_score?: {
    rrf: number
    semantic: number
    bm25_rank?: number | null
  }
}

export interface PaperPdfAnnotation {
  page: number
  kind: string
  quote: string
  note: string
  /** [x0, y0, x1, y1] in PDF user space (origin bottom-left), when known. */
  rect?: number[]
}

export interface PdfReadingPosition {
  page?: number
  top?: number | null
  sha256?: string
}

export interface PdfFigureItem {
  pdf_id: number
  pdf_label?: string
  is_primary?: boolean
  page: number
  label: string
  kind: 'figure' | 'table' | string
  caption: string
  bbox: number[]
  image_path: string
  image_url: string
  rules_version?: string
}

/** A figure in the paper's figure catalog, by its catalog key (pdf_figures primary key). */
export interface KeyFigureRef {
  pdf_id: number
  page: number
  label: string
}

/**
 * Where the paper page's key figures come from: picked automatically, chosen in the reader,
 * hand-curated (e.g. by a deep read) or an older automatic capture ("legacy").
 */
export interface KeyFiguresState {
  source: 'auto' | 'user' | 'curated' | 'legacy' | ''
  items: KeyFigureRef[]
  max: number
}

export interface PdfReferenceItem {
  pdf_id: number
  idx: number
  label: string
  text: string
  doi: string
  arxiv_id: string
  page: number
  bbox: number[]
  paper_id: number | null
  paper_slug?: string | null
  paper_title?: string | null
}

export interface AskProviderOption {
  /** `openai` for the provider's default model, `openai:<model>` for another model on its menu. */
  id: string
  provider?: string
  model: string
  configured: boolean
  default?: boolean
}

export interface AskStatus {
  has_provider: boolean
  provider: string | null
  model: string | null
  providers?: AskProviderOption[]
}

/** One answered question in the reader's Ask, kept with its paper until discarded. */
export interface AskExchange {
  id: number
  question: string
  answer: string
  provider?: string | null
  web?: boolean
  sources?: { url: string; title: string }[]
  included_pages: number[]
  unverifiable_pages?: number[]
  compacted?: boolean
  history_dropped?: number
  pdf_id?: number | null
  scope?: string
  is_pinned: boolean
  /** Part of the current conversation (sent with follow-ups). */
  in_chat: boolean
  created_at: string
}

export interface AskHistory {
  /** The current conversation, oldest first. */
  chat: AskExchange[]
  /** Pinned Q&As from earlier chats, newest first. */
  pinned: AskExchange[]
  compaction: Record<string, unknown> | null
  undo?: { cleared: number[]; kept: number[] }
}

export interface PaperAskResponse {
  question: string
  mode: 'synthesized' | 'handoff' | 'too_long'
  provider?: string | null
  answer?: string | null
  error?: string | null
  estimate?: number
  limit?: number
  total_pages?: number
  included_pages: number[]
  unverifiable_pages?: number[]
  suggestions?: string[]
  handoff_prompt: string
  /** Whether the model was allowed to search the web, and the pages it used. */
  web?: boolean
  sources?: { url: string; title: string }[]
  /** Follow-ups: earlier exchanges sent verbatim, left out to fit, and the provider's compaction state. */
  history_used?: number
  history_dropped?: number
  compaction?: Record<string, unknown> | null
  compacted?: boolean
  /** The answered question as saved with the paper. */
  exchange?: AskExchange | null
}

export interface PaperPdfAttachment {
  id: number
  label: string
  file_path: string
  orig_filename: string
  size_bytes: number
  is_primary: boolean
  annotations: PaperPdfAnnotation[]
  annotations_count: number
  exists: boolean
  created_at: string
  /** Reader v2: hash of the file on disk (save-conflict detection). */
  content_sha256?: string
  /** Reader v2: server-side resume position (0 = never opened in v2). */
  last_page?: number
  last_position?: PdfReadingPosition
  /** SQLite UTC timestamp ('YYYY-MM-DD HH:MM:SS') of the last saved position. */
  last_opened_at?: string
}

export interface PaperDetail extends PaperSummary {
  abstract: string
  pdfs?: PaperPdfAttachment[]
  pinned_pi_topics?: { slug: string; name: string; researcher_id?: number; researcher_name?: string }[]
  /** Q&As pinned in the reader's Ask, newest first. */
  pinned_qa?: AskExchange[]
  key_claims: string[]
  methods: string
  results: string
  limitations: string
  body_md: string
  user_notes: string
  concepts: PaperConcept[]
  digests: {
    slug: string
    date: string
    title: string
    item_number: number
    headline: string
  }[]
  bibtex: string
}

export interface DigestSummary {
  id: number
  slug: string
  date: string
  title: string
  covers: string
  is_read: boolean
  schema_version?: number
  counts_line: string
  paper_count: number
}

export interface DigestKeyFinding {
  label: string
  detail: string
}

export interface DigestItem {
  id: number
  paper_id: number | null
  paper_slug: string
  item_number: number
  is_starred: number
  tier?: 'lead' | 'notable' | 'radar' | string
  topic_slug?: string
  plan_slug?: string
  topic_info?: { slug: string; name: string; color: string } | null
  plan_info?: { slug: string; name: string; color: string } | null
  section_name: string
  headline: string
  tldr?: string
  key_findings?: DigestKeyFinding[]
  limitation?: string
  lemma?: string
  plan_connection?: string
  carry_for_work: string
  excerpt_md: string
  paper_title?: string
  authors?: string
  senior_author?: string
  senior_author_role?: 'corresponding' | 'last' | string
  affiliation?: string
  is_tracked_pi?: boolean
  venue?: string
  source_type?: 'peer_reviewed' | 'preprint' | 'caution_venue' | 'news' | string
  venue_tier?: number
  pub_date?: string
  confidence?: string
  confidence_reason?: string
  paper_read?: number
  paper_starred?: number
  user_feedback?: number
  deep_read_status?: string
  pdf_path?: string
  has_code?: number
  code_url?: string
  url?: string
}

export interface DigestBigPictureItem {
  theme: string
  body: string
}

export interface DigestSpotlight {
  track?: 'peer_reviewed' | 'preprint' | string
  paper_slug: string
  label: string
  venue?: string
  source_type?: string
  venue_tier?: number
  confidence?: string
  confidence_reason?: string
  paper_read?: boolean
  authors?: string
  senior_author?: string
  senior_author_role?: 'corresponding' | 'last' | string
  affiliation?: string
  is_tracked_pi?: boolean
  finding: string
  takeaway: string
}

export interface DigestLandscapeItem {
  category: string
  title: string
  url?: string
  paper_slug?: string
  summary: string
  why_it_matters?: string
}

export interface DigestEmergingLink {
  proposal_slug?: string
  proposal_id?: number
  title: string
  track?: 'convergence' | 'horizon' | string
  status?: string
  note?: string
}

export interface DigestDetail extends DigestSummary {
  read_first_md: string
  run_character_md: string
  part_b_md: string
  emerging_md: string
  cross_run_md: string
  big_picture?: DigestBigPictureItem[]
  spotlights?: DigestSpotlight[]
  landscape?: DigestLandscapeItem[]
  emerging_links?: DigestEmergingLink[]
  body_md: string
  items: DigestItem[]
}

export interface ConceptTopicTag {
  slug: string
  name: string
  color: string
  count: number
}

export interface RelatedConcept {
  id: number
  slug: string
  canonical_name: string
  tier: string
  paper_count: number
  shared_papers: number
  primary_topic_name: string
  primary_topic_color: string
}

export interface ConceptSummary {
  id: number
  slug: string
  canonical_name: string
  aliases: string[]
  tier: 'hub' | 'minor' | 'archive'
  overview: string
  paper_count: number
  has_notes?: boolean
  similarity?: number
  topic_count?: number
  topics?: ConceptTopicTag[]
}

export interface ConceptOverviewStatus {
  due: boolean
  reason: '' | 'missing' | 'new_evidence'
  written_at: string
  new_findings: number
  new_papers: number
  has_previous: boolean
}

export interface ConceptUpkeep {
  last_hygiene_run: string
  descriptions_due: number
  descriptions_missing: number
  merge_suggestions_pending: number
  concepts_without_papers: number
}

export interface ConceptDetail extends ConceptSummary {
  overview_status?: ConceptOverviewStatus
  is_hidden?: boolean
  key_papers_md: string
  open_questions: string
  connections_md: string
  body_md: string
  user_notes: string
  topics?: ConceptTopicTag[]
  related_concepts?: RelatedConcept[]
  neighbor_edges?: { source: string; target: string; weight: number }[]
  papers: {
    id: number
    slug: string
    title: string
    authors: string
    venue: string
    pub_date: string
    confidence: string
    is_read: boolean
    is_starred: boolean
    deep_read_status: string
    contribution_note: string
  }[]
}

export interface MergeSuggestion {
  id: number
  similarity: number
  reason: string
  source_id: number
  source_slug: string
  source_name: string
  source_count: number
  source_overview: string
  target_id: number
  target_slug: string
  target_name: string
  target_count: number
  target_overview: string
}

export interface TopicItem {
  id: number
  slug: string
  name: string
  tier: string
  description: string
  scope_guards: string
  seed_queries: string[]
  color: string
  is_active: boolean
  is_archived?: boolean
  paper_count: number
  pinned_pi_count?: number
  primer_status?: 'none' | 'queued' | 'ready'
  primer_queued?: boolean
  primer_generated_at?: string
}

export interface TopicPrimer {
  topic_slug: string
  topic_name: string
  status: 'none' | 'queued' | 'ready'
  queued: boolean
  primer_md: string
  source: string
  model: string
  queued_at: string
  generated_at: string
  last_error: string
  unlinked_slugs?: string[]
  web_search?: boolean
  dead_links_removed?: string[]
}

export interface PrimerProviderStatus {
  available: boolean
  provider: string | null
  model: string | null
  providers: { id: string; model: string; configured: boolean }[]
}

export interface TopicResearcher {
  id: number
  openalex_author_id: string
  name: string
  affiliation: string
  h_index: number
  works_count: number
  role: 'pi' | 'rising' | string
  status: 'pinned' | 'suggested' | 'muted' | string
  pi_score: number
  field_works: number
  field_cites: number
  recent_works: number
  local_count: number
  local_starred: number
  signature_papers: {
    title: string
    year: number
    venue: string
    cites: number
    role: string
    in_lib?: boolean
  }[]
  library_papers?: {
    id: number
    slug: string
    title: string
    venue: string
    pub_date: string
    is_starred: boolean
    confidence: string
    in_topic: boolean
  }[]
}

export interface TopicResearchersResponse {
  topic_slug: string
  pinned: TopicResearcher[]
  suggested: TopicResearcher[]
  rising: TopicResearcher[]
  muted: TopicResearcher[]
}

export interface PlanItem {
  id: number
  slug: string
  name: string
  description: string
  color: string
  is_active: boolean
  paper_count: number
}

export interface ProposalItem {
  id: number
  slug: string
  title: string
  track: 'horizon' | 'convergence'
  proposed_date: string
  summary: string
  brief_md?: string
  supporting_paper_slugs: string[]
  supporting_papers?: {
    slug: string
    title: string
    authors: string
    venue: string
    pub_date: string
    confidence: string
    key_takeaway: string
    url: string
  }[]
  independent_group_count: number
  status: 'pending' | 'watch' | 'approved' | 'rejected'
  notes: string
}

export interface Stats {
  papers_total: number
  papers_unread: number
  papers_starred: number
  deep_complete: number
  deep_pending: number
  deep_deferred: number
  pdfs_count: number
  concepts_hub: number
  concepts_minor: number
  concepts_archive: number
  merge_suggestions_pending: number
  digests_total: number
  digests_unread: number
  surveys_total: number
  proposals_pending: number
  inbox_pending: number
  last_run: {
    task_name: string
    started_at: string
    status: string
    summary: string
  } | null
}

/** A concept on a paper (GET /api/papers/{slug}). `source` says who linked it. */
export interface PaperConcept {
  id: number
  slug: string
  canonical_name: string
  tier: string
  paper_count: number
  contribution_note: string
  source: 'agent' | 'user'
  /** The concept's description as plain text (up to 600 characters). */
  description?: string
}

/** A paper's topics and plans after an add or remove on the paper page. */
export interface PaperLabels {
  ok: boolean
  topics: TagChip[]
  plans: TagChip[]
}

/** One row of the paper page's add-concept box (GET /api/papers/{slug}/concept-options). */
export interface PaperConceptOption {
  slug: string
  canonical_name: string
  paper_count: number
  /** Why it is listed: "in 7 of 20 similar papers", "alias: UQ", "similar meaning", or "" (name match). */
  why: string
  exact?: boolean
  description?: string
}

export interface PaperConceptOptions {
  query: string
  options: PaperConceptOption[]
  /** The typed name, when no concept has exactly that name or alias. */
  create: string | null
  /** Name of the concept the typed text names exactly, when it is already on the paper. */
  already_linked: string | null
  hidden?: string | null
}

