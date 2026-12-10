import { useCallback, useEffect, useRef, useState } from 'react'

export interface ArmedCapture {
  slug: string
  title: string
  sourceUrl: string
  expiresAt?: number
}

export interface CaptureDoneEvent {
  slug: string
  title?: string
  label?: string
  is_primary?: boolean
  filename?: string
}

export interface CaptureErrorEvent {
  slug?: string
  error: string
}

export interface ImportDoneEvent {
  slug: string
  title?: string
  pdf_attached?: boolean
}

export function resolvePaperSourceUrl(paper: { url?: string; doi?: string; arxiv_id?: string } | null | undefined): string {
  if (!paper) return ''
  const url = (paper.url || '').trim()
  if (/^https?:\/\//i.test(url)) return url
  const doi = (paper.doi || '').trim().replace(/^https?:\/\/(dx\.)?doi\.org\//i, '')
  if (doi) return `https://doi.org/${doi}`
  const arxiv = (paper.arxiv_id || '').trim().replace(/^arxiv:/i, '')
  if (arxiv) return `https://arxiv.org/abs/${arxiv}`
  return ''
}

/**
 * Optional, 100% backward-compatible bridge to the "Commonplace PDF Catcher" browser extension.
 * When the extension is NOT installed, `connected` stays `false` with zero errors or overhead.
 */
export function useExtensionBridge(opts?: {
  onCaptureDone?: (ev: CaptureDoneEvent) => void
  onCaptureError?: (ev: CaptureErrorEvent) => void
  onImportDone?: (ev: ImportDoneEvent) => void
}) {
  const [connected, setConnected] = useState<boolean>(() => {
    if (typeof document === 'undefined') return false
    return document.documentElement?.dataset?.rfExtension === '1'
  })
  const [armed, setArmed] = useState<ArmedCapture | null>(null)

  const cbRef = useRef(opts)
  cbRef.current = opts

  useEffect(() => {
    const onReady = () => setConnected(true)

    const onMessage = (event: MessageEvent) => {
      if (event.source !== window || !event.data || typeof event.data !== 'object') return
      const data = event.data as Record<string, any>
      if (data.type === 'RF_ARM_STATE') {
        setConnected(true)
        setArmed(data.arm || null)
      } else if (data.type === 'RF_ARM_ACK') {
        if (data.ok && data.arm) {
          setArmed(data.arm)
        } else if (!data.ok && data.error) {
          cbRef.current?.onCaptureError?.({ error: String(data.error) })
        }
      } else if (data.type === 'RF_CAPTURE_DONE') {
        cbRef.current?.onCaptureDone?.({
          slug: String(data.slug || ''),
          title: data.title,
          label: data.label,
          is_primary: data.is_primary,
          filename: data.filename,
        })
      } else if (data.type === 'RF_CAPTURE_ERROR') {
        cbRef.current?.onCaptureError?.({
          slug: data.slug,
          error: String(data.error || 'PDF capture failed'),
        })
      } else if (data.type === 'RF_IMPORT_DONE') {
        cbRef.current?.onImportDone?.({
          slug: String(data.slug || ''),
          title: data.title,
          pdf_attached: Boolean(data.pdf_attached),
        })
      }
    }

    window.addEventListener('rf-extension-ready', onReady)
    window.addEventListener('message', onMessage)

    // Silently probe for extension; harmless no-op when not installed
    try {
      window.postMessage({ type: 'RF_PING_EXTENSION' }, window.location.origin)
    } catch {
      // ignore
    }

    return () => {
      window.removeEventListener('rf-extension-ready', onReady)
      window.removeEventListener('message', onMessage)
    }
  }, [])

  const armCapture = useCallback((slug: string, title: string, sourceUrl: string) => {
    if (!sourceUrl) return
    try {
      window.postMessage({ type: 'RF_ARM_CAPTURE', slug, title, sourceUrl }, window.location.origin)
    } catch {
      // ignore
    }
  }, [])

  const disarmCapture = useCallback(() => {
    setArmed(null)
    try {
      window.postMessage({ type: 'RF_DISARM_CAPTURE' }, window.location.origin)
    } catch {
      // ignore
    }
  }, [])

  return { connected, armed, armCapture, disarmCapture }
}
