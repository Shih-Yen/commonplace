import React, { useEffect, useRef, useState } from 'react'
import {
  BookOpen,
  Check,
  CheckCircle2,
  Code2,
  Copy,
  FileText,
  Filter,
  Globe,
  Search,
  SlidersHorizontal,
  Sparkles,
  Star,
  X,
} from 'lucide-react'
import { api } from '../api'
import { PaperSummary } from '../types'
import { MarkdownView } from '../components/MarkdownView'
import { ExternalSearchPane } from '../components/ExternalSearchPane'
import { ConfidenceBadge, SourceTypeBadge } from '../components/ConfidenceBadge'
import { ExportCitationsMenu } from '../components/ExportCitationsMenu'
import { useExtensionBridge } from '../hooks/useExtensionBridge'
import { CollectionManager, apiErrorText } from '../components/CollectionManager'
import { AdvancedSearchPanel, describeAdv, parseAdv } from '../components/AdvancedSearchPanel'

interface Props {
  onOpenPaper: (slug: string) => void
  onOpenConcept: (slug: string) => void
  onStatsChange: () => void
  initialConcept?: string | null
  onClearInitialConcept?: () => void
  initialExternalSeed?: { query: string; topicSlug?: string } | null
  onClearInitialExternalSeed?: () => void
  initialFilters?: Record<string, any> | null
  onClearInitialFilters?: () => void
  // Bumped by App whenever the paper page changes a paper (collections, topics, star, archive …).
  refreshTick?: number
  /** The search and filters, reported as they change, so App's Back can return to them. */
  onViewChange?: (view: LibraryViewState) => void
  /** Set by App's Back: show this search and these filters again. */
  restoreView?: LibraryViewState | null
  onClearRestoreView?: () => void
}

export interface LibraryViewState {
  query: string
  filters: Record<string, any>
}

// Case-insensitive match on a topic's or plan's name (and description, if any).
export const matchesTopicQuery = (item: { name?: string; description?: string }, q: string) => {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  return `${item.name || ''} ${item.description || ''}`.toLowerCase().includes(needle)
}

export const LibraryView: React.FC<Props> = ({
  onOpenPaper,
  onOpenConcept,
  onStatsChange,
  initialConcept,
  onClearInitialConcept,
  initialExternalSeed,
  onClearInitialExternalSeed,
  initialFilters,
  onClearInitialFilters,
  refreshTick,
  onViewChange,
  restoreView,
  onClearRestoreView,
}) => {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<'hybrid' | 'semantic' | 'keyword'>('hybrid')
  const [sort, setSort] = useState('date_added')
  // Start with the Topics & Plans filter (if any) so the first search is already the filtered one.
  const [filters, setFilters] = useState<Record<string, any>>(() => (initialFilters ? { ...initialFilters } : {}))
  const [facets, setFacets] = useState<any>(null)
  const [results, setResults] = useState<{ total: number; items: PaperSummary[]; mode: string }>({
    total: 0,
    items: [],
    mode: 'filter',
  })
  const [loading, setLoading] = useState(false)
  const [offset, setOffset] = useState(0)

  // Ask My Library state
  const [askOpen, setAskOpen] = useState(false)
  const [asking, setAsking] = useState(false)
  const [askResult, setAskResult] = useState<any>(null)
  const [copiedPrompt, setCopiedPrompt] = useState(false)

  // External Split-View state
  const [externalOpen, setExternalOpen] = useState(false)
  const [externalSeedQuery, setExternalSeedQuery] = useState('')
  const [topicQuery, setTopicQuery] = useState('')
  const [managingCollections, setManagingCollections] = useState(false)
  const [advOpen, setAdvOpen] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)

  const reloadFacets = () => api.facets().then(setFacets)

  useEffect(() => {
    reloadFacets()
  }, [])

  // Keep the sidebar (collections and their counts, topics, plans) current after edits made on a
  // paper page, e.g. a collection created there with "+ New…". The result list is left alone so
  // your place in it is kept.
  const seenRefreshTick = useRef(refreshTick)
  useEffect(() => {
    if (refreshTick === seenRefreshTick.current) return
    seenRefreshTick.current = refreshTick
    reloadFacets()
  }, [refreshTick])

  useEffect(() => {
    if (initialConcept) {
      setFilters((f) => ({ ...f, concept: initialConcept }))
      onClearInitialConcept?.()
    }
  }, [initialConcept])

  // Opened from Topics & Plans: show just that topic's (or plan's) papers.
  useEffect(() => {
    if (initialFilters) {
      setQuery('')
      setFilters({ ...initialFilters })
      onClearInitialFilters?.()
    }
  }, [initialFilters])

  useEffect(() => {
    if (restoreView) {
      setQuery(restoreView.query)
      setFilters({ ...restoreView.filters })
      onClearRestoreView?.()
    }
  }, [restoreView])

  useEffect(() => {
    onViewChange?.({ query, filters })
  }, [query, JSON.stringify(filters)])

  useEffect(() => {
    if (initialExternalSeed) {
      setQuery(initialExternalSeed.query)
      if (initialExternalSeed.topicSlug) {
        setFilters((f) => ({ ...f, topic: initialExternalSeed.topicSlug }))
      }
      setExternalSeedQuery(initialExternalSeed.query)
      setExternalOpen(true)
      onClearInitialExternalSeed?.()
    }
  }, [initialExternalSeed])

  const runSearch = async (nextOffset = 0) => {
    setLoading(true)
    try {
      const res = await api.papers({
        q: query,
        mode,
        sort,
        limit: 30,
        offset: nextOffset,
        ...filters,
      })
      setResults(res)
      setOffset(nextOffset)
      setSearchError(null)
    } catch (e) {
      setSearchError(apiErrorText(e))
      setResults({ total: 0, items: [], mode: 'filter' })
    } finally {
      setLoading(false)
    }
  }

  useExtensionBridge({
    onImportDone: () => {
      runSearch(offset)
      onStatsChange()
    },
  })

  useEffect(() => {
    const t = setTimeout(() => runSearch(0), query ? 260 : 0)
    return () => clearTimeout(t)
  }, [query, mode, sort, JSON.stringify(filters)])

  const setFilter = (k: string, v: any) => {
    setFilters((prev) => {
      const next = { ...prev }
      if (v === undefined || v === null || v === '' || prev[k] === v) delete next[k]
      else next[k] = v
      return next
    })
  }

  const handleAsk = async () => {
    if (!query.trim()) return
    setAskOpen(true)
    setAsking(true)
    try {
      const res = await api.ask(query, filters, 14)
      setAskResult(res)
    } finally {
      setAsking(false)
    }
  }

  const quickPatch = async (slug: string, body: Record<string, any>) => {
    await api.updatePaper(slug, body)
    await runSearch(offset)
    onStatsChange()
  }

  const activeFilterEntries = Object.entries(filters).filter(([, v]) => v !== undefined && v !== '')

  return (
    <div className="flex h-full overflow-hidden">
      {/* Facet Filter Sidebar */}
      <aside className="w-64 shrink-0 border-r border-stone-200 bg-white overflow-y-auto p-4 space-y-5 text-xs">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 font-semibold uppercase tracking-wider text-stone-500">
            <Filter className="w-3.5 h-3.5" /> Filters
          </div>
          {activeFilterEntries.length > 0 && (
            <button onClick={() => setFilters({})} className="text-indigo-600 hover:underline">
              Reset
            </button>
          )}
        </div>

        {/* Quick Toggles */}
        <div className="space-y-1.5">
          <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Status</div>
          <div className="flex flex-wrap gap-1.5">
            {[
              { label: 'Unread', k: 'is_read', v: false },
              { label: 'Starred', k: 'is_starred', v: true },
              { label: 'Deep-Read', k: 'deep_read_status', v: 'complete' },
              { label: 'Has Code', k: 'has_code', v: true },
              { label: 'Has PDF', k: 'has_pdf', v: true },
              { label: 'Stale Gems', k: 'stale', v: 'any' },
              { label: 'Retracted', k: 'retracted', v: true },
              { label: 'Archived', k: 'archived', v: 'only' },
            ].map((b) => {
              const active = filters[b.k] === b.v
              return (
                <button
                  key={b.label}
                  onClick={() => setFilter(b.k, b.v)}
                  className={`px-2 py-1 rounded-md border transition ${
                    active
                      ? 'bg-indigo-600 text-white border-indigo-600'
                      : 'bg-stone-50 text-stone-600 border-stone-200 hover:bg-stone-100'
                  }`}
                >
                  {b.label}
                </button>
              )
            })}
          </div>
        </div>

        {/* Confidence */}
        <div className="space-y-1.5">
          <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Confidence</div>
          <div className="flex gap-1.5">
            {['high', 'medium', 'low'].map((c) => (
              <button
                key={c}
                onClick={() => setFilter('confidence', c)}
                className={`px-2 py-1 rounded-md border capitalize ${
                  filters.confidence === c
                    ? 'bg-stone-800 text-white border-stone-800'
                    : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                }`}
              >
                {c}
              </button>
            ))}
          </div>
        </div>

        {/* General Topics */}
        {facets?.topics && (
          <div className="space-y-1">
            <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Research Topics</div>
            {facets.topics.length + (facets.plans?.length || 0) > 8 && (
              <input
                value={topicQuery}
                onChange={(e) => setTopicQuery(e.target.value)}
                placeholder="Filter topics & plans…"
                aria-label="Filter topics and plans"
                className="w-full border border-stone-200 rounded-md px-2 py-1 bg-white text-stone-700"
              />
            )}
            {facets.topics.filter((t: any) => matchesTopicQuery(t, topicQuery) || filters.topic === t.slug).map((t: any) => (
              <button
                key={t.slug}
                onClick={() => setFilter('topic', t.slug)}
                className={`w-full flex items-center justify-between px-2 py-1.5 rounded-md text-left ${
                  filters.topic === t.slug ? 'bg-indigo-50 text-indigo-800 font-medium' : 'text-stone-700 hover:bg-stone-50'
                }`}
              >
                <span className="flex items-center gap-1.5 truncate">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: t.color }} />
                  <span className="truncate">{t.name}</span>
                </span>
                <span className="text-stone-400 font-mono">{t.paper_count}</span>
              </button>
            ))}
          </div>
        )}

        {/* Optional Research Plans */}
        {facets?.plans && (
          <div className="space-y-1">
            <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">
              Research Plans (Optional)
            </div>
            {facets.plans.filter((p: any) => matchesTopicQuery(p, topicQuery) || filters.plan === p.slug).map((p: any) => (
              <button
                key={p.slug}
                onClick={() => setFilter('plan', p.slug)}
                className={`w-full flex items-center justify-between px-2 py-1 rounded-md text-left ${
                  filters.plan === p.slug ? 'bg-indigo-50 text-indigo-800 font-medium' : 'text-stone-600 hover:bg-stone-50'
                }`}
              >
                <span className="truncate">{p.name}</span>
                <span className="text-stone-400 font-mono">{p.paper_count}</span>
              </button>
            ))}
          </div>
        )}

        {/* Collections */}
        {facets?.collections && (
          <div className="space-y-1">
            <div className="flex items-center justify-between">
              <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Collections</div>
              <button
                onClick={() => setManagingCollections((v) => !v)}
                title="Create, rename, recolor or delete collections"
                className="text-[11px] text-stone-400 hover:text-stone-700"
              >
                {managingCollections ? 'Done' : 'Manage'}
              </button>
            </div>
            {managingCollections ? (
              <CollectionManager
                collections={facets.collections}
                onChanged={() => {
                  reloadFacets()
                  runSearch(0)
                }}
                onDeleted={(slug) => {
                  if (filters.collection === slug) setFilter('collection', undefined)
                }}
              />
            ) : (
              <>
                {facets.collections.length === 0 && (
                  <div className="px-2 text-stone-400 text-[11px]">None yet: click Manage to add one.</div>
                )}
                {facets.collections.map((c: any) => (
                  <button
                    key={c.slug}
                    onClick={() => setFilter('collection', c.slug)}
                    className={`w-full flex items-center justify-between gap-2 px-2 py-1 rounded-md text-left ${
                      filters.collection === c.slug
                        ? 'bg-emerald-50 text-emerald-800 font-medium'
                        : 'text-stone-600 hover:bg-stone-50'
                    }`}
                  >
                    <span className="flex items-center gap-1.5 min-w-0">
                      <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: c.color }} />
                      <span className="truncate">{c.name}</span>
                    </span>
                    <span className="text-stone-400 font-mono">{c.paper_count}</span>
                  </button>
                ))}
              </>
            )}
          </div>
        )}

        {/* Modalities */}
        {facets?.modalities && (
          <div className="space-y-1">
            <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Modality</div>
            <div className="flex flex-wrap gap-1">
              {facets.modalities.map((m: any) => (
                <button
                  key={m.name}
                  onClick={() => setFilter('modality', m.name)}
                  className={`px-2 py-0.5 rounded border ${
                    filters.modality === m.name
                      ? 'bg-sky-600 text-white border-sky-600'
                      : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  {m.name} ({m.count})
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Datasets */}
        {facets?.datasets && (
          <div className="space-y-1">
            <div className="font-semibold text-stone-500 uppercase tracking-wider text-[11px]">Datasets</div>
            <div className="flex flex-wrap gap-1">
              {facets.datasets.slice(0, 14).map((d: any) => (
                <button
                  key={d.name}
                  onClick={() => setFilter('dataset', d.name)}
                  className={`px-2 py-0.5 rounded border ${
                    filters.dataset === d.name
                      ? 'bg-violet-600 text-white border-violet-600'
                      : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  {d.name} ({d.count})
                </button>
              ))}
            </div>
          </div>
        )}
      </aside>

      {/* Main Search & Results */}
      <main className="flex-1 overflow-y-auto px-7 py-5">
        <div className="max-w-5xl space-y-4">
          {/* Search Bar */}
          <div className="bg-white border border-stone-200 rounded-xl p-2 shadow-sm flex flex-wrap items-center gap-2">
            <div className="flex-1 min-w-[260px] flex items-center gap-2 px-2">
              <Search className="w-4 h-4 text-stone-400 shrink-0" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && e.metaKey) handleAsk()
                }}
                placeholder="Search half-remembered papers, methods, datasets, lemmas (e.g. 'age sex matching demographic erasure' or 'CAMELYON17 small lesions')..."
                className="w-full text-sm focus:outline-none py-1.5"
              />
              {query && (
                <button onClick={() => setQuery('')} className="text-stone-400 hover:text-stone-600">
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as any)}
              className="text-xs border border-stone-200 rounded-lg px-2.5 py-1.5 bg-stone-50 text-stone-700"
            >
              <option value="hybrid">Hybrid (BM25 + Semantic)</option>
              <option value="semantic">Semantic Only</option>
              <option value="keyword">Exact Keyword (FTS5)</option>
            </select>
            {!query && (
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value)}
                className="text-xs border border-stone-200 rounded-lg px-2.5 py-1.5 bg-stone-50 text-stone-700"
              >
                <option value="date_added">Newest Added</option>
                <option value="pub_date">Newest Published</option>
                <option value="starred">Starred First</option>
              </select>
            )}
            <button
              onClick={handleAsk}
              disabled={!query.trim() || asking}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-40 text-white text-xs font-medium flex items-center gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {asking ? 'Retrieving...' : 'Ask My Library'}
            </button>
            <button
              onClick={() => {
                if (!externalOpen) {
                  const activeTopicObj = facets?.topics?.find((t: any) => t.slug === filters.topic)
                  setExternalSeedQuery(query.trim() || activeTopicObj?.name || '')
                  setExternalOpen(true)
                } else {
                  setExternalOpen(false)
                }
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition ${
                externalOpen
                  ? 'bg-teal-700 border-teal-700 text-white'
                  : 'bg-teal-50 border-teal-200 text-teal-800 hover:bg-teal-100'
              }`}
            >
              <Globe className="w-3.5 h-3.5" />
              {externalOpen ? 'Hide External' : 'Search External'}
            </button>
            <button
              onClick={() => setAdvOpen((v) => !v)}
              title="Fielded search: Author, Title, Venue, Year, DOI / arXiv, Dataset, Notes & highlights, with AND / OR / NOT"
              className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition ${
                advOpen || filters.adv
                  ? 'bg-stone-800 border-stone-800 text-white'
                  : 'bg-white border-stone-200 text-stone-700 hover:bg-stone-50'
              }`}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              Advanced
            </button>
          </div>

          {/* Active Filters */}
          {advOpen && (
            <AdvancedSearchPanel
              initial={parseAdv(filters.adv)}
              onClose={() => setAdvOpen(false)}
              onApply={(rows) => {
                setFilters((prev) => {
                  const next = { ...prev }
                  if (rows.length) next.adv = JSON.stringify(rows)
                  else delete next.adv
                  return next
                })
              }}
            />
          )}

          {activeFilterEntries.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {activeFilterEntries.map(([k, v]) => (
                <span
                  key={k}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200"
                >
                  {k === 'adv' ? (
                    <button onClick={() => setAdvOpen(true)} title="Edit the advanced search" className="text-left">
                      advanced: <strong>{describeAdv(parseAdv(v))}</strong>
                    </button>
                  ) : (
                    <>
                      {k}: <strong>{String(v)}</strong>
                    </>
                  )}
                  <button onClick={() => setFilter(k, undefined)} aria-label={`Remove the ${k} filter`}>
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>
          )}

          {searchError && (
            <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">{searchError}</div>
          )}

          {/* Ask My Library Panel */}
          {askOpen && askResult && (
            <div className="bg-indigo-50/50 border border-indigo-200 rounded-xl p-5 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-semibold text-indigo-950">
                  <Sparkles className="w-4 h-4 text-indigo-600" />
                  Ask My Library — {askResult.papers.length} papers & {askResult.concepts.length} concept hubs retrieved
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      navigator.clipboard.writeText(askResult.handoff_prompt)
                      setCopiedPrompt(true)
                      setTimeout(() => setCopiedPrompt(false), 2000)
                    }}
                    className="px-2.5 py-1 rounded-md bg-white border border-indigo-200 text-xs font-medium text-indigo-700 hover:bg-indigo-50 flex items-center gap-1"
                  >
                    {copiedPrompt ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                    {copiedPrompt ? 'Copied for Antigravity!' : 'Copy Context for Antigravity ($0)'}
                  </button>
                  <button onClick={() => setAskOpen(false)} className="text-stone-400 hover:text-stone-600">
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>
              {askResult.answer ? (
                <div className="bg-white rounded-lg p-4 border border-indigo-100">
                  <div className="text-[11px] text-indigo-600 font-mono mb-2">Synthesized via {askResult.provider}</div>
                  <MarkdownView
                    content={askResult.answer}
                    onOpenPaper={onOpenPaper}
                    onOpenConcept={onOpenConcept}
                  />
                </div>
              ) : (
                <div className="space-y-2">
                  {askResult.error && (
                    <div className="text-xs text-amber-900 bg-amber-50 rounded-lg p-3 border border-amber-200">
                      <strong>In-browser synthesis failed</strong> — fell back to $0 local handoff:{' '}
                      <span className="font-mono text-[11px]">{askResult.error}</span>
                    </div>
                  )}
                  <div className="text-xs text-stone-600 bg-white/80 rounded-lg p-3 border border-indigo-100">
                    Hybrid retrieval finished locally (<strong>$0 API cost</strong>). Click{' '}
                    <strong>Copy Context for Antigravity</strong> to paste this curated 14-paper evidence packet into
                    Antigravity chat for deep synthesis—or add an optional API key / Ollama URL in <code>.env</code> for
                    in-browser synthesis.
                  </div>
                </div>
              )}
              {askResult.concepts.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {askResult.concepts.map((c: any) => (
                    <button
                      key={c.slug}
                      onClick={() => onOpenConcept(c.slug)}
                      className="text-xs px-2 py-0.5 rounded bg-emerald-50 text-emerald-800 border border-emerald-200"
                    >
                      Hub: {c.canonical_name} ({c.paper_count})
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Result Count + Scoped Citation Export */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-stone-500">
            <div className="flex items-center gap-3">
              <span>
                {loading ? 'Searching...' : `${results.total.toLocaleString()} papers`}
                {query && ` · mode: ${results.mode}`}
              </span>
              {!loading && results.total > 0 && (
                <ExportCitationsMenu
                  params={{
                    q: query,
                    mode,
                    ...filters,
                    limit: Math.min(results.total, 5000),
                  }}
                  label={`Export Citations (${Math.min(results.total, 5000).toLocaleString()})`}
                  compact
                  align="left"
                  title="Export all papers matching your current filter/collection/search as BibTeX, RIS (EndNote/Zotero), or CSL-JSON"
                />
              )}
            </div>
            {results.total > 30 && (
              <div className="flex items-center gap-2">
                <button
                  disabled={offset === 0}
                  onClick={() => runSearch(Math.max(0, offset - 30))}
                  className="px-2 py-1 rounded border border-stone-200 bg-white disabled:opacity-40"
                >
                  Prev
                </button>
                <span>
                  {offset + 1}–{Math.min(offset + 30, results.total)}
                </span>
                <button
                  disabled={offset + 30 >= results.total}
                  onClick={() => runSearch(offset + 30)}
                  className="px-2 py-1 rounded border border-stone-200 bg-white disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            )}
          </div>

          {/* Paper Cards */}
          <div className="space-y-3 pb-16">
            {results.items.map((p) => (
              <div
                key={p.id}
                className="bg-white border border-stone-200 hover:border-indigo-300 rounded-xl p-4 shadow-sm transition"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <button
                      onClick={() => onOpenPaper(p.slug)}
                      className="text-left text-[15px] font-serif font-semibold text-stone-900 hover:text-indigo-700 leading-snug"
                    >
                      {p.title}
                    </button>
                    <div className="text-xs text-stone-500 mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="truncate max-w-md">{p.authors}</span>
                      {p.venue && <span className="font-medium text-stone-700">· {p.venue}</span>}
                      {p.pub_date && <span>· {p.pub_date}</span>}
                      {p.search_score?.semantic ? (
                        <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700">
                          sim {p.search_score.semantic}
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      onClick={() => quickPatch(p.slug, { is_read: !p.is_read })}
                      title="Read"
                      className={`p-1.5 rounded border ${
                        p.is_read ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'border-stone-200 text-stone-400'
                      }`}
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() => quickPatch(p.slug, { is_starred: !p.is_starred })}
                      title="Star"
                      className={`p-1.5 rounded border ${
                        p.is_starred ? 'bg-amber-50 text-amber-600 border-amber-200' : 'border-stone-200 text-stone-400'
                      }`}
                    >
                      <Star className={`w-3.5 h-3.5 ${p.is_starred ? 'fill-amber-400' : ''}`} />
                    </button>
                    <button
                      onClick={() =>
                        quickPatch(p.slug, {
                          deep_read_status:
                            p.deep_read_status === 'pending' || p.deep_read_status === 'deferred'
                              ? 'none'
                              : 'pending',
                        })
                      }
                      disabled={p.deep_read_status === 'complete'}
                      title={
                        p.deep_read_status === 'complete'
                          ? 'Deep-Read Complete'
                          : p.deep_read_status === 'deferred'
                            ? 'Deferred Deep-Read (click to cancel)'
                            : p.deep_read_status === 'pending'
                              ? 'Queued for Deep-Read (click to cancel)'
                              : 'Queue Deep-Read'
                      }
                      className={`p-1.5 rounded border ${
                        p.deep_read_status === 'complete'
                          ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                          : p.deep_read_status === 'pending'
                            ? 'bg-sky-50 text-sky-700 border-sky-200'
                            : p.deep_read_status === 'deferred'
                              ? 'bg-amber-50 text-amber-700 border-amber-300'
                              : 'border-stone-200 text-stone-400'
                      }`}
                    >
                      <BookOpen className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                {(p.key_takeaway || p.summary) && (
                  <p className="text-xs text-stone-600 mt-2 line-clamp-2 leading-relaxed">
                    {p.key_takeaway && <strong className="text-stone-800">{p.key_takeaway} — </strong>}
                    {p.summary}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-1.5 mt-2.5 text-[11px]">
                  {p.retraction_status === 'retracted' && (
                    <span className="px-1.5 py-0.5 rounded bg-rose-600 text-white font-semibold" title="Marked retracted in OpenAlex (Retraction Watch / Crossref)">
                      Retracted
                    </span>
                  )}
                  <SourceTypeBadge sourceType={p.source_type} venueTier={p.venue_tier} />
                  <ConfidenceBadge confidence={p.confidence} reason={p.confidence_reason} />
                  {p.topics.map((t) => (
                    <span
                      key={t.slug}
                      className="px-2 py-0.5 rounded-full bg-stone-100 text-stone-700"
                    >
                      {t.name}
                    </span>
                  ))}
                  {p.modality && <span className="px-1.5 py-0.5 rounded bg-sky-50 text-sky-700">{p.modality}</span>}
                  {p.datasets.slice(0, 3).map((d) => (
                    <span key={d} className="px-1.5 py-0.5 rounded bg-violet-50 text-violet-700">
                      {d}
                    </span>
                  ))}
                  {p.has_code && (
                    <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700">
                      <Code2 className="w-3 h-3" /> code
                    </span>
                  )}
                  {p.pdf_path && (
                    <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-50 text-rose-700">
                      <FileText className="w-3 h-3" /> PDF
                    </span>
                  )}
                  {p.deep_read_status === 'complete' && (
                    <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 font-medium">Deep-Read</span>
                  )}
                  {p.deep_read_status === 'pending' && (
                    <span className="px-1.5 py-0.5 rounded bg-sky-50 text-sky-700 font-medium">Queued</span>
                  )}
                  {p.deep_read_status === 'deferred' && (
                    <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-medium">
                      Deferred
                    </span>
                  )}
                  {p.concept_count > 0 && <span className="text-stone-400 ml-auto">{p.concept_count} concepts</span>}
                </div>
              </div>
            ))}
          </div>
        </div>
      </main>

      {/* Right-Hand External Search Split View */}
      {externalOpen && (
        <ExternalSearchPane
          initialQuery={externalSeedQuery}
          activeTopicSlug={filters.topic}
          activeTopicName={facets?.topics?.find((t: any) => t.slug === filters.topic)?.name}
          onClose={() => setExternalOpen(false)}
          onOpenPaper={onOpenPaper}
          onImported={() => {
            runSearch(offset)
            api.facets().then(setFacets)
            onStatsChange()
          }}
        />
      )}
    </div>
  )
}
