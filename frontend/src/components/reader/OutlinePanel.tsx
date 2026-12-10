import React from 'react'
import { OutlineItem } from './useViewerBridge'

interface Props {
  items: OutlineItem[] | null
  currentPage: number
  /** PDF-space y at the top of the viewport on `currentPage`, when known. */
  currentTop?: number | null
  onGoto: (page: number, top?: number | null) => void
}

/** A heading counts as "reached" once it is within this many points below the viewport top. */
const REACHED_SLACK = 40

export const OutlinePanel: React.FC<Props> = ({ items, currentPage, currentTop, onGoto }) => {
  if (items === null) {
    return <div className="p-4 text-xs text-stone-400">Loading outline…</div>
  }
  if (items.length === 0) {
    return <div className="p-4 text-xs text-stone-400">This PDF has no outline (bookmarks).</div>
  }
  // The section you're in: the last heading at or above the top of the viewport
  // (PDF space: larger y is higher on the page).
  const reached = (it: OutlineItem) =>
    it.page < currentPage ||
    (it.page === currentPage && (it.top == null || currentTop == null || it.top >= currentTop - REACHED_SLACK))
  let activeIdx = -1
  items.forEach((it, i) => {
    if (reached(it)) activeIdx = i
  })

  return (
    <ul className="h-full overflow-y-auto py-2">
      {items.map((it, i) => (
        <li key={`${i}-${it.page}`}>
          <button
            onClick={() => onGoto(it.page, it.top)}
            style={{ paddingLeft: 12 + Math.min(it.depth, 5) * 14 }}
            className={`w-full text-left pr-3 py-1.5 text-xs flex items-baseline gap-2 transition ${
              i === activeIdx ? 'bg-indigo-950/70 text-indigo-200' : 'text-stone-300 hover:bg-stone-800'
            }`}
          >
            <span className={`flex-1 min-w-0 truncate ${it.depth === 0 ? 'font-medium' : ''}`} title={it.title}>
              {it.title}
            </span>
            <span className="text-[10px] font-mono text-stone-500 shrink-0">{it.page}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}
