import type {
  AskHistory,
  ConceptUpkeep,
  KeyFigureRef,
  KeyFiguresState,
  PaperConcept,
  PaperConceptOptions,
  PaperLabels,
  PrimerProviderStatus,
  TopicPrimer,
} from './types'

const BASE = ''

async function req<T>(url: string, opts?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${url}`, {
    headers: opts?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const txt = await res.text()
    throw new Error(txt || `HTTP ${res.status}`)
  }
  return res.json()
}

export const api = {
  stats: () => req<any>('/api/stats'),
  facets: () => req<any>('/api/facets'),

  digests: () => req<any>('/api/digests'),
  digest: (slug: string) => req<any>(`/api/digests/${encodeURIComponent(slug)}`),
  updateDigest: (slug: string, is_read: boolean) =>
    req<any>(`/api/digests/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify({ is_read }) }),

  papers: (params: Record<string, any>) => {
    const sp = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') sp.set(k, String(v))
    })
    return req<any>(`/api/papers?${sp.toString()}`)
  },
  paper: (slug: string) => req<any>(`/api/papers/${encodeURIComponent(slug)}`),
  updatePaper: (slug: string, body: Record<string, any>) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  // A paper's concepts on the paper page (docs/plans/paper-concepts.md)
  paperConceptOptions: (slug: string, q = '') =>
    req<PaperConceptOptions>(
      `/api/papers/${encodeURIComponent(slug)}/concept-options?q=${encodeURIComponent(q)}`,
    ),
  addPaperConcept: (slug: string, body: { concept_slug?: string; name?: string }) =>
    req<{ ok: boolean; concept_slug: string; created: boolean; concepts: PaperConcept[] }>(
      `/api/papers/${encodeURIComponent(slug)}/concepts`,
      { method: 'POST', body: JSON.stringify(body) },
    ),
  addPaperTopic: (slug: string, topicSlug: string) =>
    req<PaperLabels>(`/api/papers/${encodeURIComponent(slug)}/topics`, {
      method: 'POST',
      body: JSON.stringify({ topic_slug: topicSlug }),
    }),
  removePaperTopic: (slug: string, topicSlug: string) =>
    req<PaperLabels>(`/api/papers/${encodeURIComponent(slug)}/topics/${encodeURIComponent(topicSlug)}`, {
      method: 'DELETE',
    }),
  addPaperPlan: (slug: string, planSlug: string) =>
    req<PaperLabels>(`/api/papers/${encodeURIComponent(slug)}/plans`, {
      method: 'POST',
      body: JSON.stringify({ plan_slug: planSlug }),
    }),
  removePaperPlan: (slug: string, planSlug: string) =>
    req<PaperLabels>(`/api/papers/${encodeURIComponent(slug)}/plans/${encodeURIComponent(planSlug)}`, {
      method: 'DELETE',
    }),
  removePaperConcept: (slug: string, conceptSlug: string) =>
    req<{ ok: boolean; concepts: PaperConcept[] }>(
      `/api/papers/${encodeURIComponent(slug)}/concepts/${encodeURIComponent(conceptSlug)}`,
      { method: 'DELETE' },
    ),
  uploadPdf: (slug: string, file: File, opts?: { label?: string; replace_pdf_id?: number }) => {
    const fd = new FormData()
    fd.append('file', file)
    if (opts?.label) fd.append('label', opts.label)
    if (opts?.replace_pdf_id !== undefined) fd.append('replace_pdf_id', String(opts.replace_pdf_id))
    return req<any>(`/api/papers/${encodeURIComponent(slug)}/pdf`, { method: 'POST', body: fd })
  },
  metadataSuggestions: () => req<any>('/api/metadata-suggestions'),
  scanMetadata: (body: { limit?: number; slug?: string } = {}) =>
    req<any>('/api/metadata-suggestions/scan', { method: 'POST', body: JSON.stringify(body) }),
  applyMetadataSuggestion: (id: number) => req<any>(`/api/metadata-suggestions/${id}/apply`, { method: 'POST' }),
  dismissMetadataSuggestion: (id: number) => req<any>(`/api/metadata-suggestions/${id}/dismiss`, { method: 'POST' }),
  unfinishedReading: (limit = 8) => req<any>(`/api/reading/unfinished?limit=${limit}`),
  checkRetractions: (body: { scope?: 'key' | 'all'; limit?: number } = {}) =>
    req<any>('/api/reading/check-retractions', { method: 'POST', body: JSON.stringify(body) }),
  // Permanent; the server requires confirm=<slug>.
  deletePaper: (slug: string) =>
    req<{ ok: boolean; files_removed: number }>(
      `/api/papers/${encodeURIComponent(slug)}?confirm=${encodeURIComponent(slug)}`,
      { method: 'DELETE' },
    ),
  deleteTopic: (slug: string) =>
    req<{ ok: boolean; papers_left_without_topic: number }>(
      `/api/topics/${encodeURIComponent(slug)}?confirm=${encodeURIComponent(slug)}`,
      { method: 'DELETE' },
    ),
  updatePaperPdf: (slug: string, pdfId: number, body: { label?: string; set_primary?: boolean }) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deletePaperPdf: (slug: string, pdfId: number) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}`, { method: 'DELETE' }),
  openPaperPdfNative: (slug: string, pdfId: number) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/open-native`, { method: 'POST' }),
  savePdfPosition: (
    slug: string,
    pdfId: number,
    body: { page: number; top?: number | null; sha256?: string },
    opts?: { keepalive?: boolean },
  ) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/position`, {
      method: 'PUT',
      body: JSON.stringify(body),
      keepalive: opts?.keepalive,
    }),
  revealPaperPdf: (slug: string, pdfId: number) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/reveal`, { method: 'POST' }),
  paperPdfDownloadUrl: (slug: string, pdfId: number) =>
    `/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/download`,
  syncPaperPdfAnnotations: (slug: string, pdfId: number) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/sync-annotations`, { method: 'POST' }),
  paperPdfFigures: (slug: string, pdfId: number, refresh = false) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/figures${refresh ? '?refresh=1' : ''}`),
  deepReadPrompt: (slug: string) =>
    req<{ slug: string; prompt: string }>(`/api/papers/${encodeURIComponent(slug)}/deep-read-prompt`),
  setKeyFigures: (slug: string, body: { items?: KeyFigureRef[]; auto?: boolean }) =>
    req<{ ok: boolean; figures: string[]; key_figures: KeyFiguresState }>(
      `/api/papers/${encodeURIComponent(slug)}/key-figures`,
      { method: 'PUT', body: JSON.stringify(body) },
    ),
  paperPdfReferences: (slug: string, pdfId: number, refresh = false) =>
    req<any>(`/api/papers/${encodeURIComponent(slug)}/pdfs/${pdfId}/references${refresh ? '?refresh=1' : ''}`),
  askStatus: () => req<any>('/api/ask/status'),
  askPaper: (
    slug: string,
    body: {
      question: string
      pdf_id?: number
      pages?: [number, number] | null
      selection?: { page: number; text: string } | null
      figure?: { label: string; caption?: string; page?: number } | null
      notes_only?: boolean
      provider?: string
      mode?: 'auto' | 'handoff'
      web?: boolean
      history?: { question: string; answer: string }[]
      compaction?: Record<string, unknown> | null
    },
  ) => req<any>(`/api/papers/${encodeURIComponent(slug)}/ask`, { method: 'POST', body: JSON.stringify(body) }),
  askHistory: (slug: string) => req<AskHistory>(`/api/papers/${encodeURIComponent(slug)}/ask/history`),
  updateAskExchange: (slug: string, id: number, body: { pinned?: boolean; discarded?: boolean }) =>
    req<AskHistory>(`/api/papers/${encodeURIComponent(slug)}/ask/history/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  newAskChat: (slug: string) =>
    req<AskHistory>(`/api/papers/${encodeURIComponent(slug)}/ask/new-chat`, { method: 'POST' }),
  undoNewAskChat: (slug: string, undo: { cleared: number[]; kept: number[] }) =>
    req<AskHistory>(`/api/papers/${encodeURIComponent(slug)}/ask/new-chat/undo`, {
      method: 'POST',
      body: JSON.stringify(undo),
    }),
  extResolve: (body: { page: any; ids: any; pdf_candidates?: string[] }) =>
    req<any>('/api/ext/v1/resolve', { method: 'POST', body: JSON.stringify(body) }),
  extImport: (body: {
    request_id: string
    metadata: any
    topic_slugs?: string[]
    queue_deep_read?: boolean
    star?: boolean
    source_url?: string
    source_channel?: string
  }) => req<any>('/api/ext/v1/import', { method: 'POST', body: JSON.stringify(body) }),

  ask: (question: string, filters: Record<string, any> = {}, top_k = 12) =>
    req<any>('/api/ask', { method: 'POST', body: JSON.stringify({ question, filters, top_k }) }),

  externalSearch: (body: {
    query: string
    sources?: string[]
    sort?: 'relevance' | 'cited' | 'newest'
    window?: 'any' | '3y' | '1y' | '90d'
    limit?: number
  }) => req<any>('/api/external/search', { method: 'POST', body: JSON.stringify(body) }),
  externalImport: (body: { items: any[]; topic_slug?: string | null; queue_deep_read?: boolean; star?: boolean }) =>
    req<any>('/api/external/import', { method: 'POST', body: JSON.stringify(body) }),

  concepts: (q = '', tier = 'hub', limit = 80, offset = 0) =>
    req<any>(`/api/concepts?q=${encodeURIComponent(q)}&tier=${tier}&limit=${limit}&offset=${offset}`),
  bridgeConcepts: (q = '', limit = 80) =>
    req<any>(`/api/concepts/bridges?q=${encodeURIComponent(q)}&limit=${limit}`),
  concept: (slug: string) => req<any>(`/api/concepts/${encodeURIComponent(slug)}`),
  updateConcept: (slug: string, body: Record<string, any>) =>
    req<any>(`/api/concepts/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  resolveConcept: (name: string, description = '') =>
    req<any>('/api/concepts/resolve', { method: 'POST', body: JSON.stringify({ name, description }) }),
  mergeSuggestions: () => req<any>('/api/concepts/hygiene/suggestions'),
  mergeConcepts: (source_id: number, target_id: number) =>
    req<any>('/api/concepts/hygiene/merge', { method: 'POST', body: JSON.stringify({ source_id, target_id }) }),
  dismissSuggestion: (suggestion_id: number) =>
    req<any>('/api/concepts/hygiene/dismiss', { method: 'POST', body: JSON.stringify({ suggestion_id }) }),
  recomputeHygiene: () => req<any>('/api/concepts/hygiene/recompute', { method: 'POST' }),
  conceptUpkeep: () => req<ConceptUpkeep>('/api/concepts/upkeep'),

  topics: () => req<any>('/api/topics'),
  topicPrimer: (slug: string) => req<TopicPrimer>(`/api/topics/${encodeURIComponent(slug)}/primer`),
  queuePrimer: (slug: string) =>
    req<TopicPrimer>(`/api/topics/${encodeURIComponent(slug)}/primer/queue`, { method: 'POST' }),
  cancelPrimerQueue: (slug: string) =>
    req<TopicPrimer>(`/api/topics/${encodeURIComponent(slug)}/primer/queue`, { method: 'DELETE' }),
  synthesizePrimer: (slug: string, provider = 'auto') =>
    req<TopicPrimer>(`/api/topics/${encodeURIComponent(slug)}/primer/synthesize`, {
      method: 'POST',
      body: JSON.stringify({ provider }),
    }),
  primerPrompt: (slug: string) =>
    req<{ slug: string; prompt: string }>(`/api/topics/${encodeURIComponent(slug)}/primer-prompt`),
  primerStatus: () => req<PrimerProviderStatus>('/api/primers/status'),
  createTopic: (body: Record<string, any>) => req<any>('/api/topics', { method: 'POST', body: JSON.stringify(body) }),
  updateTopic: (slug: string, body: Record<string, any>) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  topicMatches: (slug: string, min_similarity = 0.74, limit = 60) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/matches?min_similarity=${min_similarity}&limit=${limit}`),
  backfillTopic: (slug: string, body: { paper_ids?: number[]; min_similarity?: number; max_papers?: number }) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/backfill`, { method: 'POST', body: JSON.stringify(body) }),
  topicResearchers: (slug: string) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/researchers`),
  discoverTopicResearchers: (slug: string, queries?: string[]) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/researchers/discover`, {
      method: 'POST',
      body: JSON.stringify(queries && queries.length ? { queries } : {}),
    }),
  addTopicResearcher: (slug: string, query: string) =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/researchers/add`, {
      method: 'POST',
      body: JSON.stringify({ query }),
    }),
  updateTopicResearcher: (slug: string, researcherId: number, status: 'pinned' | 'suggested' | 'muted') =>
    req<any>(`/api/topics/${encodeURIComponent(slug)}/researchers/${researcherId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),
  researcherRecentWorks: (researcherId: number, days = 180, senior_only = true) =>
    req<any>(`/api/researchers/${researcherId}/recent?days=${days}&senior_only=${senior_only}`),
  researcherPivots: (days = 90) => req<any>(`/api/researchers/pivots?days=${days}`),

  plans: () => req<any>('/api/plans'),
  createPlan: (body: Record<string, any>) => req<any>('/api/plans', { method: 'POST', body: JSON.stringify(body) }),
  updatePlan: (slug: string, body: Record<string, any>) =>
    req<any>(`/api/plans/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),

  sources: (kind?: string) => req<any>(kind ? `/api/sources?kind=${encodeURIComponent(kind)}` : '/api/sources'),
  searchOpenAlexSources: (q: string) =>
    req<any>(`/api/sources/search-openalex?q=${encodeURIComponent(q)}`),
  createSource: (body: {
    name: string
    kind?: string
    category?: string
    url?: string
    openalex_id?: string
    notes?: string
    is_active?: boolean
  }) => req<any>('/api/sources', { method: 'POST', body: JSON.stringify(body) }),
  updateSource: (
    id: number,
    body: {
      name?: string
      category?: string
      url?: string
      openalex_id?: string
      notes?: string
      is_active?: boolean
    },
  ) => req<any>(`/api/sources/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSource: (id: number) => req<any>(`/api/sources/${id}`, { method: 'DELETE' }),

  collections: () => req<any>('/api/collections'),
  createCollection: (body: Record<string, any>) =>
    req<{ ok: boolean; slug: string; name: string; color: string }>('/api/collections', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateCollection: (
    slug: string,
    body: { name?: string; color?: string; description?: string; is_hidden?: boolean },
  ) =>
    req<any>(`/api/collections/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteCollection: (slug: string) =>
    req<{ ok: boolean; papers_unlinked: number }>(
      `/api/collections/${encodeURIComponent(slug)}?confirm=${encodeURIComponent(slug)}`,
      { method: 'DELETE' },
    ),

  proposals: () => req<any>('/api/proposals'),
  proposal: (id: number) => req<any>(`/api/proposals/${id}`),
  updateProposal: (id: number, body: Record<string, any>) =>
    req<any>(`/api/proposals/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  surveys: (q?: string) => req<any>(q ? `/api/surveys?q=${encodeURIComponent(q)}` : '/api/surveys'),
  createSurvey: (body: {
    title: string
    category?: string
    question?: string
    body_md?: string
    status?: 'living' | 'draft' | 'archived'
    is_pinned?: boolean
    paper_slugs?: string[]
  }) => req<any>('/api/surveys', { method: 'POST', body: JSON.stringify(body) }),
  survey: (slug: string) => req<any>(`/api/surveys/${encodeURIComponent(slug)}`),
  updateSurvey: (slug: string, body: Record<string, any>) =>
    req<any>(`/api/surveys/${encodeURIComponent(slug)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSurvey: (slug: string) =>
    req<any>(`/api/surveys/${encodeURIComponent(slug)}`, { method: 'DELETE' }),

  queue: () => req<any>('/api/queue'),
  inbox: () => req<any>('/api/inbox'),
  addInbox: (body: Record<string, any>) => req<any>('/api/inbox', { method: 'POST', body: JSON.stringify(body) }),
  deleteInbox: (id: number) => req<any>(`/api/inbox/${id}`, { method: 'DELETE' }),
  runs: () => req<any>('/api/runs'),
  backup: () => req<any>('/api/backup', { method: 'POST' }),
}
