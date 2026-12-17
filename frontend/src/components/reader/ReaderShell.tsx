import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  AppWindow,
  BookOpen,
  BookOpenText,
  Check,
  Download,
  FileText,
  FolderOpen,
  Highlighter,
  Image as ImageIcon,
  ListTree,
  Loader2,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Save,
  Sparkles,
  Sun,
  X,
} from 'lucide-react'
import { api } from '../../api'
import { formatAnnotationsBlock, formatQuote, formatSelectionBlock } from '../../lib/annotations'
import { KeyFigureRef, KeyFiguresState, PaperPdfAttachment, PdfFigureItem, PdfReferenceItem } from '../../types'
import { AskFocusContext, AskPanel } from './AskPanel'
import { CitationCard } from './CitationCard'
import { figureKey, FiguresPanel } from './FiguresPanel'
import { FigureViewer } from './FigureViewer'
import { HighlightsPanel } from './HighlightsPanel'
import { OutlinePanel } from './OutlinePanel'
import { PinnedFigureStrip } from './PinnedFigureStrip'
import { ReaderProps } from './readerProps'
import { ReferencesPanel } from './ReferencesPanel'
import { ResumePrompt, ResumeState } from './ResumePrompt'
import { SelectionPopover } from './SelectionPopover'
import { LinkClickEvent, OutlineItem, ReaderAppearance, useViewerBridge, ViewerMessage, ViewerSelection } from './useViewerBridge'

/**
 * The in-app PDF reader: Mozilla's PDF.js viewer with in-place save, plus a side panel
 * (Highlights, Outline, Figures, References, Ask), server-side resume, a selection
 * popover, app-theme appearance and save-conflict detection. It replaced the Classic
 * reader (retired 2026-12-10). Design: docs/plans/paperdesk-overhaul.md.
 */

const PANEL_DEFAULT = 320
const PANEL_MIN = 240
const PANEL_MAX = 560
const RESUME_AUTO_DAYS = 30
const POSITION_SAVE_MS = 1500

const LS = {
  panelWidth: 'rf-reader-panel-width',
  panelOpen: 'rf-reader-panel-open',
  panelTab: 'rf-reader-panel-tab',
  appearance: 'rf-reader-appearance',
}

type PanelTab = 'highlights' | 'outline' | 'figures' | 'refs' | 'ask'

function normalizeFigText(raw: string): string {
  const m = raw.match(/^(Supplementary\s+Fig(?:ure)?\.?|Extended\s+Data\s+Fig(?:ure)?\.?|Fig(?:ure)?\.?|Table)\s*(S?\d+[a-z]?)/i)
  if (!m) return ''
  const p = m[1].toLowerCase().replace(/\s+/g, ' ').trim()
  const n = m[2].replace(/^s/i, 'S')
  if (p.startsWith('table')) return `Table ${n}`
  if (p.startsWith('supp')) return `Supplementary Fig. ${n}`
  if (p.startsWith('ext')) return `Extended Data Fig. ${n}`
  return `Figure ${n}`
}

function lsGet(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function lsSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // private mode / storage full: preferences just don't persist
  }
}

const clampWidth = (w: number) => Math.round(Math.min(PANEL_MAX, Math.max(PANEL_MIN, w)))

/** Reader appearance mirrors the app theme (single source of truth: `rf-theme` in App.tsx). */
function initialAppearance(): ReaderAppearance {
  const root = document.documentElement.classList
  if (root.contains('dark')) return 'night'
  if (root.contains('theme-sepia')) return 'sepia'
  return 'normal'
}

/** SQLite `datetime('now')` is UTC without a zone marker. */
function parseSqliteUtc(value?: string): Date | null {
  if (!value) return null
  const d = new Date(value.replace(' ', 'T') + 'Z')
  return Number.isNaN(d.getTime()) ? null : d
}

interface SavedPosition {
  page: number
  top?: number | null
  at: Date | null
}

interface ViewSpec {
  pdfId: number
  /** Cache-buster for the PDF URL; a new value reloads the viewer. */
  nonce: number
  /** Page the viewer opens on (passed as #page=N, which also overrides PDF.js's own view history). */
  initialPage: number
  resume: ResumeState | null
}

function serverPosition(pdf?: PaperPdfAttachment): SavedPosition | null {
  if (!pdf || !pdf.last_page) return null
  return { page: pdf.last_page, top: pdf.last_position?.top ?? null, at: parseSqliteUtc(pdf.last_opened_at) }
}

function planView(pdfId: number, pos: SavedPosition | null): ViewSpec {
  const base = { pdfId, nonce: Date.now() }
  if (!pos || pos.page <= 1) return { ...base, initialPage: 1, resume: null }
  const ageDays = pos.at ? (Date.now() - pos.at.getTime()) / 86_400_000 : Infinity
  if (ageDays <= RESUME_AUTO_DAYS) {
    return { ...base, initialPage: pos.page, resume: { page: pos.page, top: pos.top, mode: 'auto', when: pos.at } }
  }
  return { ...base, initialPage: 1, resume: { page: pos.page, top: pos.top, mode: 'prompt', when: pos.at } }
}

const iconBtn =
  'p-1.5 rounded-md border bg-stone-800 border-stone-700 text-stone-300 hover:bg-stone-700 hover:text-white transition inline-flex items-center'

export const ReaderShell: React.FC<ReaderProps> = ({
  paperSlug,
  paperTitle,
  pdfs,
  initialPdfId,
  onClose,
  onSaved,
  onAppendNotes,
  onOpenPaper,
}) => {
  const pdfsRef = useRef(pdfs)
  pdfsRef.current = pdfs
  // Positions reached during this session win over the (possibly stale) `pdfs` prop.
  const sessionPositions = useRef(new Map<number, SavedPosition>())
  const positionFor = (pdfId: number) =>
    sessionPositions.current.get(pdfId) ?? serverPosition(pdfsRef.current.find((p) => p.id === pdfId))

  const [view, setView] = useState<ViewSpec>(() => planView(initialPdfId, positionFor(initialPdfId)))
  const [resume, setResume] = useState<ResumeState | null>(view.resume)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState<string | null>(null)
  const [saveErr, setSaveErr] = useState<string | null>(null)
  const [conflict, setConflict] = useState<{ currentSha: string } | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [appearance, setAppearance] = useState<ReaderAppearance>(initialAppearance)
  const [panelOpen, setPanelOpen] = useState(() => lsGet(LS.panelOpen) !== '0')
  const [panelTab, setPanelTab] = useState<PanelTab>(() => {
    const saved = lsGet(LS.panelTab)
    return saved === 'outline' || saved === 'figures' || saved === 'refs' || saved === 'ask' ? saved : 'highlights'
  })
  const [panelWidth, setPanelWidth] = useState(() => clampWidth(Number(lsGet(LS.panelWidth)) || PANEL_DEFAULT))
  // Once opened, Ask stays mounted (hidden) while another tab shows, so a question in flight,
  // a draft and the conversation survive a look at Highlights or Figures.
  const [askMounted, setAskMounted] = useState(() => panelTab === 'ask')
  useEffect(() => {
    if (panelTab === 'ask') setAskMounted(true)
  }, [panelTab])
  const [dragging, setDragging] = useState(false)
  const [outline, setOutline] = useState<OutlineItem[] | null>(null)
  const [selection, setSelection] = useState<ViewerSelection | null>(null)
  const [currentPage, setCurrentPage] = useState(view.initialPage)
  const [currentTop, setCurrentTop] = useState<number | null>(null)
  const [viewerSize, setViewerSize] = useState({ width: 0, height: 0 })

  // Phase 3: Figures, References, Citation Card, Floating Window, Pinning & Ask
  const [pdfFigures, setPdfFigures] = useState<PdfFigureItem[]>([])
  const [allPaperFigures, setAllPaperFigures] = useState<PdfFigureItem[]>([])
  const [figuresLoading, setFiguresLoading] = useState(false)
  const [figureNotice, setFigureNotice] = useState<string | null>(null)
  const [keyFigures, setKeyFigures] = useState<KeyFiguresState | null>(null)
  const [keyFiguresBusy, setKeyFiguresBusy] = useState(false)
  const [openFigure, setOpenFigure] = useState<PdfFigureItem | null>(null)
  const [pinnedFigKey, setPinnedFigKey] = useState<string | null>(() => lsGet(`rf-pinned-figure:${view.pdfId}`))
  const [references, setReferences] = useState<PdfReferenceItem[]>([])
  const [refsLoading, setRefsLoading] = useState(false)
  const [activeCitation, setActiveCitation] = useState<PdfReferenceItem | null>(null)
  const [askFocus, setAskFocus] = useState<AskFocusContext | null>(null)

  const iframeRef = useRef<HTMLIFrameElement | null>(null)
  const viewerAreaRef = useRef<HTMLDivElement | null>(null)

  const activePdf = pdfs.find((p) => p.id === view.pdfId) || pdfs[0]
  const catalogList = allPaperFigures.length > 0 ? allPaperFigures : pdfFigures
  const pinnedFigure = useMemo(
    () => (pinnedFigKey ? catalogList.find((f) => figureKey(f) === pinnedFigKey) || null : null),
    [catalogList, pinnedFigKey],
  )

  // ---- Resume position: throttled saves while reading, flushed on close/switch ----
  const pendingPos = useRef<{ pdfId: number; page: number; top?: number | null } | null>(null)
  const posTimer = useRef<number | null>(null)

  const flushPosition = useCallback(
    (keepalive = false) => {
      if (posTimer.current !== null) {
        window.clearTimeout(posTimer.current)
        posTimer.current = null
      }
      const p = pendingPos.current
      if (!p) return
      pendingPos.current = null
      api.savePdfPosition(paperSlug, p.pdfId, { page: p.page, top: p.top ?? null }, { keepalive }).catch(() => {})
    },
    [paperSlug],
  )

  useEffect(() => {
    const onPageHide = () => flushPosition(true)
    window.addEventListener('pagehide', onPageHide)
    return () => {
      window.removeEventListener('pagehide', onPageHide)
      flushPosition(true)
    }
  }, [flushPosition])

  // ---- Bridge ----
  const send = useViewerBridge(iframeRef, (msg: ViewerMessage) => {
    switch (msg.type) {
      case 'RF_VIEWER_READY':
        send({ type: 'RF_SET_APPEARANCE', mode: appearance })
        send({ type: 'RF_SET_CATALOG', figureLabels: catalogList.map((f) => f.label) })
        if (resume?.mode === 'auto' && resume.top != null) {
          send({ type: 'RF_GOTO', page: resume.page, top: resume.top, user: false })
        }
        break
      case 'RF_DIRTY_STATE':
        setDirty(Boolean(msg.dirty))
        if (msg.dirty) {
          setSaveMsg(null)
          setSaveErr(null)
        }
        break
      case 'RF_SAVE_START':
        setSaving(true)
        setSaveErr(null)
        setSaveMsg(null)
        break
      case 'RF_SAVE_RESULT':
        setSaving(false)
        if (msg.ok) {
          setDirty(false)
          setConflict(null)
          const n = Number(msg.annotations_count || 0)
          setSaveMsg(n > 0 ? `Saved · ${n} note${n === 1 ? '' : 's'} indexed` : 'Saved to library')
          onSaved()
        } else if (msg.conflict) {
          setConflict({ currentSha: msg.current_sha256 || '' })
        } else {
          setSaveErr(msg.error || 'Save failed')
        }
        break
      case 'RF_PAGE_CHANGED': {
        setCurrentPage(msg.page)
        setCurrentTop(msg.top ?? null)
        if (!msg.user) break
        const pos = { pdfId: view.pdfId, page: msg.page, top: msg.top ?? null }
        sessionPositions.current.set(view.pdfId, { page: msg.page, top: msg.top ?? null, at: new Date() })
        pendingPos.current = pos
        if (posTimer.current === null) {
          posTimer.current = window.setTimeout(() => {
            posTimer.current = null
            flushPosition()
          }, POSITION_SAVE_MS)
        }
        break
      }
      case 'RF_SELECTION':
        setSelection(msg.selection)
        break
      case 'RF_OUTLINE':
        setOutline(Array.isArray(msg.items) ? msg.items : [])
        break
      case 'RF_LINK_CLICK':
        handleLinkClick(msg)
        break
    }
  })

  const loadFigures = useCallback(
    async (refresh = false) => {
      if (!activePdf) return
      setFiguresLoading(true)
      try {
        const res = await api.paperPdfFigures(paperSlug, activePdf.id, refresh)
        const figs: PdfFigureItem[] = res.figures || []
        const allFigs: PdfFigureItem[] = res.all_paper_figures || figs
        setPdfFigures(figs)
        setAllPaperFigures(allFigs)
        setKeyFigures(res.key_figures || null)
        send({ type: 'RF_SET_CATALOG', figureLabels: allFigs.map((f) => f.label) })
        const savedPin = lsGet(`rf-pinned-figure:${activePdf.id}`)
        if (savedPin && !allFigs.some((f) => figureKey(f) === savedPin)) {
          lsSet(`rf-pinned-figure:${activePdf.id}`, '')
          setPinnedFigKey(null)
        }
      } catch {
        setPdfFigures([])
      } finally {
        setFiguresLoading(false)
      }
    },
    [paperSlug, activePdf?.id, send],
  )

  // Key figures shown on the paper page: star figures here to choose them (stored server-side).
  const saveKeyFigures = async (body: { items?: KeyFigureRef[]; auto?: boolean }) => {
    setKeyFiguresBusy(true)
    try {
      const res = await api.setKeyFigures(paperSlug, body)
      setKeyFigures(res.key_figures)
      onSaved()
    } catch (e) {
      setFigureNotice(`Could not update key figures: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setKeyFiguresBusy(false)
    }
  }

  const toggleKeyFigure = (fig: PdfFigureItem) => {
    if (!keyFigures || keyFiguresBusy) return
    const refKey = (r: KeyFigureRef) => `${r.pdf_id}:${r.page}:${r.label}`
    const current = keyFigures.source === 'auto' || keyFigures.source === 'user' ? keyFigures.items : []
    const isKey = current.some((r) => refKey(r) === figureKey(fig))
    if (!isKey && keyFigures.source === 'curated') {
      if (!confirm("This paper's key figures were hand-picked (for example in a deep read). Replace them with your choice here?")) return
    }
    const next = isKey
      ? current.filter((r) => refKey(r) !== figureKey(fig))
      : [...current, { pdf_id: fig.pdf_id, page: fig.page, label: fig.label }]
    if (next.length > keyFigures.max) {
      setFigureNotice(`Up to ${keyFigures.max} key figures: unstar one first.`)
      return
    }
    // Keep the catalog's order (primary PDF first, then page) on the paper page.
    const order = new Map(catalogList.map((f, i) => [figureKey(f), i]))
    next.sort((a, b) => (order.get(refKey(a)) ?? 1e9) - (order.get(refKey(b)) ?? 1e9))
    saveKeyFigures({ items: next })
  }

  const loadReferences = useCallback(
    async (refresh = false) => {
      if (!activePdf) return
      setRefsLoading(true)
      try {
        const res = await api.paperPdfReferences(paperSlug, activePdf.id, refresh)
        setReferences(res.references || [])
      } catch {
        setReferences([])
      } finally {
        setRefsLoading(false)
      }
    },
    [paperSlug, activePdf?.id],
  )

  const handleLinkClick = (msg: LinkClickEvent) => {
    const matchByLabelText = (rawText: string): PdfFigureItem | null => {
      const norm = normalizeFigText(rawText)
      if (!norm) return null
      const exact = catalogList.find((f) => f.label.toLowerCase() === norm.toLowerCase())
      if (exact) return exact
      const base = norm.replace(/[a-z]$/i, '')
      return catalogList.find((f) => f.label.toLowerCase() === base.toLowerCase()) || null
    }

    if (msg.kind === 'text_mention') {
      const hit = matchByLabelText(msg.text)
      if (hit) {
        setOpenFigure(hit)
      } else {
        setPanelOpen(true)
        setPanelTab('figures')
        setFigureNotice(`Could not match "${msg.text}" to a detected figure in the catalog.`)
      }
      return
    }

    // Internal link: 1) check figure label text or destination hitting a figure box
    const byText = matchByLabelText(msg.text)
    if (byText) {
      setOpenFigure(byText)
      return
    }
    if (msg.page > 0) {
      const byBox = catalogList.find((f) => {
        if (f.pdf_id !== activePdf?.id || f.page !== msg.page || f.bbox.length !== 4) return false
        const [x0, y0, x1, y1] = f.bbox
        const yHit = msg.y == null || (msg.y >= y0 - 24 && msg.y <= y1 + 48)
        const xHit = msg.x == null || (msg.x >= x0 - 24 && msg.x <= x1 + 24)
        return yHit && xHit
      })
      if (byBox) {
        setOpenFigure(byBox)
        return
      }
    }
    if (/^(?:Supplementary\s+Fig|Extended\s+Data\s+Fig|Fig(?:ure)?|Table)\b/i.test(msg.text || '')) {
      setPanelOpen(true)
      setPanelTab('figures')
      setFigureNotice(`Could not match "${msg.text}" in the figure catalog.`)
      return
    }

    // 2) Check bibliography entries near destination
    if (msg.page > 0 && references.length > 0) {
      const samePage = references.filter((r) => r.page === msg.page && r.bbox.length === 4)
      let hitRef: PdfReferenceItem | null = null
      if (msg.y != null) {
        const yTol = 26 // ~3% of standard 792pt page height
        const colMatches = samePage.filter((r) => {
          const [x0, y0, x1, y1] = r.bbox
          const yClose = msg.y! >= y0 - yTol && msg.y! <= y1 + yTol
          const xClose = msg.x == null || (msg.x >= x0 - 40 && msg.x <= x1 + 40)
          return yClose && xClose
        })
        if (colMatches.length > 0) hitRef = colMatches[0]
      }
      if (!hitRef && samePage.length > 0 && /^\[?\d+\]?$/.test((msg.text || '').trim())) {
        const num = (msg.text || '').replace(/[^\d]/g, '')
        hitRef = references.find((r) => r.label.replace(/[^\d]/g, '') === num) || null
      }
      if (hitRef) {
        setActiveCitation(hitRef)
        return
      }
    }

    // 3) Default internal PDF jump (TOC, sections, equations)
    if (msg.page > 0) goto(msg.page, msg.y ?? null)
  }

  // A new view (other PDF, reload) starts from a clean slate.
  useEffect(() => {
    setResume(view.resume)
    setDirty(false)
    setSaving(false)
    setConflict(null)
    setOutline(null)
    setSelection(null)
    setCurrentPage(view.initialPage)
    setCurrentTop(null)
    setOpenFigure(null)
    setActiveCitation(null)
    setFigureNotice(null)
    setPinnedFigKey(lsGet(`rf-pinned-figure:${view.pdfId}`) || null)
    loadFigures(false)
    loadReferences(false)
  }, [view])

  useEffect(() => {
    if (!saveMsg) return
    const t = window.setTimeout(() => setSaveMsg(null), 5000)
    return () => window.clearTimeout(t)
  }, [saveMsg])

  useEffect(() => {
    const el = viewerAreaRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setViewerSize({ width: el.clientWidth, height: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => lsSet(LS.panelWidth, String(panelWidth)), [panelWidth])
  useEffect(() => lsSet(LS.panelOpen, panelOpen ? '1' : '0'), [panelOpen])
  useEffect(() => lsSet(LS.panelTab, panelTab), [panelTab])

  // ---- Actions ----
  const goto = (page: number, top?: number | null) => {
    setSelection(null)
    setResume(null)
    send({ type: 'RF_GOTO', page, top: top ?? null, user: true })
  }

  const triggerSave = (force = false) => {
    setConflict(null)
    send({ type: 'RF_SAVE_PDF', force })
  }

  const changeAppearance = (mode: ReaderAppearance) => {
    setAppearance(mode)
    send({ type: 'RF_SET_APPEARANCE', mode })
    // Switch the whole app theme so the main interface and the reader stay consistent.
    const theme = mode === 'night' ? 'dark' : mode === 'sepia' ? 'sepia' : 'light'
    window.dispatchEvent(new CustomEvent('rf-set-theme', { detail: theme }))
  }

  // Follow theme changes made elsewhere (App toggle, other tabs via the same class).
  useEffect(() => {
    const obs = new MutationObserver(() => {
      const next = initialAppearance()
      setAppearance((prev) => (prev === next ? prev : next))
    })
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    return () => obs.disconnect()
  }, [])

  const confirmDiscard = (question: string) => !dirty || confirm(question)

  const handleClose = () => {
    if (!confirmDiscard('You have unsaved PDF highlights/notes. Close without saving?')) return
    flushPosition(true)
    onClose()
  }

  const switchPdf = (nextId: number) => {
    if (nextId === view.pdfId) return
    if (!confirmDiscard('You have unsaved annotations on this PDF. Switch anyway?')) return
    flushPosition(true)
    setSaveMsg(null)
    setSaveErr(null)
    setView(planView(nextId, positionFor(nextId)))
  }

  const reloadFromDisk = () => {
    if (!confirm('Reload the PDF from disk? Highlights you added here since the last save will be discarded.')) return
    flushPosition(true)
    setView({ pdfId: view.pdfId, nonce: Date.now(), initialPage: Math.max(1, currentPage), resume: null })
  }

  const runNotice = async <T,>(fn: () => Promise<T>, ok: string | ((result: T) => string), failPrefix: string) => {
    setSaveErr(null)
    try {
      const result = await fn()
      setSaveMsg(typeof ok === 'function' ? ok(result) : ok)
    } catch (e: any) {
      setSaveErr(`${failPrefix}: ${e?.message || e}`)
    }
  }

  const handleOpenNative = () =>
    runNotice(
      () => api.openPaperPdfNative(paperSlug, activePdf.id),
      'Opened in your PDF app — after saving there, use Sync Notes',
      'Could not open native app',
    )

  const handleReveal = () =>
    runNotice(() => api.revealPaperPdf(paperSlug, activePdf.id), 'Shown in Finder', 'Could not reveal file')

  const handleSync = async () => {
    setSyncing(true)
    await runNotice(
      async () => {
        const res = await api.syncPaperPdfAnnotations(paperSlug, activePdf.id)
        onSaved()
        return Number(res.count || 0)
      },
      (n) => `Synced ${n} highlight${n === 1 ? '' : 's'}`,
      'Sync failed',
    )
    setSyncing(false)
  }

  const handleCopyQuote = async (sel: ViewerSelection) => {
    await runNotice(() => navigator.clipboard.writeText(formatQuote(sel.text, sel.page)), 'Quote copied', 'Copy failed')
    setSelection(null)
  }

  const handleAddSelectionToNotes = async (sel: ViewerSelection) => {
    if (!onAppendNotes) return
    await runNotice(() => onAppendNotes(formatSelectionBlock(sel.text, sel.page)), 'Added to Personal Notes', 'Could not add note')
    setSelection(null)
  }

  const handleAppendAll = () => {
    if (!onAppendNotes || !activePdf.annotations?.length) return
    const n = activePdf.annotations.length
    return runNotice(
      () => onAppendNotes(formatAnnotationsBlock(activePdf.label, activePdf.annotations)),
      `Appended ${n} highlight${n === 1 ? '' : 's'} to Personal Notes`,
      'Could not append',
    )
  }

  const togglePinFigure = (fig: PdfFigureItem) => {
    const key = figureKey(fig)
    const next = pinnedFigKey === key ? null : key
    setPinnedFigKey(next)
    if (activePdf) lsSet(`rf-pinned-figure:${activePdf.id}`, next || '')
  }

  const locateFigure = (fig: PdfFigureItem) => {
    if (activePdf && fig.pdf_id !== activePdf.id) {
      switchPdf(fig.pdf_id)
      return
    }
    goto(fig.page, fig.bbox.length === 4 ? fig.bbox[3] : null)
  }

  // ---- Keyboard (parent window; the bridge handles ⌘S inside the viewer) ----
  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => {})
  keyHandler.current = (e: KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && (e.key === 's' || e.key === 'S')) {
      e.preventDefault()
      triggerSave()
    } else if (e.key === 'Escape') {
      if (selection) setSelection(null)
      else if (activeCitation) setActiveCitation(null)
      else if (openFigure) {
        if (pinnedFigKey !== figureKey(openFigure)) setOpenFigure(null)
      } else handleClose()
    }
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keyHandler.current(e)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // ---- Side panel resize (pointer + keyboard) ----
  const onHandlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault() // no text selection while dragging (this also skips the default focus)
    e.currentTarget.focus()
    const startX = e.clientX
    const startW = panelWidth
    setDragging(true)
    const move = (ev: PointerEvent) => setPanelWidth(clampWidth(startW + (startX - ev.clientX)))
    const up = () => {
      setDragging(false)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onHandleKeyDown = (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 64 : 16
    if (e.key === 'ArrowLeft') setPanelWidth((w) => clampWidth(w + step))
    else if (e.key === 'ArrowRight') setPanelWidth((w) => clampWidth(w - step))
    else if (e.key === 'Home') setPanelWidth(PANEL_MAX)
    else if (e.key === 'End') setPanelWidth(PANEL_MIN)
    else if (e.key === 'Enter') setPanelWidth(PANEL_DEFAULT)
    else return
    e.preventDefault()
  }

  const viewerSrc = useMemo(() => {
    if (!activePdf) return ''
    const fileUrl = `/${activePdf.file_path}?v=${view.nonce}`
    return (
      `/pdfjs/web/viewer.html?file=${encodeURIComponent(fileUrl)}` +
      `&rfSlug=${encodeURIComponent(paperSlug)}` +
      `&rfPdfId=${activePdf.id}` +
      `&rfFilename=${encodeURIComponent(activePdf.orig_filename || `${activePdf.label}.pdf`)}` +
      `&rfV2=1#page=${view.initialPage}`
    )
    // Only a new view may change the URL; prop refreshes after a save must not reload the viewer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, paperSlug])

  if (!activePdf) return null

  const annCount = activePdf.annotations_count || 0
  const appearanceButtons: { mode: ReaderAppearance; icon: React.ReactNode; label: string }[] = [
    { mode: 'normal', icon: <Sun className="w-3.5 h-3.5" />, label: 'Light theme' },
    { mode: 'sepia', icon: <BookOpenText className="w-3.5 h-3.5" />, label: 'Warm Sepia theme' },
    { mode: 'night', icon: <Moon className="w-3.5 h-3.5" />, label: 'Dark theme' },
  ]

  return (
    <div className="rf-reader fixed inset-0 z-[60] flex flex-col bg-stone-900">
      <header className="h-12 shrink-0 bg-stone-950 text-stone-100 border-b border-stone-800 px-3 flex items-center justify-between gap-3">
        <div className="min-w-0 flex items-center gap-2.5">
          <FileText className="w-4 h-4 text-rose-400 shrink-0" />
          <span className="text-xs font-medium text-stone-200 truncate max-w-[280px]" title={paperTitle}>
            {paperTitle}
          </span>
          {pdfs.length > 1 && (
            <div className="flex items-center gap-1 pl-2 border-l border-stone-800 overflow-x-auto no-scrollbar">
              {pdfs.map((p) => (
                <button
                  key={p.id}
                  onClick={() => switchPdf(p.id)}
                  className={`px-2 py-1 rounded text-[11px] font-medium whitespace-nowrap transition ${
                    p.id === activePdf.id ? 'bg-indigo-600 text-white' : 'bg-stone-800 text-stone-300 hover:bg-stone-700'
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {saveErr && (
            <span className="text-[11px] text-rose-300 bg-rose-950/70 border border-rose-800 px-2 py-0.5 rounded max-w-[260px] truncate" title={saveErr}>
              {saveErr}
            </span>
          )}
          {saveMsg && !saveErr && (
            <span className="text-[11px] text-emerald-300 bg-emerald-950/70 border border-emerald-800 px-2 py-0.5 rounded inline-flex items-center gap-1 max-w-[260px] truncate">
              <Check className="w-3 h-3 shrink-0" /> {saveMsg}
            </span>
          )}
          {dirty && !saving && (
            <span className="text-[11px] text-amber-300 inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-400" /> Unsaved
            </span>
          )}

          <button
            onClick={() => triggerSave()}
            disabled={saving}
            title="Save all highlights & notes directly back to Commonplace (⌘S)"
            className={`px-3 py-1.5 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition disabled:opacity-50 ${
              dirty ? 'bg-indigo-500 hover:bg-indigo-400 text-white shadow-sm' : 'bg-stone-800 hover:bg-stone-700 text-stone-100 border border-stone-700'
            }`}
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            {saving ? 'Saving...' : 'Save'}
          </button>

          <div role="group" aria-label="Page appearance" className="flex items-center rounded-md border border-stone-700 overflow-hidden">
            {appearanceButtons.map((b) => (
              <button
                key={b.mode}
                onClick={() => changeAppearance(b.mode)}
                title={b.label}
                aria-pressed={appearance === b.mode}
                className={`p-1.5 transition ${
                  appearance === b.mode ? 'bg-amber-500/20 text-amber-300' : 'bg-stone-800 text-stone-400 hover:bg-stone-700 hover:text-stone-200'
                }`}
              >
                {b.icon}
              </button>
            ))}
          </div>

          <button onClick={handleOpenNative} title="Plan B: open the file in Preview / your default PDF app" className={`${iconBtn} gap-1 px-2 text-xs`}>
            <AppWindow className="w-3.5 h-3.5" /> Native
          </button>
          <button onClick={handleReveal} title="Reveal this PDF file in Finder" className={iconBtn}>
            <FolderOpen className="w-3.5 h-3.5" />
          </button>
          <a
            href={api.paperPdfDownloadUrl(paperSlug, activePdf.id)}
            download
            title={dirty ? 'Save As… downloads the last saved file (save first to include new highlights)' : 'Save As… (download a copy)'}
            className={iconBtn}
          >
            <Download className="w-3.5 h-3.5" />
          </a>
          <button
            onClick={() => setPanelOpen((o) => !o)}
            title={panelOpen ? 'Hide side panel' : 'Show highlights & outline'}
            aria-pressed={panelOpen}
            className={iconBtn}
          >
            {panelOpen ? <PanelRightClose className="w-3.5 h-3.5" /> : <PanelRightOpen className="w-3.5 h-3.5" />}
          </button>
          <button onClick={handleClose} title="Close reader (Esc)" className="p-1.5 rounded-md hover:bg-stone-800 text-stone-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      </header>

      {conflict && (
        <div role="alert" className="shrink-0 px-4 py-2 bg-amber-950 border-b border-amber-800 text-amber-100 text-xs flex items-center gap-3">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
          <span className="flex-1">
            This PDF changed on disk after you opened it (for example, edited in Preview). Saving now would replace those changes.
          </span>
          <button onClick={reloadFromDisk} className="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-medium">
            Reload from disk
          </button>
          <button
            onClick={() => triggerSave(true)}
            className="px-2.5 py-1 rounded border border-amber-600 hover:bg-amber-900 text-amber-100"
            title="Replace the file on disk with the version open in this reader"
          >
            Overwrite with this version
          </button>
          <button onClick={() => setConflict(null)} className="p-1 rounded hover:bg-amber-900" title="Dismiss">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      <div className="flex-1 min-h-0 flex">
        <div ref={viewerAreaRef} className="relative flex-1 min-w-0">
          <iframe
            ref={iframeRef}
            key={`${view.pdfId}-${view.nonce}`}
            src={viewerSrc}
            title={`${paperTitle} — ${activePdf.label}`}
            className="absolute inset-0 w-full h-full border-0 bg-stone-800"
          />
          {resume && (
            <ResumePrompt
              resume={resume}
              onResume={() => goto(resume.page, resume.top)}
              onStartOver={() => goto(1)}
              onDismiss={() => setResume(null)}
            />
          )}
          {selection && (
            <SelectionPopover
              selection={selection}
              bounds={viewerSize}
              onCopy={() => handleCopyQuote(selection)}
              onAddToNotes={onAppendNotes ? () => handleAddSelectionToNotes(selection) : undefined}
              onAsk={() => {
                setAskFocus({ selection: { page: selection.page, text: selection.text } })
                setPanelOpen(true)
                setPanelTab('ask')
                setSelection(null)
              }}
              onDismiss={() => setSelection(null)}
            />
          )}
          {openFigure && (
            <FigureViewer
              figure={openFigure}
              figures={catalogList}
              bounds={viewerSize}
              isPinned={pinnedFigKey === figureKey(openFigure)}
              onSelectFigure={setOpenFigure}
              onPinToggle={togglePinFigure}
              onLocate={locateFigure}
              onAsk={(fig) => {
                setAskFocus({ figure: { label: fig.label, caption: fig.caption, page: fig.page } })
                setPanelOpen(true)
                setPanelTab('ask')
              }}
              onClose={() => setOpenFigure(null)}
            />
          )}
          {activeCitation && (
            <CitationCard
              reference={activeCitation}
              onGotoReference={(r) => {
                setActiveCitation(null)
                if (r.page > 0) goto(r.page, r.bbox?.[3] ?? null)
              }}
              onOpenLibraryPaper={onOpenPaper}
              onImported={(idx, impSlug) => {
                setReferences((prev) =>
                  prev.map((r) => (r.idx === idx ? { ...r, paper_slug: impSlug, paper_title: r.text.slice(0, 80) } : r)),
                )
                setActiveCitation((prev) => (prev && prev.idx === idx ? { ...prev, paper_slug: impSlug } : prev))
              }}
              onDismiss={() => setActiveCitation(null)}
            />
          )}
        </div>

        {panelOpen && (
          <>
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize side panel"
              aria-valuemin={PANEL_MIN}
              aria-valuemax={PANEL_MAX}
              aria-valuenow={panelWidth}
              tabIndex={0}
              onPointerDown={onHandlePointerDown}
              onKeyDown={onHandleKeyDown}
              onDoubleClick={() => setPanelWidth(PANEL_DEFAULT)}
              title="Drag to resize · double-click to reset"
              className="w-1.5 shrink-0 cursor-col-resize bg-stone-900 hover:bg-indigo-600/60 focus-visible:bg-indigo-500 outline-none transition-colors"
            />
            <aside style={{ width: panelWidth }} className="shrink-0 bg-stone-950 border-l border-stone-800 flex flex-col min-h-0 text-stone-200">
              {pinnedFigure && (
                <PinnedFigureStrip
                  figure={pinnedFigure}
                  onExpand={() => setOpenFigure(pinnedFigure)}
                  onLocate={() => locateFigure(pinnedFigure)}
                  onUnpin={() => togglePinFigure(pinnedFigure)}
                />
              )}
              <div role="tablist" aria-label="Reader panels" className="shrink-0 flex border-b border-stone-800">
                {(
                  [
                    { id: 'highlights', label: annCount ? `Notes (${annCount})` : 'Notes', icon: <Highlighter className="w-3 h-3" /> },
                    { id: 'outline', label: 'Outline', icon: <ListTree className="w-3 h-3" /> },
                    { id: 'figures', label: catalogList.length ? `Figs (${catalogList.length})` : 'Figs', icon: <ImageIcon className="w-3 h-3" /> },
                    { id: 'refs', label: references.length ? `Refs (${references.length})` : 'Refs', icon: <BookOpen className="w-3 h-3" /> },
                    { id: 'ask', label: 'Ask', icon: <Sparkles className="w-3 h-3" /> },
                  ] as { id: PanelTab; label: string; icon: React.ReactNode }[]
                ).map((t) => (
                  <button
                    key={t.id}
                    role="tab"
                    aria-selected={panelTab === t.id}
                    onClick={() => setPanelTab(t.id)}
                    className={`flex-1 px-1.5 py-2 text-[11px] font-medium inline-flex items-center justify-center gap-1 border-b-2 transition whitespace-nowrap ${
                      panelTab === t.id ? 'border-indigo-500 text-white' : 'border-transparent text-stone-400 hover:text-stone-200'
                    }`}
                  >
                    {t.icon} {t.label}
                  </button>
                ))}
              </div>
              <div role="tabpanel" className="flex-1 min-h-0">
                {panelTab === 'highlights' && (
                  <HighlightsPanel
                    pdf={activePdf}
                    dirty={dirty}
                    syncing={syncing}
                    onGoto={goto}
                    onSync={handleSync}
                    onAppendAll={onAppendNotes ? handleAppendAll : undefined}
                  />
                )}
                {panelTab === 'outline' && (
                  <OutlinePanel items={outline} currentPage={currentPage} currentTop={currentTop} onGoto={goto} />
                )}
                {panelTab === 'figures' && (
                  <FiguresPanel
                    figures={catalogList}
                    loading={figuresLoading}
                    notice={figureNotice}
                    pinnedKey={pinnedFigKey}
                    onDismissNotice={() => setFigureNotice(null)}
                    onRefresh={() => loadFigures(true)}
                    onOpenFigure={setOpenFigure}
                    onPinFigure={togglePinFigure}
                    onLocateFigure={locateFigure}
                    keyFigures={keyFigures}
                    keyFiguresBusy={keyFiguresBusy}
                    onToggleKeyFigure={toggleKeyFigure}
                    onResetKeyFigures={() => saveKeyFigures({ auto: true })}
                  />
                )}
                {panelTab === 'refs' && (
                  <ReferencesPanel
                    references={references}
                    loading={refsLoading}
                    onRefresh={() => loadReferences(true)}
                    onGoto={goto}
                    onOpenLibraryPaper={onOpenPaper}
                    onImportedRef={(idx, impSlug) => {
                      setReferences((prev) =>
                        prev.map((r) => (r.idx === idx ? { ...r, paper_slug: impSlug, paper_title: r.text.slice(0, 80) } : r)),
                      )
                    }}
                  />
                )}
                {(askMounted || panelTab === 'ask') && (
                  <div className={panelTab === 'ask' ? 'h-full' : 'hidden'}>
                    <AskPanel
                      paperSlug={paperSlug}
                      pdfId={activePdf.id}
                      currentPage={currentPage}
                      focusContext={askFocus}
                      onClearFocus={() => setAskFocus(null)}
                      onAppendNotes={onAppendNotes}
                    />
                  </div>
                )}
              </div>
            </aside>
          </>
        )}
      </div>

      {/* While dragging, cover the iframe so pointer events keep reaching this document. */}
      {dragging && <div className="fixed inset-0 z-[70] cursor-col-resize" />}
    </div>
  )
}
