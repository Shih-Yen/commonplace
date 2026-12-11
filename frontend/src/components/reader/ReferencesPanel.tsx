import React, { useMemo, useState } from 'react'
import { BookOpen, Check, Download, ExternalLink, Loader2, RefreshCw, Search } from 'lucide-react'
import { api } from '../../api'
import { PdfReferenceItem } from '../../types'

interface Props {
  references: PdfReferenceItem[]
  loading: boolean
  onRefresh: () => void
  onGoto: (page: number, top?: number | null) => void
  onOpenLibraryPaper?: (slug: string) => void
  onImportedRef: (idx: number, slug: string) => void
}

export const ReferencesPanel: React.FC<Props> = ({
  references,
  loading,
  onRefresh,
  onGoto,
  onOpenLibraryPaper,
  onImportedRef,
}) => {
  const [filter, setFilter] = useState('')
  const [importingIdx, setImportingIdx] = useState<number | null>(null)
  const [importErr, setImportErr] = useState<string | null>(null)

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    if (!q) return references
    return references.filter(
      (r) =>
        r.text.toLowerCase().includes(q) ||
        r.label.toLowerCase().includes(q) ||
        r.doi.toLowerCase().includes(q) ||
        r.arxiv_id.toLowerCase().includes(q),
    )
  }, [references, filter])

  const handleImport = async (ref: PdfReferenceItem) => {
    if (!ref.doi && !ref.arxiv_id) return
    setImportingIdx(ref.idx)
    setImportErr(null)
    try {
      const resolved = await api.extResolve({
        page: { url: '', title: ref.text.slice(0, 140), meta: {} },
        ids: { doi: ref.doi || '', arxiv_id: ref.arxiv_id || '' },
      })
      if (resolved.status === 'exists' && resolved.match?.slug) {
        onImportedRef(ref.idx, resolved.match.slug)
        return
      }
      if (!resolved.metadata?.title) {
        setImportErr(`Could not resolve metadata for ${ref.label || `ref #${ref.idx}`}.`)
        return
      }
      const reqId =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID()
          : `ref-${Date.now()}-${ref.idx}`
      const imp = await api.extImport({
        request_id: reqId,
        metadata: resolved.metadata,
        topic_slugs: (resolved.suggested_topics || []).slice(0, 2).map((t: any) => t.slug),
        queue_deep_read: true,
        star: true,
        source_channel: 'reader-citation',
      })
      if (imp.slug) onImportedRef(ref.idx, imp.slug)
    } catch (e: any) {
      setImportErr(e?.message || 'Import failed')
    } finally {
      setImportingIdx(null)
    }
  }

  return (
    <div className="h-full flex flex-col">
      <div className="p-2.5 border-b border-stone-800 space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-stone-400">
            {references.length} parsed references
          </span>
          <button
            onClick={onRefresh}
            disabled={loading}
            className="px-2 py-1 rounded bg-stone-800 hover:bg-stone-700 disabled:opacity-40 text-[11px] text-stone-200 inline-flex items-center gap-1"
          >
            {loading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
            Reparse
          </button>
        </div>
        <div className="relative">
          <Search className="w-3 h-3 text-stone-500 absolute left-2.5 top-2" />
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter author, title, DOI..."
            className="w-full bg-stone-900 border border-stone-800 rounded-md pl-7 pr-2.5 py-1 text-[11px] text-stone-200 placeholder:text-stone-500 focus:outline-none focus:border-indigo-500"
          />
        </div>
        {importErr && <div className="text-[11px] text-rose-400">{importErr}</div>}
      </div>

      <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
        {loading && references.length === 0 && (
          <div className="py-8 text-center text-xs text-stone-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Parsing bibliography...
          </div>
        )}
        {!loading && filtered.length === 0 && (
          <div className="py-8 px-3 text-center text-xs text-stone-500">
            {references.length === 0 ? 'No References section detected.' : 'No matching references.'}
          </div>
        )}
        {filtered.map((r) => (
          <div key={r.idx} className="rounded-lg bg-stone-900 border border-stone-800 p-2.5 space-y-1.5 text-[11px]">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-indigo-300 font-mono">
                {r.label || `#${r.idx}`}
              </span>
              <div className="flex items-center gap-1.5 shrink-0">
                {r.page > 0 && (
                  <button
                    onClick={() => onGoto(r.page, r.bbox?.[3] ?? null)}
                    className="text-[10px] font-mono text-stone-400 hover:text-stone-200"
                    title="Jump to bibliography entry"
                  >
                    p.{r.page}
                  </button>
                )}
                {r.paper_slug ? (
                  <button
                    onClick={() => onOpenLibraryPaper?.(r.paper_slug!)}
                    className="px-1.5 py-0.5 rounded bg-emerald-950 border border-emerald-800 text-emerald-300 hover:bg-emerald-900 text-[10px] inline-flex items-center gap-1"
                    title={r.paper_title || r.paper_slug}
                  >
                    <BookOpen className="w-2.5 h-2.5" /> In Library
                  </button>
                ) : (r.doi || r.arxiv_id) ? (
                  <button
                    onClick={() => handleImport(r)}
                    disabled={importingIdx === r.idx}
                    className="px-1.5 py-0.5 rounded bg-indigo-950 border border-indigo-800 text-indigo-200 hover:bg-indigo-900 text-[10px] inline-flex items-center gap-1 disabled:opacity-40"
                    title="Resolve & import the cited paper: starred and queued for a deep read, like Quick Inbox saves"
                  >
                    {importingIdx === r.idx ? (
                      <Loader2 className="w-2.5 h-2.5 animate-spin" />
                    ) : (
                      <Download className="w-2.5 h-2.5" />
                    )}
                    Import
                  </button>
                ) : null}
              </div>
            </div>
            <p className="text-stone-300 leading-snug">{r.text}</p>
            {(r.doi || r.arxiv_id) && (
              <div className="flex flex-wrap gap-2 text-[10px] text-stone-400">
                {r.doi && (
                  <a
                    href={`https://doi.org/${r.doi}`}
                    target="_blank"
                    rel="noreferrer"
                    className="hover:text-indigo-300 inline-flex items-center gap-0.5"
                  >
                    DOI: {r.doi} <ExternalLink className="w-2.5 h-2.5" />
                  </a>
                )}
                {r.arxiv_id && (
                  <a
                    href={`https://arxiv.org/abs/${r.arxiv_id}`}
                    target="_blank"
                    rel="noreferrer"
                    className="hover:text-indigo-300 inline-flex items-center gap-0.5"
                  >
                    arXiv:{r.arxiv_id} <ExternalLink className="w-2.5 h-2.5" />
                  </a>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
