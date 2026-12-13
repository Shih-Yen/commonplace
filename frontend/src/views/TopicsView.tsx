import React, { useEffect, useState } from 'react'
import { Archive, ArchiveRestore, ArrowLeft, BookOpen, Check, Eye, FolderKanban, Globe, Plus, Search, Sparkles, Tag, Trash2, Users, X } from 'lucide-react'
import { api } from '../api'
import { PlanItem, ProposalItem, TopicItem } from '../types'
import { MarkdownView } from '../components/MarkdownView'
import { TopicLabsModal } from '../components/TopicLabsModal'
import { ExportCitationsMenu } from '../components/ExportCitationsMenu'
import { TopicPrimerPage } from '../components/TopicPrimerPage'
import { matchesTopicQuery } from './LibraryView'

interface Props {
  initialProposalId?: number | null
  onClearInitialProposal?: () => void
  onOpenPaper: (slug: string) => void
  onSearchTopicExternal?: (topicSlug: string, query: string) => void
  onOpenLibraryFiltered?: (filters: { topic?: string; plan?: string }) => void
  onStatsChange: () => void
  // Bumped by App when you come back to this tab (it stays open in the background) or change a paper.
  refreshTick?: number
}

export const TopicsView: React.FC<Props> = ({
  initialProposalId,
  onClearInitialProposal,
  onOpenPaper,
  onSearchTopicExternal,
  onOpenLibraryFiltered,
  onStatsChange,
  refreshTick,
}) => {
  const [topics, setTopics] = useState<TopicItem[]>([])
  const [topicQuery, setTopicQuery] = useState('')
  const [showArchivedTopics, setShowArchivedTopics] = useState(false)
  const [plans, setPlans] = useState<PlanItem[]>([])
  const [proposals, setProposals] = useState<ProposalItem[]>([])

  // New Topic form
  const [showNewTopic, setShowNewTopic] = useState(false)
  const [tName, setTName] = useState('')
  const [tTier, setTTier] = useState('active')
  const [tDesc, setTDesc] = useState('')
  const [tQueries, setTQueries] = useState('')

  // Editing topic
  const [editingSlug, setEditingSlug] = useState<string | null>(null)
  const [editDesc, setEditDesc] = useState('')
  const [editQueries, setEditQueries] = useState('')
  const [editScope, setEditScope] = useState('')

  // Backfill modal state
  const [backfillTopic, setBackfillTopic] = useState<TopicItem | null>(null)
  const [labsTopic, setLabsTopic] = useState<TopicItem | null>(null)
  const [minSim, setMinSim] = useState(0.75)
  const [matches, setMatches] = useState<any[]>([])
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set())
  const [loadingMatches, setLoadingMatches] = useState(false)
  const [backfilling, setBackfilling] = useState(false)

  // Proposal Primer Page state
  const [activeProposal, setActiveProposal] = useState<ProposalItem | null>(null)
  // Topic primer page (Roadmap: Topic Primers)
  const [primerTopic, setPrimerTopic] = useState<TopicItem | null>(null)
  const [loadingProposal, setLoadingProposal] = useState(false)

  const openProposalPrimer = async (id: number) => {
    setLoadingProposal(true)
    try {
      const full = await api.proposal(id)
      setActiveProposal(full)
    } finally {
      setLoadingProposal(false)
    }
  }

  // New Plan form
  const [showNewPlan, setShowNewPlan] = useState(false)
  const [pName, setPName] = useState('')
  const [pDesc, setPDesc] = useState('')

  const loadAll = async () => {
    const [t, p, pr] = await Promise.all([api.topics(), api.plans(), api.proposals()])
    setTopics(t)
    setPlans(p)
    setProposals(pr)
  }

  useEffect(() => {
    loadAll()
  }, [])

  const seenRefreshTick = React.useRef(refreshTick)
  useEffect(() => {
    if (refreshTick === seenRefreshTick.current) return
    seenRefreshTick.current = refreshTick
    loadAll()
  }, [refreshTick])

  useEffect(() => {
    if (initialProposalId) {
      openProposalPrimer(initialProposalId)
      onClearInitialProposal?.()
    }
  }, [initialProposalId])

  const handleCreateTopic = async () => {
    if (!tName.trim()) return
    const created = await api.createTopic({
      name: tName.trim(),
      tier: tTier,
      description: tDesc.trim(),
      seed_queries: tQueries
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean),
    })
    setTName('')
    setTDesc('')
    setTQueries('')
    setShowNewTopic(false)
    const freshTopics = await api.topics()
    setTopics(freshTopics)
    const newlyCreated = freshTopics.find((x: TopicItem) => x.slug === created.slug)
    if (newlyCreated) openBackfill(newlyCreated, 0.75)
  }

  const openBackfill = async (t: TopicItem, threshold = minSim) => {
    setBackfillTopic(t)
    setMinSim(threshold)
    setLoadingMatches(true)
    try {
      const res = await api.topicMatches(t.slug, threshold, 60)
      setMatches(res.items || [])
      setSelectedIds(
        new Set((res.items || []).filter((m: any) => !m.already_assigned).map((m: any) => m.id)),
      )
    } finally {
      setLoadingMatches(false)
    }
  }

  const runBackfill = async () => {
    if (!backfillTopic || selectedIds.size === 0) return
    setBackfilling(true)
    try {
      await api.backfillTopic(backfillTopic.slug, { paper_ids: Array.from(selectedIds) })
      setBackfillTopic(null)
      await loadAll()
      onStatsChange()
    } finally {
      setBackfilling(false)
    }
  }

  const startEditTopic = (t: TopicItem) => {
    setEditingSlug(t.slug)
    setEditDesc(t.description)
    setEditScope(t.scope_guards)
    setEditQueries((t.seed_queries || []).join('\n'))
  }

  const saveEditTopic = async (slug: string) => {
    await api.updateTopic(slug, {
      description: editDesc,
      scope_guards: editScope,
      seed_queries: editQueries
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean),
    })
    setEditingSlug(null)
    await loadAll()
  }

  const toggleTopicActive = async (t: TopicItem) => {
    await api.updateTopic(t.slug, { is_active: !t.is_active })
    await loadAll()
  }

  const handleCreatePlan = async () => {
    if (!pName.trim()) return
    await api.createPlan({ name: pName.trim(), description: pDesc.trim() })
    setPName('')
    setPDesc('')
    setShowNewPlan(false)
    await loadAll()
  }

  const handleProposal = async (id: number, status: string, create_topic = false) => {
    await api.updateProposal(id, { status, create_topic })
    await loadAll()
    if (activeProposal?.id === id) {
      const updated = await api.proposal(id)
      setActiveProposal(updated)
    }
    onStatsChange()
  }

  if (primerTopic) {
    return (
      <TopicPrimerPage
        topic={primerTopic}
        onBack={() => {
          setPrimerTopic(null)
          api.topics().then(setTopics) // a primer may have been saved meanwhile (agent run, CLI)
        }}
        onOpenPaper={onOpenPaper}
        onOpenLibraryFiltered={onOpenLibraryFiltered}
        onChanged={() => {
          api.topics().then(setTopics)
        }}
      />
    )
  }

  if (activeProposal) {
    const wordCount = (activeProposal.brief_md || activeProposal.summary || '').split(/\s+/).filter(Boolean).length
    const readMin = Math.max(1, Math.round(wordCount / 220))
    return (
      <main className="h-full overflow-y-auto bg-stone-50">
        {/* Sticky Editorial Header */}
        <div className="sticky top-0 z-10 bg-white/95 backdrop-blur border-b border-stone-200 px-6 py-3 flex items-center justify-between gap-4">
          <button
            onClick={() => setActiveProposal(null)}
            className="text-xs font-medium text-stone-600 hover:text-stone-900 flex items-center gap-1.5"
          >
            <ArrowLeft className="w-4 h-4" /> Back to Topics & Plans
          </button>
          <div className="flex items-center gap-2">
            {(activeProposal.status === 'pending' || activeProposal.status === 'watch') && (
              <>
                <button
                  onClick={() => handleProposal(activeProposal.id, 'approved', true)}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium flex items-center gap-1"
                >
                  <Check className="w-3.5 h-3.5" /> Promote to Active Topic
                </button>
                {activeProposal.status !== 'watch' && (
                  <button
                    onClick={() => handleProposal(activeProposal.id, 'watch', false)}
                    className="px-3 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-stone-50 text-stone-700 text-xs flex items-center gap-1"
                  >
                    <Eye className="w-3.5 h-3.5" /> Keep Watching
                  </button>
                )}
                <button
                  onClick={() => handleProposal(activeProposal.id, 'rejected', false)}
                  className="px-3 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-rose-50 hover:text-rose-700 text-stone-500 text-xs"
                >
                  Dismiss
                </button>
              </>
            )}
            {activeProposal.status === 'approved' && (
              <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 text-xs font-semibold">
                Promoted to Active Topic
              </span>
            )}
            {activeProposal.status === 'rejected' && (
              <span className="px-2.5 py-1 rounded-full bg-stone-200 text-stone-600 text-xs font-semibold">
                Dismissed
              </span>
            )}
          </div>
        </div>

        {/* Clean Blog-Style Primer Article */}
        <article className="max-w-3xl mx-auto px-6 py-10 pb-24">
          <div className="flex flex-wrap items-center gap-2 text-xs mb-4">
            <span
              className={`uppercase font-semibold px-2.5 py-0.5 rounded-full ${
                activeProposal.track === 'horizon'
                  ? 'bg-violet-100 text-violet-800'
                  : 'bg-teal-100 text-teal-800'
              }`}
            >
              {activeProposal.track === 'horizon' ? 'Horizon · Outside Scope' : 'Convergence · In Scope'}
            </span>
            <span className="text-stone-400">·</span>
            <span className="text-stone-500">{activeProposal.proposed_date}</span>
            <span className="text-stone-400">·</span>
            <span className="text-stone-500">{activeProposal.independent_group_count} independent groups</span>
            <span className="text-stone-400">·</span>
            <span className="text-stone-500">{readMin} min read</span>
          </div>

          <h1 className="text-3xl font-serif font-semibold text-stone-900 leading-tight tracking-tight">
            {activeProposal.title}
          </h1>

          <p className="text-base text-stone-600 leading-relaxed mt-4 pb-6 border-b border-stone-200 font-serif">
            {activeProposal.summary}
          </p>

          <div className="mt-8 bg-white border border-stone-200/80 rounded-2xl p-8 shadow-sm">
            <MarkdownView
              content={activeProposal.brief_md || activeProposal.summary}
              onOpenPaper={onOpenPaper}
            />
          </div>

          {activeProposal.supporting_papers && activeProposal.supporting_papers.length > 0 && (
            <section className="mt-8 space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                Anchor Papers in Your Library ({activeProposal.supporting_papers.length})
              </h2>
              <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100">
                {activeProposal.supporting_papers.map((p) => (
                  <div key={p.slug} className="p-4 hover:bg-stone-50 transition">
                    <button
                      onClick={() => onOpenPaper(p.slug)}
                      className="text-sm font-serif font-semibold text-indigo-700 hover:underline text-left"
                    >
                      {p.title}
                    </button>
                    <div className="text-xs text-stone-400 mt-0.5">
                      {p.venue} · {p.pub_date} {p.confidence ? `· ${p.confidence} conf.` : ''}
                    </div>
                    {p.key_takeaway && <p className="text-xs text-stone-600 mt-1">{p.key_takeaway}</p>}
                  </div>
                ))}
              </div>
            </section>
          )}
        </article>
      </main>
    )
  }

  const liveTopics = topics.filter((t) => !t.is_archived)
  const archivedTopics = topics.filter((t) => t.is_archived)

  const archiveTopic = async (t: TopicItem, archived: boolean) => {
    await api.updateTopic(t.slug, { is_archived: archived })
    await loadAll()
    onStatsChange()
  }

  const deleteTopic = async (t: TopicItem) => {
    const ok = window.confirm(
      `Delete the topic "${t.name}" permanently?\n\n` +
        `Its ${t.paper_count} papers stay in your library; they only lose this topic. ` +
        `Key Labs pins for this topic are removed.\n\nThis cannot be undone (except from a backup).`,
    )
    if (!ok) return
    try {
      await api.deleteTopic(t.slug)
      await loadAll()
      onStatsChange()
    } catch (e: any) {
      window.alert(`Could not delete: ${e?.message || e}`)
    }
  }

  return (
    <main className="h-full overflow-y-auto p-6">
      <div className="max-w-6xl mx-auto space-y-8 pb-16">
        {/* General Research Topics */}
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-lg font-semibold text-stone-900 flex items-center gap-2">
                <Tag className="w-4 h-4 text-indigo-600" />
                General Research Topics (Dynamic Feed Drivers)
              </h1>
              <p className="text-xs text-stone-500">
                Editing a topic automatically updates its semantic embedding and exports <code>config/topics.yaml</code>
                — no prompt or script edits required.
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-stone-400 absolute left-2 top-1/2 -translate-y-1/2" />
                <input
                  value={topicQuery}
                  onChange={(e) => setTopicQuery(e.target.value)}
                  placeholder="Filter topics & plans…"
                  aria-label="Filter topics and plans"
                  className="w-56 border border-stone-200 rounded-lg pl-7 pr-2 py-1.5 bg-white text-xs"
                />
              </div>
              <button
                onClick={() => setShowNewTopic(!showNewTopic)}
                className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" /> Add Topic
              </button>
            </div>
          </div>

          {showNewTopic && (
            <div className="bg-indigo-50/50 border border-indigo-200 rounded-xl p-4 space-y-3 text-xs">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <input
                  value={tName}
                  onChange={(e) => setTName(e.target.value)}
                  placeholder="Topic name (e.g. Foundation Models for Pathology)"
                  className="md:col-span-2 border border-stone-200 rounded-lg px-3 py-2 bg-white"
                />
                <select
                  value={tTier}
                  onChange={(e) => setTTier(e.target.value)}
                  className="border border-stone-200 rounded-lg px-3 py-2 bg-white"
                >
                  <option value="core">Core Priority</option>
                  <option value="active">Active</option>
                  <option value="watch">Watch</option>
                  <option value="broader">Broader Landscape</option>
                </select>
              </div>
              <textarea
                value={tDesc}
                onChange={(e) => setTDesc(e.target.value)}
                rows={2}
                placeholder="What should this topic capture? (Used directly for embedding similarity ranking)"
                className="w-full border border-stone-200 rounded-lg px-3 py-2 bg-white"
              />
              <textarea
                value={tQueries}
                onChange={(e) => setTQueries(e.target.value)}
                rows={2}
                placeholder="Optional seed search queries (one per line)"
                className="w-full border border-stone-200 rounded-lg px-3 py-2 bg-white font-mono"
              />
              <div className="flex justify-end gap-2">
                <button onClick={() => setShowNewTopic(false)} className="px-3 py-1.5 text-stone-600">
                  Cancel
                </button>
                <button
                  onClick={handleCreateTopic}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white font-medium"
                >
                  Create & Embed Topic
                </button>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {liveTopics.filter((t) => matchesTopicQuery(t, topicQuery)).length === 0 && (
              <p className="text-xs text-stone-400">
                {topicQuery ? `No topics match “${topicQuery}”.` : 'No topics yet.'}
              </p>
            )}
            {liveTopics.filter((t) => matchesTopicQuery(t, topicQuery)).map((t) => (
              <div
                key={t.slug}
                className={`bg-white border rounded-xl p-4 space-y-2.5 ${
                  t.is_active ? 'border-stone-200' : 'border-stone-200 opacity-60'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: t.color }} />
                      <h3 className="font-semibold text-sm text-stone-900">
                        {onOpenLibraryFiltered ? (
                          <button
                            onClick={() => onOpenLibraryFiltered({ topic: t.slug })}
                            title={`Show the ${t.paper_count} papers in this topic in Search & Library`}
                            className="text-left hover:text-indigo-700 hover:underline"
                          >
                            {t.name}
                          </button>
                        ) : (
                          t.name
                        )}
                      </h3>
                    </div>
                    <div className="flex items-center gap-2 text-[11px] text-stone-400 mt-0.5">
                      <span className="uppercase font-medium text-stone-500">{t.tier}</span>
                      <span>·</span>
                      {onOpenLibraryFiltered && t.paper_count > 0 ? (
                        <button
                          onClick={() => onOpenLibraryFiltered({ topic: t.slug })}
                          className="text-indigo-600 hover:text-indigo-800 hover:underline"
                        >
                          {t.paper_count} papers →
                        </button>
                      ) : (
                        <span>{t.paper_count} papers</span>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-xs">
                    <button
                      onClick={() => setPrimerTopic(t)}
                      title={
                        t.primer_status === 'ready'
                          ? `Read the ~2-minute primer for ${t.name}`
                          : t.primer_queued
                            ? 'Queued: the next daily agent run writes this primer (or write it now)'
                            : 'Get a ~2-minute primer for this topic'
                      }
                      className={`px-2 py-1 rounded border font-medium inline-flex items-center gap-1 ${
                        t.primer_status === 'ready'
                          ? 'border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-800'
                          : 'border-dashed border-stone-300 bg-white hover:bg-stone-50 text-stone-500'
                      }`}
                    >
                      <BookOpen className="w-3 h-3" />
                      {t.primer_status === 'ready' ? 'Primer' : t.primer_queued ? 'Primer queued' : 'Add primer'}
                    </button>
                    <button
                      onClick={() => setLabsTopic(t)}
                      title="View & curate Key PIs / Labs (Hall of Fame) for this topic"
                      className="px-2 py-1 rounded border border-violet-200 bg-violet-50 hover:bg-violet-100 text-violet-800 font-medium inline-flex items-center gap-1"
                    >
                      <Users className="w-3 h-3" /> Key Labs{t.pinned_pi_count ? ` (${t.pinned_pi_count})` : ''}
                    </button>
                    {onSearchTopicExternal && (
                      <button
                        onClick={() => onSearchTopicExternal(t.slug, t.name)}
                        title="Search OpenAlex, arXiv & PubMed in split view for this topic"
                        className="px-2 py-1 rounded border border-teal-200 bg-teal-50 hover:bg-teal-100 text-teal-800 font-medium inline-flex items-center gap-1"
                      >
                        <Globe className="w-3 h-3" /> External
                      </button>
                    )}
                    <button
                      onClick={() => openBackfill(t, 0.75)}
                      className="px-2 py-1 rounded border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-medium"
                    >
                      Backfill Local
                    </button>
                    {t.paper_count > 0 && (
                      <ExportCitationsMenu
                        params={{ topic: t.slug, limit: 2000 }}
                        label="Export"
                        compact
                        title={`Export ${t.paper_count} papers in ${t.name} as BibTeX, RIS, or CSL-JSON`}
                      />
                    )}
                    <button
                      onClick={() => (editingSlug === t.slug ? setEditingSlug(null) : startEditTopic(t))}
                      className="px-2 py-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-600"
                    >
                      {editingSlug === t.slug ? 'Cancel' : 'Edit'}
                    </button>
                    <button
                      onClick={() => toggleTopicActive(t)}
                      className={`px-2 py-1 rounded border ${
                        t.is_active
                          ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                          : 'border-stone-200 bg-stone-100 text-stone-500'
                      }`}
                    >
                      {t.is_active ? 'Active' : 'Paused'}
                    </button>
                    <button
                      onClick={() => archiveTopic(t, true)}
                      title="Archive: pause this topic and hide it here and in the Library sidebar (its papers keep the topic)"
                      className="p-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-500"
                    >
                      <Archive className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                {editingSlug === t.slug ? (
                  <div className="space-y-2 text-xs pt-2 border-t border-stone-100">
                    <label className="block text-stone-500">Description (drives semantic scoring)</label>
                    <textarea
                      value={editDesc}
                      onChange={(e) => setEditDesc(e.target.value)}
                      rows={3}
                      className="w-full border border-stone-200 rounded p-2"
                    />
                    <label className="block text-stone-500">Scope guards</label>
                    <input
                      value={editScope}
                      onChange={(e) => setEditScope(e.target.value)}
                      className="w-full border border-stone-200 rounded p-2"
                    />
                    <label className="block text-stone-500">Seed queries (one per line)</label>
                    <textarea
                      value={editQueries}
                      onChange={(e) => setEditQueries(e.target.value)}
                      rows={3}
                      className="w-full border border-stone-200 rounded p-2 font-mono"
                    />
                    <button
                      onClick={() => saveEditTopic(t.slug)}
                      className="px-3 py-1.5 rounded bg-indigo-600 text-white font-medium"
                    >
                      Save & Re-Embed
                    </button>
                  </div>
                ) : (
                  <>
                    <p className="text-xs text-stone-600 leading-relaxed">{t.description}</p>
                    {t.scope_guards && (
                      <p className="text-[11px] text-stone-400">Scope: {t.scope_guards}</p>
                    )}
                  </>
                )}
              </div>
            ))}
          </div>

          {archivedTopics.length > 0 && (
            <div className="text-xs">
              <button
                onClick={() => setShowArchivedTopics(!showArchivedTopics)}
                className="text-stone-500 hover:text-stone-800 font-medium"
              >
                {showArchivedTopics ? '▾' : '▸'} Archived topics ({archivedTopics.length})
              </button>
              {showArchivedTopics && (
                <div className="mt-2 bg-white border border-stone-200 rounded-xl divide-y divide-stone-100">
                  {archivedTopics.map((t) => (
                    <div key={t.slug} className="px-4 py-2.5 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <span className="font-medium text-stone-700">{t.name}</span>
                        <span className="text-stone-400 ml-2">{t.paper_count} papers</span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {onOpenLibraryFiltered && t.paper_count > 0 && (
                          <button
                            onClick={() => onOpenLibraryFiltered({ topic: t.slug })}
                            className="px-2 py-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-600"
                          >
                            Papers
                          </button>
                        )}
                        <button
                          onClick={() => archiveTopic(t, false)}
                          className="px-2 py-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-700 inline-flex items-center gap-1"
                        >
                          <ArchiveRestore className="w-3 h-3" /> Unarchive
                        </button>
                        <button
                          onClick={() => deleteTopic(t)}
                          className="px-2 py-1 rounded border border-rose-200 hover:bg-rose-50 text-rose-700 inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3 h-3" /> Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Optional Research Plans Overlay */}
        <section className="space-y-3 border-t border-stone-200 pt-6">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-stone-900 flex items-center gap-2">
                <FolderKanban className="w-4 h-4 text-violet-600" />
                Research Plans & Projects (Optional Overlay)
              </h2>
              <p className="text-xs text-stone-500">
                Optional connections to active grants, papers, or thrusts. Toggle off or add new project aims without
                affecting the general knowledge base.
              </p>
            </div>
            <button
              onClick={() => setShowNewPlan(!showNewPlan)}
              className="px-3 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-stone-50 text-xs font-medium flex items-center gap-1"
            >
              <Plus className="w-3.5 h-3.5" /> Add Plan / Project
            </button>
          </div>

          {showNewPlan && (
            <div className="bg-white border border-stone-200 rounded-xl p-4 space-y-2 text-xs">
              <input
                value={pName}
                onChange={(e) => setPName(e.target.value)}
                placeholder="Plan / Project name (e.g. R01 Aim 1 — Evidence-Aware WSI)"
                className="w-full border border-stone-200 rounded-lg px-3 py-2"
              />
              <textarea
                value={pDesc}
                onChange={(e) => setPDesc(e.target.value)}
                rows={2}
                placeholder="Brief goal / scope..."
                className="w-full border border-stone-200 rounded-lg px-3 py-2"
              />
              <button onClick={handleCreatePlan} className="px-3 py-1.5 rounded bg-violet-600 text-white font-medium">
                Save Plan
              </button>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {plans.filter((p) => matchesTopicQuery(p, topicQuery)).map((p) => (
              <div
                key={p.slug}
                className={`bg-white border border-stone-200 rounded-xl p-4 flex items-start justify-between gap-3 ${
                  p.is_active ? '' : 'opacity-55'
                }`}
              >
                <div>
                  <div className="font-semibold text-sm text-stone-900">
                    {onOpenLibraryFiltered ? (
                      <button
                        onClick={() => onOpenLibraryFiltered({ plan: p.slug })}
                        title={`Show the ${p.paper_count} papers linked to this plan in Search & Library`}
                        className="text-left hover:text-violet-700 hover:underline"
                      >
                        {p.name}
                      </button>
                    ) : (
                      p.name
                    )}
                  </div>
                  <p className="text-xs text-stone-500 mt-1">{p.description}</p>
                  {onOpenLibraryFiltered && p.paper_count > 0 ? (
                    <button
                      onClick={() => onOpenLibraryFiltered({ plan: p.slug })}
                      className="text-[11px] text-violet-600 hover:text-violet-800 hover:underline mt-1"
                    >
                      {p.paper_count} linked papers →
                    </button>
                  ) : (
                    <div className="text-[11px] text-stone-400 mt-1">{p.paper_count} linked papers</div>
                  )}
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {p.paper_count > 0 && (
                    <ExportCitationsMenu
                      params={{ plan: p.slug, limit: 2000 }}
                      label="Export"
                      compact
                      title={`Export ${p.paper_count} papers in ${p.name} as BibTeX, RIS, or CSL-JSON`}
                    />
                  )}
                  <button
                    onClick={async () => {
                      await api.updatePlan(p.slug, { is_active: !p.is_active })
                      await loadAll()
                    }}
                    className={`px-2 py-1 rounded text-xs border shrink-0 ${
                      p.is_active
                        ? 'bg-violet-50 text-violet-700 border-violet-200'
                        : 'bg-stone-100 text-stone-500 border-stone-200'
                    }`}
                  >
                    {p.is_active ? 'Active' : 'Archived'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Emerging Topic Proposals */}
        <section className="space-y-3 border-t border-stone-200 pt-6">
          <h2 className="text-base font-semibold text-stone-900 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-emerald-600" />
            Emerging Topic Proposals ({proposals.filter((p) => p.status === 'pending' || p.status === 'watch').length}{' '}
            open)
          </h2>
          <div className="space-y-3">
            {proposals.map((pr) => (
              <div
                key={pr.id}
                onClick={() => openProposalPrimer(pr.id)}
                className="bg-white border border-stone-200 hover:border-indigo-300 hover:shadow-sm rounded-xl p-4 space-y-2 cursor-pointer transition"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span
                        className={`text-[10px] uppercase font-semibold px-2 py-0.5 rounded ${
                          pr.track === 'horizon'
                            ? 'bg-violet-100 text-violet-800'
                            : 'bg-teal-100 text-teal-800'
                        }`}
                      >
                        {pr.track === 'horizon' ? 'Horizon · Outside Scope' : 'Convergence · In Scope'}
                      </span>
                      <span
                        className={`text-[10px] uppercase font-semibold px-2 py-0.5 rounded ${
                          pr.status === 'pending'
                            ? 'bg-amber-100 text-amber-800'
                            : pr.status === 'watch'
                              ? 'bg-sky-100 text-sky-800'
                              : pr.status === 'approved'
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-stone-100 text-stone-500'
                        }`}
                      >
                        {pr.status}
                      </span>
                      {pr.proposed_date && <span className="text-xs text-stone-400">{pr.proposed_date}</span>}
                    </div>
                    <h3 className="font-serif font-semibold text-base text-stone-900 hover:text-indigo-700 mt-1">
                      {pr.title}
                    </h3>
                  </div>
                  <div
                    className="flex items-center gap-1.5 shrink-0"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <button
                      onClick={() => openProposalPrimer(pr.id)}
                      className="px-2.5 py-1 rounded border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-xs font-medium flex items-center gap-1"
                    >
                      <BookOpen className="w-3.5 h-3.5" /> {loadingProposal ? 'Opening...' : 'Read Primer'}
                    </button>
                    {(pr.status === 'pending' || pr.status === 'watch') && (
                      <>
                        <button
                          onClick={() => handleProposal(pr.id, 'approved', true)}
                          className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium flex items-center gap-1"
                        >
                          <Check className="w-3.5 h-3.5" /> Promote
                        </button>
                        <button
                          onClick={() => handleProposal(pr.id, 'watch', false)}
                          className="px-2.5 py-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-600 text-xs flex items-center gap-1"
                        >
                          <Eye className="w-3.5 h-3.5" /> Watch
                        </button>
                        <button
                          onClick={() => handleProposal(pr.id, 'rejected', false)}
                          className="p-1 rounded text-stone-400 hover:text-rose-600 hover:bg-rose-50"
                          title="Dismiss"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
                <p className="text-xs text-stone-600 leading-relaxed line-clamp-2">{pr.summary}</p>
                {pr.supporting_paper_slugs.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1" onClick={(e) => e.stopPropagation()}>
                    {pr.supporting_paper_slugs.map((s) => (
                      <button
                        key={s}
                        onClick={() => onOpenPaper(s)}
                        className="text-[11px] px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 hover:underline"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Key PIs & Labs (Hall of Fame) Modal */}
      {labsTopic && (
        <TopicLabsModal
          topic={labsTopic}
          onClose={() => setLabsTopic(null)}
          onOpenPaper={onOpenPaper}
          onChanged={() => {
            loadAll()
            onStatsChange()
          }}
        />
      )}

      {/* Backfill Matching Existing Papers Modal */}
      {backfillTopic && (
        <div
          className="fixed inset-0 z-50 bg-stone-900/40 flex items-center justify-center p-4"
          onClick={() => setBackfillTopic(null)}
        >
          <div
            className="bg-white rounded-2xl shadow-2xl border border-stone-200 w-full max-w-3xl max-h-[85vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-stone-200 flex items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-stone-900">
                  Backfill Matching Papers — {backfillTopic.name}
                </h3>
                <p className="text-xs text-stone-500">
                  Ranked semantically across your 3,025 existing papers. Adjust the threshold or uncheck any false
                  positives before assigning.
                </p>
              </div>
              <button onClick={() => setBackfillTopic(null)} className="text-stone-400 hover:text-stone-700">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="px-5 py-3 bg-stone-50 border-b border-stone-200 flex items-center justify-between gap-4 text-xs">
              <div className="flex items-center gap-3">
                <label className="font-medium text-stone-700">
                  Min similarity: <span className="font-mono text-indigo-700">{minSim.toFixed(2)}</span>
                </label>
                <input
                  type="range"
                  min="0.68"
                  max="0.86"
                  step="0.01"
                  value={minSim}
                  onChange={(e) => openBackfill(backfillTopic, parseFloat(e.target.value))}
                  className="w-40"
                />
                <span className="text-stone-500">{matches.length} matches found</span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() =>
                    setSelectedIds(new Set(matches.filter((m) => !m.already_assigned).map((m) => m.id)))
                  }
                  className="text-indigo-600 hover:underline"
                >
                  Select all new
                </button>
                <span>·</span>
                <button onClick={() => setSelectedIds(new Set())} className="text-stone-500 hover:underline">
                  Clear
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-stone-100">
              {loadingMatches ? (
                <div className="p-8 text-center text-xs text-stone-400">Scoring papers against topic embedding...</div>
              ) : matches.length === 0 ? (
                <div className="p-8 text-center text-xs text-stone-500">
                  No papers above similarity {minSim.toFixed(2)}. Try lowering the slider slightly.
                </div>
              ) : (
                matches.map((m) => {
                  const checked = selectedIds.has(m.id)
                  return (
                    <label
                      key={m.id}
                      className="px-5 py-3 flex items-start gap-3 hover:bg-stone-50 cursor-pointer text-xs"
                    >
                      <input
                        type="checkbox"
                        disabled={m.already_assigned}
                        checked={m.already_assigned || checked}
                        onChange={() => {
                          setSelectedIds((prev) => {
                            const next = new Set(prev)
                            if (next.has(m.id)) next.delete(m.id)
                            else next.add(m.id)
                            return next
                          })
                        }}
                        className="mt-1"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 font-semibold">
                            {m.similarity}
                          </span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.preventDefault()
                              onOpenPaper(m.slug)
                            }}
                            className="font-medium text-stone-900 hover:text-indigo-700 text-left truncate"
                          >
                            {m.title}
                          </button>
                          {m.already_assigned && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 shrink-0">
                              Assigned
                            </span>
                          )}
                        </div>
                        <div className="text-stone-400 mt-0.5">
                          {m.venue} · {m.pub_date}
                        </div>
                        {(m.key_takeaway || m.summary) && (
                          <div className="text-stone-600 mt-0.5 line-clamp-1">{m.key_takeaway || m.summary}</div>
                        )}
                      </div>
                    </label>
                  )
                })
              )}
            </div>

            <div className="px-5 py-3 border-t border-stone-200 flex items-center justify-between bg-white">
              <span className="text-xs text-stone-500">{selectedIds.size} new papers selected</span>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setBackfillTopic(null)}
                  className="px-3 py-1.5 rounded-lg border border-stone-200 text-xs text-stone-600"
                >
                  Cancel
                </button>
                <button
                  onClick={runBackfill}
                  disabled={selectedIds.size === 0 || backfilling}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-40 text-white text-xs font-medium"
                >
                  {backfilling ? 'Assigning...' : `Assign ${selectedIds.size} Papers to Topic`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}
