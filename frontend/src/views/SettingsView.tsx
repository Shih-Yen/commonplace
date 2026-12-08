import React, { useEffect, useMemo, useState } from 'react'
import {
  BookOpen,
  Check,
  ExternalLink,
  Pause,
  Pencil,
  Play,
  Plus,
  Search,
  Settings,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api'

interface SourceItem {
  id: number
  name: string
  kind: string
  category: string
  url: string
  openalex_id: string
  notes: string
  is_active: boolean
}

interface OpenAlexSourceResult {
  openalex_id: string
  name: string
  host_organization: string
  homepage_url: string
  works_count: number
  cited_by_count: number
  is_oa: boolean
  already_tracked: boolean
}

export const SettingsView: React.FC = () => {
  const [items, setItems] = useState<SourceItem[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [filterText, setFilterText] = useState('')
  const [filterCat, setFilterCat] = useState('')
  const [filterStatus, setFilterStatus] = useState<'all' | 'active' | 'paused' | 'missing_oa'>('all')

  // Live OpenAlex journal search
  const [oaQuery, setOaQuery] = useState('')
  const [oaSearching, setOaSearching] = useState(false)
  const [oaResults, setOaResults] = useState<OpenAlexSourceResult[]>([])
  const [oaCategory, setOaCategory] = useState('')
  const [addingId, setAddingId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  // Manual add toggle
  const [showManual, setShowManual] = useState(false)
  const [manualName, setManualName] = useState('')
  const [manualCat, setManualCat] = useState('')
  const [manualOaId, setManualOaId] = useState('')
  const [manualUrl, setManualUrl] = useState('')

  // Inline edit state
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState<{
    name: string
    category: string
    openalex_id: string
    url: string
    notes: string
  }>({ name: '', category: '', openalex_id: '', url: '', notes: '' })

  const loadSources = async () => {
    setLoading(true)
    try {
      const res = await api.sources('journal')
      setItems(res.items || [])
      setCategories(res.categories || [])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadSources()
  }, [])

  const stats = useMemo(() => {
    const active = items.filter((i) => i.is_active).length
    const withOa = items.filter((i) => i.is_active && i.openalex_id).length
    const missingOa = items.filter((i) => i.is_active && !i.openalex_id).length
    const paused = items.length - active
    return { total: items.length, active, withOa, missingOa, paused }
  }, [items])

  const filtered = useMemo(() => {
    const q = filterText.trim().toLowerCase()
    return items.filter((it) => {
      if (filterCat && it.category !== filterCat) return false
      if (filterStatus === 'active' && !it.is_active) return false
      if (filterStatus === 'paused' && it.is_active) return false
      if (filterStatus === 'missing_oa' && it.openalex_id) return false
      if (q) {
        const hay = `${it.name} ${it.category} ${it.openalex_id} ${it.notes}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [items, filterText, filterCat, filterStatus])

  const handleSearchOpenAlex = async () => {
    if (oaQuery.trim().length < 2) return
    setOaSearching(true)
    setNotice(null)
    try {
      const res = await api.searchOpenAlexSources(oaQuery.trim())
      setOaResults(res.results || [])
    } catch (e: any) {
      setNotice(`OpenAlex search failed: ${e.message}`)
    } finally {
      setOaSearching(false)
    }
  }

  const handleAddFromOpenAlex = async (s: OpenAlexSourceResult) => {
    setAddingId(s.openalex_id)
    setNotice(null)
    try {
      await api.createSource({
        name: s.name,
        kind: 'journal',
        category: oaCategory.trim() || s.host_organization || 'General',
        url: s.homepage_url,
        openalex_id: s.openalex_id,
        is_active: true,
      })
      setOaResults((prev) =>
        prev.map((x) => (x.openalex_id === s.openalex_id ? { ...x, already_tracked: true } : x)),
      )
      setNotice(`Added "${s.name}" (${s.openalex_id}) to Tracked Journals and synced config/sources.yaml.`)
      await loadSources()
    } catch (e: any) {
      alert(`Could not add journal: ${e.message}`)
    } finally {
      setAddingId(null)
    }
  }

  const handleManualAdd = async () => {
    if (!manualName.trim()) return
    await api.createSource({
      name: manualName.trim(),
      kind: 'journal',
      category: manualCat.trim() || 'General',
      openalex_id: manualOaId.trim(),
      url: manualUrl.trim(),
      is_active: true,
    })
    setManualName('')
    setManualCat('')
    setManualOaId('')
    setManualUrl('')
    setShowManual(false)
    setNotice('Journal added and synced to config/sources.yaml.')
    await loadSources()
  }

  const handleToggleActive = async (it: SourceItem) => {
    await api.updateSource(it.id, { is_active: !it.is_active })
    await loadSources()
  }

  const startEdit = (it: SourceItem) => {
    setEditingId(it.id)
    setEditDraft({
      name: it.name,
      category: it.category,
      openalex_id: it.openalex_id,
      url: it.url,
      notes: it.notes,
    })
  }

  const saveEdit = async (id: number) => {
    await api.updateSource(id, editDraft)
    setEditingId(null)
    await loadSources()
  }

  const handleDelete = async (it: SourceItem) => {
    if (!confirm(`Remove "${it.name}" from Tracked Journals? (Existing papers in your library are kept.)`)) return
    await api.deleteSource(it.id)
    await loadSources()
  }

  return (
    <main className="h-full overflow-y-auto p-6">
      <div className="max-w-6xl mx-auto space-y-6 pb-16">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-serif font-semibold text-stone-900 flex items-center gap-2">
              <Settings className="w-5 h-5 text-indigo-600" />
              Settings &amp; Tracked Sources
            </h1>
            <p className="text-xs text-stone-500 mt-1 max-w-2xl">
              Tracked journals with an OpenAlex ID are polled without keyword filters on every sweep, then ranked
              semantically against your active topics — catching flagship papers whose wording doesn&apos;t match seed
              keywords. Changes sync automatically to your local gitignored <code>config/sources.yaml</code>.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <div className="px-3 py-1.5 rounded-lg bg-white border border-stone-200">
              <span className="font-semibold text-stone-900">{stats.active}</span>{' '}
              <span className="text-stone-500">active</span>
            </div>
            <div className="px-3 py-1.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800">
              <span className="font-semibold">{stats.withOa}</span> OpenAlex-polled
            </div>
            {stats.missingOa > 0 && (
              <div className="px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-800">
                <span className="font-semibold">{stats.missingOa}</span> missing ID
              </div>
            )}
          </div>
        </div>

        {/* Add Journal via OpenAlex Search (works across any academic discipline) */}
        <section className="bg-white border border-stone-200 rounded-xl p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-stone-900 flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-indigo-600" />
                Add Journal from OpenAlex (Any Discipline)
              </h2>
              <p className="text-xs text-stone-500 mt-0.5">
                Search OpenAlex&apos;s global journal index — works across medicine, biology, mathematics, sociology,
                physics, economics, and CS — and add verified OpenAlex IDs in one click.
              </p>
            </div>
            <button
              onClick={() => setShowManual((v) => !v)}
              className="text-xs px-2.5 py-1 rounded-md border border-stone-200 text-stone-600 hover:bg-stone-50"
            >
              {showManual ? 'Hide Manual Entry' : '+ Manual Entry'}
            </button>
          </div>

          <div className="flex flex-wrap gap-2 text-xs">
            <div className="relative flex-1 min-w-[240px]">
              <Search className="w-3.5 h-3.5 text-stone-400 absolute left-3 top-2.5" />
              <input
                value={oaQuery}
                onChange={(e) => setOaQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearchOpenAlex()}
                placeholder="Search journal name (e.g. Modern Pathology, Annals of Mathematics, American Sociological Review)..."
                className="w-full border border-stone-200 rounded-lg pl-8 pr-3 py-2"
              />
            </div>
            <input
              value={oaCategory}
              onChange={(e) => setOaCategory(e.target.value)}
              placeholder="Optional category tag..."
              className="w-48 border border-stone-200 rounded-lg px-3 py-2"
            />
            <button
              onClick={handleSearchOpenAlex}
              disabled={oaSearching || oaQuery.trim().length < 2}
              className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
            >
              {oaSearching ? 'Searching...' : 'Search OpenAlex'}
            </button>
          </div>

          {showManual && (
            <div className="p-3 rounded-lg bg-stone-50 border border-stone-200 grid grid-cols-1 md:grid-cols-5 gap-2 text-xs">
              <input
                value={manualName}
                onChange={(e) => setManualName(e.target.value)}
                placeholder="Journal name*"
                className="md:col-span-2 border border-stone-200 rounded px-2.5 py-1.5 bg-white"
              />
              <input
                value={manualCat}
                onChange={(e) => setManualCat(e.target.value)}
                placeholder="Category"
                className="border border-stone-200 rounded px-2.5 py-1.5 bg-white"
              />
              <input
                value={manualOaId}
                onChange={(e) => setManualOaId(e.target.value)}
                placeholder="OpenAlex ID (e.g. S203256638)"
                className="border border-stone-200 rounded px-2.5 py-1.5 bg-white font-mono"
              />
              <button
                onClick={handleManualAdd}
                disabled={!manualName.trim()}
                className="px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
              >
                Save Journal
              </button>
            </div>
          )}

          {notice && (
            <div className="flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800">
              <span>{notice}</span>
              <button onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100">
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {oaResults.length > 0 && (
            <div className="border border-stone-200 rounded-lg divide-y divide-stone-100 text-xs max-h-72 overflow-y-auto">
              {oaResults.map((r) => (
                <div key={r.openalex_id} className="px-3 py-2.5 flex items-center justify-between gap-3 hover:bg-stone-50">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-stone-900">{r.name}</span>
                      <span className="px-1.5 py-0.5 rounded bg-stone-100 text-stone-600 font-mono text-[10px]">
                        {r.openalex_id}
                      </span>
                      {r.is_oa && (
                        <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px] font-medium">
                          OA
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-stone-500 mt-0.5">
                      {r.host_organization || 'Independent publisher'} · {r.works_count.toLocaleString()} works ·{' '}
                      {r.cited_by_count.toLocaleString()} cites
                    </div>
                  </div>
                  {r.already_tracked ? (
                    <span className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 font-medium">
                      <Check className="w-3 h-3" /> Tracked
                    </span>
                  ) : (
                    <button
                      onClick={() => handleAddFromOpenAlex(r)}
                      disabled={addingId === r.openalex_id}
                      className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
                    >
                      <Plus className="w-3 h-3" /> {addingId === r.openalex_id ? 'Adding...' : 'Add'}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Auditable & Editable Tracked Journals List */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-semibold text-stone-900 flex items-center gap-1.5">
              <BookOpen className="w-4 h-4 text-indigo-600" />
              Tracked Journals ({filtered.length}
              {filtered.length !== items.length ? ` of ${items.length}` : ''})
            </h2>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-stone-400 absolute left-2.5 top-2" />
                <input
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                  placeholder="Filter journals..."
                  className="border border-stone-200 rounded-lg pl-8 pr-2.5 py-1.5 bg-white w-48"
                />
              </div>

              <select
                value={filterCat}
                onChange={(e) => setFilterCat(e.target.value)}
                className="border border-stone-200 rounded-lg px-2.5 py-1.5 bg-white max-w-[220px]"
              >
                <option value="">All categories</option>
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>

              <div className="inline-flex rounded-lg border border-stone-200 bg-white p-0.5">
                {(
                  [
                    ['all', 'All'],
                    ['active', 'Active'],
                    ['paused', 'Paused'],
                    ['missing_oa', 'No ID'],
                  ] as const
                ).map(([k, lbl]) => (
                  <button
                    key={k}
                    onClick={() => setFilterStatus(k)}
                    className={`px-2 py-1 rounded text-[11px] font-medium transition ${
                      filterStatus === k ? 'bg-indigo-600 text-white' : 'text-stone-600 hover:bg-stone-100'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="bg-white border border-stone-200 rounded-xl divide-y divide-stone-100">
            {loading ? (
              <div className="p-6 text-xs text-stone-400">Loading tracked journals...</div>
            ) : filtered.length === 0 ? (
              <div className="p-6 text-xs text-stone-500">No tracked journals match the current filter.</div>
            ) : (
              filtered.map((it) => {
                const isEditing = editingId === it.id
                return (
                  <div
                    key={it.id}
                    className={`px-4 py-3 transition ${it.is_active ? 'hover:bg-stone-50/60' : 'bg-stone-50/70 opacity-75'}`}
                  >
                    {isEditing ? (
                      <div className="grid grid-cols-1 md:grid-cols-6 gap-2 text-xs">
                        <input
                          value={editDraft.name}
                          onChange={(e) => setEditDraft({ ...editDraft, name: e.target.value })}
                          placeholder="Journal name"
                          className="md:col-span-2 border border-stone-300 rounded px-2 py-1 bg-white"
                        />
                        <input
                          value={editDraft.category}
                          onChange={(e) => setEditDraft({ ...editDraft, category: e.target.value })}
                          placeholder="Category"
                          className="border border-stone-300 rounded px-2 py-1 bg-white"
                        />
                        <input
                          value={editDraft.openalex_id}
                          onChange={(e) => setEditDraft({ ...editDraft, openalex_id: e.target.value })}
                          placeholder="OpenAlex ID (S...)"
                          className="border border-stone-300 rounded px-2 py-1 bg-white font-mono"
                        />
                        <input
                          value={editDraft.notes}
                          onChange={(e) => setEditDraft({ ...editDraft, notes: e.target.value })}
                          placeholder="Notes"
                          className="border border-stone-300 rounded px-2 py-1 bg-white"
                        />
                        <div className="flex items-center gap-1.5 justify-end">
                          <button
                            onClick={() => saveEdit(it.id)}
                            className="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-700 text-white font-medium"
                          >
                            Save
                          </button>
                          <button
                            onClick={() => setEditingId(null)}
                            className="px-2 py-1 rounded border border-stone-200 text-stone-600 hover:bg-stone-100"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center justify-between gap-4">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            {it.url ? (
                              <a
                                href={it.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-sm font-medium text-stone-900 hover:text-indigo-700 inline-flex items-center gap-1"
                              >
                                {it.name}
                                <ExternalLink className="w-3 h-3 text-stone-400" />
                              </a>
                            ) : (
                              <span className="text-sm font-medium text-stone-900">{it.name}</span>
                            )}
                            {it.openalex_id ? (
                              <span
                                title="Polled directly via OpenAlex Sources API"
                                className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 font-mono text-[10px]"
                              >
                                {it.openalex_id}
                              </span>
                            ) : (
                              <span
                                title="No OpenAlex ID — only gives a ranker boost; not polled directly"
                                className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 text-[10px]"
                              >
                                No OpenAlex ID
                              </span>
                            )}
                            {!it.is_active && (
                              <span className="px-1.5 py-0.5 rounded bg-stone-200 text-stone-600 text-[10px] font-medium">
                                Paused
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-stone-500 mt-0.5">
                            {it.category}
                            {it.notes ? ` · ${it.notes}` : ''}
                          </div>
                        </div>

                        <div className="shrink-0 flex items-center gap-1.5 text-xs">
                          <button
                            onClick={() => handleToggleActive(it)}
                            title={it.is_active ? 'Pause polling for this journal' : 'Resume polling for this journal'}
                            className={`px-2 py-1 rounded-md border inline-flex items-center gap-1 transition ${
                              it.is_active
                                ? 'border-stone-200 bg-white hover:bg-stone-100 text-stone-600'
                                : 'border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-700'
                            }`}
                          >
                            {it.is_active ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
                            {it.is_active ? 'Pause' : 'Resume'}
                          </button>
                          <button
                            onClick={() => startEdit(it)}
                            title="Edit journal details or OpenAlex ID"
                            className="p-1.5 rounded-md border border-stone-200 bg-white hover:bg-stone-100 text-stone-500"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(it)}
                            title="Remove journal"
                            className="p-1.5 rounded-md border border-stone-200 bg-white hover:bg-rose-50 hover:border-rose-200 text-stone-400 hover:text-rose-600"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )
              })
            )}
          </div>
        </section>
      </div>
    </main>
  )
}
