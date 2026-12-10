import React from 'react'
import { Crosshair, Maximize2, Pin, X } from 'lucide-react'
import { PdfFigureItem } from '../../types'

interface Props {
  figure: PdfFigureItem
  onExpand: () => void
  onLocate: () => void
  onUnpin: () => void
}

export const PinnedFigureStrip: React.FC<Props> = ({ figure, onExpand, onLocate, onUnpin }) => {
  return (
    <div className="shrink-0 bg-stone-900 border-b border-stone-800 p-2 space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <span className="inline-flex items-center gap-1 font-semibold text-indigo-300 truncate">
          <Pin className="w-3 h-3 shrink-0" />
          <span className="truncate">{figure.label}</span>
          <span className="text-stone-500 font-mono">p.{figure.page}</span>
        </span>
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={onLocate}
            className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-white"
            title={`Jump to page ${figure.page}`}
          >
            <Crosshair className="w-3 h-3" />
          </button>
          <button
            onClick={onExpand}
            className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-white"
            title="Open floating figure window"
          >
            <Maximize2 className="w-3 h-3" />
          </button>
          <button
            onClick={onUnpin}
            className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-white"
            title="Unpin figure"
          >
            <X className="w-3 h-3" />
          </button>
        </div>
      </div>
      <button
        onClick={onExpand}
        className="w-full rounded bg-white p-1 flex items-center justify-center max-h-32 overflow-hidden cursor-zoom-in"
        title="Click to zoom floating figure window"
      >
        <img src={figure.image_url} alt={figure.label} className="max-h-28 w-auto object-contain" />
      </button>
    </div>
  )
}
