import React, { useEffect, useRef, useState } from 'react'
import { ChevronDown, Download } from 'lucide-react'

interface Props {
  params: Record<string, string | number | boolean | undefined | null>
  label?: string
  compact?: boolean
  align?: 'left' | 'right'
  title?: string
}

export function buildExportCitationsUrl(
  fmt: 'bib' | 'ris' | 'csljson',
  params: Record<string, string | number | boolean | undefined | null>,
): string {
  const sp = new URLSearchParams()
  sp.set('fmt', fmt)
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      sp.set(k, String(v))
    }
  })
  return `/api/export/citations?${sp.toString()}`
}

export const ExportCitationsMenu: React.FC<Props> = ({
  params,
  label = 'Export',
  compact = false,
  align = 'right',
  title = 'Export citations for LaTeX, Zotero, EndNote, or Pandoc',
}) => {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [open])

  const triggerDownload = (fmt: 'bib' | 'ris' | 'csljson') => {
    const url = buildExportCitationsUrl(fmt, params)
    const a = document.createElement('a')
    a.href = url
    a.download = ''
    document.body.appendChild(a)
    a.click()
    a.remove()
    setOpen(false)
  }

  return (
    <div ref={ref} className="relative inline-block" onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        title={title}
        className={`inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 font-medium transition ${
          compact ? 'px-2 py-1 text-[11px]' : 'px-2.5 py-1.5 text-xs'
        }`}
      >
        <Download className={compact ? 'w-3 h-3' : 'w-3.5 h-3.5'} />
        <span>{label}</span>
        <ChevronDown className="w-3 h-3 opacity-60" />
      </button>

      {open && (
        <div
          className={`absolute z-30 mt-1 w-56 rounded-lg border border-stone-200 bg-white shadow-lg py-1 text-left ${
            align === 'right' ? 'right-0' : 'left-0'
          }`}
        >
          <button
            type="button"
            onClick={() => triggerDownload('bib')}
            className="w-full px-3 py-2 text-left hover:bg-indigo-50/70 transition"
          >
            <div className="text-xs font-semibold text-stone-800">BibTeX (.bib)</div>
            <div className="text-[10px] text-stone-500">LaTeX · Overleaf · Zotero · Typst</div>
          </button>
          <button
            type="button"
            onClick={() => triggerDownload('ris')}
            className="w-full px-3 py-2 text-left hover:bg-indigo-50/70 transition"
          >
            <div className="text-xs font-semibold text-stone-800">RIS (.ris)</div>
            <div className="text-[10px] text-stone-500">EndNote · Zotero · Paperpile · Mendeley</div>
          </button>
          <button
            type="button"
            onClick={() => triggerDownload('csljson')}
            className="w-full px-3 py-2 text-left hover:bg-indigo-50/70 transition"
          >
            <div className="text-xs font-semibold text-stone-800">CSL-JSON (.json)</div>
            <div className="text-[10px] text-stone-500">Pandoc · Quarto · Zotero · Obsidian</div>
          </button>
        </div>
      )}
    </div>
  )
}
