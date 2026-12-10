import React from 'react'
import { Highlighter, NotebookPen, RefreshCw, StickyNote } from 'lucide-react'
import { PaperPdfAnnotation, PaperPdfAttachment } from '../../types'

interface Props {
  pdf: PaperPdfAttachment
  dirty: boolean
  syncing: boolean
  onGoto: (page: number, top?: number | null) => void
  onSync: () => void
  /** Present only when the host can append to Personal Notes. */
  onAppendAll?: () => void
}

const KIND_LABEL: Record<string, string> = {
  highlight: 'Highlight',
  underline: 'Underline',
  squiggly: 'Squiggly',
  strikeout: 'Strikeout',
  text: 'Note',
  freetext: 'Text box',
}

function jumpTop(a: PaperPdfAnnotation): number | null {
  // rect is [x0, y0, x1, y1] in PDF space; land a little above the top edge.
  return a.rect && a.rect.length === 4 ? a.rect[3] + 24 : null
}

export const HighlightsPanel: React.FC<Props> = ({ pdf, dirty, syncing, onGoto, onSync, onAppendAll }) => {
  const anns = [...(pdf.annotations || [])].sort((a, b) => a.page - b.page)

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="px-3 py-2 border-b border-stone-800 flex items-center gap-1.5">
        <button
          onClick={onSync}
          disabled={syncing}
          className="px-2 py-1 rounded text-[11px] bg-stone-800 hover:bg-stone-700 text-stone-200 border border-stone-700 inline-flex items-center gap-1 disabled:opacity-50"
          title="Re-read highlights & notes saved inside this PDF (e.g. after editing in Preview) and index them for search"
        >
          <RefreshCw className={`w-3 h-3 ${syncing ? 'animate-spin' : ''}`} /> Sync Notes
        </button>
        {onAppendAll && anns.length > 0 && (
          <button
            onClick={onAppendAll}
            className="px-2 py-1 rounded text-[11px] bg-stone-800 hover:bg-stone-700 text-stone-200 border border-stone-700 inline-flex items-center gap-1"
            title="Append all highlights below to this paper's Personal Notes"
          >
            <NotebookPen className="w-3 h-3" /> Append to Notes
          </button>
        )}
      </div>

      {dirty && (
        <div className="mx-3 mt-2 px-2 py-1.5 rounded text-[11px] bg-amber-950/60 border border-amber-800 text-amber-200">
          Unsaved highlights appear here after you save (⌘S).
        </div>
      )}

      {anns.length === 0 ? (
        <div className="p-4 text-xs text-stone-400 leading-relaxed">
          No saved highlights yet. Select text and choose <span className="text-stone-200">Highlight</span>, or use the
          PDF.js editor tools, then save with ⌘S.
        </div>
      ) : (
        <ul className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {anns.map((a, i) => (
            <li key={`${a.page}-${i}`}>
              <button
                onClick={() => onGoto(a.page, jumpTop(a))}
                className="w-full text-left rounded-md p-2 bg-stone-900 hover:bg-stone-800 border border-stone-800 hover:border-stone-700 transition"
                title={`Go to page ${a.page}`}
              >
                <div className="flex items-center gap-1.5 text-[10px] text-stone-400 mb-1">
                  {a.kind === 'text' || a.kind === 'freetext' ? (
                    <StickyNote className="w-3 h-3 text-sky-400" />
                  ) : (
                    <Highlighter className="w-3 h-3 text-amber-400" />
                  )}
                  <span>{KIND_LABEL[a.kind] || a.kind}</span>
                  <span className="ml-auto font-mono">p. {a.page}</span>
                </div>
                {a.quote && <p className="text-xs text-stone-200 leading-snug line-clamp-4">“{a.quote}”</p>}
                {a.note && <p className="mt-1 text-[11px] text-sky-300 leading-snug line-clamp-3">{a.note}</p>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
