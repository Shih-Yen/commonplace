import React, { useState } from 'react'
import { ArrowDownRight, BookOpen, Download, ExternalLink, Loader2, X } from 'lucide-react'
import { api } from '../../api'
import { PdfReferenceItem } from '../../types'

interface Props {
  reference: PdfReferenceItem
  onGotoReference: (ref: PdfReferenceItem) => void
  onOpenLibraryPaper?: (slug: string) => void
  onImported: (idx: number, slug: string) => void
  onDismiss: () => void
}

export const CitationCard: React.FC<Props> = ({
  reference,
  onGotoReference,
  onOpenLibraryPaper,
  onImported,
  onDismiss,
}) => {
  const [importing, setImporting] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const handleImport = async () => {
    if (!reference.doi && !reference.arxiv_id) return
    setImporting(true)
    setErr(null)
    try {
      const resolved = await api.extResolve({
        page: { url: '', title: reference.text.slice(0, 140), meta: {} },
        ids: { doi: reference.doi || '', arxiv_id: reference.arxiv_id || '' },
      })
      if (resolved.status === 'exists' && resolved.match?.slug) {
        onImported(reference.idx, resolved.match.slug)
        return
      }
      if (!resolved.metadata?.title) {
        setErr('Could not resolve reference metadata.')
        return
      }
      const reqId =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID()
          : `card-${Date.now()}-${reference.idx}`
      const imp = await api.extImport({
        request_id: reqId,
        metadata: resolved.metadata,
        topic_slugs: (resolved.suggested_topics || []).slice(0, 2).map((t: any) => t.slug),
        queue_deep_read: true,
        star: true,
        source_channel: 'reader-citation',
      })
      if (imp.slug) onImported(reference.idx, imp.slug)
    } catch (e: any) {
      setErr(e?.message || 'Import failed')
    } finally {
      setImporting(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="false"
      aria-label={`Reference ${reference.label || reference.idx}`}
      className="absolute bottom-4 left-1/2 -translate-x-1/2 z-20 w-[min(560px,calc(100%-32px))] rounded-xl bg-stone-950/95 border border-stone-700 shadow-2xl p-3 space-y-2 text-xs text-stone-200"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-mono font-semibold text-indigo-300">
            {reference.label || `Reference #${reference.idx}`}
          </span>
          <span className="text-[11px] font-mono text-stone-500">p.{reference.page}</span>
        </div>
        <button onClick={onDismiss} className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-white" title="Dismiss (Esc)">
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      <p className="text-[11px] text-stone-200 leading-relaxed max-h-28 overflow-y-auto">{reference.text}</p>
      {err && <div className="text-[11px] text-rose-400">{err}</div>}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-stone-800">
        <div className="flex items-center gap-2 text-[11px] text-stone-400">
          {reference.doi && (
            <a
              href={`https://doi.org/${reference.doi}`}
              target="_blank"
              rel="noreferrer"
              className="hover:text-indigo-300 inline-flex items-center gap-0.5"
            >
              DOI <ExternalLink className="w-3 h-3" />
            </a>
          )}
          {reference.arxiv_id && (
            <a
              href={`https://arxiv.org/abs/${reference.arxiv_id}`}
              target="_blank"
              rel="noreferrer"
              className="hover:text-indigo-300 inline-flex items-center gap-0.5"
            >
              arXiv <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </div>
        <div className="flex items-center gap-2">
          {reference.paper_slug ? (
            <button
              onClick={() => onOpenLibraryPaper?.(reference.paper_slug!)}
              className="px-2 py-1 rounded bg-emerald-950 border border-emerald-800 text-emerald-300 hover:bg-emerald-900 text-[11px] inline-flex items-center gap-1"
            >
              <BookOpen className="w-3 h-3" /> Open in Library
            </button>
          ) : (reference.doi || reference.arxiv_id) ? (
            <button
              onClick={handleImport}
              disabled={importing}
              title="Starred and queued for a deep read, like Quick Inbox saves"
              className="px-2 py-1 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white text-[11px] inline-flex items-center gap-1"
            >
              {importing ? <Loader2 className="w-3 h-3 animate-spin" /> : <Download className="w-3 h-3" />}
              Import to Library
            </button>
          ) : null}
          <button
            onClick={() => onGotoReference(reference)}
            className="px-2 py-1 rounded bg-stone-800 hover:bg-stone-700 text-stone-100 text-[11px] inline-flex items-center gap-1"
          >
            <ArrowDownRight className="w-3 h-3" /> Go to reference
          </button>
        </div>
      </div>
    </div>
  )
}
