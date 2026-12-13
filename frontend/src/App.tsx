import React, { useEffect, useRef, useState } from 'react'
import {
  Activity,
  ArrowLeft,
  BookMarked,
  BookOpenText,
  Compass,
  Layers,
  Moon,
  Newspaper,
  Search,
  Settings,
  Sun,
} from 'lucide-react'
import { api } from './api'
import { Stats } from './types'
import { DigestView } from './views/DigestView'
import { LibraryView, LibraryViewState } from './views/LibraryView'
import { ConceptsView } from './views/ConceptsView'
import { TopicsView } from './views/TopicsView'
import { SurveysView } from './views/SurveysView'
import { QueueHealthView } from './views/QueueHealthView'
import { SettingsView } from './views/SettingsView'
import { PaperModal } from './components/PaperModal'

type NavTab = 'digests' | 'library' | 'concepts' | 'topics' | 'surveys' | 'queue' | 'settings'
type ThemeMode = 'light' | 'sepia' | 'dark'

/** Where you are: the tab, the paper open on top of it, and the concept page last opened. */
interface Nav {
  tab: NavTab
  paper: string | null
  concept: string | null
}

/** One step of Back: where you were, and the Library search you had then. */
interface NavEntry {
  nav: Nav
  library?: LibraryViewState
}

const TAB_LABELS: Record<NavTab, string> = {
  digests: 'Digests',
  library: 'Search & Library',
  concepts: 'Concepts',
  topics: 'Topics & Plans',
  surveys: 'Surveys',
  queue: 'Queue & Health',
  settings: 'Settings',
}

const sameNav = (a: Nav, b: Nav) => a.tab === b.tab && a.paper === b.paper && a.concept === b.concept
const sameView = (a?: LibraryViewState, b?: LibraryViewState) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

// Links: ?tab=<digests|library|concepts|topics|surveys|queue|settings> opens a tab, ?concept=<slug>
// a concept page, and ?paper=<slug> a paper on top of the tab (Digests unless another is given).
const startNav = (): Nav => {
  let paper: string | null = null
  let concept: string | null = null
  let tab: NavTab = 'digests'
  try {
    const q = new URLSearchParams(window.location.search)
    paper = q.get('paper')?.trim() || null
    concept = q.get('concept')?.trim() || null
    const t = q.get('tab')?.trim() || ''
    if (Object.prototype.hasOwnProperty.call(TAB_LABELS, t)) tab = t as NavTab
    else if (concept) tab = 'concepts'
  } catch {}
  return { tab, paper, concept }
}

/** A tab stays open in the background once visited, so coming back (or Back) keeps your place. */
const Pane: React.FC<{ active: boolean; children: React.ReactNode }> = ({ active, children }) => (
  <div className={`absolute inset-0 ${active ? '' : 'invisible pointer-events-none'}`} aria-hidden={!active || undefined}>
    {children}
  </div>
)

export default function App() {
  const [nav, setNav] = useState<Nav>(startNav)
  const tab = nav.tab
  const openPaperSlug = nav.paper
  const [theme, setTheme] = useState<ThemeMode>(() => {
    try {
      const saved = localStorage.getItem('rf-theme')
      if (saved === 'dark' || saved === 'sepia' || saved === 'light') return saved
    } catch {}
    return 'light'
  })
  const [stats, setStats] = useState<Stats | null>(null)
  const [targetProposalId, setTargetProposalId] = useState<number | null>(null)
  const [externalSeed, setExternalSeed] = useState<{ query: string; topicSlug?: string } | null>(null)
  const [libraryFilterSeed, setLibraryFilterSeed] = useState<Record<string, any> | null>(null)

  // Back: our own list of steps, mirrored in the browser history (so the browser's Back, a mouse's
  // back button and the trackpad swipe work too). Each history entry carries its index in `entries`.
  const entries = useRef<NavEntry[]>([{ nav }])
  const idx = useRef(0)
  const libraryView = useRef<LibraryViewState | undefined>(undefined)
  const [canGoBack, setCanGoBack] = useState(false)
  const [libraryRestore, setLibraryRestore] = useState<LibraryViewState | null>(null)
  const [visited, setVisited] = useState<Set<NavTab>>(() => new Set([nav.tab]))
  // Per tab: bumped when you come back to it, or when a paper changes while it is showing, so it shows
  // current data without losing your place. Tabs in the background wait until you come back.
  const [ticks, setTicks] = useState<Partial<Record<NavTab, number>>>({})
  const bump = (t: NavTab) => setTicks((r) => ({ ...r, [t]: (r[t] || 0) + 1 }))
  const lastTab = useRef(nav.tab)

  const go = (patch: Partial<Nav>) => {
    const cur = entries.current[idx.current]?.nav ?? nav
    const next = { ...cur, ...patch }
    if (sameNav(next, cur)) return
    const i = idx.current + 1
    entries.current = entries.current.slice(0, i)
    entries.current[i] = { nav: next, library: libraryView.current }
    idx.current = i
    window.history.pushState({ rf: i, nav: next }, '')
    setNav(next)
    setCanGoBack(true)
  }

  const goBack = () => window.history.back()

  const openPaper = (slug: string) => go({ paper: slug })

  // Closing a paper you opened from here is a step back; otherwise it is a new step.
  const closePaper = () => {
    const cur = entries.current[idx.current]?.nav
    const prev = entries.current[idx.current - 1]
    if (cur && prev && sameNav(prev.nav, { ...cur, paper: null })) goBack()
    else go({ paper: null })
  }

  const onLibraryViewChange = (view: LibraryViewState) => {
    libraryView.current = view
    const entry = entries.current[idx.current]
    if (entry) entry.library = view
  }

  useEffect(() => {
    window.history.replaceState({ rf: 0, nav: entries.current[0].nav }, '', window.location.pathname)
    const onPop = (e: PopStateEvent) => {
      const st = e.state as { rf?: number; nav?: Nav } | null
      if (!st || typeof st.rf !== 'number' || !st.nav) return
      idx.current = st.rf
      const entry = entries.current[st.rf] || (entries.current[st.rf] = { nav: st.nav })
      setNav(entry.nav)
      setCanGoBack(st.rf > 0)
      if (entry.library && !sameView(entry.library, libraryView.current)) setLibraryRestore(entry.library)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    if (lastTab.current === nav.tab) return
    lastTab.current = nav.tab
    if (visited.has(nav.tab)) bump(nav.tab)
    else setVisited((v) => new Set(v).add(nav.tab))
  }, [nav.tab])

  const backTitle = (() => {
    const prev = entries.current[idx.current - 1]?.nav
    if (!prev) return 'Back'
    if (prev.paper) return 'Back to the previous paper'
    if (prev.tab === 'concepts' && prev.concept) return 'Back to the concept page'
    return `Back to ${TAB_LABELS[prev.tab]}`
  })()

  const tick = (t: NavTab) => ticks[t] || 0
  const isOpen = (t: NavTab) => t === tab || visited.has(t)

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
  }, [])

  const handleOpenConcept = (slug: string) => go({ tab: 'concepts', concept: slug, paper: null })

  const handleOpenProposal = (proposalId: number) => {
    setTargetProposalId(proposalId)
    go({ tab: 'topics', paper: null })
  }

  // Topics & Plans, Queue & Health or a topic chip → Search & Library, filtered to one topic or plan.
  const handleOpenLibraryFiltered = (filters: Record<string, any>) => {
    setLibraryFilterSeed(filters)
    go({ tab: 'library', paper: null })
  }

  const handleSearchTopicExternal = (topicSlug: string, query: string) => {
    setExternalSeed({ query, topicSlug })
    go({ tab: 'library', paper: null })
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
            <button
              type="button"
              onClick={goBack}
              disabled={!canGoBack}
              title={canGoBack ? backTitle : 'Nothing to go back to yet'}
              aria-label={canGoBack ? backTitle : 'Back'}
              className="p-1.5 -ml-1.5 rounded-lg text-stone-500 hover:bg-stone-100 hover:text-stone-900 disabled:opacity-30 disabled:hover:bg-transparent"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>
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
                onClick={() => go({ tab: n.id, paper: null })}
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
            onClick={() => go({ tab: 'settings', paper: null })}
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

      {/* Main Content Area: every visited tab stays open; only the current one shows */}
      <div className="flex-1 overflow-hidden relative">
        {isOpen('digests') && (
          <Pane active={tab === 'digests'}>
            <DigestView
              onOpenPaper={openPaper}
              onOpenConcept={handleOpenConcept}
              onOpenProposal={handleOpenProposal}
              onStatsChange={refreshStats}
              refreshTick={tick('digests')}
            />
          </Pane>
        )}
        {isOpen('library') && (
          <Pane active={tab === 'library'}>
            <LibraryView
              onOpenPaper={openPaper}
              onOpenConcept={handleOpenConcept}
              onStatsChange={refreshStats}
              initialExternalSeed={externalSeed}
              onClearInitialExternalSeed={() => setExternalSeed(null)}
              initialFilters={libraryFilterSeed}
              onClearInitialFilters={() => setLibraryFilterSeed(null)}
              refreshTick={tick('library')}
              onViewChange={onLibraryViewChange}
              restoreView={libraryRestore}
              onClearRestoreView={() => setLibraryRestore(null)}
            />
          </Pane>
        )}
        {isOpen('concepts') && (
          <Pane active={tab === 'concepts'}>
            <ConceptsView
              selectedSlug={nav.concept}
              onSelectConcept={handleOpenConcept}
              refreshTick={tick('concepts')}
              onOpenPaper={openPaper}
              onStatsChange={refreshStats}
            />
          </Pane>
        )}
        {isOpen('topics') && (
          <Pane active={tab === 'topics'}>
            <TopicsView
              initialProposalId={targetProposalId}
              onClearInitialProposal={() => setTargetProposalId(null)}
              onOpenPaper={openPaper}
              onSearchTopicExternal={handleSearchTopicExternal}
              onOpenLibraryFiltered={handleOpenLibraryFiltered}
              onStatsChange={refreshStats}
              refreshTick={tick('topics')}
            />
          </Pane>
        )}
        {isOpen('surveys') && (
          <Pane active={tab === 'surveys'}>
            <SurveysView onOpenPaper={openPaper} onOpenConcept={handleOpenConcept} refreshTick={tick('surveys')} />
          </Pane>
        )}
        {isOpen('queue') && (
          <Pane active={tab === 'queue'}>
            <QueueHealthView
              onOpenPaper={openPaper}
              onOpenLibraryFiltered={handleOpenLibraryFiltered}
              onStatsChange={refreshStats}
              refreshTick={tick('queue')}
            />
          </Pane>
        )}
        {isOpen('settings') && (
          <Pane active={tab === 'settings'}>
            <SettingsView />
          </Pane>
        )}
      </div>

      {/* Global Paper Detail Slide-over */}
      <PaperModal
        slug={openPaperSlug}
        onClose={closePaper}
        onOpenPaper={openPaper}
        onOpenConcept={handleOpenConcept}
        onOpenLibrary={handleOpenLibraryFiltered}
        onBack={canGoBack ? goBack : undefined}
        backTitle={backTitle}
        onUpdated={() => {
          refreshStats()
          bump(tab)
        }}
      />
    </div>
  )
}
