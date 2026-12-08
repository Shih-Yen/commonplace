import React, { useEffect, useState } from 'react'
import { Activity, Cloud, Download, FileText, Inbox, Plus, Trash2, Upload, X } from 'lucide-react'
import { api } from '../api'
import { resolvePaperSourceUrl, useExtensionBridge } from '../hooks/useExtensionBridge'

interface Props {
  onOpenPaper: (slug: string) => void
  onStatsChange: () => void
}

export const QueueHealthView: React.FC<Props> = ({ onOpenPaper, onStatsChange }) => {
  const [queue, setQueue] = useState<{ pending: any[]; deferred: any[] }>({ pending: [], deferred: [] })
  const [inbox, setInbox] = useState<any[]>([])
  const [runs, setRuns] = useState<any[]>([])
  const [url, setUrl] = useState('')
  const [title, setTitle] = useState('')
  const [notes, setNotes] = useState('')
  const [uploadingSlug, setUploadingSlug] = useState<string | null>(null)
  const [backingUp, setBackingUp] = useState(false)
  const [backupMsg, setBackupMsg] = useState<string | null>(null)
  const [catchNotice, setCatchNotice] = useState<{ text: string; isError?: boolean } | null>(null)

  const loadAll = async () => {
    const [q, ib, r] = await Promise.all([api.queue(), api.inbox(), api.runs()])
    setQueue(q)
    setInbox(ib)
    setRuns(r)
  }

  const ext = useExtensionBridge({
    onCaptureDone: async (ev) => {
      await loadAll()
      onStatsChange()
      setCatchNotice({
        text: `Captured "${ev.filename || 'PDF'}" for "${ev.title || ev.slug}" — attached and ready in queue.`,
      })
    },
    onCaptureError: (ev) => {
      setCatchNotice({ text: ev.error, isError: true })
    },
  })

  useEffect(() => {
    loadAll()
  }, [])

  const handleAddInbox = async () => {
    if (!url.trim() && !title.trim()) return
    await api.addInbox({ url, title, notes, source: 'manual' })
    setUrl('')
    setTitle('')
    setNotes('')
    await loadAll()
    onStatsChange()
  }

  const handleUploadDeferredPdf = async (slug: string, file: File) => {
    setUploadingSlug(slug)
    try {
      await api.uploadPdf(slug, file)
      await loadAll()
      onStatsChange()
    } catch (e: any) {
      alert(`Upload failed: ${e.message}`)
    } finally {
      setUploadingSlug(null)
    }
  }

  const handleDismissDeepRead = async (slug: string) => {
    await api.updatePaper(slug, { deep_read_status: 'none' })
    await loadAll()
    onStatsChange()
  }

  const handleBackup = async () => {
    setBackingUp(true)
    setBackupMsg(null)
    try {
      const res = await api.backup()
      setBackupMsg(
        `Backed up ${res.size_mb} MB${res.icloud_synced ? ' to local + iCloud Drive' : ' locally'}.`,
      )
      await loadAll()
    } finally {
      setBackingUp(false)
    }
  }

  return (
    <main className="h-full overflow-y-auto p-6">
      <div className="max-w-6xl mx-auto space-y-8 pb-16">
        {/* Top Row: Quick Inbox + Backup */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 bg-white border border-stone-200 rounded-xl p-5 space-y-3">
            <h2 className="text-sm font-semibold text-stone-900 flex items-center gap-2">
              <Inbox className="w-4 h-4 text-indigo-600" />
              Quick Inbox Capture (replaces inbox.md)
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="Paper / LinkedIn / blog URL..."
                className="border border-stone-200 rounded-lg px-3 py-2"
              />
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Optional title or paper hint..."
                className="border border-stone-200 rounded-lg px-3 py-2"
              />
            </div>
            <div className="flex gap-2 text-xs">
              <input
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Why save this? (optional note)"
                className="flex-1 border border-stone-200 rounded-lg px-3 py-2"
              />
              <button
                onClick={handleAddInbox}
                className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-medium flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" /> Add to Inbox
              </button>
            </div>
            {inbox.length > 0 && (
              <div className="divide-y divide-stone-100 text-xs pt-2">
                {inbox.slice(0, 8).map((item) => (
                  <div key={item.id} className="py-2 flex items-center justify-between gap-2">
                    <div className="truncate">
                      <span className="font-medium text-stone-800">{item.title || item.url}</span>
                      {item.notes && <span className="text-stone-400 ml-2">— {item.notes}</span>}
                    </div>
                    <button
                      onClick={async () => {
                        await api.deleteInbox(item.id)
                        await loadAll()
                        onStatsChange()
                      }}
                      className="text-stone-400 hover:text-rose-600"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-white border border-stone-200 rounded-xl p-5 flex flex-col justify-between space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-stone-900 flex items-center gap-2">
                <Cloud className="w-4 h-4 text-sky-600" />
                Safe SQLite & PDF Backup
              </h2>
              <p className="text-xs text-stone-500 mt-1">
                Runs SQLite online <code>.backup()</code> (safe while running) and syncs snapshots + new PDFs one-way to
                iCloud Drive.
              </p>
            </div>
            <div className="space-y-2">
              <button
                onClick={handleBackup}
                disabled={backingUp}
                className="w-full py-2 rounded-lg bg-sky-600 hover:bg-sky-700 text-white text-xs font-medium disabled:opacity-50"
              >
                {backingUp ? 'Backing up...' : 'Run Backup to iCloud Drive Now'}
              </button>
              {backupMsg && <div className="text-xs text-emerald-700">{backupMsg}</div>}
            </div>
          </div>
        </div>

        {/* Deferred Deep-Reads with Drag-and-Drop PDF Unblock */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-stone-900">
                Deferred Deep-Reads ({queue.deferred.length}) — Drop PDF to Unblock
              </h2>
              <p className="text-xs text-stone-500">
                Drag a paywalled PDF onto any row below to attach it, extract figures, and move it straight into the
                pending deep-read queue.
                {ext.connected && ' Browser PDF Catcher detected — click Open & Catch PDF to fetch via your institutional session.'}
              </p>
            </div>
            {ext.connected && ext.armed && (
              <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-indigo-50 border border-indigo-200 text-xs text-indigo-800">
                <span className="w-2 h-2 rounded-full bg-indigo-600 animate-pulse" />
                <span className="truncate max-w-xs">
                  Armed: <strong className="font-semibold">{ext.armed.title}</strong>
                </span>
                <button
                  onClick={ext.disarmCapture}
                  className="text-indigo-600 hover:text-indigo-900 font-semibold ml-1"
                >
                  Disarm
                </button>
              </div>
            )}
          </div>
          {catchNotice && (
            <div
              className={`flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-lg border ${
                catchNotice.isError
                  ? 'bg-rose-50 border-rose-200 text-rose-800'
                  : 'bg-emerald-50 border-emerald-200 text-emerald-800'
              }`}
            >
              <span>{catchNotice.text}</span>
              <button onClick={() => setCatchNotice(null)} className="opacity-60 hover:opacity-100">
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
          <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100">
            {queue.deferred.map((p) => {
              const sourceUrl = resolvePaperSourceUrl(p)
              const isArmed = ext.armed?.slug === p.slug
              return (
                <div
                  key={p.slug}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault()
                    const f = e.dataTransfer.files?.[0]
                    if (f) handleUploadDeferredPdf(p.slug, f)
                  }}
                  className="px-4 py-3 flex items-center justify-between gap-4 hover:bg-amber-50/40 transition"
                >
                  <div className="min-w-0">
                    <button
                      onClick={() => onOpenPaper(p.slug)}
                      className="text-sm font-medium text-indigo-700 hover:underline text-left truncate block"
                    >
                      {p.title}
                    </button>
                    <div className="text-xs text-stone-500">
                      {p.venue} · {p.pub_date} {p.doi ? `· ${p.doi}` : ''}
                    </div>
                    {p.deferred_reason && (
                      <div className="text-xs text-amber-700 mt-0.5 line-clamp-2" title={p.deferred_reason}>
                        {p.deferred_reason}
                      </div>
                    )}
                  </div>
                  <div className="shrink-0 flex items-center gap-2">
                    {ext.connected && sourceUrl && (
                      <button
                        onClick={() => (isArmed ? ext.disarmCapture() : ext.armCapture(p.slug, p.title, sourceUrl))}
                        className={`px-3 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 transition ${
                          isArmed
                            ? 'bg-indigo-600 text-white border-indigo-600 hover:bg-indigo-700'
                            : 'border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800'
                        }`}
                        title={
                          isArmed
                            ? 'Listening for downloaded PDF in browser tab (click to disarm)'
                            : 'Open publisher page in browser and automatically catch the downloaded PDF'
                        }
                      >
                        {isArmed ? (
                          <>
                            <span className="w-2 h-2 rounded-full bg-white animate-pulse" />
                            Armed · Disarm
                          </>
                        ) : (
                          <>
                            <Download className="w-3.5 h-3.5" />
                            Open &amp; Catch PDF
                          </>
                        )}
                      </button>
                    )}
                    <label className="px-3 py-1.5 rounded-lg border border-dashed border-stone-300 hover:border-indigo-500 bg-stone-50 text-xs text-stone-600 cursor-pointer flex items-center gap-1.5">
                      <Upload className="w-3.5 h-3.5 text-indigo-500" />
                      {uploadingSlug === p.slug ? 'Uploading...' : 'Attach PDF'}
                      <input
                        type="file"
                        accept="application/pdf"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0]
                          if (f) handleUploadDeferredPdf(p.slug, f)
                        }}
                      />
                    </label>
                    <button
                      onClick={() => handleDismissDeepRead(p.slug)}
                      title="Cancel deep-read and remove from Deferred list (keeps paper in library)"
                      className="p-1.5 rounded-lg border border-stone-200 bg-white hover:bg-rose-50 hover:border-rose-200 text-stone-400 hover:text-rose-600 transition"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        {/* Pending Deep-Read Queue */}
        <section className="space-y-3">
          <h2 className="text-base font-semibold text-stone-900">
            Pending Deep-Read Queue ({queue.pending.length})
          </h2>
          <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100 max-h-96 overflow-y-auto">
            {queue.pending.map((p, idx) => {
              const sourceUrl = resolvePaperSourceUrl(p)
              const isArmed = ext.armed?.slug === p.slug
              return (
                <div key={p.slug} className="px-4 py-2.5 flex items-center justify-between gap-3 text-xs">
                  <div className="min-w-0 flex items-center gap-2.5">
                    <span className="font-mono text-stone-400 w-6">{idx + 1}.</span>
                    <div className="min-w-0">
                      <button
                        onClick={() => onOpenPaper(p.slug)}
                        className="font-medium text-stone-900 hover:text-indigo-700 text-left truncate block"
                      >
                        {p.is_starred ? '⭐ ' : ''}
                        {p.title}
                      </button>
                      <div className="text-stone-400">
                        {p.venue} · added {p.date_added} · {p.confidence}
                      </div>
                    </div>
                  </div>
                  <div className="shrink-0 flex items-center gap-1.5">
                    {p.pdf_path ? (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-50 text-rose-700 shrink-0">
                        <FileText className="w-3 h-3" /> PDF Ready
                      </span>
                    ) : (
                      ext.connected &&
                      sourceUrl && (
                        <button
                          onClick={() => (isArmed ? ext.disarmCapture() : ext.armCapture(p.slug, p.title, sourceUrl))}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border font-medium shrink-0 transition ${
                            isArmed
                              ? 'bg-indigo-600 text-white border-indigo-600'
                              : 'bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100'
                          }`}
                        >
                          <Download className="w-3 h-3" />
                          {isArmed ? 'Armed' : 'Catch PDF'}
                        </button>
                      )
                    )}
                    <button
                      onClick={() => handleDismissDeepRead(p.slug)}
                      title="Remove from Pending Deep-Read Queue"
                      className="p-1 rounded border border-transparent hover:border-rose-200 hover:bg-rose-50 text-stone-400 hover:text-rose-600 transition"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        {/* Run Health Timeline */}
        <section className="space-y-3">
          <h2 className="text-base font-semibold text-stone-900 flex items-center gap-2">
            <Activity className="w-4 h-4 text-emerald-600" />
            Run Health Log ({runs.length})
          </h2>
          <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100 text-xs">
            {runs.map((r) => (
              <div key={r.id} className="px-4 py-3 flex items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-1.5 py-0.5 rounded font-semibold uppercase text-[10px] ${
                        r.status === 'ok'
                          ? 'bg-emerald-100 text-emerald-800'
                          : r.status === 'warning'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-rose-100 text-rose-800'
                      }`}
                    >
                      {r.status}
                    </span>
                    <span className="font-semibold text-stone-800">{r.task_name}</span>
                    <span className="text-stone-400 font-mono">{r.started_at}</span>
                  </div>
                  <p className="text-stone-600 mt-1">{r.summary}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </main>
  )
}
