import React, { useEffect, useState } from 'react'
import { ArrowRightLeft, GitMerge, RefreshCw, Search, ShieldCheck, X } from 'lucide-react'
import { api } from '../api'
import { ConceptDetail, ConceptSummary, MergeSuggestion } from '../types'
import { MarkdownView } from '../components/MarkdownView'

interface Props {
  initialSlug?: string | null
  onClearInitialSlug?: () => void
  onOpenPaper: (slug: string) => void
  onStatsChange: () => void
}

export const ConceptsView: React.FC<Props> = ({ initialSlug, onClearInitialSlug, onOpenPaper, onStatsChange }) => {
  const [tab, setTab] = useState<'index' | 'hygiene'>('index')
  const [tier, setTier] = useState<'hub' | 'minor' | 'archive' | 'all'>('hub')
  const [query, setQuery] = useState('')
  const [concepts, setConcepts] = useState<{ total: number; items: ConceptSummary[] }>({ total: 0, items: [] })
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null)
  const [detail, setDetail] = useState<ConceptDetail | null>(null)
  const [notes, setNotes] = useState('')

  // Hygiene state
  const [suggestions, setSuggestions] = useState<MergeSuggestion[]>([])
  const [recomputing, setRecomputing] = useState(false)
  const [resolveInput, setResolveInput] = useState('')
  const [resolveOut, setResolveOut] = useState<any>(null)

  const loadConcepts = async () => {
    const res = await api.concepts(query, tier, 100, 0)
    setConcepts(res)
  }

  const loadSuggestions = async () => {
    const res = await api.mergeSuggestions()
    setSuggestions(res.items)
  }

  useEffect(() => {
    if (initialSlug) {
      setTab('index')
      setSelectedSlug(initialSlug)
      onClearInitialSlug?.()
    }
  }, [initialSlug])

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
            {(['hub', 'minor', 'archive', 'all'] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTier(t)}
                className={`px-2.5 py-1 rounded text-xs capitalize ${
                  tier === t ? 'bg-emerald-600 text-white' : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                }`}
              >
                {t === 'hub' ? 'Active Hubs (≥3)' : t === 'minor' ? 'Minor (1–2)' : t}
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
                  <p className="text-xs text-stone-500 line-clamp-2 mt-1">{c.overview}</p>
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
                    <span className="text-stone-400 font-mono">{detail.slug}</span>
                  </div>
                  <h1 className="text-2xl font-serif font-semibold text-stone-900 mt-1">{detail.canonical_name}</h1>
                  {detail.aliases.length > 0 && (
                    <div className="text-xs text-stone-500 mt-1">Aliases: {detail.aliases.join(' · ')}</div>
                  )}
                </div>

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
                      <span className="text-stone-400">{s.reason}</span>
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
                      <p className="text-stone-600 mt-1 line-clamp-2">{s.source_overview}</p>
                    </div>
                    <div className="bg-emerald-50/40 border border-emerald-200/60 rounded-lg p-3">
                      <div className="text-[10px] uppercase font-semibold text-emerald-700 mb-1">
                        Target (canonical hub) · {s.target_count} papers
                      </div>
                      <div className="font-semibold text-stone-900 text-sm">{s.target_name}</div>
                      <div className="font-mono text-[11px] text-stone-400">{s.target_slug}</div>
                      <p className="text-stone-600 mt-1 line-clamp-2">{s.target_overview}</p>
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
