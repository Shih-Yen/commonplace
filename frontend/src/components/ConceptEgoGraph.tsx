import React, { useMemo, useState } from 'react'
import { RelatedConcept } from '../types'

interface Props {
  centerName: string
  centerPaperCount: number
  related: RelatedConcept[]
  edges: { source: string; target: string; weight: number }[]
  onSelectConcept: (slug: string) => void
}

/**
 * Deterministic, zero-runtime-CPU 1-hop SVG ego-graph (max 14 co-occurring concepts).
 * No physics loop, no canvas ticks — instant static layout grouped by primary topic.
 */
export const ConceptEgoGraph: React.FC<Props> = ({
  centerName,
  centerPaperCount,
  related,
  edges,
  onSelectConcept,
}) => {
  const [hoveredSlug, setHoveredSlug] = useState<string | null>(null)

  const W = 740
  const H = 370
  const CX = W / 2
  const CY = H / 2

  const layout = useMemo(() => {
    // Group neighbors by primary topic so same-topic concepts cluster cleanly around the ellipse
    const ordered = [...related].sort((a, b) => {
      const ta = a.primary_topic_name || 'zzz'
      const tb = b.primary_topic_name || 'zzz'
      if (ta !== tb) return ta.localeCompare(tb)
      return b.shared_papers - a.shared_papers
    })
    const n = ordered.length
    const maxShared = Math.max(1, ...ordered.map((x) => x.shared_papers))

    const nodes = ordered.map((item, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, n) - Math.PI / 2
      const strength = item.shared_papers / maxShared // 0..1 (stronger = slightly closer)
      const rx = 248 - strength * 38
      const ry = 138 - strength * 22
      const x = CX + Math.cos(angle) * rx
      const y = CY + Math.sin(angle) * ry
      const r = Math.min(18, Math.max(8, 7 + Math.sqrt(item.shared_papers) * 3.2))
      return { ...item, x, y, r, angle }
    })

    const bySlug = new Map(nodes.map((nd) => [nd.slug, nd]))
    return { nodes, bySlug, maxShared }
  }, [related])

  const hovered = hoveredSlug ? layout.bySlug.get(hoveredSlug) || null : null

  const shortLabel = (s: string, max = 22) => (s.length > max ? s.slice(0, max - 1).trimEnd() + '…' : s)

  return (
    <div className="space-y-2">
      <div className="relative rounded-xl border border-stone-200 bg-stone-50/70 overflow-hidden">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto block select-none">
          {/* Inter-neighbor co-occurrence chords */}
          {edges.map((e, i) => {
            const a = layout.bySlug.get(e.source)
            const b = layout.bySlug.get(e.target)
            if (!a || !b) return null
            const active = hoveredSlug && (e.source === hoveredSlug || e.target === hoveredSlug)
            const mx = (a.x + b.x) * 0.42 + CX * 0.16
            const my = (a.y + b.y) * 0.42 + CY * 0.16
            return (
              <path
                key={i}
                d={`M ${a.x} ${a.y} Q ${mx} ${my} ${b.x} ${b.y}`}
                fill="none"
                stroke={active ? '#6366f1' : '#cbd5e1'}
                strokeWidth={active ? 2 : 1}
                strokeOpacity={hoveredSlug ? (active ? 0.8 : 0.18) : 0.45}
              />
            )
          })}

          {/* Radial edges from center concept */}
          {layout.nodes.map((nd) => {
            const isHov = hoveredSlug === nd.slug
            const w = 1.2 + (nd.shared_papers / layout.maxShared) * 2.8
            return (
              <line
                key={`rad-${nd.slug}`}
                x1={CX}
                y1={CY}
                x2={nd.x}
                y2={nd.y}
                stroke={isHov ? nd.primary_topic_color : '#94a3b8'}
                strokeWidth={isHov ? w + 1 : w}
                strokeOpacity={hoveredSlug ? (isHov ? 0.9 : 0.2) : 0.45}
              />
            )
          })}

          {/* Neighbor nodes */}
          {layout.nodes.map((nd) => {
            const isHov = hoveredSlug === nd.slug
            const onRight = nd.x >= CX
            const labelX = nd.x + (onRight ? nd.r + 6 : -(nd.r + 6))
            const anchor = onRight ? 'start' : 'end'
            return (
              <g
                key={nd.slug}
                className="cursor-pointer"
                onMouseEnter={() => setHoveredSlug(nd.slug)}
                onMouseLeave={() => setHoveredSlug(null)}
                onClick={() => onSelectConcept(nd.slug)}
              >
                <circle
                  cx={nd.x}
                  cy={nd.y}
                  r={isHov ? nd.r + 3 : nd.r}
                  fill={nd.primary_topic_color || '#6366f1'}
                  fillOpacity={hoveredSlug && !isHov ? 0.45 : 0.92}
                  stroke="#ffffff"
                  strokeWidth="2.5"
                />
                <text
                  x={nd.x}
                  y={nd.y + 3.5}
                  textAnchor="middle"
                  fontSize="9"
                  fontWeight="700"
                  fill="#ffffff"
                  pointerEvents="none"
                >
                  {nd.shared_papers}
                </text>
                <text
                  x={labelX}
                  y={nd.y + 4}
                  textAnchor={anchor}
                  fontSize={isHov ? '11.5' : '10.5'}
                  fontWeight={isHov ? '700' : '500'}
                  fill={isHov ? '#1e1b4b' : '#44403c'}
                  opacity={hoveredSlug && !isHov ? 0.45 : 1}
                >
                  {shortLabel(nd.canonical_name)}
                </text>
              </g>
            )
          })}

          {/* Center concept node */}
          <g>
            <circle cx={CX} cy={CY} r={28} fill="#4f46e5" fillOpacity="0.14" />
            <circle cx={CX} cy={CY} r={20} fill="#4f46e5" stroke="#ffffff" strokeWidth="3" />
            <text x={CX} y={CY + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill="#ffffff">
              {centerPaperCount}
            </text>
            <rect
              x={CX - 90}
              y={CY + 24}
              width={180}
              height={18}
              rx={6}
              fill="#ffffff"
              fillOpacity="0.92"
              stroke="#e7e5e4"
              strokeWidth="1"
            />
            <text x={CX} y={CY + 36} textAnchor="middle" fontSize="10.5" fontWeight="700" fill="#1c1917">
              {shortLabel(centerName, 26)}
            </text>
          </g>
        </svg>
      </div>

      {/* Hover status strip */}
      <div className="flex items-center justify-between text-[11px] text-stone-500 px-1">
        {hovered ? (
          <span>
            <strong className="text-stone-800">{hovered.canonical_name}</strong> —{' '}
            <strong className="text-indigo-700">{hovered.shared_papers}</strong> shared paper
            {hovered.shared_papers === 1 ? '' : 's'} ({hovered.paper_count} total)
            {hovered.primary_topic_name ? ` · ${hovered.primary_topic_name}` : ''} · Click to open
          </span>
        ) : (
          <span>
            Numbers inside nodes show shared papers with <strong>{centerName}</strong>. Hover to inspect; click any
            node to jump.
          </span>
        )}
        <span className="font-mono text-[10px] text-stone-400 shrink-0 ml-2">static SVG · 0% CPU</span>
      </div>
    </div>
  )
}
