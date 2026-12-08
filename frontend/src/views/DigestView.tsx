import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Compass,
  ExternalLink,
  FileText,
  Globe,
  Layers,
  Sparkles,
  Star,
  ThumbsDown,
} from 'lucide-react'
import { api } from '../api'
import { DigestDetail, DigestItem, DigestSummary } from '../types'
import { MarkdownView } from '../components/MarkdownView'
import { ConfidenceBadge, SourceTypeBadge } from '../components/ConfidenceBadge'

interface Props {
  onOpenPaper: (slug: string) => void
  onOpenConcept: (slug: string) => void
  onOpenProposal?: (proposalId: number) => void
  onStatsChange: () => void
  refreshTick?: number
}

type FilterMode = 'all' | 'starred' | 'unread'
type DensityMode = 'editorial' | 'skim'

// Strip accidentally captured Obsidian "> [!abstract]- All N papers..." table from legacy read_first_md
function cleanLegacyReadFirst(md: string): string {
  if (!md) return ''
  const cut = md.search(/\n>\s*\[!abstract\]/i)
  const trimmed = cut >= 0 ? md.slice(0, cut) : md
  return trimmed.replace(/^>\s?\[!tip\][^\n]*\n?/i, '').replace(/^>\s?/gm, '').trim()
}

function estimateReadMinutes(detail: DigestDetail): number {
  if ((detail.schema_version || 1) >= 2) {
    let words = 0
    for (const bp of detail.big_picture || []) words += (bp.theme + ' ' + bp.body).split(/\s+/).length
    for (const sp of detail.spotlights || []) words += (sp.finding + ' ' + sp.takeaway).split(/\s+/).length
    for (const it of detail.items) {
      words += (it.headline + ' ' + (it.tldr || '') + ' ' + (it.limitation || '') + ' ' + (it.lemma || '')).split(/\s+/).length
      for (const f of it.key_findings || []) words += (f.label + ' ' + f.detail).split(/\s+/).length
    }
    for (const l of detail.landscape || []) words += (l.title + ' ' + l.summary + ' ' + (l.why_it_matters || '')).split(/\s+/).length
    return Math.max(2, Math.round(words / 220))
  }
  const words = (detail.body_md || '').split(/\s+/).filter(Boolean).length
  return Math.max(2, Math.round(words / 220))
}

function ReadStateIndicator({ isRead }: { isRead?: boolean | number }) {
  if (isRead) {
    return (
      <span
        title="Marked as read"
        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 shrink-0"
      >
        <CheckCircle2 className="w-2.5 h-2.5" />
        Read
      </span>
    )
  }
  return (
    <span
      title="Unread"
      aria-label="Unread"
      className="w-2 h-2 rounded-full bg-indigo-500 shrink-0 inline-block"
    />
  )
}

function AuthorLabByline({
  authors,
  seniorAuthor,
  seniorRole,
  affiliation,
  isTracked,
  compact = false,
}: {
  authors?: string
  seniorAuthor?: string
  seniorRole?: string
  affiliation?: string
  isTracked?: boolean
  compact?: boolean
}) {
  const rawAuth = (authors || '').trim()
  const parts = rawAuth
    ? rawAuth
        .split(/[,;]/)
        .map((s) => s.trim())
        .filter((s) => s && s !== '…' && s !== '...' && !/^et\s+al\.?$/i.test(s))
    : []
  const hasEtAl = /\bet\s+al\.?\s*$/i.test(rawAuth)
  const senior = (seniorAuthor || (!hasEtAl && parts.length > 0 ? parts[parts.length - 1] : '')).trim()
  const role = seniorRole || (senior ? 'last' : '')
  const affil = (affiliation || '').trim()

  if (!senior && !affil && parts.length === 0) return null

  const roleTooltip =
    role === 'corresponding'
      ? 'Corresponding author(s) verified via OpenAlex'
      : 'Last author (senior/PI by convention; corresponding author not explicitly tagged)'

  const piClass = isTracked ? 'text-indigo-700 font-semibold' : 'text-stone-700 font-medium'

  if (compact) {
    if (!senior && !affil) return null
    return (
      <span className="inline-flex items-center gap-1 text-[11px] text-stone-500" title={roleTooltip}>
        <span>·</span>
        {senior && (
          <span className={piClass}>
            {role === 'corresponding' ? `Corr: ${senior}` : `… ${senior}`}
          </span>
        )}
        {affil && <span className="text-stone-400">({affil})</span>}
      </span>
    )
  }

  // Full crisp card byline (1-author, 2-author, or multi-author with first + Corr/Last + affiliation)
  if (!hasEtAl && parts.length === 1) {
    return (
      <div className="text-xs text-stone-500 mt-1 flex flex-wrap items-center gap-1.5">
        <span className={piClass}>{parts[0]}</span>
        {affil && <span className="text-stone-400">· {affil}</span>}
      </div>
    )
  }

  if (!hasEtAl && parts.length === 2) {
    return (
      <div className="text-xs text-stone-500 mt-1 flex flex-wrap items-center gap-1.5" title={roleTooltip}>
        <span>
          {parts[0]} &amp; <span className={piClass}>{parts[1]}</span>
        </span>
        {affil && <span className="text-stone-400">· {affil}</span>}
      </div>
    )
  }

  const firstAuthor = parts[0] || ''
  const firstShort = firstAuthor ? `${firstAuthor.split(/\s+/).slice(-1)[0]} et al.` : ''

  return (
    <div className="text-xs text-stone-500 mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
      {firstShort && <span className="text-stone-500">{firstShort}</span>}
      {senior && (
        <span title={roleTooltip} className="inline-flex items-center gap-1">
          {firstShort && <span className="text-stone-300">·</span>}
          <span className="text-stone-400">{role === 'corresponding' ? 'Corr:' : 'Last:'}</span>
          <span className={piClass}>{senior}</span>
        </span>
      )}
      {affil && (
        <span className="text-stone-400">
          {senior || firstShort ? `(${affil})` : affil}
        </span>
      )}
    </div>
  )
}

function TriageButtons({
  item,
  onPatch,
  compact = false,
}: {
  item: DigestItem
  onPatch: (slug: string, body: Record<string, any>) => void
  compact?: boolean
}) {
  if (!item.paper_id) return null
  const pad = compact ? 'p-1' : 'p-1.5'
  const ico = compact ? 'w-3.5 h-3.5' : 'w-4 h-4'
  return (
    <div className="flex items-center gap-1 shrink-0">
      <button
        onClick={(e) => {
          e.stopPropagation()
          onPatch(item.paper_slug, { is_read: !item.paper_read })
        }}
        title={item.paper_read ? 'Marked Read (click to mark unread)' : 'Mark Read'}
        className={`${pad} rounded-md border transition ${
          item.paper_read
            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
            : 'border-stone-200 text-stone-400 hover:text-stone-700 hover:bg-stone-50'
        }`}
      >
        <CheckCircle2 className={ico} />
      </button>
      <button
        onClick={(e) => {
          e.stopPropagation()
          onPatch(item.paper_slug, { is_starred: !item.paper_starred })
        }}
        title="Star / Favorite"
        className={`${pad} rounded-md border transition ${
          item.paper_starred
            ? 'bg-amber-50 text-amber-600 border-amber-200'
            : 'border-stone-200 text-stone-400 hover:text-amber-600 hover:bg-amber-50/40'
        }`}
      >
        <Star className={`${ico} ${item.paper_starred ? 'fill-amber-400' : ''}`} />
      </button>
      <button
        onClick={(e) => {
          e.stopPropagation()
          onPatch(item.paper_slug, {
            deep_read_status:
              item.deep_read_status === 'pending' || item.deep_read_status === 'deferred'
                ? 'none'
                : 'pending',
          })
        }}
        disabled={item.deep_read_status === 'complete'}
        title={
          item.deep_read_status === 'complete'
            ? 'Deep-Read Complete'
            : item.deep_read_status === 'deferred'
              ? 'Deferred Deep-Read (click to cancel)'
              : item.deep_read_status === 'pending'
                ? 'Queued for Deep-Read (click to cancel)'
                : 'Queue for Deep-Read'
        }
        className={`${pad} rounded-md border transition ${
          item.deep_read_status === 'complete'
            ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
            : item.deep_read_status === 'pending'
              ? 'bg-sky-50 text-sky-700 border-sky-200'
              : item.deep_read_status === 'deferred'
                ? 'bg-amber-50 text-amber-700 border-amber-300'
                : 'border-stone-200 text-stone-400 hover:text-indigo-700 hover:bg-indigo-50/40'
        }`}
      >
        <BookOpen className={ico} />
      </button>
      <button
        onClick={(e) => {
          e.stopPropagation()
          onPatch(item.paper_slug, { user_feedback: item.user_feedback === -1 ? 0 : -1 })
        }}
        title="Not Relevant"
        className={`${pad} rounded-md border transition ${
          item.user_feedback === -1
            ? 'bg-rose-50 text-rose-600 border-rose-200'
            : 'border-stone-200 text-stone-400 hover:text-rose-600 hover:bg-rose-50/40'
        }`}
      >
        <ThumbsDown className={ico} />
      </button>
    </div>
  )
}

export const DigestView: React.FC<Props> = ({
  onOpenPaper,
  onOpenConcept,
  onOpenProposal,
  onStatsChange,
  refreshTick,
}) => {
  const [digests, setDigests] = useState<DigestSummary[]>([])
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null)
  const [detail, setDetail] = useState<DigestDetail | null>(null)
  const [filterMode, setFilterMode] = useState<FilterMode>('all')
  const [topicFilter, setTopicFilter] = useState<string>('all')
  const [density, setDensity] = useState<DensityMode>('editorial')
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())
  const [showDiagnostics, setShowDiagnostics] = useState(false)
  const [rawMode, setRawMode] = useState(false)
  const [activeSec, setActiveSec] = useState<string>('')
  const mainRef = useRef<HTMLElement | null>(null)

  const loadList = async () => {
    const res = await api.digests()
    setDigests(res.items)
    if (!selectedSlug && res.items.length > 0) {
      setSelectedSlug(res.items[0].slug)
    }
  }

  useEffect(() => {
    loadList()
  }, [])

  const loadDetail = async (slug: string) => {
    const d = await api.digest(slug)
    setDetail(d)
    setTopicFilter('all')
    setExpandedIds(new Set())
    setShowDiagnostics(false)
    setRawMode(false)
  }

  useEffect(() => {
    if (selectedSlug) loadDetail(selectedSlug)
  }, [selectedSlug])

  // Silently re-sync current digest whenever a paper is mutated in PaperModal
  const lastRefreshTick = useRef(refreshTick ?? 0)
  useEffect(() => {
    if (refreshTick === undefined || refreshTick === lastRefreshTick.current) return
    lastRefreshTick.current = refreshTick
    if (!selectedSlug) return
    let cancelled = false
    api
      .digest(selectedSlug)
      .then((d) => {
        if (!cancelled) setDetail(d)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [refreshTick, selectedSlug])

  const toggleDigestRead = async () => {
    if (!detail) return
    await api.updateDigest(detail.slug, !detail.is_read)
    await loadDetail(detail.slug)
    await loadList()
    onStatsChange()
  }

  const quickPatchPaper = async (slug: string, body: Record<string, any>) => {
    await api.updatePaper(slug, body)
    if (selectedSlug) {
      const d = await api.digest(selectedSlug)
      setDetail(d)
    }
    onStatsChange()
  }

  const toggleExpand = (id: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const isV2 = (detail?.schema_version || 1) >= 2

  // Compute topic pills for v2 digests
  const topicPills = useMemo(() => {
    if (!detail || !isV2) return []
    const map = new Map<string, { slug: string; name: string; color: string; count: number }>()
    for (const it of detail.items) {
      const info = it.topic_info
      const slug = info?.slug || it.topic_slug || 'other'
      const name = info?.name || (slug === 'other' ? 'General' : slug)
      const color = info?.color || '#64748b'
      const cur = map.get(slug)
      if (cur) cur.count += 1
      else map.set(slug, { slug, name, color, count: 1 })
    }
    return Array.from(map.values()).sort((a, b) => b.count - a.count)
  }, [detail, isV2])

  const filteredItems = useMemo(() => {
    if (!detail) return []
    return detail.items.filter((it) => {
      if (filterMode === 'starred' && !(it.is_starred || it.tier === 'lead' || it.paper_starred)) return false
      if (filterMode === 'unread' && it.paper_read) return false
      if (topicFilter !== 'all') {
        const slug = it.topic_info?.slug || it.topic_slug || 'other'
        if (slug !== topicFilter) return false
      }
      return true
    })
  }, [detail, filterMode, topicFilter])

  const v2Tiers = useMemo(() => {
    const lead = filteredItems.filter((it) => it.tier === 'lead')
    const notable = filteredItems.filter((it) => it.tier === 'notable' || (!it.tier && !it.is_starred))
    const radar = filteredItems.filter((it) => it.tier === 'radar')
    return { lead, notable, radar }
  }, [filteredItems])

  const legacySections = useMemo(() => {
    const map = new Map<string, DigestItem[]>()
    for (const it of filteredItems) {
      const key = it.section_name || 'Papers'
      if (!map.has(key)) map.set(key, [])
      map.get(key)!.push(it)
    }
    return Array.from(map.entries())
  }, [filteredItems])

  const readMin = detail ? estimateReadMinutes(detail) : 0
  const leadCount = detail ? detail.items.filter((x) => x.tier === 'lead').length : 0
  const notableCount = detail ? detail.items.filter((x) => x.tier === 'notable').length : 0
  const radarCount = detail ? detail.items.filter((x) => x.tier === 'radar').length : 0
  const unreadCount = detail ? detail.items.filter((x) => !x.paper_read).length : 0
  const readCount = detail ? detail.items.length - unreadCount : 0

  const activeEmerging = useMemo(
    () => (detail?.emerging_links || []).filter((el) => el.status !== 'rejected'),
    [detail],
  )

  const navSections = useMemo(() => {
    if (!detail) return []
    const secs: { id: string; label: string; count?: number; dot?: string }[] = []
    if (isV2) {
      if (detail.big_picture && detail.big_picture.length > 0 && filterMode === 'all' && topicFilter === 'all') {
        secs.push({ id: 'sec-big-picture', label: 'Big Picture' })
      }
      if (detail.spotlights && detail.spotlights.length > 0 && filterMode === 'all' && topicFilter === 'all') {
        secs.push({ id: 'sec-spotlights', label: 'Top Picks', count: detail.spotlights.length })
      }
      if (v2Tiers.lead.length > 0) {
        secs.push({ id: 'sec-lead', label: 'Lead', count: v2Tiers.lead.length, dot: '#f59e0b' })
      }
      if (v2Tiers.notable.length > 0) {
        secs.push({ id: 'sec-notable', label: 'Notable', count: v2Tiers.notable.length, dot: '#6366f1' })
      }
      if (v2Tiers.radar.length > 0) {
        secs.push({ id: 'sec-radar', label: 'Radar', count: v2Tiers.radar.length, dot: '#a8a29e' })
      }
      if (detail.landscape && detail.landscape.length > 0 && filterMode === 'all' && topicFilter === 'all') {
        secs.push({ id: 'sec-landscape', label: 'Landscape', count: detail.landscape.length })
      }
      if (activeEmerging.length > 0 && filterMode === 'all' && topicFilter === 'all') {
        secs.push({ id: 'sec-emerging', label: 'Emerging', count: activeEmerging.length, dot: '#0d9488' })
      }
    } else if (!rawMode && detail.items.length > 0) {
      if (detail.read_first_md) secs.push({ id: 'sec-legacy-top', label: 'Read First' })
      if (detail.run_character_md) secs.push({ id: 'sec-legacy-char', label: 'Synthesis' })
      legacySections.forEach(([name, items], idx) => {
        const short = name.replace(/^[^\w]+/, '').split('—')[0].trim().slice(0, 18)
        secs.push({ id: `sec-legacy-${idx}`, label: short || `Section ${idx + 1}`, count: items.length })
      })
      if (detail.part_b_md) secs.push({ id: 'sec-legacy-partb', label: 'Landscape' })
    }
    if (detail.counts_line || detail.cross_run_md) {
      secs.push({ id: 'sec-diagnostics', label: 'Diagnostics' })
    }
    return secs
  }, [detail, isV2, filterMode, topicFilter, v2Tiers, activeEmerging, legacySections, rawMode])

  useEffect(() => {
    const el = mainRef.current
    if (!el || navSections.length === 0) return
    setActiveSec(navSections[0].id)
    const onScroll = () => {
      const topOffset = el.getBoundingClientRect().top + 135
      let current = navSections[0].id
      for (const s of navSections) {
        const target = document.getElementById(s.id)
        if (target && target.getBoundingClientRect().top <= topOffset) {
          current = s.id
        }
      }
      setActiveSec(current)
    }
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [navSections, selectedSlug])

  const jumpToSection = (id: string) => {
    if (id === 'sec-diagnostics') setShowDiagnostics(true)
    const target = document.getElementById(id)
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' })
      setActiveSec(id)
    }
  }

  return (
    <div className="flex h-full overflow-hidden">
      {/* Digest Date Rail */}
      <aside className="w-64 shrink-0 border-r border-stone-200 bg-white overflow-y-auto">
        <div className="p-3 border-b border-stone-200 sticky top-0 bg-white z-10">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
            Digests ({digests.length})
          </h2>
        </div>
        <div className="divide-y divide-stone-100">
          {digests.map((d) => {
            const active = d.slug === selectedSlug
            const v2Badge = (d.schema_version || 1) >= 2
            return (
              <button
                key={d.slug}
                onClick={() => setSelectedSlug(d.slug)}
                className={`w-full text-left px-3.5 py-2.5 transition flex items-start justify-between gap-2 ${
                  active ? 'bg-indigo-50/80 border-r-2 border-indigo-600' : 'hover:bg-stone-50'
                }`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    {!d.is_read && <span className="w-2 h-2 rounded-full bg-indigo-500 shrink-0" />}
                    <span className={`text-sm font-medium truncate ${active ? 'text-indigo-900' : 'text-stone-800'}`}>
                      {d.date || d.slug}
                    </span>
                    {v2Badge && (
                      <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-700 text-[9px] font-semibold uppercase tracking-wide shrink-0">
                        v2
                      </span>
                    )}
                  </div>
                  {d.slug.includes('preview') ? (
                    <div className="text-[11px] text-indigo-600 font-medium mt-0.5 truncate">
                      Briefing Preview
                    </div>
                  ) : d.covers ? (
                    <div className="text-[11px] text-stone-400 mt-0.5 truncate">{d.covers}</div>
                  ) : null}
                </div>
                <span className="text-xs text-stone-400 font-mono shrink-0">{d.paper_count}</span>
              </button>
            )
          })}
        </div>
      </aside>

      {/* Main Digest Reading Canvas */}
      <main ref={mainRef} className="flex-1 overflow-y-auto bg-stone-50">
        {!detail ? (
          <div className="text-sm text-stone-400 py-12 px-8">Select a digest to read...</div>
        ) : (
          <>
            {/* Sticky Editorial Toolbar + Section Jump Bar */}
            <div className="sticky top-0 z-10 bg-white/95 backdrop-blur border-b border-stone-200 px-6">
              <div className="max-w-3xl mx-auto py-2.5 flex flex-wrap items-center justify-between gap-3">
                {/* Left: Filter Pills */}
                <div className="flex items-center gap-1.5">
                  {(
                    [
                      ['all', `All (${detail.items.length})`],
                      ['starred', isV2 ? `⭐ Lead (${leadCount})` : `⭐ Highlights`],
                      ['unread', `Unread (${unreadCount})`],
                    ] as [FilterMode, string][]
                  ).map(([mode, label]) => (
                    <button
                      key={mode}
                      onClick={() => setFilterMode(mode)}
                      className={`px-2.5 py-1 rounded-full text-xs font-medium transition ${
                        filterMode === mode
                          ? 'bg-stone-900 text-white'
                          : 'bg-stone-100 text-stone-600 hover:bg-stone-200'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {/* Right: Density + Read Toggle */}
                <div className="flex items-center gap-2">
                  <div className="inline-flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-xs">
                    <button
                      onClick={() => setDensity('editorial')}
                      className={`px-2.5 py-1 rounded-md font-medium transition ${
                        density === 'editorial'
                          ? 'bg-white text-stone-900 shadow-sm'
                          : 'text-stone-500 hover:text-stone-800'
                      }`}
                    >
                      Editorial
                    </button>
                    <button
                      onClick={() => setDensity('skim')}
                      className={`px-2.5 py-1 rounded-md font-medium transition ${
                        density === 'skim'
                          ? 'bg-white text-stone-900 shadow-sm'
                          : 'text-stone-500 hover:text-stone-800'
                      }`}
                    >
                      Skim
                    </button>
                  </div>
                  {!isV2 && detail.body_md && (
                    <button
                      onClick={() => setRawMode(!rawMode)}
                      className="px-2.5 py-1 rounded-lg text-xs border border-stone-200 text-stone-600 hover:bg-stone-100"
                    >
                      {rawMode ? 'Cards' : 'Raw MD'}
                    </button>
                  )}
                  <button
                    onClick={toggleDigestRead}
                    className={`px-3 py-1 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition ${
                      detail.is_read
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        : 'bg-indigo-600 text-white border-indigo-600 hover:bg-indigo-700'
                    }`}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {detail.is_read ? 'Read' : 'Mark Read'}
                  </button>
                </div>
              </div>

              {/* Section Jump Bar */}
              {navSections.length > 1 && (
                <nav
                  aria-label="Jump to digest section"
                  className="max-w-3xl mx-auto border-t border-stone-100 py-1.5 flex items-center gap-1 overflow-x-auto no-scrollbar"
                >
                  {navSections.map((s) => {
                    const isActive = activeSec === s.id
                    return (
                      <button
                        key={s.id}
                        onClick={() => jumpToSection(s.id)}
                        className={`px-2.5 py-1 rounded-md text-[11px] font-medium whitespace-nowrap inline-flex items-center gap-1.5 transition shrink-0 ${
                          isActive
                            ? 'bg-indigo-50 text-indigo-700'
                            : 'text-stone-500 hover:text-stone-900 hover:bg-stone-100'
                        }`}
                      >
                        {s.dot && (
                          <span
                            className="w-1.5 h-1.5 rounded-full shrink-0"
                            style={{ backgroundColor: s.dot }}
                          />
                        )}
                        <span>{s.label}</span>
                        {s.count !== undefined && (
                          <span className={`font-mono text-[10px] ${isActive ? 'text-indigo-500' : 'text-stone-400'}`}>
                            {s.count}
                          </span>
                        )}
                      </button>
                    )
                  })}
                </nav>
              )}
            </div>

            {/* Calm Centered Editorial Column */}
            <article className="max-w-3xl mx-auto px-6 py-8 pb-24 space-y-8">
              {/* Header */}
              <header className="border-b border-stone-200 pb-6">
                <div className="flex flex-wrap items-center gap-2 text-xs text-stone-500 mb-2">
                  {isV2 ? (
                    <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-semibold border border-indigo-200/70">
                      Briefing v2
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full bg-stone-200/70 text-stone-600 font-medium">
                      Legacy Archive
                    </span>
                  )}
                  {detail.covers && (
                    <>
                      <span>·</span>
                      <span>{detail.covers}</span>
                    </>
                  )}
                  <span>·</span>
                  <span>~{readMin} min read</span>
                  {isV2 && (
                    <>
                      <span>·</span>
                      <span className="text-stone-600 font-medium">
                        {leadCount} Lead · {notableCount} Notable · {radarCount} Radar
                      </span>
                    </>
                  )}
                  {detail.items.length > 0 && (
                    <>
                      <span>·</span>
                      <span
                        className={
                          readCount === detail.items.length
                            ? 'text-emerald-700 font-medium'
                            : 'text-stone-500'
                        }
                      >
                        {readCount}/{detail.items.length} read
                      </span>
                    </>
                  )}
                </div>
                <h1 className="text-3xl font-serif font-semibold text-stone-900 tracking-tight leading-tight">
                  {detail.title}
                </h1>

                {/* Topic Filter Pills for v2 */}
                {isV2 && topicPills.length > 1 && (
                  <div className="flex flex-wrap items-center gap-1.5 mt-4">
                    <button
                      onClick={() => setTopicFilter('all')}
                      className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition ${
                        topicFilter === 'all'
                          ? 'bg-indigo-50 border-indigo-300 text-indigo-800'
                          : 'bg-white border-stone-200 text-stone-600 hover:bg-stone-100'
                      }`}
                    >
                      All Topics
                    </button>
                    {topicPills.map((tp) => (
                      <button
                        key={tp.slug}
                        onClick={() => setTopicFilter(topicFilter === tp.slug ? 'all' : tp.slug)}
                        className={`px-2.5 py-1 rounded-full text-[11px] font-medium border inline-flex items-center gap-1.5 transition ${
                          topicFilter === tp.slug
                            ? 'bg-stone-900 border-stone-900 text-white'
                            : 'bg-white border-stone-200 text-stone-600 hover:bg-stone-100'
                        }`}
                      >
                        <span
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ backgroundColor: tp.color }}
                        />
                        <span>{tp.name}</span>
                        <span className="opacity-60">{tp.count}</span>
                      </button>
                    ))}
                  </div>
                )}
              </header>

              {/* ================= V2 STRUCTURED BRIEFING ================= */}
              {isV2 ? (
                <>
                  {/* 1. The Big Picture */}
                  {detail.big_picture && detail.big_picture.length > 0 && filterMode === 'all' && topicFilter === 'all' && (
                    <section id="sec-big-picture" className="scroll-mt-28 bg-white border border-stone-200/90 rounded-2xl p-6 shadow-sm space-y-4">
                      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-700">
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>The Big Picture</span>
                      </div>
                      <div className="space-y-4">
                        {detail.big_picture.map((bp, i) => (
                          <div key={i} className={i > 0 ? 'pt-3 border-t border-stone-100' : ''}>
                            <h3 className="text-base font-serif font-semibold text-stone-900 mb-1">
                              {bp.theme.replace(/`/g, '')}
                            </h3>
                            <p className="text-[15px] text-stone-700 leading-relaxed">
                              {bp.body.replace(/`/g, '')}
                            </p>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 2. Two-Track Top Picks (Peer-Reviewed vs. Preprints) */}
                  {detail.spotlights && detail.spotlights.length > 0 && filterMode === 'all' && topicFilter === 'all' && (() => {
                    const peerReviewed = detail.spotlights.filter(
                      (sp) => sp.track === 'peer_reviewed' || sp.source_type === 'peer_reviewed',
                    )
                    const preprints = detail.spotlights.filter(
                      (sp) => sp.track !== 'peer_reviewed' && sp.source_type !== 'peer_reviewed',
                    )
                    const renderSpotlightCard = (sp: typeof detail.spotlights[number], idx: number, isPeer: boolean) => {
                      const isRead = Boolean(sp.paper_read)
                      return (
                        <div
                          key={`${sp.paper_slug}-${idx}`}
                          onClick={() => onOpenPaper(sp.paper_slug)}
                          className={`cursor-pointer rounded-xl p-4 transition flex items-start gap-3.5 group border ${
                            isRead
                              ? 'opacity-60 hover:opacity-90 bg-white border-stone-200/80'
                              : isPeer
                                ? 'bg-emerald-50/40 hover:bg-emerald-50/80 border-emerald-200/80 border-l-4 border-l-emerald-500'
                                : 'bg-amber-50/45 hover:bg-amber-50/85 border-amber-200/80 border-l-4 border-l-amber-500'
                          }`}
                        >
                          <span
                            className={`w-6 h-6 rounded-full font-serif font-bold text-xs flex items-center justify-center shrink-0 mt-0.5 ${
                              isRead
                                ? 'bg-stone-100 text-stone-400'
                                : isPeer
                                  ? 'bg-emerald-600/15 text-emerald-800'
                                  : 'bg-amber-500/15 text-amber-800'
                            }`}
                          >
                            {idx + 1}
                          </span>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5 text-xs text-stone-500 mb-1">
                              <ReadStateIndicator isRead={isRead} />
                              <span
                                className={`font-semibold group-hover:text-indigo-700 transition ${
                                  isRead ? 'text-stone-500' : 'text-stone-900'
                                }`}
                              >
                                {sp.label}
                              </span>
                              <SourceTypeBadge
                                sourceType={sp.source_type || (isPeer ? 'peer_reviewed' : 'preprint')}
                                venueTier={sp.venue_tier}
                              />
                              {sp.venue && <span className="text-stone-600">{sp.venue}</span>}
                              <ConfidenceBadge confidence={sp.confidence} reason={sp.confidence_reason} />
                              <AuthorLabByline
                                authors={sp.authors}
                                seniorAuthor={sp.senior_author}
                                seniorRole={sp.senior_author_role}
                                affiliation={sp.affiliation}
                                isTracked={sp.is_tracked_pi}
                                compact
                              />
                            </div>
                            <p
                              className={`text-sm font-medium leading-snug ${
                                isRead ? 'text-stone-500' : 'text-stone-900'
                              }`}
                            >
                              {sp.finding}
                            </p>
                            <p className="text-xs text-stone-600 mt-1 leading-relaxed">
                              <span className={`font-semibold ${isPeer ? 'text-emerald-900' : 'text-amber-900'}`}>
                                Takeaway:
                              </span>{' '}
                              {sp.takeaway}
                            </p>
                          </div>
                          <ArrowRight className="w-4 h-4 text-stone-400 group-hover:text-indigo-600 shrink-0 mt-1 transition" />
                        </div>
                      )
                    }
                    return (
                      <section id="sec-spotlights" className="scroll-mt-28 space-y-4">
                        <div className="flex items-center justify-between">
                          <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                            Top Picks — Separated by Evidence Track
                          </h2>
                          <span className="text-[11px] text-stone-400">
                            Hover or click any confidence pill for screening notes
                          </span>
                        </div>
                        {peerReviewed.length > 0 && (
                          <div className="space-y-2">
                            <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-emerald-800">
                              <span className="w-2 h-2 rounded-full bg-emerald-600" />
                              Peer-Reviewed Picks ({peerReviewed.length})
                            </div>
                            <div className="grid grid-cols-1 gap-2.5">
                              {peerReviewed.map((sp, i) => renderSpotlightCard(sp, i, true))}
                            </div>
                          </div>
                        )}
                        {preprints.length > 0 && (
                          <div className="space-y-2">
                            <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-amber-800">
                              <span className="w-2 h-2 rounded-full bg-amber-500" />
                              Preprints to Watch ({preprints.length})
                            </div>
                            <div className="grid grid-cols-1 gap-2.5">
                              {preprints.map((sp, i) => renderSpotlightCard(sp, i, false))}
                            </div>
                          </div>
                        )}
                      </section>
                    )
                  })()}

                  {/* 3. Tier 1 — Lead Papers */}
                  {v2Tiers.lead.length > 0 && (
                    <section id="sec-lead" className="scroll-mt-28 space-y-4">
                      <div className="flex items-center justify-between border-b border-stone-200 pb-2">
                        <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-800 flex items-center gap-2">
                          <span className="w-2 h-2 rounded-full bg-amber-500" />
                          Lead Papers ({v2Tiers.lead.length})
                        </h2>
                        <span className="text-xs text-stone-400">Highest impact & evidence</span>
                      </div>

                      {v2Tiers.lead.map((it) => {
                        const isSkimCollapsed = density === 'skim' && !expandedIds.has(it.id)
                        const isRead = Boolean(it.paper_read)
                        return (
                          <div
                            key={it.id}
                            className={`bg-white border rounded-2xl transition shadow-sm ${
                              isRead
                                ? 'border-stone-200/70 opacity-60 hover:opacity-90'
                                : 'border-stone-200 border-l-4 border-l-indigo-500 hover:border-indigo-300'
                            } ${isSkimCollapsed ? 'p-4' : 'p-6'}`}
                          >
                            {/* Meta bar */}
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-1.5 text-xs mb-1.5">
                                  <ReadStateIndicator isRead={isRead} />
                                  <span className="font-mono text-stone-400">#{it.item_number}</span>
                                  {it.topic_info && (
                                    <span
                                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-stone-100 text-stone-700"
                                    >
                                      <span
                                        className="w-1.5 h-1.5 rounded-full"
                                        style={{ backgroundColor: it.topic_info.color }}
                                      />
                                      {it.topic_info.name}
                                    </span>
                                  )}
                                  <SourceTypeBadge sourceType={it.source_type} venueTier={it.venue_tier} />
                                  {it.venue && <span className="text-stone-600 font-medium">{it.venue}</span>}
                                  <ConfidenceBadge confidence={it.confidence} reason={it.confidence_reason} />
                                  {it.has_code ? (
                                    <span className="inline-flex items-center gap-0.5 text-emerald-700 text-[11px]">
                                      <Code2 className="w-3 h-3" /> code
                                    </span>
                                  ) : null}
                                  {it.pdf_path && (
                                    <span className="inline-flex items-center gap-0.5 text-rose-600 text-[11px]">
                                      <FileText className="w-3 h-3" /> PDF
                                    </span>
                                  )}
                                </div>

                                <button
                                  onClick={() => onOpenPaper(it.paper_slug)}
                                  className={`text-left text-xl font-serif font-semibold hover:text-indigo-700 leading-snug transition ${
                                    isRead ? 'text-stone-500' : 'text-stone-900'
                                  }`}
                                >
                                  {it.headline || it.paper_title}
                                </button>
                                {it.paper_title && it.headline !== it.paper_title && (
                                  <div className="text-xs text-stone-400 mt-0.5 leading-snug">
                                    {it.paper_title}
                                  </div>
                                )}
                                <AuthorLabByline
                                  authors={it.authors}
                                  seniorAuthor={it.senior_author}
                                  seniorRole={it.senior_author_role}
                                  affiliation={it.affiliation}
                                  isTracked={it.is_tracked_pi}
                                />
                              </div>
                              <TriageButtons item={it} onPatch={quickPatchPaper} />
                            </div>

                            {isSkimCollapsed ? (
                              <div className="mt-2 flex items-center justify-between gap-3">
                                <p className="text-sm text-stone-600 line-clamp-1">{it.tldr}</p>
                                <button
                                  onClick={() => toggleExpand(it.id)}
                                  className="text-xs text-indigo-600 hover:underline shrink-0"
                                >
                                  Expand
                                </button>
                              </div>
                            ) : (
                              <div className="mt-4 space-y-4">
                                {it.tldr && (
                                  <p className="text-[15px] text-stone-700 leading-relaxed">{it.tldr}</p>
                                )}

                                {it.key_findings && it.key_findings.length > 0 && (
                                  <ul className="space-y-2 border-l-2 border-indigo-100 pl-4">
                                    {it.key_findings.map((f, idx) => (
                                      <li key={idx} className="text-sm text-stone-700 leading-relaxed">
                                        <span className="font-semibold text-stone-900">{f.label}:</span>{' '}
                                        {f.detail}
                                      </li>
                                    ))}
                                  </ul>
                                )}

                                {it.limitation && (
                                  <div className="flex items-start gap-2 text-xs text-stone-600 bg-stone-50 rounded-lg px-3 py-2 border border-stone-200/70">
                                    <AlertCircle className="w-3.5 h-3.5 text-stone-400 shrink-0 mt-0.5" />
                                    <span>
                                      <span className="font-semibold text-stone-700">Caveat:</span> {it.limitation}
                                    </span>
                                  </div>
                                )}

                                {it.lemma && (
                                  <div className="bg-indigo-50/50 border-l-4 border-indigo-400 rounded-r-lg px-3.5 py-2.5 text-sm text-indigo-950 italic font-serif">
                                    <span className="not-italic font-sans text-[10px] font-semibold uppercase tracking-wider text-indigo-700 block mb-0.5">
                                      Transferable Principle
                                    </span>
                                    {it.lemma}
                                  </div>
                                )}

                                {it.plan_connection && (
                                  <div className="flex items-start gap-2 text-xs text-teal-900 bg-teal-50/60 border border-teal-200/70 rounded-lg px-3 py-2">
                                    <Layers className="w-3.5 h-3.5 text-teal-600 shrink-0 mt-0.5" />
                                    <span>
                                      <span className="font-semibold">
                                        {it.plan_info?.name || 'Plan connection'}:
                                      </span>{' '}
                                      {it.plan_connection}
                                    </span>
                                  </div>
                                )}

                                {density === 'skim' && (
                                  <button
                                    onClick={() => toggleExpand(it.id)}
                                    className="text-xs text-stone-400 hover:text-stone-700"
                                  >
                                    Collapse
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </section>
                  )}

                  {/* 4. Tier 2 — Notable Papers (Compact Cards) */}
                  {v2Tiers.notable.length > 0 && (
                    <section id="sec-notable" className="scroll-mt-28 space-y-3">
                      <div className="flex items-center justify-between border-b border-stone-200 pb-2">
                        <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-800 flex items-center gap-2">
                          <span className="w-2 h-2 rounded-full bg-indigo-500" />
                          Notable Papers ({v2Tiers.notable.length})
                        </h2>
                        <span className="text-xs text-stone-400">Worth knowing — 20-second reads</span>
                      </div>

                      <div className="space-y-2.5">
                        {v2Tiers.notable.map((it) => {
                          const expanded = expandedIds.has(it.id)
                          const isRead = Boolean(it.paper_read)
                          const hasExtra = (it.key_findings && it.key_findings.length > 0) || Boolean(it.lemma) || Boolean(it.plan_connection)
                          return (
                            <div
                              key={it.id}
                              className={`bg-white border rounded-xl p-4 transition ${
                                isRead
                                  ? 'border-stone-200/70 opacity-60 hover:opacity-90'
                                  : 'border-stone-200 border-l-4 border-l-indigo-500 hover:border-indigo-200'
                              }`}
                            >
                              <div className="flex items-start justify-between gap-3">
                                <div className="min-w-0 flex-1">
                                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-stone-500 mb-1">
                                    <ReadStateIndicator isRead={isRead} />
                                    <span className="font-mono text-stone-400">#{it.item_number}</span>
                                    {it.topic_info && (
                                      <span className="inline-flex items-center gap-1 text-stone-600 font-medium">
                                        <span
                                          className="w-1.5 h-1.5 rounded-full"
                                          style={{ backgroundColor: it.topic_info.color }}
                                        />
                                        {it.topic_info.name}
                                      </span>
                                    )}
                                    <SourceTypeBadge sourceType={it.source_type} venueTier={it.venue_tier} />
                                    {it.venue && <span>· {it.venue}</span>}
                                    <ConfidenceBadge confidence={it.confidence} reason={it.confidence_reason} />
                                  </div>
                                  <button
                                    onClick={() => onOpenPaper(it.paper_slug)}
                                    className={`text-left text-base font-serif font-semibold hover:text-indigo-700 leading-snug ${
                                      isRead ? 'text-stone-500' : 'text-stone-900'
                                    }`}
                                  >
                                    {it.headline || it.paper_title}
                                  </button>
                                  <AuthorLabByline
                                    authors={it.authors}
                                    seniorAuthor={it.senior_author}
                                    seniorRole={it.senior_author_role}
                                    affiliation={it.affiliation}
                                    isTracked={it.is_tracked_pi}
                                  />
                                </div>
                                <TriageButtons item={it} onPatch={quickPatchPaper} compact />
                              </div>

                              {density === 'editorial' || expanded ? (
                                <div className="mt-2 space-y-2">
                                  {it.tldr && (
                                    <p className="text-sm text-stone-600 leading-relaxed">{it.tldr}</p>
                                  )}
                                  {it.limitation && (
                                    <p className="text-xs text-stone-500">
                                      <span className="font-medium text-stone-600">Caveat:</span> {it.limitation}
                                    </p>
                                  )}
                                  {expanded && it.key_findings && it.key_findings.length > 0 && (
                                    <ul className="space-y-1.5 pt-1 border-t border-stone-100">
                                      {it.key_findings.map((f, idx) => (
                                        <li key={idx} className="text-xs text-stone-600 leading-relaxed">
                                          <span className="font-semibold text-stone-800">{f.label}:</span> {f.detail}
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                  {expanded && it.lemma && (
                                    <p className="text-xs italic text-indigo-900 bg-indigo-50/50 rounded px-2.5 py-1.5">
                                      {it.lemma}
                                    </p>
                                  )}
                                  {expanded && it.plan_connection && (
                                    <p className="text-xs text-teal-800 bg-teal-50/50 rounded px-2.5 py-1.5">
                                      <span className="font-semibold">Plan:</span> {it.plan_connection}
                                    </p>
                                  )}
                                  {hasExtra && (
                                    <button
                                      onClick={() => toggleExpand(it.id)}
                                      className="text-xs text-indigo-600 hover:underline font-medium"
                                    >
                                      {expanded ? 'Show less' : 'Show details'}
                                    </button>
                                  )}
                                </div>
                              ) : (
                                <div className="mt-1 flex items-center justify-between gap-2">
                                  <p className="text-xs text-stone-500 line-clamp-1">{it.tldr}</p>
                                  <button
                                    onClick={() => toggleExpand(it.id)}
                                    className="text-[11px] text-indigo-600 hover:underline shrink-0"
                                  >
                                    More
                                  </button>
                                </div>
                              )}
                            </div>
                          )
                        })}
                      </div>
                    </section>
                  )}

                  {/* 5. Tier 3 — Also on the Radar (1-Line Scannable List) */}
                  {v2Tiers.radar.length > 0 && (
                    <section id="sec-radar" className="scroll-mt-28 space-y-3">
                      <div className="flex items-center justify-between border-b border-stone-200 pb-2">
                        <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-800 flex items-center gap-2">
                          <span className="w-2 h-2 rounded-full bg-stone-400" />
                          Also on the Radar ({v2Tiers.radar.length})
                        </h2>
                        <span className="text-xs text-stone-400">One-liners — click any title for full card</span>
                      </div>

                      <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100">
                        {v2Tiers.radar.map((it) => {
                          const isRead = Boolean(it.paper_read)
                          return (
                            <div
                              key={it.id}
                              className={`px-4 py-3 flex items-start justify-between gap-3 hover:bg-stone-50/80 transition ${
                                isRead ? 'opacity-55 hover:opacity-90' : ''
                              }`}
                            >
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                                  <ReadStateIndicator isRead={isRead} />
                                  <span className="font-mono text-[11px] text-stone-400">#{it.item_number}</span>
                                  {it.topic_info && (
                                    <span
                                      className="w-2 h-2 rounded-full inline-block shrink-0"
                                      style={{ backgroundColor: it.topic_info.color }}
                                      title={it.topic_info.name}
                                    />
                                  )}
                                  <button
                                    onClick={() => onOpenPaper(it.paper_slug)}
                                    className={`text-sm font-semibold hover:text-indigo-700 text-left ${
                                      isRead ? 'text-stone-500' : 'text-stone-900'
                                    }`}
                                  >
                                    {it.headline || it.paper_title}
                                  </button>
                                  <SourceTypeBadge sourceType={it.source_type} venueTier={it.venue_tier} />
                                  {it.venue && (
                                    <span className="text-[11px] text-stone-400">{it.venue}</span>
                                  )}
                                  <ConfidenceBadge confidence={it.confidence} reason={it.confidence_reason} />
                                  <AuthorLabByline
                                    authors={it.authors}
                                    seniorAuthor={it.senior_author}
                                    seniorRole={it.senior_author_role}
                                    affiliation={it.affiliation}
                                    isTracked={it.is_tracked_pi}
                                    compact
                                  />
                                </div>
                                {it.tldr && (
                                  <p className="text-xs text-stone-600 mt-1 leading-relaxed">{it.tldr}</p>
                                )}
                              </div>
                              <TriageButtons item={it} onPatch={quickPatchPaper} compact />
                            </div>
                          )
                        })}
                      </div>
                    </section>
                  )}

                  {/* 6. Broader Landscape (Structured External Cards) */}
                  {detail.landscape && detail.landscape.length > 0 && filterMode === 'all' && topicFilter === 'all' && (
                    <section id="sec-landscape" className="scroll-mt-28 space-y-3">
                      <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-800 flex items-center gap-2 border-b border-stone-200 pb-2">
                        <Globe className="w-4 h-4 text-stone-500" />
                        Broader Landscape ({detail.landscape.length})
                      </h2>
                      <div className="grid grid-cols-1 gap-2.5">
                        {detail.landscape.map((l, i) => (
                          <div
                            key={i}
                            className="bg-white border border-stone-200 rounded-xl p-4 space-y-1.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="px-2 py-0.5 rounded bg-stone-100 text-stone-600 text-[10px] font-semibold uppercase tracking-wide">
                                {l.category}
                              </span>
                              <div className="flex items-center gap-2">
                                {l.paper_slug && (
                                  <button
                                    onClick={() => onOpenPaper(l.paper_slug!)}
                                    className="text-xs text-indigo-600 hover:underline font-medium"
                                  >
                                    Library entry
                                  </button>
                                )}
                                {l.url && (
                                  <a
                                    href={l.url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-xs text-stone-500 hover:text-indigo-700 inline-flex items-center gap-1"
                                  >
                                    Source <ExternalLink className="w-3 h-3" />
                                  </a>
                                )}
                              </div>
                            </div>
                            <div className="text-sm font-semibold text-stone-900">{l.title}</div>
                            <p className="text-xs text-stone-600 leading-relaxed">{l.summary}</p>
                            {l.why_it_matters && (
                              <p className="text-xs text-stone-700 pt-1">
                                <span className="font-semibold text-stone-900">Why it matters:</span>{' '}
                                {l.why_it_matters}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* 7. Emerging Signals (Direct Links to Primer Pages) */}
                  {activeEmerging.length > 0 && filterMode === 'all' && topicFilter === 'all' && (
                    <section id="sec-emerging" className="scroll-mt-28 space-y-3">
                      <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-800 flex items-center gap-2 border-b border-stone-200 pb-2">
                        <Compass className="w-4 h-4 text-teal-600" />
                        Emerging Signals ({activeEmerging.length})
                      </h2>
                      <div className="grid grid-cols-1 gap-2.5">
                        {activeEmerging.map((el, i) => (
                          <div
                            key={i}
                            onClick={() => el.proposal_id && onOpenProposal?.(el.proposal_id)}
                            className={`bg-white border border-stone-200 rounded-xl p-4 flex items-center justify-between gap-4 transition ${
                              el.proposal_id ? 'cursor-pointer hover:border-teal-300 hover:bg-teal-50/20' : ''
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 mb-1">
                                <span
                                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase ${
                                    el.track === 'horizon'
                                      ? 'bg-violet-100 text-violet-800'
                                      : 'bg-teal-100 text-teal-800'
                                  }`}
                                >
                                  {el.track === 'horizon' ? 'Horizon · Outside Scope' : 'Convergence · In Scope'}
                                </span>
                                {el.status && (
                                  <span className="text-[11px] text-stone-400">{el.status}</span>
                                )}
                              </div>
                              <div className="text-sm font-serif font-semibold text-stone-900">
                                {el.title}
                              </div>
                              {el.note && <p className="text-xs text-stone-600 mt-0.5">{el.note}</p>}
                            </div>
                            {el.proposal_id && (
                              <span className="px-3 py-1.5 rounded-lg bg-stone-100 text-stone-700 text-xs font-medium shrink-0 inline-flex items-center gap-1">
                                Read Primer <ArrowRight className="w-3.5 h-3.5" />
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </section>
                  )}
                </>
              ) : rawMode || detail.items.length === 0 ? (
                /* ================= RAW MARKDOWN FALLBACK ================= */
                <div className="bg-white border border-stone-200 rounded-2xl p-6">
                  <MarkdownView
                    content={detail.body_md}
                    onOpenPaper={onOpenPaper}
                    onOpenConcept={onOpenConcept}
                  />
                </div>
              ) : (
                /* ================= LEGACY V1 IMPROVED VIEW ================= */
                <>
                  {detail.read_first_md && (
                    <div id="sec-legacy-top" className="scroll-mt-28 bg-amber-50/60 border border-amber-200 rounded-2xl p-5">
                      <div className="text-xs font-semibold uppercase tracking-wider text-amber-900 mb-2">
                        Read These First
                      </div>
                      <MarkdownView
                        content={cleanLegacyReadFirst(detail.read_first_md)}
                        onOpenPaper={onOpenPaper}
                        onOpenConcept={onOpenConcept}
                      />
                    </div>
                  )}

                  {detail.run_character_md && (
                    <div id="sec-legacy-char" className="scroll-mt-28 bg-white border-l-4 border-indigo-400 rounded-r-2xl p-5 shadow-sm">
                      <div className="text-xs font-semibold uppercase tracking-wider text-indigo-900 mb-1.5">
                        Run Character & Synthesis
                      </div>
                      <MarkdownView
                        content={detail.run_character_md.replace(/^>\s?/gm, '')}
                        onOpenPaper={onOpenPaper}
                        onOpenConcept={onOpenConcept}
                      />
                    </div>
                  )}

                  {legacySections.map(([secName, items], idx) => (
                    <section id={`sec-legacy-${idx}`} key={secName} className="scroll-mt-28 space-y-3">
                      <h2 className="text-base font-semibold text-stone-900 border-b border-stone-200 pb-1.5">
                        {secName} ({items.length})
                      </h2>
                      {items.map((it) => {
                        const collapsed = density === 'skim' && !expandedIds.has(it.id)
                        const isRead = Boolean(it.paper_read)
                        return (
                          <div
                            key={it.id}
                            className={`bg-white border rounded-xl transition ${
                              isRead
                                ? 'border-stone-200/70 opacity-60 hover:opacity-90'
                                : 'border-stone-200 border-l-4 border-l-indigo-500 hover:border-indigo-200'
                            } ${collapsed ? 'p-3.5' : 'p-5 shadow-sm'}`}
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-1.5 text-xs text-stone-500 mb-1">
                                  <ReadStateIndicator isRead={isRead} />
                                  <span className="font-mono font-semibold text-stone-400">
                                    #{it.item_number}
                                  </span>
                                  {it.is_starred ? <span title="Digest highlight">⭐</span> : null}
                                  <SourceTypeBadge sourceType={it.source_type} venueTier={it.venue_tier} />
                                  {it.venue && <span className="font-medium text-stone-700">{it.venue}</span>}
                                  <ConfidenceBadge confidence={it.confidence} reason={it.confidence_reason} />
                                  {it.has_code ? (
                                    <span className="inline-flex items-center gap-0.5 text-emerald-700">
                                      <Code2 className="w-3 h-3" /> code
                                    </span>
                                  ) : null}
                                  {it.pdf_path && (
                                    <span className="inline-flex items-center gap-0.5 text-rose-600">
                                      <FileText className="w-3 h-3" /> PDF
                                    </span>
                                  )}
                                </div>
                                <button
                                  onClick={() => onOpenPaper(it.paper_slug)}
                                  className={`text-left text-base font-serif font-semibold hover:text-indigo-700 leading-snug ${
                                    isRead ? 'text-stone-500' : 'text-stone-900'
                                  }`}
                                >
                                  {it.headline || it.paper_title}
                                </button>
                                {it.paper_title && it.headline !== it.paper_title && (
                                  <div className="text-xs text-stone-400 mt-0.5">{it.paper_title}</div>
                                )}
                                <AuthorLabByline
                                  authors={it.authors}
                                  seniorAuthor={it.senior_author}
                                  seniorRole={it.senior_author_role}
                                  affiliation={it.affiliation}
                                  isTracked={it.is_tracked_pi}
                                />
                              </div>
                              <TriageButtons item={it} onPatch={quickPatchPaper} compact={collapsed} />
                            </div>

                            {collapsed ? (
                              <button
                                onClick={() => toggleExpand(it.id)}
                                className="mt-2 text-xs text-indigo-600 hover:underline font-medium"
                              >
                                Expand summary
                              </button>
                            ) : (
                              <div className="mt-3">
                                <MarkdownView
                                  content={it.excerpt_md}
                                  onOpenPaper={onOpenPaper}
                                  onOpenConcept={onOpenConcept}
                                />
                                {density === 'skim' && (
                                  <button
                                    onClick={() => toggleExpand(it.id)}
                                    className="mt-2 text-xs text-stone-400 hover:text-stone-700"
                                  >
                                    Collapse
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </section>
                  ))}

                  {detail.part_b_md && (
                    <section className="bg-white border border-stone-200 rounded-xl p-5">
                      <h2 className="text-base font-semibold text-stone-900 mb-3">
                        Broader Landscape
                      </h2>
                      <MarkdownView
                        content={detail.part_b_md}
                        onOpenPaper={onOpenPaper}
                        onOpenConcept={onOpenConcept}
                      />
                    </section>
                  )}
                  {detail.emerging_md && (
                    <section className="bg-emerald-50/40 border border-emerald-200/70 rounded-xl p-5">
                      <h2 className="text-base font-semibold text-emerald-950 mb-3">
                        Emerging-Topics Scan
                      </h2>
                      <MarkdownView
                        content={detail.emerging_md}
                        onOpenPaper={onOpenPaper}
                        onOpenConcept={onOpenConcept}
                      />
                    </section>
                  )}
                </>
              )}

              {/* Collapsed Run Diagnostics Drawer (Crawl Counts + Cross-Run Housekeeping) */}
              {(detail.counts_line || detail.cross_run_md) && (
                <section id="sec-diagnostics" className="scroll-mt-28 border border-stone-200 rounded-xl bg-white/70 overflow-hidden">
                  <button
                    onClick={() => setShowDiagnostics(!showDiagnostics)}
                    className="w-full px-4 py-2.5 flex items-center justify-between text-xs font-medium text-stone-500 hover:bg-stone-100/70 transition"
                  >
                    <span>Run Diagnostics & Agent Housekeeping</span>
                    {showDiagnostics ? (
                      <ChevronDown className="w-4 h-4" />
                    ) : (
                      <ChevronRight className="w-4 h-4" />
                    )}
                  </button>
                  {showDiagnostics && (
                    <div className="px-4 py-3 border-t border-stone-200 space-y-3 text-xs text-stone-600">
                      {detail.counts_line && (
                        <div>
                          <div className="font-semibold text-stone-700 mb-1">Sweep Counts</div>
                          <MarkdownView content={detail.counts_line} />
                        </div>
                      )}
                      {detail.cross_run_md && (
                        <div>
                          <div className="font-semibold text-stone-700 mb-1">Cross-Run Notes</div>
                          <MarkdownView
                            content={detail.cross_run_md}
                            onOpenPaper={onOpenPaper}
                            onOpenConcept={onOpenConcept}
                          />
                        </div>
                      )}
                    </div>
                  )}
                </section>
              )}
            </article>
          </>
        )}
      </main>
    </div>
  )
}
