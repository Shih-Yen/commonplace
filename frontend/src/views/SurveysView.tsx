import React, { useEffect, useMemo, useState } from 'react'
import {
  Check,
  Copy,
  Download,
  FileText,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api'
import { MarkdownView } from '../components/MarkdownView'
import { ExportCitationsMenu } from '../components/ExportCitationsMenu'

interface Props {
  onOpenPaper: (slug: string) => void
  onOpenConcept: (slug: string) => void
  // Bumped by App when you come back to this tab (it stays open in the background) or change a paper.
  refreshTick?: number
}

type SurveyStatus = 'living' | 'draft' | 'archived'

export const SurveysView: React.FC<Props> = ({ onOpenPaper, onOpenConcept, refreshTick }) => {
  const [surveys, setSurveys] = useState<any[]>([])
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [notes, setNotes] = useState('')
  const [notesSaved, setNotesSaved] = useState(false)
  const [filterText, setFilterText] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | SurveyStatus>('all')

  // Inline Edit / Rename state
  const [editing, setEditing] = useState(false)
  const [editTitle, setEditTitle] = useState('')
  const [editCategory, setEditCategory] = useState('')
  const [editQuestion, setEditQuestion] = useState('')
  const [editBody, setEditBody] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)

  // New Survey modal/form state
  const [showNew, setShowNew] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [newCategory, setNewCategory] = useState('')
  const [newQuestion, setNewQuestion] = useState('')
  const [newBody, setNewBody] = useState('')
  const [creating, setCreating] = useState(false)

  // Copy prompt feedback
  const [copiedRefresh, setCopiedRefresh] = useState(false)
  const [copiedStarter, setCopiedStarter] = useState(false)

  const loadList = async (keepSelection = true) => {
    const list = await api.surveys()
    setSurveys(list)
    if (list.length === 0) {
      setSelectedSlug(null)
      setDetail(null)
    } else if (!keepSelection || !selectedSlug || !list.some((s: any) => s.slug === selectedSlug)) {
      setSelectedSlug(list[0].slug)
    }
  }

  const loadDetail = async (slug: string) => {
    const s = await api.survey(slug)
    setDetail(s)
    setNotes(s.user_notes || '')
    setEditing(false)
  }

  useEffect(() => {
    loadList(false)
  }, [])

  useEffect(() => {
    if (!selectedSlug) return
    loadDetail(selectedSlug)
  }, [selectedSlug])

  const seenRefreshTick = React.useRef(refreshTick)
  useEffect(() => {
    if (refreshTick === seenRefreshTick.current) return
    seenRefreshTick.current = refreshTick
    loadList()
    if (selectedSlug && !editing) api.survey(selectedSlug).then(setDetail).catch(() => {})
  }, [refreshTick])

  const filteredSurveys = useMemo(() => {
    const q = filterText.trim().toLowerCase()
    return surveys.filter((s) => {
      const st: SurveyStatus = s.status || 'living'
      if (statusFilter !== 'all' && st !== statusFilter) return false
      if (q) {
        const hay = `${s.title} ${s.category} ${s.question || ''} ${s.slug}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [surveys, filterText, statusFilter])

  const saveNotes = async () => {
    if (!detail) return
    await api.updateSurvey(detail.slug, { user_notes: notes })
    setNotesSaved(true)
    setTimeout(() => setNotesSaved(false), 1800)
  }

  const startEdit = () => {
    if (!detail) return
    setEditTitle(detail.title || '')
    setEditCategory(detail.category || '')
    setEditQuestion(detail.question || '')
    setEditBody(detail.body_md || '')
    setEditing(true)
  }

  const saveEdit = async () => {
    if (!detail || !editTitle.trim()) return
    setSavingEdit(true)
    try {
      await api.updateSurvey(detail.slug, {
        title: editTitle.trim(),
        category: editCategory.trim(),
        question: editQuestion.trim(),
        body_md: editBody,
      })
      await Promise.all([loadList(true), loadDetail(detail.slug)])
      setEditing(false)
    } finally {
      setSavingEdit(false)
    }
  }

  const togglePin = async () => {
    if (!detail) return
    await api.updateSurvey(detail.slug, { is_pinned: !detail.is_pinned })
    await Promise.all([loadList(true), loadDetail(detail.slug)])
  }

  const changeStatus = async (status: SurveyStatus) => {
    if (!detail) return
    await api.updateSurvey(detail.slug, { status })
    await Promise.all([loadList(true), loadDetail(detail.slug)])
  }

  const handleDelete = async () => {
    if (!detail) return
    if (
      !confirm(
        `Delete survey "${detail.title}"?\n\nAll cited papers stay safely in your library — only this survey document is removed.`,
      )
    ) {
      return
    }
    const delSlug = detail.slug
    await api.deleteSurvey(delSlug)
    setDetail(null)
    setSelectedSlug(null)
    await loadList(false)
  }

  const handleCreate = async () => {
    if (!newTitle.trim()) return
    setCreating(true)
    try {
      const res = await api.createSurvey({
        title: newTitle.trim(),
        category: newCategory.trim() || 'Synthesis',
        question: newQuestion.trim(),
        body_md: newBody,
        status: 'draft',
      })
      setNewTitle('')
      setNewCategory('')
      setNewQuestion('')
      setNewBody('')
      setShowNew(false)
      await loadList(false)
      if (res?.slug) setSelectedSlug(res.slug)
    } finally {
      setCreating(false)
    }
  }

  const copyRefreshPrompt = () => {
    if (!detail) return
    const prompt = `Read skills/write-survey/SKILL.md and refresh my existing living survey "${detail.title}" (slug: ${detail.slug}, last dated ${detail.date || 'unknown'}). Search both my curated Commonplace library (via ./rf search) and recent external literature for new papers since ${detail.date || 'the last update'}, integrate new findings/contradictions with clickable [[slug]] citations, and save back via ./rf save-survey.`
    navigator.clipboard.writeText(prompt)
    setCopiedRefresh(true)
    setTimeout(() => setCopiedRefresh(false), 2200)
  }

  const copyStarterPrompt = () => {
    const prompt = `Read skills/write-survey/SKILL.md, search my curated Commonplace library (via ./rf search) and supplement with recent external literature, then synthesize a rigorous living survey on "<YOUR RESEARCH QUESTION OR TOPIC>" and save it via ./rf save-survey.`
    navigator.clipboard.writeText(prompt)
    setCopiedStarter(true)
    setTimeout(() => setCopiedStarter(false), 2200)
  }

  const statusBadgeClass = (st: string) => {
    if (st === 'draft') return 'bg-amber-50 text-amber-800 border-amber-200'
    if (st === 'archived') return 'bg-stone-100 text-stone-600 border-stone-200'
    return 'bg-emerald-50 text-emerald-700 border-emerald-200'
  }

  return (
    <div className="flex h-full overflow-hidden">
      {/* Left Sidebar */}
      <aside className="w-80 shrink-0 border-r border-stone-200 bg-white flex flex-col overflow-hidden">
        <div className="p-3 border-b border-stone-200 space-y-2 bg-white">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
              Living Surveys ({surveys.length})
            </h2>
            <button
              onClick={() => setShowNew((v) => !v)}
              className="px-2 py-1 rounded-md border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-[11px] font-medium inline-flex items-center gap-1"
            >
              <Plus className="w-3 h-3" /> New
            </button>
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-stone-400 absolute left-2.5 top-2" />
            <input
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filter surveys..."
              className="w-full text-xs border border-stone-200 rounded-lg pl-8 pr-2.5 py-1.5"
            />
          </div>

          <div className="flex items-center gap-1 text-[11px]">
            {(['all', 'living', 'draft', 'archived'] as const).map((st) => (
              <button
                key={st}
                onClick={() => setStatusFilter(st)}
                className={`px-2 py-0.5 rounded capitalize transition ${
                  statusFilter === st ? 'bg-indigo-600 text-white font-medium' : 'text-stone-500 hover:bg-stone-100'
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto divide-y divide-stone-100">
          {filteredSurveys.map((s) => (
            <button
              key={s.slug}
              onClick={() => {
                setShowNew(false)
                setSelectedSlug(s.slug)
              }}
              className={`w-full text-left px-4 py-3 hover:bg-stone-50 transition ${
                selectedSlug === s.slug && !showNew ? 'bg-indigo-50/70 border-r-2 border-indigo-600' : ''
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-[11px] text-indigo-600 font-medium truncate">
                  {s.is_pinned ? '📌 ' : ''}
                  {s.category || 'Synthesis'}
                </span>
                {s.status && s.status !== 'living' && (
                  <span
                    className={`px-1.5 py-0.5 rounded border text-[9px] uppercase font-semibold shrink-0 ${statusBadgeClass(s.status)}`}
                  >
                    {s.status}
                  </span>
                )}
              </div>
              <div className="text-sm font-medium text-stone-900 mt-0.5 leading-snug">{s.title}</div>
              <div className="text-[11px] text-stone-400 mt-1">
                {s.date} · {s.linked_papers_count} linked papers
              </div>
            </button>
          ))}
          {filteredSurveys.length === 0 && surveys.length > 0 && (
            <div className="p-4 text-xs text-stone-400">No surveys match your filter.</div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto p-7">
        <div className="max-w-5xl mx-auto pb-16">
          {showNew ? (
            <div className="bg-white border border-stone-200 rounded-xl p-6 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-serif font-semibold text-stone-900">Create New Survey</h2>
                <button onClick={() => setShowNew(false)} className="text-stone-400 hover:text-stone-700">
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                <input
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Survey title*"
                  className="md:col-span-2 border border-stone-200 rounded-lg px-3 py-2"
                />
                <input
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value)}
                  placeholder="Category (e.g. Pathology FMs)"
                  className="border border-stone-200 rounded-lg px-3 py-2"
                />
              </div>
              <input
                value={newQuestion}
                onChange={(e) => setNewQuestion(e.target.value)}
                placeholder="Core synthesis question (optional)..."
                className="w-full text-xs border border-stone-200 rounded-lg px-3 py-2"
              />
              <textarea
                value={newBody}
                onChange={(e) => setNewBody(e.target.value)}
                rows={12}
                placeholder="Write or paste Markdown synthesis here. Reference library papers using [[paper-slug]] to auto-link them..."
                className="w-full text-xs font-mono border border-stone-200 rounded-lg p-3"
              />
              <div className="flex items-center justify-between gap-3">
                <span className="text-[11px] text-stone-400">
                  Tip: You can also ask your AI agent to generate a survey using <code>skills/write-survey/SKILL.md</code>.
                </span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setShowNew(false)}
                    className="px-3 py-1.5 rounded-lg border border-stone-200 text-xs text-stone-600"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleCreate}
                    disabled={creating || !newTitle.trim()}
                    className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium disabled:opacity-50"
                  >
                    {creating ? 'Creating...' : 'Create Survey'}
                  </button>
                </div>
              </div>
            </div>
          ) : !detail ? (
            <div className="bg-white border border-stone-200 rounded-2xl p-10 text-center max-w-xl mx-auto mt-10 space-y-4">
              <div className="w-11 h-11 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center mx-auto">
                <Sparkles className="w-5 h-5" />
              </div>
              <h2 className="text-lg font-serif font-semibold text-stone-900">On-Demand Living Surveys</h2>
              <p className="text-xs text-stone-600 leading-relaxed">
                Ask your AI agent to synthesize a deep, citation-grounded literature review tapping into both your
                curated Commonplace knowledge base (<code>./rf search</code>) and recent external literature, then save
                it directly here via <code>./rf save-survey</code>.
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
                <button
                  onClick={copyStarterPrompt}
                  className="px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium inline-flex items-center gap-1.5"
                >
                  {copiedStarter ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                  {copiedStarter ? 'Copied Agent Prompt!' : 'Copy Agent Survey Prompt'}
                </button>
                <button
                  onClick={() => setShowNew(true)}
                  className="px-3.5 py-2 rounded-lg border border-stone-200 bg-white hover:bg-stone-50 text-stone-700 text-xs font-medium inline-flex items-center gap-1.5"
                >
                  <Plus className="w-3.5 h-3.5" /> Create Blank Survey
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-6">
              {/* Header + Actions */}
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-stone-400">
                    <span className="font-medium text-indigo-600">{detail.category || 'Synthesis'}</span>
                    <span>·</span>
                    <span>{detail.date}</span>
                    <span
                      className={`px-1.5 py-0.5 rounded border text-[10px] uppercase font-semibold ${statusBadgeClass(detail.status || 'living')}`}
                    >
                      {detail.status || 'living'}
                    </span>
                    {detail.is_pinned && (
                      <span className="px-1.5 py-0.5 rounded bg-violet-50 text-violet-700 border border-violet-200 text-[10px] font-semibold">
                        Pinned
                      </span>
                    )}
                  </div>
                  <h1 className="text-2xl font-serif font-semibold text-stone-900 mt-1">{detail.title}</h1>
                  {detail.question && <p className="text-xs text-stone-500 mt-1.5 italic">Question: {detail.question}</p>}
                </div>

                {/* Action Controls */}
                <div className="flex flex-wrap items-center gap-1.5 shrink-0 text-xs">
                  <button
                    onClick={togglePin}
                    title={detail.is_pinned ? 'Unpin survey' : 'Pin survey to top of sidebar'}
                    className={`px-2.5 py-1.5 rounded-md border inline-flex items-center gap-1 transition ${
                      detail.is_pinned
                        ? 'bg-violet-50 text-violet-700 border-violet-200'
                        : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                    }`}
                  >
                    <Pin className="w-3.5 h-3.5" /> {detail.is_pinned ? 'Pinned' : 'Pin'}
                  </button>

                  <select
                    value={detail.status || 'living'}
                    onChange={(e) => changeStatus(e.target.value as SurveyStatus)}
                    title="Survey lifecycle status"
                    className="px-2 py-1.5 rounded-md border border-stone-200 bg-white text-xs text-stone-700"
                  >
                    <option value="living">Living</option>
                    <option value="draft">Draft</option>
                    <option value="archived">Archived</option>
                  </select>

                  <button
                    onClick={() => (editing ? setEditing(false) : startEdit())}
                    title="Rename or edit survey title, category, question, and Markdown body"
                    className={`px-2.5 py-1.5 rounded-md border inline-flex items-center gap-1 transition ${
                      editing
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white text-stone-600 border-stone-200 hover:bg-stone-50'
                    }`}
                  >
                    <Pencil className="w-3.5 h-3.5" /> {editing ? 'Cancel Edit' : 'Edit'}
                  </button>

                  <button
                    onClick={copyRefreshPrompt}
                    title="Copy an agent prompt to refresh this survey with newer papers ($0)"
                    className="px-2.5 py-1.5 rounded-md border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-medium inline-flex items-center gap-1"
                  >
                    {copiedRefresh ? <Check className="w-3.5 h-3.5" /> : <RefreshCw className="w-3.5 h-3.5" />}
                    {copiedRefresh ? 'Copied!' : 'Refresh Prompt'}
                  </button>

                  <a
                    href={`/api/surveys/${encodeURIComponent(detail.slug)}/markdown`}
                    download
                    title="Download survey as Markdown (.md)"
                    className="px-2.5 py-1.5 rounded-md border border-stone-200 bg-white hover:bg-stone-50 text-stone-600 inline-flex items-center gap-1"
                  >
                    <Download className="w-3.5 h-3.5" /> .md
                  </a>

                  <button
                    onClick={handleDelete}
                    title="Delete this survey (keeps all cited papers in library)"
                    className="p-1.5 rounded-md border border-stone-200 bg-white hover:bg-rose-50 hover:border-rose-200 text-stone-400 hover:text-rose-600 transition"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Inline Rename & Markdown Editor */}
              {editing && (
                <div className="bg-white border border-indigo-200 rounded-xl p-5 space-y-3 shadow-sm">
                  <div className="text-xs font-semibold uppercase tracking-wider text-indigo-700 flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5" /> Edit / Rename Survey
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
                    <input
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      placeholder="Survey title"
                      className="md:col-span-2 border border-stone-300 rounded-lg px-3 py-2 font-medium"
                    />
                    <input
                      value={editCategory}
                      onChange={(e) => setEditCategory(e.target.value)}
                      placeholder="Category"
                      className="border border-stone-300 rounded-lg px-3 py-2"
                    />
                  </div>
                  <input
                    value={editQuestion}
                    onChange={(e) => setEditQuestion(e.target.value)}
                    placeholder="Core research question..."
                    className="w-full text-xs border border-stone-300 rounded-lg px-3 py-2"
                  />
                  <textarea
                    value={editBody}
                    onChange={(e) => setEditBody(e.target.value)}
                    rows={16}
                    className="w-full text-xs font-mono border border-stone-300 rounded-lg p-3 leading-relaxed"
                  />
                  <div className="flex items-center justify-end gap-2">
                    <button
                      onClick={() => setEditing(false)}
                      className="px-3 py-1.5 rounded-lg border border-stone-200 text-xs text-stone-600"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={saveEdit}
                      disabled={savingEdit || !editTitle.trim()}
                      className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium disabled:opacity-50"
                    >
                      {savingEdit ? 'Saving...' : 'Save Changes'}
                    </button>
                  </div>
                </div>
              )}

              {/* Reader Notes */}
              <div className="bg-amber-50/40 border border-amber-200/70 rounded-xl p-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-amber-900">Survey Notes</span>
                  <button
                    onClick={saveNotes}
                    className="text-xs px-2.5 py-1 rounded bg-amber-600 text-white hover:bg-amber-700"
                  >
                    {notesSaved ? 'Saved ✓' : 'Save'}
                  </button>
                </div>
                <textarea
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  rows={2}
                  placeholder="Add updates, grant angles, or open questions for this survey..."
                  className="w-full rounded border border-amber-200 bg-white p-2 text-sm"
                />
              </div>

              {/* Cited Library Papers */}
              {detail.papers?.length > 0 && (
                <div className="bg-white border border-stone-200 rounded-xl p-4">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <div className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                      Cited Library Papers ({detail.papers.length})
                    </div>
                    <ExportCitationsMenu
                      params={{ survey: detail.slug }}
                      label="Export Cited"
                      compact
                      title="Export all cited papers in this survey as BibTeX, RIS (EndNote/Zotero), or CSL-JSON"
                    />
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {detail.papers.map((p: any) => (
                      <button
                        key={p.slug}
                        onClick={() => onOpenPaper(p.slug)}
                        className="text-xs px-2 py-1 rounded bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
                      >
                        {p.title.slice(0, 60)}
                        {p.title.length > 60 ? '…' : ''}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Survey Body */}
              {!editing && (
                <div className="bg-white border border-stone-200 rounded-xl p-6">
                  <MarkdownView
                    content={detail.body_md}
                    onOpenPaper={onOpenPaper}
                    onOpenConcept={onOpenConcept}
                  />
                </div>
              )}
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
