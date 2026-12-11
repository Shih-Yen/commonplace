import React, { useEffect, useRef, useState } from 'react'
import { ChevronDown, Download, X } from 'lucide-react'
import { apiErrorText } from './CollectionManager'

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

// Synthesis packet (Markdown) for the same selection as the citation export.
export function buildPacketUrl(
  params: Record<string, string | number | boolean | undefined | null>,
  opts: { download?: boolean; bibtex?: boolean } = {},
): string {
  const sp = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') sp.set(k, String(v))
  })
  if (opts.download) sp.set('download', 'true')
  if (opts.bibtex) sp.set('bibtex', 'true')
  return `/api/export/packet?${sp.toString()}`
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
  const [packetBusy, setPacketBusy] = useState(false)
  const [packetNotice, setPacketNotice] = useState<string | null>(null)
  // Shown when the browser blocks the clipboard, so the packet can still be copied by hand.
  const [packetFallback, setPacketFallback] = useState<string | null>(null)

  useEffect(() => {
    if (!packetNotice) return
    const t = setTimeout(() => setPacketNotice(null), 4000)
    return () => clearTimeout(t)
  }, [packetNotice])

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

  const downloadUrl = (url: string) => {
    const a = document.createElement('a')
    a.href = url
    a.download = ''
    document.body.appendChild(a)
    a.click()
    a.remove()
  }

  const copyPacket = async () => {
    setPacketBusy(true)
    try {
      const res = await fetch(buildPacketUrl(params))
      if (!res.ok) throw new Error(await res.text())
      const text = await res.text()
      const n = res.headers.get('X-Export-Count') || '?'
      setOpen(false)
      try {
        await navigator.clipboard.writeText(text)
        setPacketNotice(`Copied the synthesis packet (${n} paper${n === '1' ? '' : 's'}).`)
      } catch {
        setPacketFallback(text)
      }
    } catch (e) {
      setOpen(false)
      setPacketNotice(`Could not build the packet: ${apiErrorText(e)}`)
    } finally {
      setPacketBusy(false)
    }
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
          <div className="border-t border-stone-100 my-1" />
          <div className="px-3 pt-1 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
            Synthesis packet
          </div>
          <button
            type="button"
            onClick={copyPacket}
            disabled={packetBusy}
            title="One Markdown block with citekeys, takeaways, lemmas, claims, limitations, your notes and PDF highlights"
            className="w-full px-3 py-2 text-left hover:bg-indigo-50/70 transition disabled:opacity-50"
          >
            <div className="text-xs font-semibold text-stone-800">
              {packetBusy ? 'Building packet…' : 'Copy synthesis packet'}
            </div>
            <div className="text-[10px] text-stone-500">Markdown for a manuscript, grant or LLM chat</div>
          </button>
          <button
            type="button"
            onClick={() => {
              downloadUrl(buildPacketUrl(params, { download: true, bibtex: true }))
              setOpen(false)
            }}
            className="w-full px-3 py-2 text-left hover:bg-indigo-50/70 transition"
          >
            <div className="text-xs font-semibold text-stone-800">Download packet (.md)</div>
            <div className="text-[10px] text-stone-500">The packet plus its BibTeX</div>
          </button>
        </div>
      )}

      {packetNotice && (
        <div className="absolute z-30 mt-1 left-0 whitespace-nowrap rounded-md bg-stone-800 text-white text-[11px] px-2 py-1 shadow">
          {packetNotice}
        </div>
      )}

      {packetFallback !== null && (
        <div className="fixed inset-0 z-50 bg-black/30 flex items-center justify-center p-6" onClick={() => setPacketFallback(null)}>
          <div
            className="bg-white rounded-xl shadow-xl w-full max-w-3xl p-4 space-y-2 text-left"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-stone-800">Synthesis packet</div>
              <button onClick={() => setPacketFallback(null)} aria-label="Close" className="text-stone-400 hover:text-stone-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs text-stone-500">
              The browser did not allow copying automatically. Select the text below and copy it, or download it.
            </div>
            <textarea
              readOnly
              value={packetFallback}
              onFocus={(e) => e.currentTarget.select()}
              aria-label="Synthesis packet text"
              className="w-full h-80 text-xs font-mono border border-stone-200 rounded-md p-2 bg-stone-50"
            />
            <div className="flex justify-end">
              <button
                onClick={() => downloadUrl(buildPacketUrl(params, { download: true, bibtex: true }))}
                className="px-3 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium"
              >
                Download packet (.md)
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
