import React, { useEffect, useState } from 'react'
import { Activity, BookMarked, BookOpenText, Compass, Layers, Moon, Newspaper, Search, Settings, Sun } from 'lucide-react'
import { api } from './api'
import { Stats } from './types'
import { DigestView } from './views/DigestView'
import { LibraryView } from './views/LibraryView'
import { ConceptsView } from './views/ConceptsView'
import { TopicsView } from './views/TopicsView'
import { SurveysView } from './views/SurveysView'
import { QueueHealthView } from './views/QueueHealthView'
import { SettingsView } from './views/SettingsView'
import { PaperModal } from './components/PaperModal'

type NavTab = 'digests' | 'library' | 'concepts' | 'topics' | 'surveys' | 'queue' | 'settings'
type ThemeMode = 'light' | 'sepia' | 'dark'

export default function App() {
  const [tab, setTab] = useState<NavTab>('digests')
  const [theme, setTheme] = useState<ThemeMode>(() => {
    try {
      const saved = localStorage.getItem('rf-theme')
      if (saved === 'dark' || saved === 'sepia' || saved === 'light') return saved
    } catch {}
    return 'light'
  })
  const [stats, setStats] = useState<Stats | null>(null)
  const [openPaperSlug, setOpenPaperSlug] = useState<string | null>(null)
  const [targetConceptSlug, setTargetConceptSlug] = useState<string | null>(null)
  const [targetProposalId, setTargetProposalId] = useState<number | null>(null)
  const [externalSeed, setExternalSeed] = useState<{ query: string; topicSlug?: string } | null>(null)
  const [libraryFilterSeed, setLibraryFilterSeed] = useState<Record<string, any> | null>(null)
  const [paperMutationTick, setPaperMutationTick] = useState(0)

  useEffect(() => {
    const root = document.documentElement
    root.classList.remove('dark', 'sepia', 'theme-sepia')
    if (theme === 'dark') root.classList.add('dark')
    else if (theme === 'sepia') root.classList.add('theme-sepia')
    try {
      localStorage.setItem('rf-theme', theme)
    } catch {}
    const meta = document.querySelector('meta[name="theme-color"]')
    if (meta) {
      meta.setAttribute('content', theme === 'dark' ? '#18181b' : theme === 'sepia' ? '#fcfaf5' : '#ffffff')
    }
  }, [theme])

  // The PDF reader's appearance buttons switch the app theme too (one theme everywhere).
  useEffect(() => {
    const onSetTheme = (e: Event) => {
      const next = (e as CustomEvent).detail
      if (next === 'light' || next === 'sepia' || next === 'dark') setTheme(next)
    }
    window.addEventListener('rf-set-theme', onSetTheme)
    return () => window.removeEventListener('rf-set-theme', onSetTheme)
  }, [])

  const refreshStats = () => {
    api.stats().then(setStats).catch(() => {})
  }

  useEffect(() => {
    refreshStats()
    try {
      const slug = new URLSearchParams(window.location.search).get('paper')
      if (slug && slug.trim()) {
        setOpenPaperSlug(slug.trim())
        window.history.replaceState({}, '', window.location.pathname)
      }
    } catch {}
  }, [])

  const handleOpenConcept = (slug: string) => {
    setOpenPaperSlug(null)
    setTargetConceptSlug(slug)
    setTab('concepts')
  }

  const handleOpenProposal = (proposalId: number) => {
    setOpenPaperSlug(null)
    setTargetProposalId(proposalId)
    setTab('topics')
  }

  // Topics & Plans → Search & Library, filtered to one topic or plan.
  const handleOpenLibraryFiltered = (filters: Record<string, any>) => {
    setOpenPaperSlug(null)
    setLibraryFilterSeed(filters)
    setTab('library')
  }

  const handleSearchTopicExternal = (topicSlug: string, query: string) => {
    setOpenPaperSlug(null)
    setExternalSeed({ query, topicSlug })
    setTab('library')
  }

  const navItems: { id: NavTab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'digests', label: 'Digests', icon: <Newspaper className="w-4 h-4" />, badge: stats?.digests_unread },
    { id: 'library', label: 'Search & Library', icon: <Search className="w-4 h-4" /> },
    {
      id: 'concepts',
      label: 'Concepts',
      icon: <Layers className="w-4 h-4" />,
      badge: stats?.merge_suggestions_pending,
    },
    {
      id: 'topics',
      label: 'Topics & Plans',
      icon: <Compass className="w-4 h-4" />,
      badge: stats?.proposals_pending,
    },
    { id: 'surveys', label: 'Surveys', icon: <BookMarked className="w-4 h-4" /> },
    {
      id: 'queue',
      label: 'Queue & Health',
      icon: <Activity className="w-4 h-4" />,
      badge: stats ? stats.deep_pending + stats.deep_deferred : undefined,
    },
  ]

  return (
    <div className="h-screen flex flex-col overflow-hidden bg-stone-50">
      {/* Top Bar */}
      <header className="h-14 shrink-0 bg-white border-b border-stone-200 px-5 flex items-center justify-between gap-4">
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2">
            <img
              src="/icon.svg"
              alt="Commonplace"
              className="w-8 h-8 rounded-lg shadow-sm shrink-0"
            />
            <div>
              <div className="text-sm font-semibold text-stone-900 leading-none">Commonplace</div>
              <div className="text-[10px] text-stone-400 font-mono mt-0.5">
                {stats ? `${stats.papers_total.toLocaleString()} papers · ${stats.concepts_hub} hubs` : 'v2'}
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1">
            {navItems.map((n) => (
              <button
                key={n.id}
                onClick={() => setTab(n.id)}
                className={`px-3 py-2 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                  tab === n.id
                    ? 'bg-indigo-50 text-indigo-700'
                    : 'text-stone-600 hover:bg-stone-100 hover:text-stone-900'
                }`}
              >
                {n.icon}
                <span>{n.label}</span>
                {n.badge ? (
                  <span className="ml-0.5 px-1.5 py-0.5 rounded-full bg-stone-200 text-stone-700 text-[10px] font-semibold">
                    {n.badge}
                  </span>
                ) : null}
              </button>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          {stats && (
            <div className="hidden xl:flex items-center gap-3 text-[11px] text-stone-500">
              <span>{stats.deep_complete} deep-reads</span>
              <span>·</span>
              <span>{stats.pdfs_count} PDFs</span>
              <span>·</span>
              <span>{stats.papers_starred} starred</span>
            </div>
          )}

          {/* Settings & Tracked Sources */}
          <button
            type="button"
            onClick={() => setTab('settings')}
            title="Settings & Tracked Journals"
            className={`p-2 rounded-lg border transition ${
              tab === 'settings'
                ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                : 'border-stone-200 bg-white text-stone-500 hover:bg-stone-100 hover:text-stone-800'
            }`}
          >
            <Settings className="w-4 h-4" />
          </button>

          {/* 3-Way Reading Theme Switcher: Light / Sepia / Dark */}
          <div
            className="inline-flex items-center rounded-lg border border-stone-200 bg-stone-50 p-0.5"
            role="group"
            aria-label="Color theme"
          >
            {(
              [
                ['light', 'Light theme', <Sun key="l" className="w-3.5 h-3.5" />],
                ['sepia', 'Warm Sepia theme', <BookOpenText key="s" className="w-3.5 h-3.5" />],
                ['dark', 'Dark theme', <Moon key="d" className="w-3.5 h-3.5" />],
              ] as [ThemeMode, string, React.ReactNode][]
            ).map(([mode, title, icon]) => (
              <button
                key={mode}
                type="button"
                onClick={() => setTheme(mode)}
                title={title}
                className={`p-1.5 rounded-md transition ${
                  theme === mode
                    ? 'bg-white text-indigo-700 shadow-sm'
                    : 'text-stone-400 hover:text-stone-700'
                }`}
              >
                {icon}
              </button>
            ))}
          </div>
        </div>
      </header>

      {/* Main Content Area */}
      <div className="flex-1 overflow-hidden">
        {tab === 'digests' && (
          <DigestView
            onOpenPaper={setOpenPaperSlug}
            onOpenConcept={handleOpenConcept}
            onOpenProposal={handleOpenProposal}
            onStatsChange={refreshStats}
            refreshTick={paperMutationTick}
          />
        )}
        {tab === 'library' && (
          <LibraryView
            onOpenPaper={setOpenPaperSlug}
            onOpenConcept={handleOpenConcept}
            onStatsChange={refreshStats}
            initialExternalSeed={externalSeed}
            onClearInitialExternalSeed={() => setExternalSeed(null)}
            initialFilters={libraryFilterSeed}
            onClearInitialFilters={() => setLibraryFilterSeed(null)}
            refreshTick={paperMutationTick}
          />
        )}
        {tab === 'concepts' && (
          <ConceptsView
            initialSlug={targetConceptSlug}
            onClearInitialSlug={() => setTargetConceptSlug(null)}
            onOpenPaper={setOpenPaperSlug}
            onStatsChange={refreshStats}
          />
        )}
        {tab === 'topics' && (
          <TopicsView
            initialProposalId={targetProposalId}
            onClearInitialProposal={() => setTargetProposalId(null)}
            onOpenPaper={setOpenPaperSlug}
            onSearchTopicExternal={handleSearchTopicExternal}
            onOpenLibraryFiltered={handleOpenLibraryFiltered}
            onStatsChange={refreshStats}
          />
        )}
        {tab === 'surveys' && (
          <SurveysView onOpenPaper={setOpenPaperSlug} onOpenConcept={handleOpenConcept} />
        )}
        {tab === 'queue' && (
          <QueueHealthView
            onOpenPaper={setOpenPaperSlug}
            onOpenLibraryFiltered={handleOpenLibraryFiltered}
            onStatsChange={refreshStats}
          />
        )}
        {tab === 'settings' && <SettingsView />}
      </div>

      {/* Global Paper Detail Slide-over */}
      <PaperModal
        slug={openPaperSlug}
        onClose={() => setOpenPaperSlug(null)}
        onOpenPaper={setOpenPaperSlug}
        onOpenConcept={handleOpenConcept}
        onUpdated={() => {
          refreshStats()
          setPaperMutationTick((t) => t + 1)
        }}
      />
    </div>
  )
}
