import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  BookOpen,
  Check,
  ExternalLink,
  FileText,
  Globe,
  Loader2,
  Plus,
  Search,
  X,
} from 'lucide-react'
import { api } from '../api'

export interface ExternalItem {
  title: string
  authors: string
  venue: string
  pub_date: string
  year: number | null
  doi: string
  arxiv_id: string
  biorxiv_id: string
  pmid: string
  pmcid?: string
  url: string
  pdf_url: string
  abstract: string
  cited_by_count: number | null
  sources: string[]
  in_library: boolean
  library_slug: string | null
  possible_duplicate?: {
    slug: string
    title: string
    similarity: number
    reason: string
  } | null
  relevance: number
  suggested_topics: { slug: string; name: string; color: string; score: number }[]
}

interface Props {
  initialQuery: string
  activeTopicSlug?: string
  activeTopicName?: string
  onClose: () => void
  onOpenPaper: (slug: string) => void
  onImported: () => void
}

const ALL_SOURCES = [
  { id: 'openalex', label: 'OpenAlex' },
  { id: 'arxiv', label: 'arXiv' },
  { id: 'pubmed', label: 'PubMed' },
]

export const ExternalSearchPane: React.FC<Props> = ({
  initialQuery,
  activeTopicSlug,
  activeTopicName,
  onClose,
  onOpenPaper,
  onImported,
}) => {
  const [extQuery, setExtQuery] = useState(initialQuery)
  const [sources, setSources] = useState<string[]>(['openalex', 'arxiv', 'pubmed'])
  const [sort, setSort] = useState<'relevance' | 'cited' | 'newest'>('relevance')
  const [window, setWindow] = useState<'any' | '3y' | '1y' | '90d'>('any')

  const [loading, setLoading] = useState(false)
  const [items, setItems] = useState<ExternalItem[]>([])
  const [sourceCounts, setSourceCounts] = useState<Record<string, number>>({})
  const [warnings, setWarnings] = useState<string[]>([])
  const [hasSearched, setHasSearched] = useState(false)

  const [selectedIdx, setSelectedIdx] = useState<Set<number>>(new Set())
  const [expandedAbs, setExpandedAbs] = useState<Set<number>>(new Set())
  const [savingKeys, setSavingKeys] = useState<Set<number>>(new Set())
  const [batchSaving, setBatchSaving] = useState(false)

  const runExternalSearch = async (
    qOverride?: string,
    srcOverride?: string[],
    sortOverride?: 'relevance' | 'cited' | 'newest',
    winOverride?: 'any' | '3y' | '1y' | '90d',
  ) => {
    const q = (qOverride ?? extQuery).trim()
    const srcs = srcOverride ?? sources
    if (!q || srcs.length === 0) return
    setLoading(true)
    setHasSearched(true)
    setSelectedIdx(new Set())
    try {
      const res = await api.externalSearch({
        query: q,
        sources: srcs,
        sort: sortOverride ?? sort,
        window: winOverride ?? window,
        limit: 25,
      })
      setItems(res.items || [])
      setSourceCounts(res.source_counts || {})
      setWarnings(res.warnings || [])
    } catch (e: any) {
      setWarnings([String(e?.message || e)])
    } finally {
      setLoading(false)
    }
  }

  // Sync & search when pane opens or initialQuery changes from parent
  useEffect(() => {
    if (initialQuery.trim()) {
      setExtQuery(initialQuery)
      runExternalSearch(initialQuery)
    }
  }, [initialQuery])

  const toggleSource = (id: string) => {
    setSources((prev) => {
      const next = prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]
      if (next.length === 0) return prev
      if (extQuery.trim()) runExternalSearch(extQuery, next, sort, window)
      return next
    })
  }

  const handleSortChange = (nextSort: 'relevance' | 'cited' | 'newest') => {
    setSort(nextSort)
    if (extQuery.trim()) runExternalSearch(extQuery, sources, nextSort, window)
  }

  const handleWindowChange = (nextWin: 'any' | '3y' | '1y' | '90d') => {
    setWindow(nextWin)
    if (extQuery.trim()) runExternalSearch(extQuery, sources, sort, nextWin)
  }

  // "Add & Deep-Read" gives imports the Quick Inbox treatment (starred + queued for the deep-read
  // sweep, which writes the AI summary and assessment); "Add only" just adds the paper.
  const importSingle = async (idx: number, queueDeepRead: boolean) => {
    const it = items[idx]
    if (!it || it.in_library) return
    setSavingKeys((prev) => new Set(prev).add(idx))
    try {
      const res = await api.externalImport({
        items: [it],
        topic_slug: activeTopicSlug || null,
        queue_deep_read: queueDeepRead,
        star: queueDeepRead,
      })
      const newSlug = (res.slugs && res.slugs[0]) || null
      setItems((prev) =>
        prev.map((row, i) => (i === idx ? { ...row, in_library: true, library_slug: newSlug } : row)),
      )
      setSelectedIdx((prev) => {
        const next = new Set(prev)
        next.delete(idx)
        return next
      })
      onImported()
    } finally {
      setSavingKeys((prev) => {
        const next = new Set(prev)
        next.delete(idx)
        return next
      })
    }
  }

  const importSelected = async (queueDeepRead: boolean) => {
    const idxs = Array.from(selectedIdx).filter((i) => items[i] && !items[i].in_library)
    if (idxs.length === 0) return
    setBatchSaving(true)
    try {
      const batch = idxs.map((i) => items[i])
      const res = await api.externalImport({
        items: batch,
        topic_slug: activeTopicSlug || null,
        queue_deep_read: queueDeepRead,
        star: queueDeepRead,
      })
      const slugMap = new Map<number, string | null>()
      idxs.forEach((idx, pos) => slugMap.set(idx, res.slugs?.[pos] || null))
      setItems((prev) =>
        prev.map((row, i) =>
          slugMap.has(i) ? { ...row, in_library: true, library_slug: slugMap.get(i) || null } : row,
        ),
      )
      setSelectedIdx(new Set())
      onImported()
    } finally {
      setBatchSaving(false)
    }
  }

  const toggleSelect = (idx: number) => {
    setSelectedIdx((prev) => {
      const next = new Set(prev)
      if (next.has(idx)) next.delete(idx)
      else next.add(idx)
      return next
    })
  }

  const newItemsIndices = items
    .map((it, idx) => (!it.in_library && !it.possible_duplicate ? idx : -1))
    .filter((i) => i >= 0)

  return (
    <section className="w-[46%] min-w-[400px] max-w-[680px] shrink-0 border-l border-stone-200 bg-white flex flex-col h-full">
      {/* Pane Header */}
      <div className="px-4 py-3 border-b border-stone-200 bg-teal-50/40 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Globe className="w-4 h-4 text-teal-700 shrink-0" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-teal-950 truncate">
              External Literature
            </h2>
            {activeTopicSlug && (
              <span className="px-2 py-0.5 rounded-full bg-teal-100 text-teal-800 text-[10px] font-medium truncate">
                Topic: {activeTopicName || activeTopicSlug}
              </span>
            )}
          </div>
          <button
            onClick={onClose}
            title="Close external search pane"
            className="p-1 rounded-md text-stone-400 hover:text-stone-700 hover:bg-stone-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Dedicated External Query Input */}
        <div className="flex items-center gap-1.5">
          <div className="flex-1 flex items-center gap-1.5 bg-white border border-stone-200 rounded-lg px-2.5 py-1.5 focus-within:border-teal-400">
            <Search className="w-3.5 h-3.5 text-stone-400 shrink-0" />
            <input
              value={extQuery}
              onChange={(e) => setExtQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') runExternalSearch()
              }}
              placeholder="Search OpenAlex, arXiv & PubMed..."
              className="w-full text-xs focus:outline-none"
            />
          </div>
          <button
            onClick={() => runExternalSearch()}
            disabled={!extQuery.trim() || loading}
            className="px-3 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-700 disabled:opacity-40 text-white text-xs font-medium shrink-0"
          >
            {loading ? 'Searching...' : 'Search'}
          </button>
        </div>

        {/* Source Pills + Sort + Time Window */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex items-center gap-1">
            {ALL_SOURCES.map((s) => {
              const active = sources.includes(s.id)
              const cnt = sourceCounts[s.id]
              return (
                <button
                  key={s.id}
                  onClick={() => toggleSource(s.id)}
                  className={`px-2 py-0.5 rounded-full border font-medium transition ${
                    active
                      ? 'bg-teal-700 border-teal-700 text-white'
                      : 'bg-white border-stone-200 text-stone-500 hover:bg-stone-50'
                  }`}
                >
                  {s.label}
                  {hasSearched && cnt !== undefined ? ` (${cnt})` : ''}
                </button>
              )
            })}
          </div>

          <div className="flex items-center gap-1.5">
            <select
              value={sort}
              onChange={(e) => handleSortChange(e.target.value as any)}
              className="border border-stone-200 rounded-md px-1.5 py-0.5 bg-white text-stone-700 text-[11px]"
            >
              <option value="relevance">Relevance</option>
              <option value="cited">Most Cited</option>
              <option value="newest">Newest</option>
            </select>
            <select
              value={window}
              onChange={(e) => handleWindowChange(e.target.value as any)}
              className="border border-stone-200 rounded-md px-1.5 py-0.5 bg-white text-stone-700 text-[11px]"
            >
              <option value="any">Any time</option>
              <option value="3y">Last 3 yrs</option>
              <option value="1y">Last 1 yr</option>
              <option value="90d">Last 90d</option>
            </select>
          </div>
        </div>
      </div>

      {/* Batch Action Bar */}
      {items.length > 0 && (
        <div className="px-4 py-2 border-b border-stone-200 bg-stone-50 flex items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2 text-stone-500">
            <span>
              {items.length} results ({newItemsIndices.length} new)
            </span>
            {newItemsIndices.length > 0 && (
              <button
                onClick={() => {
                  if (selectedIdx.size === newItemsIndices.length) setSelectedIdx(new Set())
                  else setSelectedIdx(new Set(newItemsIndices))
                }}
                className="text-teal-700 hover:underline font-medium"
              >
                {selectedIdx.size === newItemsIndices.length ? 'Clear' : 'Select all new'}
              </button>
            )}
          </div>
          {selectedIdx.size > 0 && (
            <div className="flex items-center gap-1.5">
              <button
                onClick={() => importSelected(true)}
                disabled={batchSaving}
                title="Add, star and queue a full deep read (the AI summary and assessment arrive with the next deep-read sweep)"
                className="px-2.5 py-1 rounded-md bg-teal-600 hover:bg-teal-700 text-white font-medium text-[11px] flex items-center gap-1"
              >
                <BookOpen className="w-3 h-3" /> Add &amp; Deep-Read ({selectedIdx.size})
              </button>
              <button
                onClick={() => importSelected(false)}
                disabled={batchSaving}
                title="Add without starring or queueing a deep read"
                className="px-2.5 py-1 rounded-md border border-stone-300 bg-white hover:bg-stone-50 text-stone-700 font-medium text-[11px] flex items-center gap-1"
              >
                <Plus className="w-3 h-3" /> Add only ({selectedIdx.size})
              </button>
            </div>
          )}
        </div>
      )}

      {/* Warnings */}
      {warnings.length > 0 && (
        <div className="px-4 py-2 bg-amber-50 border-b border-amber-200 text-[11px] text-amber-800 flex items-start gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <div>{warnings.join(' · ')}</div>
        </div>
      )}

      {/* Results List */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2.5 bg-stone-50/50">
        {loading ? (
          <div className="py-16 flex flex-col items-center justify-center text-stone-400 gap-2 text-xs">
            <Loader2 className="w-5 h-5 animate-spin text-teal-600" />
            <span>Querying OpenAlex, arXiv & PubMed + local semantic re-rank...</span>
          </div>
        ) : !hasSearched ? (
          <div className="py-16 text-center text-xs text-stone-400 px-6 space-y-2">
            <Globe className="w-7 h-7 mx-auto text-stone-300" />
            <p className="text-stone-600 font-medium">Search external papers without polluting your library</p>
            <p>
              Enter a query above to search OpenAlex, arXiv, and PubMed in parallel. Existing library papers are
              flagged automatically; click <strong>+ Add</strong> on anything worth keeping.
            </p>
          </div>
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-xs text-stone-400">
            No external papers found for &ldquo;{extQuery}&rdquo;. Try broader keywords or widening the time window.
          </div>
        ) : (
          items.map((it, idx) => {
            const isSaving = savingKeys.has(idx)
            const absOpen = expandedAbs.has(idx)
            return (
              <div
                key={`${it.doi || it.arxiv_id || it.pmid || idx}-${idx}`}
                className={`bg-white border rounded-xl p-3.5 space-y-2 transition ${
                  it.in_library
                    ? 'border-emerald-200/80 bg-emerald-50/15'
                    : selectedIdx.has(idx)
                      ? 'border-teal-400 ring-1 ring-teal-200'
                      : 'border-stone-200 hover:border-teal-300'
                }`}
              >
                <div className="flex items-start gap-2.5">
                  <input
                    type="checkbox"
                    disabled={it.in_library}
                    checked={selectedIdx.has(idx)}
                    onChange={() => toggleSelect(idx)}
                    className="mt-1 rounded border-stone-300 text-teal-600 focus:ring-teal-500 disabled:opacity-30"
                  />
                  <div className="min-w-0 flex-1">
                    {/* Metadata strip */}
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-stone-500 mb-1">
                      {it.sources.map((s) => (
                        <span
                          key={s}
                          className={`px-1.5 py-0.5 rounded font-semibold uppercase ${
                            s === 'openalex'
                              ? 'bg-sky-50 text-sky-700'
                              : s === 'arxiv'
                                ? 'bg-rose-50 text-rose-700'
                                : 'bg-emerald-50 text-emerald-700'
                          }`}
                        >
                          {s}
                        </span>
                      ))}
                      {it.venue && <span className="font-medium text-stone-700 truncate max-w-[180px]">{it.venue}</span>}
                      {it.pub_date && <span>· {it.pub_date.slice(0, 7)}</span>}
                      {it.cited_by_count !== null && it.cited_by_count > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 font-medium">
                          {it.cited_by_count.toLocaleString()} cites
                        </span>
                      )}
                      <span className="ml-auto font-mono text-stone-400" title="Semantic match to query">
                        {Math.round(it.relevance * 100)}%
                      </span>
                    </div>

                    {/* Title */}
                    <a
                      href={it.url || '#'}
                      target="_blank"
                      rel="noreferrer"
                      className="text-sm font-serif font-semibold text-stone-900 hover:text-teal-700 leading-snug inline-flex items-start gap-1 group"
                    >
                      <span>{it.title}</span>
                      <ExternalLink className="w-3 h-3 shrink-0 mt-1 text-stone-300 group-hover:text-teal-600" />
                    </a>
                    {it.authors && <div className="text-[11px] text-stone-400 mt-0.5 truncate">{it.authors}</div>}
                  </div>
                </div>

                {/* Abstract (2-line clamp with expand toggle) */}
                {it.abstract && (
                  <div className="pl-6">
                    <p className={`text-xs text-stone-600 leading-relaxed ${absOpen ? '' : 'line-clamp-2'}`}>
                      {it.abstract}
                    </p>
                    {it.abstract.length > 180 && (
                      <button
                        onClick={() =>
                          setExpandedAbs((prev) => {
                            const next = new Set(prev)
                            if (next.has(idx)) next.delete(idx)
                            else next.add(idx)
                            return next
                          })
                        }
                        className="text-[11px] text-teal-700 hover:underline mt-0.5"
                      >
                        {absOpen ? 'Show less' : 'Read abstract'}
                      </button>
                    )}
                  </div>
                )}

                {/* Possible Duplicate Warning Banner */}
                {!it.in_library && it.possible_duplicate && (
                  <div className="ml-6 px-2.5 py-1.5 rounded-lg bg-amber-50 border border-amber-200/90 text-[11px] text-amber-900 flex items-center justify-between gap-2">
                    <div className="flex items-start gap-1.5 min-w-0">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                      <span className="truncate">
                        Possible duplicate ({Math.round(it.possible_duplicate.similarity * 100)}%):{' '}
                        <strong>{it.possible_duplicate.title}</strong>
                      </span>
                    </div>
                    <button
                      onClick={() => onOpenPaper(it.possible_duplicate!.slug)}
                      className="text-amber-800 hover:underline font-semibold shrink-0"
                    >
                      Open existing
                    </button>
                  </div>
                )}

                {/* Footer: suggested topics + PDF link + Add / In Library buttons */}
                <div className="pl-6 pt-1 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1">
                    {it.suggested_topics.map((st) => (
                      <span
                        key={st.slug}
                        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full bg-stone-100 text-stone-600 text-[10px]"
                      >
                        <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: st.color }} />
                        {st.name}
                      </span>
                    ))}
                    {it.pdf_url && (
                      <a
                        href={it.pdf_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-50 text-rose-700 hover:bg-rose-100 text-[10px] font-medium"
                      >
                        <FileText className="w-2.5 h-2.5" /> PDF
                      </a>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {it.in_library ? (
                      <button
                        onClick={() => it.library_slug && onOpenPaper(it.library_slug)}
                        className="px-2.5 py-1 rounded-md bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 text-[11px] font-medium flex items-center gap-1"
                      >
                        <Check className="w-3 h-3" /> In Library · Open
                      </button>
                    ) : (
                      <>
                        <button
                          onClick={() => importSingle(idx, true)}
                          disabled={isSaving}
                          title="Add, star and queue a full deep read (the AI summary and assessment arrive with the next deep-read sweep)"
                          className={`px-2.5 py-1 rounded-md disabled:opacity-50 text-[11px] font-medium flex items-center gap-1 ${
                            it.possible_duplicate
                              ? 'border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900'
                              : 'bg-teal-600 hover:bg-teal-700 text-white'
                          }`}
                        >
                          {isSaving ? <Loader2 className="w-3 h-3 animate-spin" /> : <BookOpen className="w-3 h-3" />}
                          {it.possible_duplicate ? 'Add anyway' : 'Add & Deep-Read'}
                        </button>
                        <button
                          onClick={() => importSingle(idx, false)}
                          disabled={isSaving}
                          title="Add without starring or queueing a deep read"
                          className="px-2 py-1 rounded-md border border-stone-200 bg-white hover:bg-stone-50 disabled:opacity-50 text-stone-600 text-[11px] font-medium flex items-center gap-1"
                        >
                          <Plus className="w-3 h-3" /> Add only
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>
            )
          })
        )}
      </div>
    </section>
  )
}
