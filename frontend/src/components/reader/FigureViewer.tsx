import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Crosshair, Maximize2, Minimize2, Pin, RotateCcw, Sparkles, X, ZoomIn, ZoomOut } from 'lucide-react'
import { PdfFigureItem } from '../../types'

interface Props {
  figure: PdfFigureItem
  figures: PdfFigureItem[]
  bounds: { width: number; height: number }
  isPinned: boolean
  onSelectFigure: (fig: PdfFigureItem) => void
  onPinToggle: (fig: PdfFigureItem) => void
  onLocate: (fig: PdfFigureItem) => void
  onAsk: (fig: PdfFigureItem) => void
  onClose: () => void
}

interface WinRect {
  x: number
  y: number
  width: number
  height: number
}

const RECT_LS_KEY = 'rf-figure-window-rect'
const MIN_W = 340
const MIN_H = 260

function loadSavedRect(bounds: { width: number; height: number }): WinRect {
  const maxW = Math.max(MIN_W, (bounds.width || 900) - 32)
  const maxH = Math.max(MIN_H, (bounds.height || 680) - 32)
  let r: WinRect = {
    x: 24,
    y: 24,
    width: Math.min(540, maxW),
    height: Math.min(440, maxH),
  }
  try {
    const raw = localStorage.getItem(RECT_LS_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (typeof parsed.width === 'number' && typeof parsed.height === 'number') {
        r = {
          x: Number(parsed.x) || 24,
          y: Number(parsed.y) || 24,
          width: parsed.width,
          height: parsed.height,
        }
      }
    }
  } catch {}
  return clampRect(r, bounds)
}

function clampRect(r: WinRect, bounds: { width: number; height: number }): WinRect {
  const bw = bounds.width || 900
  const bh = bounds.height || 680
  const width = Math.max(MIN_W, Math.min(r.width, Math.max(MIN_W, bw - 16)))
  const height = Math.max(MIN_H, Math.min(r.height, Math.max(MIN_H, bh - 16)))
  const x = Math.max(8, Math.min(r.x, Math.max(8, bw - width - 8)))
  const y = Math.max(8, Math.min(r.y, Math.max(8, bh - height - 8)))
  return { x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height) }
}

export const FigureViewer: React.FC<Props> = ({
  figure,
  figures,
  bounds,
  isPinned,
  onSelectFigure,
  onPinToggle,
  onLocate,
  onAsk,
  onClose,
}) => {
  const [rect, setRect] = useState<WinRect>(() => loadSavedRect(bounds))
  const [maximized, setMaximized] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [panning, setPanning] = useState(false)
  const dialogRef = useRef<HTMLDivElement | null>(null)
  const prevFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    prevFocusRef.current = document.activeElement as HTMLElement | null
    dialogRef.current?.focus()
    return () => {
      try {
        prevFocusRef.current?.focus?.()
      } catch {}
    }
  }, [])

  useEffect(() => {
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }, [figure.pdf_id, figure.page, figure.label])

  useEffect(() => {
    setRect((r) => clampRect(r, bounds))
  }, [bounds.width, bounds.height])

  useEffect(() => {
    if (!maximized) {
      try {
        localStorage.setItem(RECT_LS_KEY, JSON.stringify(rect))
      } catch {}
    }
  }, [rect, maximized])

  const idx = figures.findIndex(
    (f) => f.pdf_id === figure.pdf_id && f.page === figure.page && f.label === figure.label,
  )

  const onDragStart = (e: React.PointerEvent) => {
    if (maximized || (e.target as HTMLElement).closest('button')) return
    e.preventDefault()
    const startX = e.clientX
    const startY = e.clientY
    const orig = rect
    const move = (ev: PointerEvent) => {
      setRect(clampRect({ ...orig, x: orig.x + (ev.clientX - startX), y: orig.y + (ev.clientY - startY) }, bounds))
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onResizeStart = (e: React.PointerEvent) => {
    if (maximized) return
    e.preventDefault()
    e.stopPropagation()
    const startX = e.clientX
    const startY = e.clientY
    const orig = rect
    const move = (ev: PointerEvent) => {
      setRect(
        clampRect(
          {
            ...orig,
            width: orig.width + (ev.clientX - startX),
            height: orig.height + (ev.clientY - startY),
          },
          bounds,
        ),
      )
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onImagePanStart = (e: React.PointerEvent) => {
    if (e.button !== 0) return
    e.preventDefault()
    setPanning(true)
    const startX = e.clientX
    const startY = e.clientY
    const orig = pan
    const move = (ev: PointerEvent) => {
      setPan({ x: orig.x + (ev.clientX - startX), y: orig.y + (ev.clientY - startY) })
    }
    const up = () => {
      setPanning(false)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onWheel = (e: React.WheelEvent) => {
    e.preventDefault()
    const delta = e.deltaY < 0 ? 0.15 : -0.15
    setZoom((z) => Math.max(0.5, Math.min(4.0, Math.round((z + delta) * 100) / 100)))
  }

  const style: React.CSSProperties = maximized
    ? { left: 12, top: 12, width: Math.max(MIN_W, (bounds.width || 900) - 24), height: Math.max(MIN_H, (bounds.height || 680) - 24) }
    : { left: rect.x, top: rect.y, width: rect.width, height: rect.height }

  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="false"
      aria-label={figure.label}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          if (!isPinned) onClose()
        } else if (e.key === 'ArrowLeft' && idx > 0) {
          onSelectFigure(figures[idx - 1])
        } else if (e.key === 'ArrowRight' && idx >= 0 && idx < figures.length - 1) {
          onSelectFigure(figures[idx + 1])
        }
      }}
      style={style}
      className="absolute z-20 rounded-xl bg-stone-950 border border-stone-700 shadow-2xl flex flex-col overflow-hidden outline-none"
    >
      {/* Header (drag handle) */}
      <div
        onPointerDown={onDragStart}
        className={`h-9 px-2.5 bg-stone-900 border-b border-stone-800 flex items-center justify-between gap-2 shrink-0 ${
          maximized ? '' : 'cursor-move'
        }`}
      >
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="text-xs font-semibold text-stone-100 truncate">{figure.label}</span>
          <span className="text-[10px] font-mono text-stone-400 shrink-0">p.{figure.page}</span>
        </div>
        <div className="flex items-center gap-1 shrink-0 text-stone-300">
          {figures.length > 1 && (
            <>
              <button
                onClick={() => idx > 0 && onSelectFigure(figures[idx - 1])}
                disabled={idx <= 0}
                className="p-1 rounded hover:bg-stone-800 disabled:opacity-30"
                title="Previous figure"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => idx >= 0 && idx < figures.length - 1 && onSelectFigure(figures[idx + 1])}
                disabled={idx < 0 || idx >= figures.length - 1}
                className="p-1 rounded hover:bg-stone-800 disabled:opacity-30"
                title="Next figure"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </>
          )}
          <button
            onClick={() => setZoom((z) => Math.max(0.5, Math.round((z - 0.25) * 100) / 100))}
            className="p-1 rounded hover:bg-stone-800"
            title="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <span className="text-[10px] font-mono w-9 text-center">{Math.round(zoom * 100)}%</span>
          <button
            onClick={() => setZoom((z) => Math.min(4, Math.round((z + 0.25) * 100) / 100))}
            className="p-1 rounded hover:bg-stone-800"
            title="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => {
              setZoom(1)
              setPan({ x: 0, y: 0 })
            }}
            className="p-1 rounded hover:bg-stone-800"
            title="Reset zoom & pan"
          >
            <RotateCcw className="w-3 h-3" />
          </button>
          <button
            onClick={() => onPinToggle(figure)}
            className={`p-1 rounded hover:bg-stone-800 ${isPinned ? 'text-indigo-400 bg-indigo-950/60' : ''}`}
            title={isPinned ? 'Unpin figure' : 'Pin figure to side panel'}
          >
            <Pin className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => onLocate(figure)}
            className="px-1.5 py-0.5 rounded bg-stone-800 hover:bg-stone-700 text-[11px] inline-flex items-center gap-1"
            title={`Jump to page ${figure.page}`}
          >
            <Crosshair className="w-3 h-3" /> Locate
          </button>
          <button
            onClick={() => onAsk(figure)}
            className="px-1.5 py-0.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] inline-flex items-center gap-1"
            title="Ask about this figure"
          >
            <Sparkles className="w-3 h-3" /> Ask
          </button>
          <button
            onClick={() => setMaximized((m) => !m)}
            className="p-1 rounded hover:bg-stone-800"
            title={maximized ? 'Restore size' : 'Maximize'}
          >
            {maximized ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
          <button onClick={onClose} className="p-1 rounded hover:bg-stone-800 text-stone-400 hover:text-white" title="Close">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Image viewport */}
      <div
        onWheel={onWheel}
        onPointerDown={onImagePanStart}
        className={`flex-1 min-h-0 bg-white overflow-hidden flex items-center justify-center relative select-none ${
          panning ? 'cursor-grabbing' : 'cursor-grab'
        }`}
      >
        <img
          src={figure.image_url}
          alt={figure.label}
          draggable={false}
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: 'center center',
          }}
          className="max-w-[95%] max-h-[95%] object-contain transition-transform duration-75"
        />
      </div>

      {figure.caption && (
        <div className="shrink-0 max-h-24 overflow-y-auto px-3 py-2 bg-stone-900 border-t border-stone-800 text-[11px] text-stone-300 leading-snug">
          {figure.caption}
        </div>
      )}

      {!maximized && (
        <div
          onPointerDown={onResizeStart}
          title="Drag to resize"
          className="absolute right-0 bottom-0 w-3.5 h-3.5 cursor-nwse-resize"
          style={{
            background: 'linear-gradient(135deg, transparent 50%, rgba(168,162,158,0.5) 50%)',
          }}
        />
      )}
    </div>
  )
}
