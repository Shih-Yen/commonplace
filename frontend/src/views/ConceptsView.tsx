import React, { useEffect, useState } from 'react'
import { ArrowRightLeft, Eye, EyeOff, GitMerge, Network, RefreshCw, Search, ShieldCheck, X } from 'lucide-react'
import { api } from '../api'
import { ConceptDetail, ConceptSummary, ConceptUpkeep, MergeSuggestion } from '../types'
import { MarkdownView } from '../components/MarkdownView'
import { ConceptEgoGraph } from '../components/ConceptEgoGraph'

// Descriptions are Markdown (bold, [[paper]] links); cards show them as plain text.
const plainText = (md: string) =>
  (md || '')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[\[([^\]|\\]+)(?:\\?\|([^\]]*))?\]\]/g, (_m, target: string, label?: string) =>
      (label || target.replace(/^concepts\//, '')).trim(),
    )
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\*\*|__|`/g, '')
    .replace(/(^|\s)[#>]+\s/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()

const MERGE_REASON: Record<string, string> = {
  embedding_similarity: 'similar meaning',
  token_permutation: 'same words, different order',
  new_concept_near_match: 'new concept close to an existing one',
}

const shortDate = (s: string) => (s || '').slice(0, 10)

interface Props {
  /** The open concept page; App keeps it so Back can return to it. */
  selectedSlug?: string | null
  onSelectConcept: (slug: string) => void
  /** Bumped by App when you come back to this tab or change a paper, to show current counts. */
  refreshTick?: number
  onOpenPaper: (slug: string) => void
  onStatsChange: () => void
}

export const ConceptsView: React.FC<Props> = ({
  selectedSlug = null,
  onSelectConcept,
  refreshTick,
  onOpenPaper,
  onStatsChange,
}) => {
  const [tab, setTab] = useState<'index' | 'hygiene'>('index')
  const [tier, setTier] = useState<'hub' | 'bridges' | 'minor' | 'archive' | 'all' | 'hidden'>('hub')
  const [hiding, setHiding] = useState(false)
  const [query, setQuery] = useState('')
  const [concepts, setConcepts] = useState<{ total: number; items: ConceptSummary[] }>({ total: 0, items: [] })
  const setSelectedSlug = onSelectConcept
  const [detail, setDetail] = useState<ConceptDetail | null>(null)
  const [notes, setNotes] = useState('')
  const [showEgoGraph, setShowEgoGraph] = useState(false)

  // Hygiene state
  const [suggestions, setSuggestions] = useState<MergeSuggestion[]>([])
  const [recomputing, setRecomputing] = useState(false)
  const [resolveInput, setResolveInput] = useState('')
  const [resolveOut, setResolveOut] = useState<any>(null)
  const [upkeep, setUpkeep] = useState<ConceptUpkeep | null>(null)

  const loadConcepts = async () => {
    const res = tier === 'bridges' ? await api.bridgeConcepts(query, 100) : await api.concepts(query, tier, 100, 0)
    setConcepts(res)
  }

  const loadSuggestions = async () => {
    const [res, up] = await Promise.all([api.mergeSuggestions(), api.conceptUpkeep().catch(() => null)])
    setSuggestions(res.items)
    setUpkeep(up)
  }

  // Opening a concept (from a paper, the index or Back) shows the Concept Index tab.
  useEffect(() => {
    if (selectedSlug) setTab('index')
  }, [selectedSlug])

  useEffect(() => {
    const t = setTimeout(loadConcepts, query ? 220 : 0)
    return () => clearTimeout(t)
  }, [query, tier])

  useEffect(() => {
    loadSuggestions()
  }, [])

  useEffect(() => {
    if (!selectedSlug) {
      setDetail(null)
      return
    }
    api.concept(selectedSlug).then((c) => {
      setDetail(c)
      setNotes(c.user_notes || '')
    })
  }, [selectedSlug])

  // Back on this tab, or a paper changed: refresh the list and the open page (notes being typed stay).
  const seenRefreshTick = React.useRef(refreshTick)
  useEffect(() => {
    if (refreshTick === seenRefreshTick.current) return
    seenRefreshTick.current = refreshTick
    loadConcepts()
    loadSuggestions()
    if (selectedSlug) api.concept(selectedSlug).then(setDetail).catch(() => {})
  }, [refreshTick])

  // Hide: the concept keeps its papers but leaves paper pages, + Add, search and connected lists,
  // and agents stop linking it. Show brings all of it back.
  const toggleHidden = async () => {
    if (!detail) return
    setHiding(true)
    try {
      await api.updateConcept(detail.slug, { is_hidden: !detail.is_hidden })
      setDetail(await api.concept(detail.slug))
      await loadConcepts()
    } finally {
      setHiding(false)
    }
  }

  const handleMerge = async (sourceId: number, targetId: number) => {
    await api.mergeConcepts(sourceId, targetId)
    await Promise.all([loadSuggestions(), loadConcepts()])
    onStatsChange()
  }

  const handleDismiss = async (id: number) => {
    await api.dismissSuggestion(id)
    setSuggestions((prev) => prev.filter((s) => s.id !== id))
    onStatsChange()
  }

  const handleRecompute = async () => {
    setRecomputing(true)
    try {
      await api.recomputeHygiene()
      await loadSuggestions()
      onStatsChange()
    } finally {
      setRecomputing(false)
    }
  }

  const handleTestResolve = async () => {
    if (!resolveInput.trim()) return
    const res = await api.resolveConcept(resolveInput.trim())
    setResolveOut(res)
  }

  const saveNotes = async () => {
    if (!detail) return
    await api.updateConcept(detail.slug, { user_notes: notes })
    const fresh = await api.concept(detail.slug)
    setDetail(fresh)
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Sub-navigation */}
      <div className="bg-white border-b border-stone-200 px-6 py-3 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setTab('index')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
              tab === 'index' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            Concept Index
          </button>
          <button
            onClick={() => setTab('hygiene')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 ${
              tab === 'hygiene' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <GitMerge className="w-3.5 h-3.5" />
            Concept Hygiene & Synonym Guard
            {suggestions.length > 0 && (
              <span className="px-1.5 py-0.5 rounded-full bg-amber-500 text-white text-[10px] font-bold">
                {suggestions.length}
              </span>
            )}
          </button>
        </div>
        {tab === 'index' && (
          <div className="flex items-center gap-2">
            {(['hub', 'bridges', 'minor', 'archive', 'all', 'hidden'] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTier(t)}
                className={`px-2.5 py-1 rounded text-xs capitalize ${
                  tier === t ? 'bg-emerald-600 text-white' : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                }`}
              >
                {t === 'hub'
                  ? 'Active Hubs (≥3)'
                  : t === 'bridges'
                    ? 'Cross-Topic Bridges'
                    : t === 'minor'
                      ? 'Minor (1–2)'
                      : t}
              </button>
            ))}
          </div>
        )}
      </div>

      {tab === 'index' ? (
        <div className="flex flex-1 overflow-hidden">
          <aside className="w-96 shrink-0 border-r border-stone-200 bg-white flex flex-col overflow-hidden">
            <div className="p-3 border-b border-stone-200">
              <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg border border-stone-200 bg-stone-50">
                <Search className="w-4 h-4 text-stone-400" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search concepts & synonyms..."
                  className="w-full text-xs bg-transparent focus:outline-none"
                />
              </div>
              <div className="text-[11px] text-stone-400 mt-1.5">{concepts.total} concepts</div>
            </div>
            <div className="flex-1 overflow-y-auto divide-y divide-stone-100">
              {concepts.items.map((c) => (
                <button
                  key={c.slug}
                  onClick={() => setSelectedSlug(c.slug)}
                  className={`w-full text-left px-4 py-3 hover:bg-stone-50 transition ${
                    selectedSlug === c.slug ? 'bg-emerald-50/70 border-r-2 border-emerald-600' : ''
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium text-stone-900 truncate">{c.canonical_name}</span>
                    <span className="text-xs font-mono text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded">
                      {c.paper_count}
                    </span>
                  </div>
                  {c.aliases.length > 0 && (
                    <div className="text-[11px] text-stone-400 truncate mt-0.5">
                      aka: {c.aliases.join(', ')}
                    </div>
                  )}
                  {c.topics && c.topics.length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-1">
                      {c.topics.slice(0, 4).map((t) => (
                        <span
                          key={t.slug}
                          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-stone-100 text-stone-600 text-[10px]"
                        >
                          <span
                            className="w-1.5 h-1.5 rounded-full shrink-0"
                            style={{ backgroundColor: t.color || '#6366f1' }}
                          />
                          <span className="truncate max-w-[125px]">{t.name}</span>
                        </span>
                      ))}
                    </div>
                  )}
                  <p className="text-xs text-stone-500 line-clamp-2 mt-1">{plainText(c.overview)}</p>
                </button>
              ))}
            </div>
          </aside>

          <main className="flex-1 overflow-y-auto p-7 max-w-4xl">
            {!detail ? (
              <div className="text-sm text-stone-400 py-16 text-center">
                Select a concept hub to view its synthesis, linked papers, and open questions.
              </div>
            ) : (
              <div className="space-y-6 pb-16">
                <div>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-medium uppercase">
                      {detail.tier}
                    </span>
                    {detail.is_hidden && (
                      <span className="px-2 py-0.5 rounded bg-stone-200 text-stone-600 font-medium uppercase">hidden</span>
                    )}
                    <span className="text-stone-400 font-mono">{detail.slug}</span>
                    <button
                      onClick={toggleHidden}
                      disabled={hiding}
                      className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-stone-200 bg-white text-stone-600 hover:bg-stone-50 disabled:opacity-50"
                      title={
                        detail.is_hidden
                          ? 'Show this concept again on paper pages, in + Add and in search; agents can link it again.'
                          : 'Hide this concept everywhere: its papers keep it, but it leaves paper pages, + Add, search and connected concepts, and agents stop adding it.'
                      }
                    >
                      {detail.is_hidden ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
                      {detail.is_hidden ? 'Show' : 'Hide'}
                    </button>
                  </div>
                  <h1
                    className={`text-2xl font-serif font-semibold mt-1 ${
                      detail.is_hidden ? 'text-stone-400' : 'text-stone-900'
                    }`}
                  >
                    {detail.canonical_name}
                  </h1>
                  {detail.is_hidden && (
                    <div className="text-xs text-stone-500 mt-1">
                      Hidden: not shown on paper pages, in + Add or in search, and agents don't add it to papers.
                      Find it again under the Hidden filter.
                    </div>
                  )}
                  {detail.aliases.length > 0 && (
                    <div className="text-xs text-stone-500 mt-1">Aliases: {detail.aliases.join(' · ')}</div>
                  )}
                  {detail.topics && detail.topics.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 mt-2">
                      {detail.topics.map((t) => (
                        <span
                          key={t.slug}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-white"
                          style={{ backgroundColor: t.color || '#4f46e5' }}
                        >
                          {t.name} ({t.count})
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Connected Concepts (Co-occurrence Pills + Opt-In Zero-CPU Local Ego-Graph) */}
                {detail.related_concepts && detail.related_concepts.length > 0 && (
                  <div className="bg-white border border-stone-200 rounded-xl p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500 flex items-center gap-1.5">
                        <Network className="w-3.5 h-3.5 text-indigo-600" />
                        Connected Concepts ({detail.related_concepts.length} by shared papers)
                      </h2>
                      <button
                        onClick={() => setShowEgoGraph((v) => !v)}
                        className={`text-xs px-2.5 py-1 rounded-md border font-medium inline-flex items-center gap-1 transition ${
                          showEgoGraph
                            ? 'bg-indigo-600 text-white border-indigo-600'
                            : 'border-stone-200 bg-white hover:bg-stone-50 text-stone-600'
                        }`}
                        title="Toggle static 1-hop neighborhood SVG graph (zero continuous CPU)"
                      >
                        <Network className="w-3 h-3" /> {showEgoGraph ? 'Hide Graph' : 'Local Graph'}
                      </button>
                    </div>

                    {showEgoGraph ? (
                      <ConceptEgoGraph
                        centerName={detail.canonical_name}
                        centerPaperCount={detail.paper_count}
                        related={detail.related_concepts}
                        edges={detail.neighbor_edges || []}
                        onSelectConcept={(s) => setSelectedSlug(s)}
                      />
                    ) : (
                      <div className="flex flex-wrap gap-1.5">
                        {detail.related_concepts.map((rc) => (
                          <button
                            key={rc.slug}
                            onClick={() => setSelectedSlug(rc.slug)}
                            title={`${rc.shared_papers} shared papers (${rc.paper_count} total)${rc.primary_topic_name ? ` · ${rc.primary_topic_name}` : ''}`}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-stone-200 bg-stone-50 hover:bg-indigo-50 hover:border-indigo-200 text-xs text-stone-700 hover:text-indigo-800 transition"
                          >
                            <span
                              className="w-2 h-2 rounded-full shrink-0"
                              style={{ backgroundColor: rc.primary_topic_color || '#6366f1' }}
                            />
                            <span>{rc.canonical_name}</span>
                            <span className="font-mono text-[10px] text-stone-400">{rc.shared_papers}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Personal notes */}
                <div className="bg-amber-50/40 border border-amber-200/70 rounded-xl p-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-amber-900">
                      Personal Synthesis Notes
                    </span>
                    <button
                      onClick={saveNotes}
                      className="text-xs px-2.5 py-1 rounded bg-amber-600 text-white hover:bg-amber-700"
                    >
                      Save
                    </button>
                  </div>
                  <textarea
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    rows={2}
                    placeholder="Add your own synthesis or framing for this concept..."
                    className="w-full rounded-lg border border-amber-200 bg-white p-2 text-sm focus:outline-none"
                  />
                </div>

                {/* Linked Papers */}
                <div className="bg-white border border-stone-200 rounded-xl p-4">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500 mb-3">
                    Linked Papers ({detail.papers.length})
                  </h2>
                  <div className="divide-y divide-stone-100">
                    {detail.papers.map((p) => (
                      <div key={p.slug} className="py-2.5">
                        <button
                          onClick={() => onOpenPaper(p.slug)}
                          className="text-sm font-medium text-indigo-700 hover:underline text-left"
                        >
                          {p.title}
                        </button>
                        <div className="text-xs text-stone-500">
                          {p.venue} · {p.pub_date} {p.deep_read_status === 'complete' ? '· Deep-Read' : ''}
                        </div>
                        {p.contribution_note && (
                          <div className="text-xs text-stone-600 mt-1">{p.contribution_note}</div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>

                {/* Full Synthesis Markdown */}
                <div className="bg-white border border-stone-200 rounded-xl p-5">
                  {detail.overview_status && (
                    <div
                      className={`text-[11px] mb-3 pb-2 border-b border-stone-100 ${
                        detail.overview_status.due ? 'text-amber-700' : 'text-stone-400'
                      }`}
                    >
                      {detail.overview_status.reason === 'missing'
                        ? detail.paper_count > 0
                          ? 'No description yet. The daily deep-read run will write one from the linked papers.'
                          : 'No description yet.'
                        : `Description updated ${shortDate(detail.overview_status.written_at) || 'at import'}`}
                      {detail.overview_status.reason === 'new_evidence' &&
                        ` · ${Math.max(detail.overview_status.new_findings, detail.overview_status.new_papers)} papers added or deep-read since, so the daily deep-read run will revise it`}
                    </div>
                  )}
                  <MarkdownView
                    content={detail.body_md || detail.overview}
                    onOpenPaper={onOpenPaper}
                    onOpenConcept={(s) => setSelectedSlug(s)}
                  />
                </div>
              </div>
            )}
          </main>
        </div>
      ) : (
        /* Concept Hygiene Tab */
        <main className="flex-1 overflow-y-auto p-6">
          <div className="max-w-5xl space-y-6 pb-16">
            {/* Interactive Synonym Guard Tester */}
            <div className="bg-white border border-stone-200 rounded-xl p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
                <ShieldCheck className="w-4 h-4 text-emerald-600" />
                Test Embedding-First Concept Resolver (Synonym Guard)
              </div>
              <p className="text-xs text-stone-500">
                Before any agent links or creates a concept, it checks this resolver. Try typing a synonym (e.g.
                "multicalibration game dynamics" or "OOD shift detection") to see how it catches existing concepts.
              </p>
              <div className="flex gap-2">
                <input
                  value={resolveInput}
                  onChange={(e) => setResolveInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleTestResolve()}
                  placeholder="Enter candidate concept name..."
                  className="flex-1 text-sm border border-stone-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
                />
                <button
                  onClick={handleTestResolve}
                  className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700"
                >
                  Resolve
                </button>
              </div>
              {resolveOut && (
                <div className="bg-stone-50 rounded-lg p-3 border border-stone-200 text-xs space-y-2">
                  <div>
                    Decision:{' '}
                    <span
                      className={`px-2 py-0.5 rounded font-semibold uppercase ${
                        resolveOut.decision === 'reuse'
                          ? 'bg-emerald-100 text-emerald-800'
                          : resolveOut.decision === 'review'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-sky-100 text-sky-800'
                      }`}
                    >
                      {resolveOut.decision}
                    </span>{' '}
                    <span className="text-stone-500">({resolveOut.reason})</span>
                  </div>
                  {resolveOut.matched_concept && (
                    <div>
                      Best match: <strong>{resolveOut.matched_concept.canonical_name}</strong> (sim{' '}
                      {resolveOut.matched_concept.similarity}, {resolveOut.matched_concept.paper_count} papers)
                    </div>
                  )}
                  {resolveOut.candidates?.length > 1 && (
                    <div className="text-stone-500">
                      Top candidates:{' '}
                      {resolveOut.candidates
                        .map((c: any) => `${c.canonical_name} (${c.similarity})`)
                        .join(' · ')}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Upkeep summary: weekly hygiene (rf hygiene) and description rewrites (rf concept-queue) */}
            {upkeep && (
              <div className="bg-white border border-stone-200 rounded-xl p-4 text-xs text-stone-600 space-y-1">
                <div className="text-sm font-semibold text-stone-900">Upkeep</div>
                <div>
                  Weekly check (merge suggestions and tiers):{' '}
                  {upkeep.last_hygiene_run ? `last run ${shortDate(upkeep.last_hygiene_run)}` : 'never run'}. The daily
                  deep-read run starts it when the last one is a week old.
                </div>
                <div>
                  Descriptions due for a rewrite: <strong>{upkeep.descriptions_due}</strong>
                  {upkeep.descriptions_missing > 0 && ` (${upkeep.descriptions_missing} have none yet)`}. The daily
                  deep-read run rewrites a few each day from the linked papers and their findings.
                </div>
                <div>
                  Concepts without papers: {upkeep.concepts_without_papers} (Archive tier). They are kept so a matching
                  paper can link to them again; <code className="font-mono">./rf prune-concepts</code> lists them.
                </div>
              </div>
            )}

            {/* Near-Duplicate Merge Queue */}
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-stone-900">
                  Near-Duplicate Merge Suggestions ({suggestions.length})
                </h2>
                <p className="text-xs text-stone-500">
                  Merging atomically unions aliases, appends notes, and updates every paper link in SQLite.
                </p>
              </div>
              <button
                onClick={handleRecompute}
                disabled={recomputing}
                className="px-3 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-stone-50 text-xs font-medium flex items-center gap-1.5"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${recomputing ? 'animate-spin' : ''}`} />
                Re-scan Duplicates
              </button>
            </div>

            <div className="space-y-3">
              {suggestions.map((s) => (
                <div key={s.id} className="bg-white border border-stone-200 rounded-xl p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 font-mono font-semibold">
                        sim {s.similarity}
                      </span>
                      <span className="text-stone-400">{MERGE_REASON[s.reason] || s.reason}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleMerge(s.source_id, s.target_id)}
                        className="px-3 py-1 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium flex items-center gap-1"
                      >
                        <GitMerge className="w-3.5 h-3.5" /> Merge Left → Right
                      </button>
                      <button
                        onClick={() => handleMerge(s.target_id, s.source_id)}
                        title="Merge in reverse direction"
                        className="px-2.5 py-1 rounded-md border border-stone-200 hover:bg-stone-50 text-stone-600 text-xs flex items-center gap-1"
                      >
                        <ArrowRightLeft className="w-3.5 h-3.5" /> Reverse
                      </button>
                      <button
                        onClick={() => handleDismiss(s.id)}
                        className="p-1 rounded-md text-stone-400 hover:text-stone-700 hover:bg-stone-100"
                        title="Not a duplicate"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                    <div className="bg-rose-50/40 border border-rose-200/60 rounded-lg p-3">
                      <div className="text-[10px] uppercase font-semibold text-rose-700 mb-1">
                        Source (will become alias) · {s.source_count} papers
                      </div>
                      <div className="font-semibold text-stone-900 text-sm">{s.source_name}</div>
                      <div className="font-mono text-[11px] text-stone-400">{s.source_slug}</div>
                      <p className="text-stone-600 mt-1 line-clamp-2">{plainText(s.source_overview)}</p>
                    </div>
                    <div className="bg-emerald-50/40 border border-emerald-200/60 rounded-lg p-3">
                      <div className="text-[10px] uppercase font-semibold text-emerald-700 mb-1">
                        Target (canonical hub) · {s.target_count} papers
                      </div>
                      <div className="font-semibold text-stone-900 text-sm">{s.target_name}</div>
                      <div className="font-mono text-[11px] text-stone-400">{s.target_slug}</div>
                      <p className="text-stone-600 mt-1 line-clamp-2">{plainText(s.target_overview)}</p>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </main>
      )}
    </div>
  )
}
