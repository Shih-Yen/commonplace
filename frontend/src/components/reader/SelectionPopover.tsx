import React from 'react'
import { Copy, NotebookPen, Sparkles, X } from 'lucide-react'
import { ViewerSelection } from './useViewerBridge'

interface Props {
  selection: ViewerSelection
  /** Size of the viewer area the selection rect is relative to. */
  bounds: { width: number; height: number }
  onCopy: () => void
  onAddToNotes?: () => void
  onAsk?: () => void
  onDismiss: () => void
}

const POPOVER_W = 300
const POPOVER_H = 36

export const SelectionPopover: React.FC<Props> = ({ selection, bounds, onCopy, onAddToNotes, onAsk, onDismiss }) => {
  const { rect } = selection
  // Prefer above the selection (PDF.js puts its own Highlight button below/after it).
  let top = rect.y - POPOVER_H - 10
  if (top < 8) top = Math.min(rect.y + rect.height + 10, bounds.height - POPOVER_H - 8)
  const left = Math.max(8, Math.min(rect.x + rect.width / 2 - POPOVER_W / 2, bounds.width - POPOVER_W - 8))

  return (
    <div
      role="toolbar"
      aria-label="Selected text actions"
      style={{ top, left, width: POPOVER_W }}
      className="absolute z-10 h-9 px-1 rounded-lg bg-stone-950/95 border border-stone-700 shadow-xl flex items-center gap-0.5 text-[11px] text-stone-200"
    >
      <button
        onClick={onCopy}
        className="px-2 py-1 rounded hover:bg-stone-800 inline-flex items-center gap-1"
        title={`Copy as "quote" (p. ${selection.page})`}
      >
        <Copy className="w-3 h-3" /> Copy quote
      </button>
      {onAddToNotes && (
        <button
          onClick={onAddToNotes}
          className="px-2 py-1 rounded hover:bg-stone-800 inline-flex items-center gap-1"
          title="Append this passage to the paper's Personal Notes"
        >
          <NotebookPen className="w-3 h-3" /> Add to Notes
        </button>
      )}
      <button
        onClick={onAsk}
        disabled={!onAsk}
        className={`px-2 py-1 rounded inline-flex items-center gap-1 ${
          onAsk ? 'hover:bg-stone-800 text-indigo-300 hover:text-indigo-200' : 'text-stone-500 cursor-not-allowed'
        }`}
        title="Open Ask this paper with this passage attached"
      >
        <Sparkles className="w-3 h-3" /> Ask
      </button>
      <button onClick={onDismiss} className="ml-auto p-1 rounded hover:bg-stone-800 text-stone-400" title="Dismiss (Esc)">
        <X className="w-3 h-3" />
      </button>
    </div>
  )
}
