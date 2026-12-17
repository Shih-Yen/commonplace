import React, { useEffect, useRef, useState } from 'react'
import {
  AppWindow,
  ArrowLeft,
  Archive,
  ArchiveRestore,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  FolderOpen,
  Highlighter,
  Pencil,
  Pin,
  RefreshCw,
  Star,
  ThumbsDown,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { api } from '../api'
import { PaperDetail, PaperPdfAttachment } from '../types'
import { MarkdownView } from './MarkdownView'
import { ConfidenceBadge, SourceTypeBadge } from './ConfidenceBadge'
import { PdfReaderModal } from './PdfReaderModal'
import { appendToNotes, formatAnnotationsBlock } from '../lib/annotations'
import { LabelRow } from './AddPicker'
import { CollectionFacet, CollectionManager, apiErrorText, nextCollectionColor } from './CollectionManager'
import { PaperTopics, TopicChoice } from './PaperTopics'
import { ExportCitationsMenu } from './ExportCitationsMenu'
import { PaperConcepts } from './PaperConcepts'
import { resolvePaperSourceUrl, useExtensionBridge } from '../hooks/useExtensionBridge'

interface Props {
  slug: string | null
  onClose: () => void
  onOpenPaper: (slug: string) => void
  onOpenConcept: (slug: string) => void
  /** Open Search & Library with these filters (a topic or plan chip). */
  onOpenLibrary?: (filters: Record<string, any>) => void
  /** Go back to where you were before (App's history); absent when there is nowhere to go back to. */
  onBack?: () => void
  backTitle?: string
  onUpdated?: () => void
}

export const PaperModal: React.FC<Props> = ({
  slug,
  onClose,
  onOpenPaper,
  onOpenConcept,
  onOpenLibrary,
  onBack,
  backTitle,
  onUpdated,
}) => {
  const [paper, setPaper] = useState<PaperDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [notes, setNotes] = useState('')
  const [savingNotes, setSavingNotes] = useState(false)
  // Notes show formatted (Markdown) unless being edited; empty notes open straight in the editor.
  const [editingNotes, setEditingNotes] = useState(false)
  const notesBoxRef = useRef<HTMLTextAreaElement | null>(null)
  // Pinned Q&A from the reader's Ask: folded to one line until opened.
  const [showPinnedQa, setShowPinnedQa] = useState(false)
  const [openQaId, setOpenQaId] = useState<number | null>(null)
  const [copiedBib, setCopiedBib] = useState(false)
  const [deepReadPromptState, setDeepReadPromptState] = useState<'idle' | 'copied' | 'error'>('idle')
  const [deepReadPrompt, setDeepReadPrompt] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [pdfNotice, setPdfNotice] = useState<string | null>(null)
  const [syncingPdfId, setSyncingPdfId] = useState<number | null>(null)
  const [editingPdfId, setEditingPdfId] = useState<number | null>(null)
  const [editingPdfLabel, setEditingPdfLabel] = useState('')
  const [expandedAnnPdfId, setExpandedAnnPdfId] = useState<number | null>(null)
  const [readerPdfId, setReaderPdfId] = useState<number | null>(null)
  const [allCollections, setAllCollections] = useState<CollectionFacet[]>([])
  const [managingCollections, setManagingCollections] = useState(false)
  // "+ New" collection from the paper page: null = closed, otherwise the name being typed.
  const [newCollection, setNewCollection] = useState<string | null>(null)
  const [newCollectionError, setNewCollectionError] = useState<string | null>(null)
  const [allTopics, setAllTopics] = useState<(TopicChoice & { color?: string; is_active: boolean })[]>([])
  const [allPlans, setAllPlans] = useState<TopicChoice[]>([])
  const [showPinPicker, setShowPinPicker] = useState(false)
  const [pinSelectedTopics, setPinSelectedTopics] = useState<Set<string>>(new Set())
  const [pinTargetPi, setPinTargetPi] = useState('')
  const [pinningPi, setPinningPi] = useState(false)
  const [pinNotice, setPinNotice] = useState<string | null>(null)
  const [editingConf, setEditingConf] = useState(false)
  const [confDraft, setConfDraft] = useState('medium')
  const [confReasonDraft, setConfReasonDraft] = useState('')
  const [savingConf, setSavingConf] = useState(false)

  useEffect(() => {
    if (!slug) return
    setLoading(true)
    setShowPinPicker(false)
    setPinNotice(null)
    setNewCollection(null)
    setNewCollectionError(null)
    setEditingConf(false)
    setManagingCollections(false)
    Promise.all([api.paper(slug), api.collections(), api.topics(), api.plans().catch(() => [])])
      .then(([p, cols, tops, plans]) => {
        setPaper(p)
        setNotes(p.user_notes || '')
        setEditingNotes(!(p.user_notes || '').trim())
        setShowPinnedQa(false)
        setOpenQaId(null)
        setConfDraft((p.confidence || 'medium').toLowerCase())
        setConfReasonDraft(p.confidence_reason || '')
        setAllCollections(cols)
        const activeTops = (tops || []).filter((t: any) => t.is_active)
        setAllTopics(activeTops)
        setAllPlans((plans || []).filter((pl: any) => pl.is_active))
        const firstPi = (p.senior_author || '').split(',')[0]?.trim() || ''
        setPinTargetPi(firstPi)
        const existingPins = (p.pinned_pi_topics || []).map((pt: any) => pt.slug)
        setPinSelectedTopics(
          new Set(existingPins.length > 0 ? existingPins : (p.topics || []).map((t: any) => t.slug)),
        )
      })
      .catch(() => setPaper(null))
      .finally(() => setLoading(false))
  }, [slug])

  const ext = useExtensionBridge({
    onCaptureDone: async (ev) => {
      if (!slug || ev.slug !== slug) return
      try {
        const fresh = await api.paper(slug)
        setPaper(fresh)
        setPdfNotice(`Captured "${ev.filename || ev.label || 'PDF'}" directly from browser.`)
        onUpdated?.()
      } catch {
        // ignore
      }
    },
    onCaptureError: (ev) => {
      if (slug && (!ev.slug || ev.slug === slug)) {
        setPdfNotice(ev.error)
      }
    },
  })

  // Latest notes (incl. unsaved textarea edits), so back-to-back appends from the reader don't drop text.
  const notesRef = useRef(notes)
  notesRef.current = notes

  // Prefetch the "Deep-read now" prompt for queued papers (see copyDeepReadPrompt below).
  const queuedSlug = paper?.deep_read_status === 'pending' && !paper.is_archived ? paper.slug : null
  useEffect(() => {
    setDeepReadPrompt(null)
    setDeepReadPromptState('idle')
    if (!queuedSlug) return
    let cancelled = false
    api
      .deepReadPrompt(queuedSlug)
      .then((res) => !cancelled && setDeepReadPrompt(res.prompt))
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [queuedSlug])

  // The editor grows with the notes (up to a cap, then it scrolls).
  // Every hook stays above the early return below, or opening a paper crashes the app.
  useEffect(() => {
    const el = notesBoxRef.current
    if (!el || !editingNotes) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(Math.max(el.scrollHeight, 72), 560)}px`
  }, [notes, editingNotes])

  if (!slug) return null

  const patch = async (fields: Record<string, any>) => {
    if (!paper) return
    await api.updatePaper(paper.slug, fields)
    const fresh = await api.paper(paper.slug)
    setPaper(fresh)
    onUpdated?.()
  }

  const handleSaveNotes = async () => {
    if (!paper) return
    setSavingNotes(true)
    try {
      await patch({ user_notes: notes })
      if (notes.trim()) setEditingNotes(false)
    } finally {
      setSavingNotes(false)
    }
  }

  const cancelNotesEdit = () => {
    setNotes(paper?.user_notes || '')
    setEditingNotes(false)
  }

  const handlePdfUpload = async (files: FileList | File[], replacePdfId?: number) => {
    if (!paper) return
    const list = Array.from(files).filter(Boolean)
    if (list.length === 0) return
    setUploading(true)
    setPdfNotice(null)
    try {
      for (let i = 0; i < list.length; i++) {
        await api.uploadPdf(paper.slug, list[i], replacePdfId && i === 0 ? { replace_pdf_id: replacePdfId } : undefined)
      }
      const fresh = await api.paper(paper.slug)
      setPaper(fresh)
      setPdfNotice(
        replacePdfId
          ? 'PDF replaced and figures refreshed.'
          : list.length === 1
            ? `Attached ${list[0].name}.`
            : `Attached ${list.length} PDFs.`,
      )
      onUpdated?.()
    } catch (e: any) {
      alert(`PDF upload failed: ${e.message}`)
    } finally {
      setUploading(false)
    }
  }

  const handleDeletePdf = async (pdf: PaperPdfAttachment) => {
    if (!paper) return
    if (!confirm(`Delete "${pdf.label}" (${pdf.orig_filename}) from disk?`)) return
    setPdfNotice(null)
    await api.deletePaperPdf(paper.slug, pdf.id)
    const fresh = await api.paper(paper.slug)
    setPaper(fresh)
    setPdfNotice(`Deleted "${pdf.label}".`)
    onUpdated?.()
  }

  const handleRenamePdf = async (pdfId: number) => {
    if (!paper || !editingPdfLabel.trim()) return
    await api.updatePaperPdf(paper.slug, pdfId, { label: editingPdfLabel.trim() })
    setEditingPdfId(null)
    const fresh = await api.paper(paper.slug)
    setPaper(fresh)
  }

  const handleSetPrimaryPdf = async (pdfId: number) => {
    if (!paper) return
    await api.updatePaperPdf(paper.slug, pdfId, { set_primary: true })
    const fresh = await api.paper(paper.slug)
    setPaper(fresh)
    onUpdated?.()
  }

  const handleOpenNative = async (pdf: PaperPdfAttachment) => {
    if (!paper) return
    setPdfNotice(null)
    try {
      await api.openPaperPdfNative(paper.slug, pdf.id)
      setPdfNotice(`Opened "${pdf.label}" in native PDF app. Cmd+S saves in-place — click Sync Highlights afterward to index notes.`)
    } catch (e: any) {
      alert(`Could not open native app: ${e.message}`)
    }
  }

  const handleSyncAnnotations = async (pdf: PaperPdfAttachment) => {
    if (!paper) return
    setSyncingPdfId(pdf.id)
    setPdfNotice(null)
    try {
      const res = await api.syncPaperPdfAnnotations(paper.slug, pdf.id)
      const fresh = await api.paper(paper.slug)
      setPaper(fresh)
      setExpandedAnnPdfId(pdf.id)
      setPdfNotice(`Synced ${res.count} highlight/note annotation${res.count === 1 ? '' : 's'} into library search.`)
    } catch (e: any) {
      alert(`Annotation sync failed: ${e.message}`)
    } finally {
      setSyncingPdfId(null)
    }
  }

  const handleRevealPdf = async (pdf: PaperPdfAttachment) => {
    if (!paper) return
    setPdfNotice(null)
    try {
      await api.revealPaperPdf(paper.slug, pdf.id)
      setPdfNotice(`Revealed "${pdf.label}" in Finder.`)
    } catch (e: any) {
      alert(`Could not reveal file: ${e.message}`)
    }
  }

  const appendBlockToNotes = async (block: string) => {
    const hadUnsavedEdits = notesRef.current !== (paper?.user_notes || '')
    const merged = appendToNotes(notesRef.current, block)
    notesRef.current = merged
    setNotes(merged)
    await patch({ user_notes: merged })
    // Show the result formatted, unless it landed in the middle of an edit.
    if (!hadUnsavedEdits) setEditingNotes(false)
  }

  const appendAnnotationsToNotes = async (pdf: PaperPdfAttachment) => {
    if (!paper || !pdf.annotations?.length) return
    await appendBlockToNotes(formatAnnotationsBlock(pdf.label, pdf.annotations))
    setPdfNotice(`Appended ${pdf.annotations.length} highlights to Personal Notes.`)
  }

  const toggleCollection = async (colSlug: string) => {
    if (!paper) return
    const current = new Set(paper.collections.map((c) => c.slug))
    if (current.has(colSlug)) current.delete(colSlug)
    else current.add(colSlug)
    await patch({ collection_slugs: Array.from(current) })
  }

  // Create a collection and put this paper in it.
  const createCollectionWithPaper = async () => {
    if (!paper || !newCollection?.trim()) return
    setNewCollectionError(null)
    try {
      const created = await api.createCollection({
        name: newCollection.trim(),
        color: nextCollectionColor(allCollections),
      })
      setAllCollections(await api.collections())
      await patch({ collection_slugs: [...paper.collections.map((c) => c.slug), created.slug] })
      setNewCollection(null)
    } catch (e) {
      setNewCollectionError(apiErrorText(e))
    }
  }

  const copyBibtex = () => {
    if (!paper) return
    navigator.clipboard.writeText(paper.bibtex)
    setCopiedBib(true)
    setTimeout(() => setCopiedBib(false), 1800)
  }

  // Permanent delete, offered only on archived papers (archive first, then delete).
  const handleDeletePaper = async () => {
    if (!paper) return
    const pdfCount = paper.pdfs?.length || 0
    const ok = window.confirm(
      `Delete "${paper.title}" permanently?\n\n` +
        `This removes the paper with its notes, deep read and topic/collection links` +
        (pdfCount ? `, plus its ${pdfCount} PDF file${pdfCount === 1 ? '' : 's'} on disk` : '') +
        `. Digests keep their text but no longer link to it.\n\nThis cannot be undone (except from a backup).`,
    )
    if (!ok) return
    try {
      await api.deletePaper(paper.slug)
      onUpdated?.()
      onClose()
    } catch (e: any) {
      window.alert(`Could not delete: ${e?.message || e}`)
    }
  }

  // $0 "Deep-read now": copy a prompt for a desktop agent instead of waiting for the scheduled sweep.
  // The prompt is fetched ahead of the click so the copy runs inside the click itself (Safari
  // refuses clipboard writes that follow an await); if the copy is refused anyway, the prompt is
  // shown for copying by hand.
  const copyDeepReadPrompt = async () => {
    if (!paper) return
    try {
      const text = deepReadPrompt ?? (await api.deepReadPrompt(paper.slug)).prompt
      if (!deepReadPrompt) setDeepReadPrompt(text)
      await navigator.clipboard.writeText(text)
      setDeepReadPromptState('copied')
      setTimeout(() => setDeepReadPromptState('idle'), 4000)
    } catch {
      setDeepReadPromptState('error')
    }
  }

  const handleSaveConfidence = async () => {
    if (!paper) return
    setSavingConf(true)
    try {
      await patch({ confidence: confDraft, confidence_reason: confReasonDraft })
      setEditingConf(false)
    } finally {
      setSavingConf(false)
    }
  }

  const togglePinTopic = (tslug: string) => {
    setPinSelectedTopics((prev) => {
      const next = new Set(prev)
      if (next.has(tslug)) next.delete(tslug)
      else next.add(tslug)
      return next
    })
  }

  const handleSavePiPins = async () => {
    if (!paper) return
    const targetPi = pinTargetPi.trim()
    if (!targetPi) return
    setPinningPi(true)
    setPinNotice(null)
    try {
      const currentForPi = (paper.pinned_pi_topics || []).filter(
        (pt) => !pt.researcher_name || pt.researcher_name.toLowerCase() === targetPi.toLowerCase(),
      )
      const currentSlugs = new Set(currentForPi.map((pt) => pt.slug))
      const toAdd = Array.from(pinSelectedTopics).filter((s) => !currentSlugs.has(s))
      const toRemove = currentForPi.filter((pt) => !pinSelectedTopics.has(pt.slug) && pt.researcher_id)

      for (const tslug of toAdd) {
        await api.addTopicResearcher(tslug, targetPi)
      }
      for (const rem of toRemove) {
        if (rem.researcher_id) {
          await api.updateTopicResearcher(rem.slug, rem.researcher_id, 'suggested')
        }
      }
      const fresh = await api.paper(paper.slug)
      setPaper(fresh)
      setShowPinPicker(false)
      setPinNotice(
        toAdd.length || toRemove.length
          ? `Updated Key Labs for ${targetPi} (+${toAdd.length}${toRemove.length ? `, -${toRemove.length}` : ''})`
          : 'No changes',
      )
      onUpdated?.()
    } catch (e: any) {
      alert(`Could not update Key Labs: ${e.message}`)
    } finally {
      setPinningPi(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-stone-900/40 backdrop-blur-[1px]" onClick={onClose}>
      <div
        className="w-full max-w-4xl bg-white h-full overflow-y-auto shadow-2xl border-l border-stone-200 flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 bg-white/95 backdrop-blur border-b border-stone-200 px-6 py-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0">
            {onBack && (
              <button
                onClick={onBack}
                title={backTitle || 'Back'}
                className="shrink-0 inline-flex items-center gap-1 px-2 py-1.5 rounded-md text-xs font-medium text-stone-600 border border-stone-200 bg-white hover:bg-stone-50"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                Back
              </button>
            )}
            <div className="text-xs font-mono text-stone-400 truncate">{slug}</div>
          </div>
          <div className="flex items-center gap-2">
            {paper && (
              <>
                <button
                  onClick={() => patch({ is_read: !paper.is_read })}
                  className={`px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 border ${
                    paper.is_read
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {paper.is_read ? 'Read' : 'Mark Read'}
                </button>
                <button
                  onClick={() => patch({ is_starred: !paper.is_starred })}
                  className={`px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 border ${
                    paper.is_starred
                      ? 'bg-amber-50 text-amber-700 border-amber-200'
                      : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  <Star className={`w-3.5 h-3.5 ${paper.is_starred ? 'fill-amber-400' : ''}`} />
                  Star
                </button>
                <button
                  onClick={() =>
                    patch({
                      deep_read_status:
                        paper.deep_read_status === 'pending' || paper.deep_read_status === 'deferred'
                          ? 'none'
                          : 'pending',
                    })
                  }
                  disabled={paper.deep_read_status === 'complete'}
                  title={
                    paper.deep_read_status === 'complete'
                      ? 'Deep-Read Complete'
                      : paper.deep_read_status === 'deferred'
                        ? 'Deferred deep-read — click to cancel and remove from queue'
                        : paper.deep_read_status === 'pending'
                          ? 'Queued for deep-read — click to cancel'
                          : 'Queue for deep-read'
                  }
                  className={`px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 border ${
                    paper.deep_read_status === 'complete'
                      ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                      : paper.deep_read_status === 'pending'
                        ? 'bg-sky-50 text-sky-700 border-sky-200 hover:bg-sky-100'
                        : paper.deep_read_status === 'deferred'
                          ? 'bg-amber-50 text-amber-800 border-amber-300 hover:bg-amber-100'
                          : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  <BookOpen className="w-3.5 h-3.5" />
                  {paper.deep_read_status === 'complete'
                    ? 'Deep-Read Done'
                    : paper.deep_read_status === 'pending'
                      ? 'Queued'
                      : paper.deep_read_status === 'deferred'
                        ? 'Deferred · Cancel'
                        : 'Queue Deep-Read'}
                </button>
                <button
                  onClick={() => patch({ user_feedback: paper.user_feedback === -1 ? 0 : -1 })}
                  title="Downvote / Not Relevant"
                  className={`p-1.5 rounded-md border ${
                    paper.user_feedback === -1
                      ? 'bg-rose-50 text-rose-700 border-rose-200'
                      : 'bg-white text-stone-500 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  <ThumbsDown className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={() => patch({ is_archived: !paper.is_archived })}
                  title={
                    paper.is_archived
                      ? 'Unarchive: show it in Library, search and the deep-read queue again'
                      : 'Archive: hide from Library, search and the deep-read queue (links and notes are kept)'
                  }
                  className={`p-1.5 rounded-md border ${
                    paper.is_archived
                      ? 'bg-stone-700 text-white border-stone-700'
                      : 'bg-white text-stone-500 border-stone-200 hover:bg-stone-50'
                  }`}
                >
                  {paper.is_archived ? <ArchiveRestore className="w-3.5 h-3.5" /> : <Archive className="w-3.5 h-3.5" />}
                </button>
                <button
                  onClick={copyBibtex}
                  title="Copy BibTeX to clipboard"
                  className="px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 border border-stone-200 text-stone-600 hover:bg-stone-50"
                >
                  {copiedBib ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                  {copiedBib ? 'Copied' : 'BibTeX'}
                </button>
                <ExportCitationsMenu
                  params={{ slug: paper.slug }}
                  label="Cite"
                  title="Download citation as .bib (LaTeX), .ris (EndNote/Zotero), or .json (CSL-JSON)"
                />
              </>
            )}
            <button onClick={onClose} className="p-1.5 rounded-md hover:bg-stone-100 text-stone-500">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {loading ? (
          <div className="p-10 text-sm text-stone-400">Loading paper...</div>
        ) : !paper ? (
          <div className="p-10 text-sm text-stone-500">Paper not found in database (`{slug}`).</div>
        ) : (
          <div className="p-6 space-y-6">
            <div>
              <h1 className="text-2xl font-serif font-semibold text-stone-900 leading-snug">{paper.title}</h1>
              <p className="text-sm text-stone-600 mt-1.5">{paper.authors}</p>
              {(paper.senior_author || paper.affiliation) && (() => {
                const piCandidates = (paper.senior_author || '')
                  .split(',')
                  .map((s) => s.trim())
                  .filter(Boolean)
                const pinnedTopics = paper.pinned_pi_topics || []
                const openPickerForPi = (pi: string) => {
                  setPinTargetPi(pi)
                  const existingForPi = pinnedTopics
                    .filter((pt) => !pt.researcher_name || pt.researcher_name.toLowerCase() === pi.toLowerCase())
                    .map((pt) => pt.slug)
                  setPinSelectedTopics(
                    new Set(existingForPi.length > 0 ? existingForPi : paper.topics.map((t) => t.slug)),
                  )
                  setShowPinPicker(true)
                }
                return (
                  <div className="mt-1.5 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2 text-xs text-stone-500">
                      {paper.senior_author && (
                        <span
                          title={
                            paper.senior_author_role === 'corresponding'
                              ? 'Corresponding author(s) verified via OpenAlex'
                              : 'Last author (senior/PI by convention)'
                          }
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-stone-100 text-stone-700 font-medium"
                        >
                          <span className="text-stone-400 font-normal">
                            {paper.senior_author_role === 'corresponding' ? 'Corr:' : 'Last:'}
                          </span>
                          {paper.senior_author}
                        </span>
                      )}
                      {paper.affiliation && (
                        <span className="text-stone-500">{paper.affiliation}</span>
                      )}
                      {pinnedTopics.length > 0 && (
                        <span
                          title={`Pinned in Key Labs: ${pinnedTopics.map((t) => t.name).join(', ')}`}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-50 text-violet-700 border border-violet-200 text-[11px] font-medium"
                        >
                          <Pin className="w-2.5 h-2.5" /> Key Lab
                          {pinnedTopics.length === 1 ? ` · ${pinnedTopics[0].name}` : ` (${pinnedTopics.length})`}
                        </span>
                      )}
                      {piCandidates.length > 0 && allTopics.length > 0 && (
                        <button
                          onClick={() => {
                            if (showPinPicker) setShowPinPicker(false)
                            else openPickerForPi(piCandidates[0])
                          }}
                          disabled={pinningPi}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-violet-200 bg-white hover:bg-violet-50 text-violet-700 text-[11px] font-medium transition disabled:opacity-50"
                          title="Choose one or more topics to pin this PI to Key Labs"
                        >
                          <Pin className="w-2.5 h-2.5" />
                          {pinnedTopics.length > 0 ? 'Edit Key Labs' : '+ Pin to Key Labs'}
                        </button>
                      )}
                      {pinNotice && <span className="text-[11px] text-emerald-700 font-medium">{pinNotice}</span>}
                    </div>

                    {showPinPicker && piCandidates.length > 0 && (
                      <div className="bg-violet-50/60 border border-violet-200 rounded-lg p-3 space-y-2.5 text-xs">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-violet-950">Pin PI to Key Labs:</span>
                            {piCandidates.length > 1 ? (
                              <select
                                value={pinTargetPi}
                                onChange={(e) => openPickerForPi(e.target.value)}
                                className="border border-stone-200 rounded px-2 py-0.5 bg-white text-xs font-medium"
                              >
                                {piCandidates.map((nm) => (
                                  <option key={nm} value={nm}>
                                    {nm}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <span className="font-medium text-stone-800">{pinTargetPi}</span>
                            )}
                          </div>
                          <span className="text-[11px] text-stone-500">
                            {pinSelectedTopics.size} topic{pinSelectedTopics.size === 1 ? '' : 's'} selected
                          </span>
                        </div>

                        <div className="flex flex-wrap gap-1.5">
                          {allTopics.map((t) => {
                            const selected = pinSelectedTopics.has(t.slug)
                            const onPaper = paper.topics.some((pt) => pt.slug === t.slug)
                            return (
                              <button
                                key={t.slug}
                                type="button"
                                onClick={() => togglePinTopic(t.slug)}
                                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border inline-flex items-center gap-1.5 transition ${
                                  selected
                                    ? 'bg-violet-600 text-white border-violet-600'
                                    : 'bg-white text-stone-700 border-stone-200 hover:border-violet-300'
                                }`}
                              >
                                <span
                                  className="w-1.5 h-1.5 rounded-full shrink-0"
                                  style={{ backgroundColor: selected ? '#ffffff' : t.color || '#6366f1' }}
                                />
                                <span>{t.name}</span>
                                {onPaper && !selected && (
                                  <span className="text-[9px] uppercase text-stone-400">on paper</span>
                                )}
                              </button>
                            )
                          })}
                        </div>

                        <div className="flex items-center gap-2 pt-1">
                          <button
                            onClick={handleSavePiPins}
                            disabled={pinningPi}
                            className="px-3 py-1 rounded bg-violet-600 hover:bg-violet-700 text-white font-medium disabled:opacity-50"
                          >
                            {pinningPi ? 'Saving...' : 'Save Key Labs'}
                          </button>
                          <button
                            onClick={() => setShowPinPicker(false)}
                            className="text-stone-500 hover:text-stone-800"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )
              })()}
              <div className="flex flex-wrap items-center gap-2 mt-3 text-xs">
                <SourceTypeBadge sourceType={paper.source_type} venueTier={paper.venue_tier} />
                {paper.venue && (
                  <span className="px-2 py-0.5 rounded bg-stone-100 text-stone-700 font-medium">{paper.venue}</span>
                )}
                {paper.pub_date && <span className="text-stone-500">{paper.pub_date}</span>}
                <span className="inline-flex items-center gap-1">
                  <ConfidenceBadge confidence={paper.confidence} reason={paper.confidence_reason} />
                  <button
                    onClick={() => {
                      setConfDraft((paper.confidence || 'medium').toLowerCase())
                      setConfReasonDraft(paper.confidence_reason || '')
                      setEditingConf(!editingConf)
                    }}
                    title="Edit confidence rating & rationale"
                    className="p-0.5 rounded text-stone-400 hover:text-indigo-700 hover:bg-stone-100 transition"
                  >
                    <Pencil className="w-3 h-3" />
                  </button>
                </span>
                {paper.modality && (
                  <span className="px-2 py-0.5 rounded bg-sky-50 text-sky-700">{paper.modality}</span>
                )}
                {paper.datasets.map((d) => (
                  <span key={d} className="px-2 py-0.5 rounded bg-violet-50 text-violet-700">
                    {d}
                  </span>
                ))}
                {paper.url && (
                  <a
                    href={paper.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-indigo-600 hover:underline ml-1"
                  >
                    Source <ExternalLink className="w-3 h-3" />
                  </a>
                )}
                {paper.code_url && (
                  <a
                    href={paper.code_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-emerald-700 hover:underline ml-1"
                  >
                    <Code2 className="w-3.5 h-3.5" /> Code
                  </a>
                )}
                {paper.pdfs && paper.pdfs.length > 0 ? (
                  <button
                    onClick={() => setReaderPdfId(paper.pdfs![0].id)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-50 text-rose-700 hover:bg-rose-100 font-medium"
                    title="Open primary PDF in built-in Mozilla PDF.js reader (highlights & Cmd+S save in-place)"
                  >
                    <FileText className="w-3.5 h-3.5" /> Read PDF{paper.pdfs.length > 1 ? ` (${paper.pdfs.length})` : ''}
                  </button>
                ) : (
                  ext.connected &&
                  resolvePaperSourceUrl(paper) && (
                    <button
                      onClick={() =>
                        ext.armed?.slug === paper.slug
                          ? ext.disarmCapture()
                          : ext.armCapture(paper.slug, paper.title, resolvePaperSourceUrl(paper))
                      }
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded font-medium border transition ${
                        ext.armed?.slug === paper.slug
                          ? 'bg-indigo-600 text-white border-indigo-600'
                          : 'bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100'
                      }`}
                      title="Open publisher page in browser and automatically catch the downloaded PDF into this paper"
                    >
                      <Download className="w-3.5 h-3.5" />
                      {ext.armed?.slug === paper.slug ? 'Armed · Disarm' : 'Open & Catch PDF'}
                    </button>
                  )
                )}
              </div>
              {editingConf ? (
                <div className="mt-2.5 p-3 rounded-lg bg-stone-50 border border-stone-200 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-stone-500 font-medium mr-1">Confidence:</span>
                    {(['high', 'medium', 'low'] as const).map((lvl) => (
                      <button
                        key={lvl}
                        onClick={() => setConfDraft(lvl)}
                        className={`px-2.5 py-0.5 rounded-full font-semibold capitalize border transition ${
                          confDraft === lvl
                            ? lvl === 'high'
                              ? 'bg-emerald-600 text-white border-emerald-600'
                              : lvl === 'low'
                                ? 'bg-rose-600 text-white border-rose-600'
                                : 'bg-amber-500 text-white border-amber-500'
                            : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-100'
                        }`}
                      >
                        {lvl}
                      </button>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      value={confReasonDraft}
                      onChange={(e) => setConfReasonDraft(e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && handleSaveConfidence()}
                      placeholder="Optional rationale (shown on confidence pill hover/click)..."
                      className="flex-1 border border-stone-200 rounded px-2.5 py-1 bg-white text-xs"
                    />
                    <button
                      onClick={handleSaveConfidence}
                      disabled={savingConf}
                      className="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
                    >
                      {savingConf ? 'Saving...' : 'Save'}
                    </button>
                    <button
                      onClick={() => setEditingConf(false)}
                      className="text-stone-400 hover:text-stone-700"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                paper.confidence_reason && (
                  <p className="text-xs text-stone-500 mt-2">Confidence basis: {paper.confidence_reason}</p>
                )
              )}
            </div>

            {paper.retraction_status === 'retracted' && (
              <div className="bg-rose-50 border border-rose-300 rounded-xl px-4 py-3 text-xs">
                <div className="font-semibold text-rose-800">Retracted</div>
                <div className="text-rose-700 mt-0.5">
                  OpenAlex marks this paper as retracted (from Retraction Watch / Crossref)
                  {paper.retraction_checked_at ? `, checked ${paper.retraction_checked_at.slice(0, 10)}` : ''}. Check the
                  retraction notice before citing it or building on its results.
                </div>
              </div>
            )}

            {/* Archived: hidden from Library, search, Ask and the deep-read queue */}
            {paper.is_archived && (
              <div className="bg-stone-100 border border-stone-300 rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold text-stone-800">Archived</div>
                  <div className="text-stone-600 mt-0.5">
                    Hidden from Library, search, Ask and the deep-read queue. Digests, concepts, collections and your
                    notes still link to it. Find archived papers with the Archived filter in Search &amp; Library.
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => patch({ is_archived: false })}
                    className="px-2.5 py-1 rounded-md border border-stone-300 bg-white hover:bg-stone-50 text-stone-800 font-medium flex items-center gap-1.5"
                  >
                    <ArchiveRestore className="w-3.5 h-3.5" /> Unarchive
                  </button>
                  <button
                    onClick={handleDeletePaper}
                    className="px-2.5 py-1 rounded-md border border-rose-300 bg-white hover:bg-rose-50 text-rose-700 font-medium flex items-center gap-1.5"
                    title="Delete this paper, its PDFs and its notes permanently"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Delete permanently
                  </button>
                </div>
              </div>
            )}

            {/* Queued deep read: say what is still to come (imports start with the abstract and an automatic score) */}
            {paper.deep_read_status === 'pending' && !paper.is_archived && (
              <div className="bg-sky-50/80 border border-sky-200 rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold text-sky-900">Deep read queued</div>
                  <div className="text-sky-800/90 mt-0.5">
                    The next deep-read sweep adds the AI summary, key claims and assessment.
                    {!!paper.abstract &&
                      !!paper.summary &&
                      paper.abstract.trim().startsWith(paper.summary.trim().slice(0, 300)) &&
                      ' Until then, the summary is the abstract.'}
                    {(paper.confidence_reason || '').startsWith('Auto-screened') &&
                      ' The confidence score is automatic (venue, authors, citations).'}
                  </div>
                </div>
                <button
                  onClick={copyDeepReadPrompt}
                  className="shrink-0 px-2.5 py-1 rounded-md border border-sky-300 bg-white hover:bg-sky-100/60 text-sky-900 font-medium flex items-center gap-1.5"
                  title="Copy a prompt that asks Antigravity or Claude to deep-read this paper now, with the same skill as the sweep ($0)"
                >
                  {deepReadPromptState === 'copied' ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                  {deepReadPromptState === 'copied'
                    ? 'Copied: paste into your agent'
                    : deepReadPromptState === 'error' && !deepReadPrompt
                      ? 'Could not load the prompt'
                      : 'Deep-read now ($0)'}
                </button>
                {deepReadPromptState === 'error' && deepReadPrompt && (
                  <div className="basis-full">
                    <div className="text-sky-900 mb-1">The browser blocked copying. Copy the prompt below and paste it into Antigravity or Claude:</div>
                    <textarea
                      readOnly
                      value={deepReadPrompt}
                      rows={8}
                      onFocus={(e) => e.currentTarget.select()}
                      className="w-full font-mono text-[11px] leading-snug p-2 rounded-md border border-sky-200 bg-white text-stone-800"
                    />
                  </div>
                )}
              </div>
            )}

            {/* Deferred Deep-Read status banner with Cancel / Re-queue controls */}
            {paper.deep_read_status === 'deferred' && (
              <div className="bg-amber-50/80 border border-amber-200 rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold text-amber-900">Deferred Deep-Read (PDF needed)</div>
                  {paper.deferred_reason && (
                    <div className="text-amber-800/90 mt-0.5 line-clamp-2" title={paper.deferred_reason}>
                      {paper.deferred_reason}
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => patch({ deep_read_status: 'pending' })}
                    className="px-2.5 py-1 rounded-md border border-amber-300 bg-white hover:bg-amber-100/60 text-amber-900 font-medium"
                    title="Move back to Pending Deep-Read Queue"
                  >
                    Re-queue
                  </button>
                  <button
                    onClick={() => patch({ deep_read_status: 'none' })}
                    className="px-2.5 py-1 rounded-md border border-rose-200 bg-white hover:bg-rose-50 text-rose-700 font-medium"
                    title="Cancel deep-read and remove from Deferred list"
                  >
                    Cancel Deep-Read
                  </button>
                </div>
              </div>
            )}

            {/* Topics & plans, collections and concepts: one labelled row each */}
            <div className="border-y border-stone-100 py-3 space-y-2.5">
              <PaperTopics
                paperSlug={paper.slug}
                topics={paper.topics}
                plans={paper.plans}
                allTopics={allTopics}
                allPlans={allPlans}
                onOpenTopic={(t) => onOpenLibrary?.({ topic: t })}
                onOpenPlan={(pl) => onOpenLibrary?.({ plan: pl })}
                onChange={(labels) => {
                  setPaper((prev) => (prev ? { ...prev, topics: labels.topics, plans: labels.plans } : prev))
                  onUpdated?.()
                }}
              />

              <LabelRow label="Collections">
                {allCollections
                  .filter((c) => !c.is_hidden || paper.collections.some((pc) => pc.slug === c.slug))
                  .map((c) => {
                    const active = paper.collections.some((pc) => pc.slug === c.slug)
                    return (
                      <button
                        key={c.slug}
                        onClick={() => toggleCollection(c.slug)}
                        title={active ? 'Click to take this paper out of the collection' : 'Click to add this paper'}
                        className={`text-xs px-2 py-0.5 rounded border transition whitespace-nowrap inline-flex items-center gap-1 ${
                          active
                            ? 'bg-stone-800 text-white border-stone-800'
                            : 'bg-white text-stone-500 border-stone-200 hover:border-stone-400'
                        }`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ backgroundColor: c.color }} />
                        {active ? '✓ ' : '+ '}
                        {c.name}
                      </button>
                    )
                  })}
                {newCollection === null ? (
                  <button
                    onClick={() => {
                      setNewCollection('')
                      setNewCollectionError(null)
                    }}
                    title="Create a collection and add this paper to it"
                    className="text-xs px-2 py-0.5 rounded border border-dashed border-stone-300 text-stone-400 hover:text-stone-700 hover:border-stone-400 whitespace-nowrap"
                  >
                    + New…
                  </button>
                ) : (
                  <span className="flex items-center gap-1">
                    <input
                      autoFocus
                      value={newCollection}
                      onChange={(e) => setNewCollection(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') createCollectionWithPaper()
                        if (e.key === 'Escape') setNewCollection(null)
                      }}
                      placeholder="Collection name"
                      aria-label="New collection name"
                      maxLength={80}
                      className="text-xs w-36 px-2 py-0.5 rounded border border-stone-300 bg-white"
                    />
                    <button
                      onClick={createCollectionWithPaper}
                      disabled={!newCollection.trim()}
                      className="text-xs px-2 py-0.5 rounded bg-stone-800 text-white disabled:opacity-40"
                    >
                      Add
                    </button>
                    <button
                      onClick={() => setNewCollection(null)}
                      aria-label="Cancel new collection"
                      className="text-xs px-1 text-stone-400 hover:text-stone-700"
                    >
                      ✕
                    </button>
                  </span>
                )}
                <button
                  onClick={() => setManagingCollections((v) => !v)}
                  title="Rename, recolor, hide or delete collections"
                  className="text-[11px] px-1 text-stone-400 hover:text-stone-700"
                >
                  {managingCollections ? 'Done' : 'Manage'}
                </button>
                {newCollectionError && <span className="text-[11px] text-red-600">{newCollectionError}</span>}
              </LabelRow>
              {managingCollections && (
                <div className="pl-[7.75rem] max-w-md text-xs">
                  <CollectionManager
                    collections={allCollections}
                    onChanged={async () => {
                      setAllCollections(await api.collections())
                      if (slug) {
                        const fresh = await api.paper(slug)
                        setPaper((prev) => (prev ? { ...prev, collections: fresh.collections } : prev))
                      }
                      onUpdated?.()
                    }}
                  />
                </div>
              )}

              {/* Concepts: open, remove (×) or add (+) — components/PaperConcepts.tsx */}
              <PaperConcepts
                paperSlug={paper.slug}
                concepts={paper.concepts}
                onOpenConcept={onOpenConcept}
                onChange={(concepts) => {
                  setPaper((prev) => (prev ? { ...prev, concepts } : prev))
                  onUpdated?.()
                }}
              />
            </div>

            {/* Takeaway / Lemma / Plan Implication highlight box */}
            {(paper.key_takeaway || paper.lemma || paper.plan_implication) && (
              <div className="bg-indigo-50/50 border border-indigo-200/70 rounded-xl p-4 space-y-2 text-sm">
                {paper.key_takeaway && (
                  <div>
                    <span className="font-semibold text-indigo-950">Key Takeaway: </span>
                    <span className="text-stone-800">{paper.key_takeaway}</span>
                  </div>
                )}
                {paper.lemma && (
                  <div className="italic text-stone-700">
                    <span className="not-italic font-semibold text-indigo-900">Lemma: </span>
                    {paper.lemma}
                  </div>
                )}
                {paper.plan_implication && (
                  <div className="pt-1 border-t border-indigo-200/50 text-stone-700">
                    <span className="font-semibold text-indigo-950">Research Plan Connection: </span>
                    {paper.plan_implication}
                  </div>
                )}
              </div>
            )}

            {/* PDFs & Attachments Manager (Multi-PDF, Replace, Delete, Native App, Sync Highlights) */}
            <div className="border border-stone-200 rounded-xl bg-stone-50/50 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-600 flex items-center gap-1.5">
                  <FileText className="w-3.5 h-3.5 text-rose-600" />
                  PDFs &amp; Attachments ({paper.pdfs?.length || 0})
                </h2>
                <div className="flex items-center gap-2">
                  {ext.connected && resolvePaperSourceUrl(paper) && (
                    <button
                      onClick={() =>
                        ext.armed?.slug === paper.slug
                          ? ext.disarmCapture()
                          : ext.armCapture(paper.slug, paper.title, resolvePaperSourceUrl(paper))
                      }
                      className={`text-xs px-2.5 py-1 rounded-md border font-medium inline-flex items-center gap-1.5 transition ${
                        ext.armed?.slug === paper.slug
                          ? 'bg-indigo-600 text-white border-indigo-600 hover:bg-indigo-700'
                          : 'border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800'
                      }`}
                      title={
                        ext.armed?.slug === paper.slug
                          ? 'Listening for PDF download or PDF tab (click to disarm)'
                          : 'Open publisher page with your browser institutional session and catch the PDF directly here'
                      }
                    >
                      {ext.armed?.slug === paper.slug ? (
                        <>
                          <span className="w-2 h-2 rounded-full bg-white animate-pulse" />
                          Armed · Disarm
                        </>
                      ) : (
                        <>
                          <Download className="w-3 h-3" />
                          Open &amp; Catch PDF
                        </>
                      )}
                    </button>
                  )}
                  <label className="text-xs px-2.5 py-1 rounded-md border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-medium cursor-pointer inline-flex items-center gap-1">
                    <Upload className="w-3 h-3" />
                    {uploading ? 'Uploading...' : '+ Add PDF(s)'}
                    <input
                      type="file"
                      accept="application/pdf"
                      multiple
                      className="hidden"
                      onChange={(e) => {
                        if (e.target.files?.length) handlePdfUpload(e.target.files)
                        e.target.value = ''
                      }}
                    />
                  </label>
                </div>
              </div>

              {pdfNotice && (
                <div className="text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-1.5">
                  {pdfNotice}
                </div>
              )}

              {paper.pdfs && paper.pdfs.length > 0 ? (
                <div className="space-y-2">
                  {paper.pdfs.map((pdf) => {
                    const sizeMb = pdf.size_bytes > 0 ? `${(pdf.size_bytes / (1024 * 1024)).toFixed(1)} MB` : ''
                    const showAnns = expandedAnnPdfId === pdf.id
                    return (
                      <div key={pdf.id} className="bg-white border border-stone-200 rounded-lg p-3 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="min-w-0 flex items-center gap-2">
                            {editingPdfId === pdf.id ? (
                              <div className="flex items-center gap-1">
                                <input
                                  value={editingPdfLabel}
                                  onChange={(e) => setEditingPdfLabel(e.target.value)}
                                  onKeyDown={(e) => e.key === 'Enter' && handleRenamePdf(pdf.id)}
                                  className="text-xs border border-stone-300 rounded px-2 py-0.5 w-36"
                                  autoFocus
                                />
                                <button
                                  onClick={() => handleRenamePdf(pdf.id)}
                                  className="text-xs px-2 py-0.5 rounded bg-indigo-600 text-white"
                                >
                                  Save
                                </button>
                                <button
                                  onClick={() => setEditingPdfId(null)}
                                  className="text-xs text-stone-400 hover:text-stone-700"
                                >
                                  Cancel
                                </button>
                              </div>
                            ) : (
                              <button
                                onClick={() => {
                                  setEditingPdfId(pdf.id)
                                  setEditingPdfLabel(pdf.label)
                                }}
                                title="Click to rename label (e.g. Main Paper, Supplement, Rebuttal)"
                                className="text-xs font-semibold text-stone-800 hover:text-indigo-700 truncate"
                              >
                                {pdf.label}
                              </button>
                            )}
                            {pdf.is_primary && (
                              <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-semibold">
                                Primary
                              </span>
                            )}
                            {sizeMb && <span className="text-[11px] font-mono text-stone-400">{sizeMb}</span>}
                            {pdf.annotations_count > 0 && (
                              <button
                                onClick={() => setExpandedAnnPdfId(showAnns ? null : pdf.id)}
                                className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 text-[10px] font-medium inline-flex items-center gap-1"
                              >
                                <Highlighter className="w-2.5 h-2.5" /> {pdf.annotations_count} notes
                              </button>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                            <button
                              onClick={() => setReaderPdfId(pdf.id)}
                              className="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-700 text-white font-medium inline-flex items-center gap-1"
                              title="Open in built-in Mozilla PDF.js reader (highlight, add notes, Cmd+S saves back in-place)"
                            >
                              <FileText className="w-3 h-3" /> Read PDF
                            </button>
                            <button
                              onClick={() => handleOpenNative(pdf)}
                              className="px-2 py-1 rounded bg-white hover:bg-stone-50 text-stone-700 border border-stone-200 font-medium inline-flex items-center gap-1"
                              title="Plan B: Open actual file on disk in Preview / default PDF app (Cmd+S saves in-place)"
                            >
                              <AppWindow className="w-3 h-3" /> Native App
                            </button>
                            <a
                              href={`/${pdf.file_path}`}
                              target="_blank"
                              rel="noreferrer"
                              className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 inline-flex items-center gap-1"
                              title="Open raw PDF in browser tab"
                            >
                              <ExternalLink className="w-3 h-3" /> Tab
                            </a>
                            <button
                              onClick={() => handleRevealPdf(pdf)}
                              className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 inline-flex items-center gap-1"
                              title="Reveal this PDF file in Finder"
                            >
                              <FolderOpen className="w-3 h-3" /> Reveal
                            </button>
                            <a
                              href={api.paperPdfDownloadUrl(paper.slug, pdf.id)}
                              download
                              className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 inline-flex items-center gap-1"
                              title="Save As… (download a copy named Author_Year_slug.pdf)"
                            >
                              <Download className="w-3 h-3" /> Save As
                            </a>
                            <button
                              onClick={() => handleSyncAnnotations(pdf)}
                              disabled={syncingPdfId === pdf.id}
                              className="px-2 py-1 rounded border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-800 inline-flex items-center gap-1 disabled:opacity-50"
                              title="Read highlights & sticky notes saved inside this PDF and index for search"
                            >
                              <RefreshCw className={`w-3 h-3 ${syncingPdfId === pdf.id ? 'animate-spin' : ''}`} />
                              Sync Notes
                            </button>
                            <label
                              className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 cursor-pointer inline-flex items-center gap-1"
                              title="Replace this PDF file in-place"
                            >
                              Replace
                              <input
                                type="file"
                                accept="application/pdf"
                                className="hidden"
                                onChange={(e) => {
                                  if (e.target.files?.length) handlePdfUpload(e.target.files, pdf.id)
                                  e.target.value = ''
                                }}
                              />
                            </label>
                            {!pdf.is_primary && (
                              <button
                                onClick={() => handleSetPrimaryPdf(pdf.id)}
                                className="px-2 py-1 rounded border border-stone-200 bg-white hover:bg-stone-50 text-stone-600"
                                title="Make this the primary PDF"
                              >
                                Set Primary
                              </button>
                            )}
                            <button
                              onClick={() => handleDeletePdf(pdf)}
                              className="p-1 rounded border border-stone-200 text-stone-400 hover:text-rose-600 hover:bg-rose-50"
                              title="Delete PDF"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>

                        {showAnns && pdf.annotations.length > 0 && (
                          <div className="pt-2 border-t border-stone-100 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-[11px] font-semibold text-stone-500">
                                Extracted PDF Highlights &amp; Notes ({pdf.annotations.length})
                              </span>
                              <button
                                onClick={() => appendAnnotationsToNotes(pdf)}
                                className="text-[11px] text-indigo-600 hover:underline font-medium"
                              >
                                Copy to Personal Notes
                              </button>
                            </div>
                            <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                              {pdf.annotations.map((a, idx) => (
                                <div key={idx} className="text-xs bg-amber-50/50 border border-amber-200/70 rounded px-2.5 py-1.5">
                                  <span className="text-[10px] font-mono text-amber-800 mr-1.5">p.{a.page}</span>
                                  {a.quote && <span className="italic text-stone-700">&ldquo;{a.quote}&rdquo;</span>}
                                  {a.note && <div className="text-stone-800 font-medium mt-0.5">{a.note}</div>}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              ) : null}

              {/* Multi-file dropzone (always available for adding Main or Supplemental PDFs) */}
              <label
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault()
                  if (e.dataTransfer.files?.length) handlePdfUpload(e.dataTransfer.files)
                }}
                className="flex items-center justify-between gap-3 border-2 border-dashed border-stone-300 hover:border-indigo-400 rounded-lg px-3.5 py-2.5 cursor-pointer bg-white/70 transition"
              >
                <div className="flex items-center gap-2.5 text-xs text-stone-600">
                  <Upload className="w-4 h-4 text-indigo-500 shrink-0" />
                  <div>
                    <div className="font-medium text-stone-700">
                      {uploading
                        ? 'Uploading & extracting figures...'
                        : paper.pdfs && paper.pdfs.length > 0
                          ? 'Drop supplemental PDF(s) here or click to attach'
                          : 'Drop PDF(s) here or click to attach (Main + Supplement supported)'}
                    </div>
                    {paper.deferred_reason && (
                      <div className="text-[11px] text-amber-700 mt-0.5">Deferred: {paper.deferred_reason}</div>
                    )}
                  </div>
                </div>
                <input
                  type="file"
                  accept="application/pdf"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    if (e.target.files?.length) handlePdfUpload(e.target.files)
                    e.target.value = ''
                  }}
                />
              </label>
            </div>

            {/* Key Figures (choose them with the star in the reader's Figures tab) */}
            {paper.figures.length > 0 && (
              <div>
                <div className="flex items-baseline justify-between gap-2 mb-2">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">Key Figures</h2>
                  {paper.pdfs && paper.pdfs.length > 0 && (
                    <span className="text-[11px] text-stone-400">Change with ★ in the reader&apos;s Figures tab</span>
                  )}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {paper.figures.map((fig) => (
                    <a key={fig} href={`/${fig}`} target="_blank" rel="noreferrer">
                      <img
                        src={`/${fig}`}
                        alt="Paper figure"
                        className="rounded-lg border border-stone-200 max-h-72 object-contain bg-white w-full p-1"
                      />
                    </a>
                  ))}
                </div>
              </div>
            )}

            {/* Personal Notes / Marginalia */}
            <div className="bg-amber-50/40 border border-amber-200/70 rounded-xl p-4">
              <div className="flex items-center justify-between mb-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-amber-900">
                  Personal Notes & Marginalia
                </h2>
                {editingNotes ? (
                  <div className="flex items-center gap-2">
                    {(paper.user_notes || '').trim() && (
                      <button
                        onClick={cancelNotesEdit}
                        disabled={savingNotes}
                        className="text-xs px-2 py-1 rounded text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                      >
                        Cancel
                      </button>
                    )}
                    <button
                      onClick={handleSaveNotes}
                      disabled={savingNotes}
                      title="Save (Cmd/Ctrl+Enter)"
                      className="text-xs px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-700 text-white font-medium disabled:opacity-50"
                    >
                      {savingNotes ? 'Saving...' : 'Save Notes'}
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={() => setEditingNotes(true)}
                    title="Edit the Markdown (or double-click the notes)"
                    className="text-xs px-2.5 py-1 rounded border border-amber-300 text-amber-900 hover:bg-amber-100 font-medium"
                  >
                    Edit
                  </button>
                )}
              </div>
              {editingNotes ? (
                <textarea
                  ref={notesBoxRef}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                      e.preventDefault()
                      handleSaveNotes()
                    }
                  }}
                  rows={3}
                  autoFocus={!!(paper.user_notes || '').trim()}
                  placeholder="Add your own critique, grant-relevance notes, or follow-up ideas. Markdown works, including [[paper-slug]] and [[concepts/slug]] links (indexed for hybrid search)..."
                  className="w-full rounded-lg border border-amber-200 bg-white p-2.5 text-sm font-mono leading-relaxed resize-y focus:outline-none focus:ring-2 focus:ring-amber-400"
                />
              ) : (
                <div
                  onDoubleClick={() => setEditingNotes(true)}
                  className="rounded-lg border border-amber-200 bg-white px-3 py-2 text-sm max-h-[560px] overflow-y-auto"
                >
                  <MarkdownView content={notes} onOpenPaper={onOpenPaper} onOpenConcept={onOpenConcept} />
                </div>
              )}
            </div>

            {/* Pinned Q&A (pinned in the reader's Ask) */}
            {paper.pinned_qa && paper.pinned_qa.length > 0 && (
              <div className="border border-stone-200 rounded-xl">
                <button
                  type="button"
                  onClick={() => setShowPinnedQa((v) => !v)}
                  aria-expanded={showPinnedQa}
                  className="w-full flex items-center gap-1.5 px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-stone-600 hover:text-stone-900"
                >
                  {showPinnedQa ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                  <Pin className="w-3 h-3" />
                  Pinned Q&amp;A · {paper.pinned_qa.length}
                  <span className="ml-auto normal-case tracking-normal font-normal text-stone-400">
                    pinned in the reader&apos;s Ask
                  </span>
                </button>
                {showPinnedQa && (
                  <ul className="border-t border-stone-200 divide-y divide-stone-100">
                    {paper.pinned_qa.map((qa) => {
                      const open = openQaId === qa.id
                      return (
                        <li key={qa.id} className="px-4 py-2">
                          <button
                            type="button"
                            onClick={() => setOpenQaId(open ? null : qa.id)}
                            aria-expanded={open}
                            className="w-full text-left text-sm font-medium text-stone-800 hover:text-indigo-700 flex items-start gap-1.5"
                          >
                            {open ? (
                              <ChevronDown className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                            )}
                            <span>{qa.question}</span>
                          </button>
                          {open && (
                            <div className="mt-2 pl-5 text-sm space-y-2">
                              <MarkdownView content={qa.answer} onOpenPaper={onOpenPaper} onOpenConcept={onOpenConcept} />
                              {qa.sources && qa.sources.length > 0 && (
                                <ol className="list-decimal pl-4 text-xs text-stone-500 space-y-0.5">
                                  {qa.sources.map((src) => (
                                    <li key={src.url} className="break-words">
                                      <a href={src.url} target="_blank" rel="noopener noreferrer" className="underline hover:text-stone-800">
                                        {src.title || src.url}
                                      </a>
                                    </li>
                                  ))}
                                </ol>
                              )}
                              <div className="text-[11px] text-stone-400">
                                {qa.provider}
                                {qa.web ? ' · web' : ''}
                                {qa.created_at
                                  ? ` · ${new Date(qa.created_at.replace(' ', 'T') + 'Z').toLocaleDateString()}`
                                  : ''}
                              </div>
                            </div>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                )}
              </div>
            )}

            {/* Full Body / Deep-Read Content */}
            <div className="border-t border-stone-200 pt-5">
              <MarkdownView
                content={paper.body_md || paper.summary || paper.abstract}
                onOpenPaper={onOpenPaper}
                onOpenConcept={onOpenConcept}
              />
            </div>
          </div>
        )}
      </div>

      {paper && readerPdfId !== null && paper.pdfs && paper.pdfs.length > 0 && (
        <PdfReaderModal
          paperSlug={paper.slug}
          paperTitle={paper.title}
          pdfs={paper.pdfs}
          initialPdfId={readerPdfId}
          onClose={() => {
            setReaderPdfId(null)
            // Pins made in the reader's Ask show here once it closes.
            api
              .paper(paper.slug)
              .then(setPaper)
              .catch(() => {})
          }}
          onSaved={async () => {
            const fresh = await api.paper(paper.slug)
            setPaper(fresh)
            onUpdated?.()
          }}
          onAppendNotes={appendBlockToNotes}
          onOpenPaper={(citedSlug) => {
            setReaderPdfId(null)
            onOpenPaper(citedSlug)
          }}
        />
      )}
    </div>
  )
}
