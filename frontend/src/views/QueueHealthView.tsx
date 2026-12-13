import React, { useEffect, useState } from 'react'
import { Activity, Check, Cloud, Download, FileText, Gem, Inbox, Loader2, Plus, ShieldAlert, Trash2, Upload, Wrench, X } from 'lucide-react'
import { api } from '../api'
import { resolvePaperSourceUrl, useExtensionBridge } from '../hooks/useExtensionBridge'

interface Props {
  onOpenPaper: (slug: string) => void
  onOpenLibraryFiltered?: (filters: Record<string, any>) => void
  onStatsChange: () => void
  // Bumped by App when you come back to this tab (it stays open in the background) or change a paper.
  refreshTick?: number
}

export const QueueHealthView: React.FC<Props> = ({ onOpenPaper, onOpenLibraryFiltered, onStatsChange, refreshTick }) => {
  const [unfinished, setUnfinished] = useState<any>(null)
  const [checkingRetractions, setCheckingRetractions] = useState(false)
  const [retractionMsg, setRetractionMsg] = useState<{ text: string; isError?: boolean } | null>(null)
  const [meta, setMeta] = useState<any>(null)
  const [scanningMeta, setScanningMeta] = useState(false)
  const [metaMsg, setMetaMsg] = useState<{ text: string; isError?: boolean } | null>(null)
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
    const [q, ib, r, uf, md] = await Promise.all([
      api.queue(),
      api.inbox(),
      api.runs(),
      api.unfinishedReading(6),
      api.metadataSuggestions(),
    ])
    setQueue(q)
    setInbox(ib)
    setRuns(r)
    setUnfinished(uf)
    setMeta(md)
  }

  const scanMetadata = async () => {
    setScanningMeta(true)
    setMetaMsg(null)
    try {
      const res = await api.scanMetadata({ limit: 10 })
      setMetaMsg({
        text: `Checked ${res.scanned} papers: ${res.suggested} new suggestion${res.suggested === 1 ? '' : 's'}` +
          (res.unmatched ? `, ${res.unmatched} with no confident match` : '') + '.',
      })
      setMeta(await api.metadataSuggestions())
    } catch (e: any) {
      setMetaMsg({ text: `Metadata check failed: ${e?.message || e}`, isError: true })
    } finally {
      setScanningMeta(false)
    }
  }

  const decideSuggestion = async (id: number, apply: boolean) => {
    try {
      if (apply) await api.applyMetadataSuggestion(id)
      else await api.dismissMetadataSuggestion(id)
    } catch (e: any) {
      setMetaMsg({ text: `Could not ${apply ? 'apply' : 'dismiss'}: ${e?.message || e}`, isError: true })
    }
    setMeta(await api.metadataSuggestions())
  }

  const runRetractionCheck = async () => {
    setCheckingRetractions(true)
    setRetractionMsg(null)
    try {
      const res = await api.checkRetractions({ scope: 'key', limit: 400 })
      const newly = res.newly_retracted?.length || 0
      setRetractionMsg({
        text:
          `Checked ${res.checked} papers` +
          (res.not_found ? ` (${res.not_found} not in OpenAlex)` : '') +
          `: ${newly ? `${newly} newly marked retracted` : 'no new retractions'}.` +
          (res.failed_batches ? ` ${res.failed_batches} lookups failed; try again later.` : ''),
        isError: !res.ok,
      })
      await loadAll()
    } catch (e: any) {
      setRetractionMsg({ text: `Retraction check failed: ${e?.message || e}`, isError: true })
    } finally {
      setCheckingRetractions(false)
    }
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

  const seenRefreshTick = React.useRef(refreshTick)
  useEffect(() => {
    if (refreshTick === seenRefreshTick.current) return
    seenRefreshTick.current = refreshTick
    loadAll()
  }, [refreshTick])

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

        {/* Unfinished Reading: stale gems + retraction check */}
        {unfinished && (
          <section className="space-y-3">
            <h2 className="text-base font-semibold text-stone-900 flex items-center gap-2">
              <Gem className="w-4 h-4 text-violet-600" /> Unfinished Reading
            </h2>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 text-xs">
              {[
                {
                  key: 'deep_read_unread',
                  title: 'Deep reads you haven’t opened',
                  hint: 'Deep-read notes are done, but the paper is still unread.',
                  filters: { stale: 'deep' },
                  meta: (p: any) => `${p.venue || ''}${p.pub_date ? ` · ${p.pub_date.slice(0, 4)}` : ''}`,
                },
                {
                  key: 'starred_unread',
                  title: 'Starred 60+ days ago, still unread',
                  hint: 'Oldest stars first.',
                  filters: { stale: 'starred' },
                  meta: (p: any) => `starred ${String(p.starred_since || '').slice(0, 10)}`,
                },
                {
                  key: 'retracted',
                  title: 'Retracted papers',
                  hint: 'Starred, plan-linked or collected papers that OpenAlex marks retracted.',
                  filters: { retracted: true, archived: 'include' },
                  meta: (p: any) => `${p.venue || ''}${p.pub_date ? ` · ${p.pub_date.slice(0, 4)}` : ''}`,
                },
              ].map((b) => {
                const data = unfinished[b.key] || { count: 0, items: [] }
                return (
                  <div key={b.key} className="bg-white border border-stone-200 rounded-xl p-3 flex flex-col">
                    <div className="flex items-baseline justify-between gap-2">
                      <div className="font-semibold text-stone-800">{b.title}</div>
                      <span className={`font-mono ${b.key === 'retracted' && data.count ? 'text-rose-700 font-bold' : 'text-stone-400'}`}>
                        {data.count}
                      </span>
                    </div>
                    <div className="text-stone-400 mt-0.5">{b.hint}</div>
                    <div className="mt-2 divide-y divide-stone-100 flex-1">
                      {data.items.map((p: any) => (
                        <button
                          key={p.slug}
                          onClick={() => onOpenPaper(p.slug)}
                          className="w-full text-left py-1.5 hover:text-indigo-700"
                        >
                          <div className="truncate text-stone-800">
                            {p.is_starred ? '⭐ ' : ''}
                            {p.title}
                          </div>
                          <div className="text-stone-400 truncate">{b.meta(p)}</div>
                        </button>
                      ))}
                      {data.count === 0 && <div className="py-1.5 text-stone-400">Nothing here.</div>}
                    </div>
                    {b.key === 'retracted' ? (
                      <div className="mt-2 pt-2 border-t border-stone-100 space-y-1.5">
                        <div className="text-stone-400">
                          {unfinished.retraction_check.checked} of {unfinished.retraction_check.in_scope} key papers checked
                          {unfinished.retraction_check.last_checked
                            ? ` · last ${String(unfinished.retraction_check.last_checked).slice(0, 10)}`
                            : ''}
                        </div>
                        <button
                          onClick={runRetractionCheck}
                          disabled={checkingRetractions}
                          title="Look up starred, plan-linked and collected papers with a DOI in OpenAlex (up to 400 per click, never-checked first)"
                          className="px-2.5 py-1 rounded-md border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-800 font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                        >
                          {checkingRetractions ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldAlert className="w-3.5 h-3.5" />}
                          {checkingRetractions ? 'Checking…' : 'Check for retractions'}
                        </button>
                        {retractionMsg && (
                          <div className={retractionMsg.isError ? 'text-rose-700' : 'text-emerald-700'}>{retractionMsg.text}</div>
                        )}
                      </div>
                    ) : (
                      data.count > data.items.length &&
                      onOpenLibraryFiltered && (
                        <button
                          onClick={() => onOpenLibraryFiltered(b.filters)}
                          className="mt-2 pt-2 border-t border-stone-100 text-left text-indigo-600 hover:text-indigo-800"
                        >
                          See all {data.count} in Search &amp; Library →
                        </button>
                      )
                    )}
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* Metadata Repair: suggestions from Crossref / arXiv / DBLP */}
        {meta && (
          <section className="space-y-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-stone-900 flex items-center gap-2">
                  <Wrench className="w-4 h-4 text-sky-600" /> Metadata Repair ({meta.pending})
                </h2>
                <p className="text-xs text-stone-500">
                  Compares titles, authors, DOIs, venues and dates with Crossref, arXiv and DBLP (exact DOI match, or
                  title similarity of 0.92 or more). Nothing changes until you apply a suggestion.
                  {' '}
                  {meta.papers_checked} of {meta.papers_total} papers checked.
                </p>
              </div>
              <button
                onClick={scanMetadata}
                disabled={scanningMeta}
                className="px-3 py-1.5 rounded-lg border border-sky-200 bg-sky-50 hover:bg-sky-100 text-sky-800 text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                title="Look up the next 10 unchecked papers (broken-looking ones first)"
              >
                {scanningMeta ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Wrench className="w-3.5 h-3.5" />}
                {scanningMeta ? 'Checking…' : 'Check 10 more papers'}
              </button>
            </div>
            {metaMsg && <div className={`text-xs ${metaMsg.isError ? 'text-rose-700' : 'text-emerald-700'}`}>{metaMsg.text}</div>}
            {meta.items.length > 0 && (
              <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100 max-h-[28rem] overflow-y-auto text-xs">
                {Object.values(
                  meta.items.reduce((acc: Record<string, any>, s: any) => {
                    ;(acc[s.slug] = acc[s.slug] || { slug: s.slug, title: s.paper_title, rows: [] }).rows.push(s)
                    return acc
                  }, {}),
                ).map((g: any) => (
                  <div key={g.slug} className="px-4 py-2.5 space-y-1.5">
                    <button onClick={() => onOpenPaper(g.slug)} className="font-medium text-stone-900 hover:text-indigo-700 text-left">
                      {g.title}
                    </button>
                    {g.rows.map((s: any) => (
                      <div key={s.id} className="flex items-start justify-between gap-3 pl-3 border-l-2 border-sky-100">
                        <div className="min-w-0">
                          <span className="uppercase text-[10px] font-semibold text-stone-500 mr-1.5">{s.field.replace('_', ' ')}</span>
                          {s.current_value ? (
                            <span className="line-through text-stone-400 mr-1.5 break-words">{s.current_value}</span>
                          ) : (
                            <span className="text-stone-400 mr-1.5">(empty)</span>
                          )}
                          <span className="text-stone-800 break-words">→ {s.proposed_value}</span>
                          <div className="text-stone-400">
                            {s.source} ·{' '}
                            {s.basis === 'doi'
                              ? 'DOI match'
                              : s.basis === 'arxiv'
                                ? 'arXiv ID match'
                                : s.basis === 'arxiv-published-doi'
                                  ? 'published version of the arXiv preprint'
                                  : `title match ${Number(s.similarity).toFixed(2)}`}
                          </div>
                          {s.note && <div className="text-amber-700">{s.note}</div>}
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={() => decideSuggestion(s.id, true)}
                            title="Apply this change to the paper"
                            className="p-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-700"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => decideSuggestion(s.id, false)}
                            title="Dismiss"
                            className="p-1 rounded border border-stone-200 hover:bg-stone-50 text-stone-500"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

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
