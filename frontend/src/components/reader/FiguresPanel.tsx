import React from 'react'
import { AlertCircle, Crosshair, Image as ImageIcon, Loader2, Pin, RefreshCw, Star } from 'lucide-react'
import { KeyFiguresState, PdfFigureItem } from '../../types'

interface Props {
  figures: PdfFigureItem[]
  loading: boolean
  notice: string | null
  pinnedKey: string | null
  onDismissNotice: () => void
  onRefresh: () => void
  onOpenFigure: (fig: PdfFigureItem) => void
  onPinFigure: (fig: PdfFigureItem) => void
  onLocateFigure: (fig: PdfFigureItem) => void
  /** Key figures shown on the paper page; null hides the star controls. */
  keyFigures?: KeyFiguresState | null
  keyFiguresBusy?: boolean
  onToggleKeyFigure?: (fig: PdfFigureItem) => void
  onResetKeyFigures?: () => void
}

const KEY_SOURCE_TEXT: Record<string, string> = {
  auto: 'picked automatically',
  user: 'chosen by you',
  curated: 'hand-picked earlier (★ here replaces them)',
  legacy: 'from an older automatic capture',
}

export function figureKey(fig: PdfFigureItem): string {
  return `${fig.pdf_id}:${fig.page}:${fig.label}`
}

export const FiguresPanel: React.FC<Props> = ({
  figures,
  loading,
  notice,
  pinnedKey,
  onDismissNotice,
  onRefresh,
  onOpenFigure,
  onPinFigure,
  onLocateFigure,
  keyFigures,
  keyFiguresBusy,
  onToggleKeyFigure,
  onResetKeyFigures,
}) => {
  const keySet = new Set(
    keyFigures && (keyFigures.source === 'auto' || keyFigures.source === 'user')
      ? keyFigures.items.map((r) => `${r.pdf_id}:${r.page}:${r.label}`)
      : [],
  )
  return (
    <div className="h-full flex flex-col">
      <div className="p-2.5 border-b border-stone-800 flex items-center justify-between gap-2 shrink-0">
        <span className="text-[11px] text-stone-400">
          {figures.length} {figures.length === 1 ? 'figure/table' : 'figures & tables'}
        </span>
        <button
          onClick={onRefresh}
          disabled={loading}
          className="px-2 py-1 rounded bg-stone-800 hover:bg-stone-700 disabled:opacity-40 text-[11px] text-stone-200 inline-flex items-center gap-1"
          title="Re-scan caption-anchored figures"
        >
          {loading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
          Rescan
        </button>
      </div>

      {keyFigures && onToggleKeyFigure && figures.length > 0 && (
        <div className="px-2.5 py-1.5 border-b border-stone-800 text-[11px] text-stone-400 flex items-center justify-between gap-2 shrink-0">
          <span className="min-w-0">
            <Star className="w-3 h-3 inline -mt-0.5 mr-1 text-amber-400" fill="currentColor" />
            Key figures on the paper page: {KEY_SOURCE_TEXT[keyFigures.source] || 'none yet'}
          </span>
          {keyFigures.source !== 'auto' && onResetKeyFigures && (
            <button
              onClick={onResetKeyFigures}
              disabled={keyFiguresBusy}
              className="shrink-0 text-indigo-300 hover:text-indigo-200 disabled:opacity-40"
              title="Replace the paper page's key figures with automatic picks from this paper's figures"
            >
              {keyFigures.source === 'user' ? 'Reset to automatic' : 'Use automatic picks'}
            </button>
          )}
        </div>
      )}

      {notice && (
        <div className="m-2.5 p-2 rounded-lg bg-amber-950/70 border border-amber-800 text-[11px] text-amber-200 flex items-start gap-2">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-400" />
          <span className="flex-1">{notice}</span>
          <button onClick={onDismissNotice} className="text-amber-300 hover:text-white">
            ×
          </button>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-2.5 space-y-2.5">
        {loading && figures.length === 0 && (
          <div className="py-8 text-center text-xs text-stone-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Detecting figures...
          </div>
        )}
        {!loading && figures.length === 0 && (
          <div className="py-8 px-3 text-center text-xs text-stone-500 space-y-1">
            <ImageIcon className="w-5 h-5 mx-auto text-stone-600" />
            <p>No caption-anchored figures or tables detected in this PDF.</p>
          </div>
        )}
        {figures.map((fig) => {
          const key = figureKey(fig)
          const isPinned = pinnedKey === key
          const isKey = keySet.has(key)
          return (
            <div
              key={key}
              className="rounded-lg bg-stone-900 border border-stone-800 overflow-hidden hover:border-stone-700 transition"
            >
              <button
                onClick={() => onOpenFigure(fig)}
                className="w-full bg-white p-1.5 flex items-center justify-center max-h-40 overflow-hidden cursor-zoom-in"
                title="Open floating zoomable figure window"
              >
                <img
                  src={fig.image_url}
                  alt={fig.label}
                  className="max-h-36 w-auto object-contain"
                  loading="lazy"
                />
              </button>
              <div className="p-2 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <button
                    onClick={() => onOpenFigure(fig)}
                    className="text-xs font-semibold text-stone-100 hover:text-indigo-300 text-left"
                  >
                    {fig.label}
                    {fig.pdf_label && !fig.is_primary ? ` · ${fig.pdf_label}` : ''}
                  </button>
                  <div className="flex items-center gap-1 shrink-0">
                    {keyFigures && onToggleKeyFigure && (
                      <button
                        onClick={() => onToggleKeyFigure(fig)}
                        disabled={keyFiguresBusy}
                        aria-pressed={isKey}
                        className={`p-1 rounded hover:bg-stone-800 disabled:opacity-40 ${
                          isKey ? 'text-amber-400' : 'text-stone-400 hover:text-stone-100'
                        }`}
                        title={isKey ? 'Remove from the paper page\'s key figures' : 'Show as a key figure on the paper page'}
                      >
                        <Star className="w-3 h-3" fill={isKey ? 'currentColor' : 'none'} />
                      </button>
                    )}
                    <button
                      onClick={() => onLocateFigure(fig)}
                      className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-stone-100"
                      title={`Jump to page ${fig.page}`}
                    >
                      <Crosshair className="w-3 h-3" />
                    </button>
                    <button
                      onClick={() => onPinFigure(fig)}
                      className={`p-1 rounded hover:bg-stone-800 ${
                        isPinned ? 'text-indigo-400' : 'text-stone-400 hover:text-stone-100'
                      }`}
                      title={isPinned ? 'Unpin figure' : 'Pin figure to top of side panel'}
                    >
                      <Pin className="w-3 h-3" />
                    </button>
                    <span className="text-[10px] font-mono text-stone-500">p.{fig.page}</span>
                  </div>
                </div>
                {fig.caption && (
                  <p className="text-[11px] text-stone-400 line-clamp-2 leading-snug">{fig.caption}</p>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
