import React, { useEffect, useRef, useState } from 'react'
import { AlertTriangle, BookCheck, FileClock, ShieldAlert, ShieldCheck, ShieldQuestion } from 'lucide-react'

interface ConfidenceProps {
  confidence?: string
  reason?: string
}

/**
 * Compact confidence pill (`high` / `medium` / `low`).
 * Completely calm at rest; hovering or clicking opens a floating screening-notes popover
 * when `reason` is present so detailed rationale stays hidden until requested.
 */
export const ConfidenceBadge: React.FC<ConfidenceProps> = ({ confidence, reason }) => {
  const [pinned, setPinned] = useState(false)
  const [hovered, setHovered] = useState(false)
  const wrapRef = useRef<HTMLSpanElement | null>(null)

  useEffect(() => {
    if (!pinned) return
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setPinned(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [pinned])

  if (!confidence) return null
  const c = confidence.toLowerCase()
  const cls =
    c === 'high'
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200/80'
      : c === 'medium'
        ? 'bg-amber-50 text-amber-800 border-amber-200/80'
        : 'bg-rose-50 text-rose-700 border-rose-200/80'

  const Icon = c === 'high' ? ShieldCheck : c === 'medium' ? ShieldQuestion : ShieldAlert
  const hasReason = Boolean(reason && reason.trim())
  const open = hasReason && (pinned || hovered)

  return (
    <span
      ref={wrapRef}
      className="relative inline-flex items-center"
      onMouseEnter={() => hasReason && setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation()
          if (hasReason) setPinned((v) => !v)
        }}
        title={hasReason ? 'Hover or click for credibility screening notes' : undefined}
        className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium border transition ${cls} ${
          hasReason ? 'cursor-pointer hover:brightness-95 underline decoration-dotted underline-offset-2' : 'cursor-default'
        }`}
      >
        <Icon className="w-2.5 h-2.5 shrink-0" />
        <span>{c}</span>
      </button>

      {open && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="absolute left-0 top-full mt-1.5 z-40 w-72 sm:w-80 rounded-xl bg-stone-900 text-stone-100 shadow-xl border border-stone-700 p-3 text-left text-[11px] leading-relaxed"
        >
          <div className="flex items-center justify-between gap-2 pb-1.5 mb-1.5 border-b border-stone-700/80">
            <span className="font-semibold uppercase tracking-wider text-[10px] text-stone-300 flex items-center gap-1">
              <Icon className="w-3 h-3" />
              Confidence Screening · {c}
            </span>
            {pinned && (
              <button
                type="button"
                onClick={() => setPinned(false)}
                className="text-[10px] text-stone-400 hover:text-white"
              >
                Close
              </button>
            )}
          </div>
          <p className="text-stone-200 whitespace-pre-wrap">{reason}</p>
        </div>
      )}
    </span>
  )
}

interface SourceTypeProps {
  sourceType?: string
  venueTier?: number
}

/**
 * At-a-glance venue credibility chip:
 * - Peer-Reviewed (emerald)
 * - Preprint (amber)
 * - Caution Venue (rose — e.g. Scientific Reports, Cureus, MDPI, Frontiers)
 */
export const SourceTypeBadge: React.FC<SourceTypeProps> = ({ sourceType, venueTier }) => {
  if (!sourceType || sourceType === 'news') return null
  if (sourceType === 'peer_reviewed') {
    return (
      <span
        title={venueTier === 1 ? 'Tier-1 Flagship Peer-Reviewed Venue' : 'Peer-Reviewed Journal'}
        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-emerald-600/10 text-emerald-800 border border-emerald-300/60"
      >
        <BookCheck className="w-2.5 h-2.5 shrink-0" />
        <span>Peer-Reviewed</span>
      </span>
    )
  }
  if (sourceType === 'caution_venue') {
    return (
      <span
        title="Caution / Red-Flag Venue (e.g. Scientific Reports, Cureus, MDPI, Frontiers) — extra scrutiny required"
        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-rose-600/10 text-rose-800 border border-rose-300/70"
      >
        <AlertTriangle className="w-2.5 h-2.5 shrink-0" />
        <span>Caution Venue</span>
      </span>
    )
  }
  return (
    <span
      title="Unreviewed Preprint (arXiv / bioRxiv / medRxiv / Research Square)"
      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-500/10 text-amber-800 border border-amber-300/70"
    >
      <FileClock className="w-2.5 h-2.5 shrink-0" />
      <span>Preprint</span>
    </span>
  )
}
