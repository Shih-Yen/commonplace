import React, { useEffect, useState } from 'react'
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Download,
  EyeOff,
  Loader2,
  Pin,
  PinOff,
  Plus,
  RefreshCw,
  Sparkles,
  Star,
  Users,
  X,
} from 'lucide-react'
import { api } from '../api'
import { TopicItem, TopicResearcher, TopicResearchersResponse } from '../types'

interface Props {
  topic: TopicItem
  onClose: () => void
  onOpenPaper: (slug: string) => void
  onChanged: () => void
}

export const TopicLabsModal: React.FC<Props> = ({ topic, onClose, onOpenPaper, onChanged }) => {
  const [roster, setRoster] = useState<TopicResearchersResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [discovering, setDiscovering] = useState(false)
  const [focusQuery, setFocusQuery] = useState('')
  const [addName, setAddName] = useState('')
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // Expanded "Recent Papers" drawer for a single PI
  const [recentForId, setRecentForId] = useState<number | null>(null)
  const [recentLoading, setRecentLoading] = useState(false)
  const [recentItems, setRecentItems] = useState<any[]>([])
  const [importingUrl, setImportingUrl] = useState<string | null>(null)
  const [expandedLibIds, setExpandedLibIds] = useState<Set<number>>(new Set())
  const [showMuted, setShowMuted] = useState(false)

  const toggleLibPapers = (id: number) => {
    setExpandedLibIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const loadRoster = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.topicResearchers(topic.slug)
      setRoster(res)
    } catch (e: any) {
      setError(e.message || 'Failed to load researchers')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadRoster()
  }, [topic.slug])

  const handleDiscover = async () => {
    setDiscovering(true)
    setError(null)
    setNotice(null)
    try {
      const queries = focusQuery
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
      const res = await api.discoverTopicResearchers(topic.slug, queries.length ? queries : undefined)
      setRoster({
        topic_slug: res.topic_slug,
        pinned: res.pinned,
        suggested: res.suggested,
        rising: res.rising,
        muted: res.muted,
      })
      const s = res.summary || {}
      setNotice(
        `Discovered ${s.pis_discovered ?? 0} candidate PIs & ${s.rising_discovered ?? 0} rising authors from ${s.total_unique_works_analyzed ?? 0} works (${s.filtered_out_drift ?? 0} off-domain works filtered out).`,
      )
      onChanged()
    } catch (e: any) {
      setError(e.message || 'Discovery failed')
    } finally {
      setDiscovering(false)
    }
  }

  const handleAddPi = async () => {
    if (!addName.trim()) return
    setAdding(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api.addTopicResearcher(topic.slug, addName.trim())
      setAddName('')
      setNotice(`Pinned ${res.name}${res.affiliation ? ` (${res.affiliation})` : ''} [${res.openalex_author_id}].`)
      await loadRoster()
      onChanged()
    } catch (e: any) {
      setError(e.message || 'Could not resolve researcher')
    } finally {
      setAdding(false)
    }
  }

  const setStatus = async (r: TopicResearcher, status: 'pinned' | 'suggested' | 'muted') => {
    setError(null)
    try {
      await api.updateTopicResearcher(topic.slug, r.id, status)
      await loadRoster()
      onChanged()
    } catch (e: any) {
      setError(e.message || 'Update failed')
    }
  }

  const toggleRecent = async (r: TopicResearcher) => {
    if (recentForId === r.id) {
      setRecentForId(null)
      setRecentItems([])
      return
    }
    setRecentForId(r.id)
    setRecentLoading(true)
    setRecentItems([])
    try {
      const res = await api.researcherRecentWorks(r.id, 180, true)
      setRecentItems(res.items || [])
    } catch (e: any) {
      setError(e.message || 'Failed to fetch recent papers')
    } finally {
      setRecentLoading(false)
    }
  }

  const importRecentPaper = async (item: any) => {
    const key = item.url || item.title
    setImportingUrl(key)
    try {
      await api.externalImport({
        items: [item],
        topic_slug: topic.slug,
        queue_deep_read: false,
      })
      setRecentItems((prev) => prev.map((x) => ((x.url || x.title) === key ? { ...x, in_library: true } : x)))
      onChanged()
    } catch (e: any) {
      setError(e.message || 'Import failed')
    } finally {
      setImportingUrl(null)
    }
  }

  const renderResearcherRow = (r: TopicResearcher, kind: 'pinned' | 'suggested' | 'rising') => {
    const sig = r.signature_papers?.[0]
    const isExpanded = recentForId === r.id
    return (
      <div
        key={r.id}
        className={`border rounded-xl p-3.5 transition space-y-2 ${
          kind === 'pinned'
            ? 'bg-indigo-50/35 border-indigo-200/80'
            : 'bg-white border-stone-200'
        }`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-sm text-stone-900">{r.name}</span>
              {r.affiliation && (
                <span className="text-xs text-stone-500">{r.affiliation}</span>
              )}
              {r.h_index > 0 && (
                <span className="px-1.5 py-0.5 rounded bg-stone-100 text-stone-600 text-[10px] font-mono">
                  h={r.h_index}
                </span>
              )}
              <span className="text-[10px] font-mono text-stone-400">{r.openalex_author_id}</span>
            </div>

            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] text-stone-500 mt-1">
              {r.field_works > 0 && <span>{r.field_works} field works</span>}
              {r.field_cites > 0 && <span>· {r.field_cites.toLocaleString()} field cites</span>}
              {r.recent_works > 0 && <span>· {r.recent_works} in 2025–26</span>}
              {r.local_count > 0 && (
                <span className="text-indigo-700 font-medium">
                  · {r.local_count} in library{r.local_starred > 0 ? ` (${r.local_starred}★)` : ''}
                </span>
              )}
            </div>

            {sig && (
              <div className="text-[11px] text-stone-500 mt-1 truncate">
                <span className="text-stone-400">Signature:</span> {sig.title} ({sig.year}, {sig.cites}c)
              </div>
            )}

            {r.library_papers && r.library_papers.length > 0 && (
              <div className="mt-1.5">
                <button
                  onClick={() => toggleLibPapers(r.id)}
                  className="text-[11px] font-medium text-indigo-700 hover:text-indigo-900 inline-flex items-center gap-1"
                >
                  {expandedLibIds.has(r.id) ? (
                    <ChevronDown className="w-3 h-3" />
                  ) : (
                    <ChevronRight className="w-3 h-3" />
                  )}
                  <BookOpen className="w-3 h-3" />
                  In Our Library ({r.library_papers.length})
                </button>
                {expandedLibIds.has(r.id) && (
                  <div className="mt-1.5 space-y-1 pl-3 border-l-2 border-indigo-200">
                    {r.library_papers.map((lp) => (
                      <div key={lp.slug} className="flex items-start gap-1.5 text-[11px]">
                        {lp.is_starred && (
                          <Star className="w-3 h-3 text-amber-500 fill-amber-400 shrink-0 mt-0.5" />
                        )}
                        <button
                          onClick={() => {
                            onOpenPaper(lp.slug)
                            onClose()
                          }}
                          className="text-left text-stone-800 hover:text-indigo-700 hover:underline leading-snug"
                        >
                          {lp.title}
                        </button>
                        <span className="text-stone-400 shrink-0">
                          ({lp.venue || 'Preprint'}{lp.pub_date ? `, ${lp.pub_date.slice(0, 4)}` : ''})
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0 text-xs">
            <button
              onClick={() => toggleRecent(r)}
              className={`px-2 py-1 rounded-md border transition ${
                isExpanded
                  ? 'bg-indigo-600 text-white border-indigo-600'
                  : 'bg-white border-stone-200 text-stone-600 hover:bg-stone-50'
              }`}
              title="Inspect last 180 days of senior/corresponding papers on OpenAlex"
            >
              {isExpanded ? 'Hide Recent' : 'Recent Papers'}
            </button>
            {kind === 'pinned' ? (
              <button
                onClick={() => setStatus(r, 'suggested')}
                className="px-2 py-1 rounded-md border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 inline-flex items-center gap-1"
                title="Unpin from Hall of Fame"
              >
                <PinOff className="w-3 h-3" /> Unpin
              </button>
            ) : (
              <>
                <button
                  onClick={() => setStatus(r, 'pinned')}
                  className="px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium inline-flex items-center gap-1"
                  title="Pin to Hall of Fame (enables buzzword-proof author sweeps & lab pivot radar)"
                >
                  <Pin className="w-3 h-3" /> Pin
                </button>
                <button
                  onClick={() => setStatus(r, 'muted')}
                  className="p-1 rounded-md border border-stone-200 text-stone-400 hover:text-rose-600 hover:bg-rose-50"
                  title="Mute from suggestions"
                >
                  <EyeOff className="w-3.5 h-3.5" />
                </button>
              </>
            )}
          </div>
        </div>

        {/* Inline Recent Papers Drawer */}
        {isExpanded && (
          <div className="pt-2 border-t border-stone-200/80 space-y-2">
            {recentLoading ? (
              <div className="text-xs text-stone-400 flex items-center gap-1.5 py-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin" /> Fetching last 180 days of senior/corresponding papers from OpenAlex...
              </div>
            ) : recentItems.length === 0 ? (
              <div className="text-xs text-stone-400 py-1">No senior/corresponding works found in the last 180 days.</div>
            ) : (
              <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                {recentItems.map((it, idx) => {
                  const key = it.url || it.title
                  return (
                    <div
                      key={`${key}-${idx}`}
                      className="flex items-start justify-between gap-2 text-xs bg-stone-50 border border-stone-200/70 rounded-lg px-2.5 py-2"
                    >
                      <div className="min-w-0">
                        <div className="font-medium text-stone-800 leading-snug">{it.title}</div>
                        <div className="text-[11px] text-stone-400 mt-0.5">
                          {it.pub_date} · {it.venue || 'Preprint'} · role: {it.researcher_role}
                          {it.cited_by_count > 0 ? ` · ${it.cited_by_count}c` : ''}
                        </div>
                      </div>
                      {it.in_library ? (
                        <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-medium shrink-0 inline-flex items-center gap-1">
                          <Check className="w-3 h-3" /> In Library
                        </span>
                      ) : (
                        <button
                          onClick={() => importRecentPaper(it)}
                          disabled={importingUrl === key}
                          className="px-2 py-1 rounded bg-white hover:bg-indigo-50 text-indigo-700 border border-indigo-200 text-[11px] font-medium shrink-0 inline-flex items-center gap-1 disabled:opacity-50"
                        >
                          <Download className="w-3 h-3" />
                          {importingUrl === key ? 'Importing...' : 'Import'}
                        </button>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/45 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl max-h-[88vh] bg-white border border-stone-200 rounded-2xl shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-stone-200 flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Users className="w-4 h-4 text-indigo-600" />
              <h3 className="font-semibold text-base text-stone-900">
                Key PIs &amp; Labs — {topic.name}
              </h3>
            </div>
            <p className="text-xs text-stone-500 mt-0.5">
              Pinned PIs power buzzword-proof recall (<code className="text-[11px]">rf sweep --sources ...,authors</code>), digest PI highlights, and Lab Pivot detection.
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-md hover:bg-stone-100 text-stone-500">
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Action Toolbar: Discover + Add by Name */}
        <div className="px-5 py-3 bg-stone-50 border-b border-stone-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 flex-1 min-w-[260px]">
            <input
              value={focusQuery}
              onChange={(e) => setFocusQuery(e.target.value)}
              placeholder="Optional sub-focus query (blank = topic seed queries, e.g. pathology foundation model)"
              className="flex-1 text-xs border border-stone-200 rounded-lg px-2.5 py-1.5 bg-white"
            />
            <button
              onClick={handleDiscover}
              disabled={discovering}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium inline-flex items-center gap-1.5 shrink-0 disabled:opacity-50"
            >
              {discovering ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
              {discovering ? 'Discovering...' : 'Auto-Discover Labs'}
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            <input
              value={addName}
              onChange={(e) => setAddName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleAddPi()}
              placeholder="Add PI name or A-ID..."
              className="w-44 text-xs border border-stone-200 rounded-lg px-2.5 py-1.5 bg-white"
            />
            <button
              onClick={handleAddPi}
              disabled={adding || !addName.trim()}
              className="px-2.5 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-stone-100 text-stone-700 text-xs font-medium inline-flex items-center gap-1 disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" /> {adding ? 'Adding...' : 'Pin PI'}
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-5 space-y-6">
          {error && (
            <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}
          {notice && (
            <div className="text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
              {notice}
            </div>
          )}

          {loading ? (
            <div className="text-sm text-stone-400 flex items-center gap-2 py-8 justify-center">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading researchers...
            </div>
          ) : !roster ||
            (roster.pinned.length === 0 && roster.suggested.length === 0 && roster.rising.length === 0) ? (
            <div className="text-center py-10 space-y-2">
              <div className="text-sm font-medium text-stone-700">No Hall-of-Fame PIs discovered for this topic yet.</div>
              <p className="text-xs text-stone-500 max-w-md mx-auto">
                Click <strong>Auto-Discover Labs</strong> to combine your library with OpenAlex field citations (embedding-gated to stay on-topic), or pin any PI directly by name.
              </p>
            </div>
          ) : (
            <>
              {/* Pinned Hall of Fame */}
              <section className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-indigo-800 flex items-center gap-1.5">
                    <Pin className="w-3.5 h-3.5" /> Pinned Hall of Fame ({roster.pinned.length})
                  </h4>
                  <button
                    onClick={loadRoster}
                    className="text-[11px] text-stone-400 hover:text-stone-700 inline-flex items-center gap-1"
                  >
                    <RefreshCw className="w-3 h-3" /> Refresh
                  </button>
                </div>
                {roster.pinned.length === 0 ? (
                  <p className="text-xs text-stone-400">
                    Pin PIs from the suggestions below to activate buzzword-proof author sweeps and Lab Pivot detection.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {roster.pinned.map((r) => renderResearcherRow(r, 'pinned'))}
                  </div>
                )}
              </section>

              {/* Suggested PIs */}
              {roster.suggested.length > 0 && (
                <section className="space-y-2.5">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                    Suggested PIs &amp; Labs ({roster.suggested.length})
                  </h4>
                  <div className="space-y-2">
                    {roster.suggested.map((r) => renderResearcherRow(r, 'suggested'))}
                  </div>
                </section>
              )}

              {/* Rising First Authors */}
              {roster.rising.length > 0 && (
                <section className="space-y-2.5">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-teal-700">
                    Rising / Key First-Author Contributors ({roster.rising.length})
                  </h4>
                  <div className="space-y-2">
                    {roster.rising.map((r) => renderResearcherRow(r, 'rising'))}
                  </div>
                </section>
              )}

              {/* Muted (Recoverable) */}
              {roster.muted && roster.muted.length > 0 && (
                <section className="pt-2 border-t border-stone-200 space-y-2">
                  <button
                    onClick={() => setShowMuted(!showMuted)}
                    className="text-xs font-medium text-stone-400 hover:text-stone-700 inline-flex items-center gap-1"
                  >
                    {showMuted ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                    Muted ({roster.muted.length})
                  </button>
                  {showMuted && (
                    <div className="space-y-1.5">
                      {roster.muted.map((r) => (
                        <div
                          key={r.id}
                          className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-stone-50 border border-stone-200 text-xs"
                        >
                          <div className="min-w-0">
                            <span className="font-medium text-stone-600">{r.name}</span>
                            {r.affiliation && <span className="text-stone-400 ml-1.5">({r.affiliation})</span>}
                          </div>
                          <button
                            onClick={() => setStatus(r, 'suggested')}
                            className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-100 text-stone-700 font-medium shrink-0"
                          >
                            Restore
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
