import { RefObject, useCallback, useEffect, useRef } from 'react'

/**
 * Typed postMessage protocol between the reader (parent) and the embedded PDF.js
 * viewer (`/pdfjs/web/viewer.html` + `public/pdfjs-bridge.js`). Bridge protocol v2:
 * docs/plans/paperdesk-overhaul.md §3.1. All messages stay same-origin.
 */

export type ReaderAppearance = 'normal' | 'night' | 'sepia'

export interface ViewerSelection {
  text: string
  page: number
  /** Selection bounds in the iframe's client coordinates (CSS px). */
  rect: { x: number; y: number; width: number; height: number }
}

export interface OutlineItem {
  title: string
  page: number
  depth: number
  /** PDF-space y of the destination, when the outline entry has one. */
  top?: number | null
}

export interface LinkClickEvent {
  type: 'RF_LINK_CLICK'
  kind: 'internal_link' | 'text_mention'
  page: number
  x?: number | null
  y?: number | null
  text: string
  altKey?: boolean
}

export type ViewerMessage =
  | { type: 'RF_VIEWER_READY'; numPages?: number; fingerprint?: string }
  | { type: 'RF_DIRTY_STATE'; dirty: boolean }
  | { type: 'RF_SAVE_START' }
  | {
      type: 'RF_SAVE_RESULT'
      ok: boolean
      annotations_count?: number
      content_sha256?: string
      error?: string
      conflict?: boolean
      current_sha256?: string
    }
  | {
      type: 'RF_PAGE_CHANGED'
      page: number
      scale?: number | string
      /** PDF-space y at the top of the viewport (for an XYZ jump back). */
      top?: number | null
      /** True once the reader scrolled/clicked/typed or jumped; only then is it worth persisting. */
      user?: boolean
    }
  | { type: 'RF_SELECTION'; selection: ViewerSelection | null }
  | { type: 'RF_OUTLINE'; items: OutlineItem[] }
  | LinkClickEvent

export type ParentMessage =
  | { type: 'RF_SAVE_PDF'; force?: boolean; expectedSha256?: string }
  | { type: 'RF_GOTO'; page: number; top?: number | null; user?: boolean }
  | { type: 'RF_SET_APPEARANCE'; mode: ReaderAppearance }
  | { type: 'RF_SET_NIGHT'; night: boolean }
  | { type: 'RF_SET_CATALOG'; figureLabels: string[] }

/**
 * Subscribe to messages from *this* iframe only (same origin and same source window),
 * and get a `send` function that posts to it.
 */
export function useViewerBridge(
  iframeRef: RefObject<HTMLIFrameElement | null>,
  onMessage: (msg: ViewerMessage) => void,
): (msg: ParentMessage) => void {
  const handlerRef = useRef(onMessage)
  handlerRef.current = onMessage

  useEffect(() => {
    const listener = (e: MessageEvent) => {
      if (e.origin !== window.location.origin) return
      if (!iframeRef.current || e.source !== iframeRef.current.contentWindow) return
      const data = e.data
      if (!data || typeof data !== 'object' || typeof data.type !== 'string') return
      handlerRef.current(data as ViewerMessage)
    }
    window.addEventListener('message', listener)
    return () => window.removeEventListener('message', listener)
  }, [iframeRef])

  return useCallback(
    (msg: ParentMessage) => {
      iframeRef.current?.contentWindow?.postMessage(msg, window.location.origin)
    },
    [iframeRef],
  )
}
