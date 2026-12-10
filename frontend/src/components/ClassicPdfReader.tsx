import React, { useEffect, useRef, useState } from 'react'
import { AppWindow, Check, Download, FileText, FolderOpen, Loader2, Moon, Save, Sun, X } from 'lucide-react'
import { api } from '../api'
import { ReaderProps, ReaderSwitchProps } from './reader/readerProps'

/** The original in-app reader (default until Reader v2 graduates). */
export const ClassicPdfReader: React.FC<ReaderProps & ReaderSwitchProps> = ({
  paperSlug,
  paperTitle,
  pdfs,
  initialPdfId,
  onClose,
  onSaved,
  onSwitchVersion,
}) => {
  const [activePdfId, setActivePdfId] = useState<number>(initialPdfId)
  const [cacheBust, setCacheBust] = useState<number>(() => Date.now())
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState<string | null>(null)
  const [saveErr, setSaveErr] = useState<string | null>(null)
  const [nightPage, setNightPage] = useState<boolean>(() => {
    try {
      return document.documentElement.classList.contains('dark')
    } catch {
      return false
    }
  })
  const iframeRef = useRef<HTMLIFrameElement | null>(null)

  const activePdf = pdfs.find((p) => p.id === activePdfId) || pdfs[0]

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.origin !== window.location.origin || !e.data || typeof e.data !== 'object') return
      const msg = e.data
      if (msg.type === 'RF_VIEWER_READY') {
        if (nightPage) {
          iframeRef.current?.contentWindow?.postMessage({ type: 'RF_SET_NIGHT', night: true }, window.location.origin)
        }
      } else if (msg.type === 'RF_DIRTY_STATE') {
        setDirty(Boolean(msg.dirty))
        if (msg.dirty) {
          setSaveMsg(null)
          setSaveErr(null)
        }
      } else if (msg.type === 'RF_SAVE_START') {
        setSaving(true)
        setSaveErr(null)
        setSaveMsg(null)
      } else if (msg.type === 'RF_SAVE_RESULT') {
        setSaving(false)
        if (msg.ok) {
          setDirty(false)
          const n = Number(msg.annotations_count || 0)
          setSaveMsg(n > 0 ? `Saved · ${n} note${n === 1 ? '' : 's'} indexed` : 'Saved to library')
          onSaved()
        } else {
          setSaveErr(msg.error || 'Save failed')
        }
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [nightPage, onSaved])

  // Also intercept Cmd+S when focus is on the parent top bar
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === 's' || e.key === 'S')) {
        e.preventDefault()
        triggerSave()
      } else if (e.key === 'Escape') {
        handleClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [dirty])

  const triggerSave = () => {
    iframeRef.current?.contentWindow?.postMessage({ type: 'RF_SAVE_PDF' }, window.location.origin)
  }

  const toggleNight = () => {
    const next = !nightPage
    setNightPage(next)
    iframeRef.current?.contentWindow?.postMessage({ type: 'RF_SET_NIGHT', night: next }, window.location.origin)
  }

  const switchPdf = (nextId: number) => {
    if (nextId === activePdfId) return
    if (dirty && !confirm('You have unsaved annotations on this PDF. Switch anyway?')) return
    setDirty(false)
    setSaveMsg(null)
    setSaveErr(null)
    setActivePdfId(nextId)
    setCacheBust(Date.now())
  }

  const handleClose = () => {
    if (dirty && !confirm('You have unsaved PDF highlights/notes. Close without saving?')) return
    onClose()
  }

  const handleReveal = async () => {
    if (!activePdf) return
    try {
      await api.revealPaperPdf(paperSlug, activePdf.id)
      setSaveMsg('Shown in Finder')
    } catch (e: any) {
      setSaveErr(e.message || 'Could not reveal file')
    }
  }

  const handleSwitchVersion = () => {
    if (!onSwitchVersion) return
    if (dirty && !confirm('You have unsaved PDF highlights/notes. Switch to Reader v2 without saving?')) return
    onSwitchVersion()
  }

  const handleOpenNative = async () => {
    if (!activePdf) return
    try {
      await api.openPaperPdfNative(paperSlug, activePdf.id)
      setSaveMsg('Opened in native PDF app')
    } catch (e: any) {
      setSaveErr(e.message || 'Could not open native app')
    }
  }

  if (!activePdf) return null

  const fileUrl = `/${activePdf.file_path}?v=${cacheBust}`
  const viewerSrc =
    `/pdfjs/web/viewer.html?file=${encodeURIComponent(fileUrl)}` +
    `&rfSlug=${encodeURIComponent(paperSlug)}` +
    `&rfPdfId=${activePdf.id}` +
    `&rfFilename=${encodeURIComponent(activePdf.orig_filename || `${activePdf.label}.pdf`)}`

  return (
    <div className="fixed inset-0 z-[60] flex flex-col bg-stone-900">
      {/* Compact Reader Toolbar */}
      <header className="h-12 shrink-0 bg-stone-950 text-stone-100 border-b border-stone-800 px-4 flex items-center justify-between gap-3">
        <div className="min-w-0 flex items-center gap-3">
          <div className="flex items-center gap-2 min-w-0">
            <FileText className="w-4 h-4 text-rose-400 shrink-0" />
            <span className="text-xs font-medium text-stone-200 truncate max-w-[340px]" title={paperTitle}>
              {paperTitle}
            </span>
          </div>

          {pdfs.length > 1 && (
            <div className="flex items-center gap-1 pl-2 border-l border-stone-800 overflow-x-auto no-scrollbar">
              {pdfs.map((p) => (
                <button
                  key={p.id}
                  onClick={() => switchPdf(p.id)}
                  className={`px-2 py-1 rounded text-[11px] font-medium whitespace-nowrap transition ${
                    p.id === activePdf.id
                      ? 'bg-indigo-600 text-white'
                      : 'bg-stone-800 text-stone-300 hover:bg-stone-700'
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {saveErr && (
            <span className="text-[11px] text-rose-300 bg-rose-950/70 border border-rose-800 px-2 py-0.5 rounded">
              {saveErr}
            </span>
          )}
          {saveMsg && !saveErr && (
            <span className="text-[11px] text-emerald-300 bg-emerald-950/70 border border-emerald-800 px-2 py-0.5 rounded inline-flex items-center gap-1">
              <Check className="w-3 h-3" /> {saveMsg}
            </span>
          )}
          {dirty && !saving && (
            <span className="text-[11px] text-amber-300 inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-400" /> Unsaved
            </span>
          )}

          <button
            onClick={triggerSave}
            disabled={saving}
            title="Save all highlights & notes directly back to Commonplace (Cmd+S)"
            className={`px-3 py-1.5 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition disabled:opacity-50 ${
              dirty
                ? 'bg-indigo-500 hover:bg-indigo-400 text-white shadow-sm'
                : 'bg-stone-800 hover:bg-stone-700 text-stone-100 border border-stone-700'
            }`}
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            {saving ? 'Saving...' : 'Save to Library'}
          </button>

          <button
            onClick={toggleNight}
            title={nightPage ? 'Normal white PDF pages' : 'Invert PDF pages for night reading'}
            className={`p-1.5 rounded-md border transition ${
              nightPage
                ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                : 'bg-stone-800 border-stone-700 text-stone-300 hover:bg-stone-700'
            }`}
          >
            {nightPage ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
          </button>

          <button
            onClick={handleOpenNative}
            title="Plan B: Open actual PDF file in macOS Preview / default PDF app"
            className="px-2.5 py-1.5 rounded-md text-xs bg-stone-800 hover:bg-stone-700 text-stone-200 border border-stone-700 inline-flex items-center gap-1"
          >
            <AppWindow className="w-3.5 h-3.5" /> Native App
          </button>

          <button
            onClick={handleReveal}
            title="Reveal this PDF file in Finder"
            className="p-1.5 rounded-md bg-stone-800 hover:bg-stone-700 text-stone-300 border border-stone-700"
          >
            <FolderOpen className="w-3.5 h-3.5" />
          </button>

          <a
            href={api.paperPdfDownloadUrl(paperSlug, activePdf.id)}
            download
            title="Save As… (download a copy of the saved file)"
            className="p-1.5 rounded-md bg-stone-800 hover:bg-stone-700 text-stone-300 border border-stone-700"
          >
            <Download className="w-3.5 h-3.5" />
          </a>

          {onSwitchVersion && (
            <button
              onClick={handleSwitchVersion}
              title="Try Reader v2: highlights & outline panel, resume where you left off, sepia mode"
              className="px-2.5 py-1.5 rounded-md text-xs bg-indigo-950 hover:bg-indigo-900 text-indigo-200 border border-indigo-800"
            >
              Try Reader v2
            </button>
          )}

          <button
            onClick={handleClose}
            title="Close PDF Reader (Esc)"
            className="p-1.5 rounded-md hover:bg-stone-800 text-stone-400 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Pre-Built Mozilla PDF.js Viewer (Highlight, FreeText Notes, Draw, Search, Thumbnails, Outline) */}
      <iframe
        ref={iframeRef}
        key={`${activePdf.id}-${cacheBust}`}
        src={viewerSrc}
        title={`${paperTitle} — ${activePdf.label}`}
        className="flex-1 w-full border-0 bg-stone-800"
      />
    </div>
  )
}
