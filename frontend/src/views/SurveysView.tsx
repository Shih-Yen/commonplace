import React, { useEffect, useState } from 'react'
import { api } from '../api'
import { MarkdownView } from '../components/MarkdownView'
import { ExportCitationsMenu } from '../components/ExportCitationsMenu'

interface Props {
  onOpenPaper: (slug: string) => void
  onOpenConcept: (slug: string) => void
}

export const SurveysView: React.FC<Props> = ({ onOpenPaper, onOpenConcept }) => {
  const [surveys, setSurveys] = useState<any[]>([])
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [notes, setNotes] = useState('')

  useEffect(() => {
    api.surveys().then((list) => {
      setSurveys(list)
      if (list.length > 0) setSelectedSlug(list[0].slug)
    })
  }, [])

  useEffect(() => {
    if (!selectedSlug) return
    api.survey(selectedSlug).then((s) => {
      setDetail(s)
      setNotes(s.user_notes || '')
    })
  }, [selectedSlug])

  const saveNotes = async () => {
    if (!detail) return
    await api.updateSurvey(detail.slug, { user_notes: notes })
  }

  return (
    <div className="flex h-full overflow-hidden">
      <aside className="w-80 shrink-0 border-r border-stone-200 bg-white overflow-y-auto">
        <div className="p-3 border-b border-stone-200 sticky top-0 bg-white">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">
            Living Surveys ({surveys.length})
          </h2>
        </div>
        <div className="divide-y divide-stone-100">
          {surveys.map((s) => (
            <button
              key={s.slug}
              onClick={() => setSelectedSlug(s.slug)}
              className={`w-full text-left px-4 py-3 hover:bg-stone-50 ${
                selectedSlug === s.slug ? 'bg-indigo-50/70 border-r-2 border-indigo-600' : ''
              }`}
            >
              <div className="text-[11px] text-indigo-600 font-medium">{s.category}</div>
              <div className="text-sm font-medium text-stone-900 mt-0.5 leading-snug">{s.title}</div>
              <div className="text-[11px] text-stone-400 mt-1">
                {s.date} · {s.linked_papers_count} linked papers
              </div>
            </button>
          ))}
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-7 max-w-5xl">
        {detail && (
          <div className="space-y-6 pb-16">
            <div>
              <div className="text-xs text-stone-400">
                {detail.category} · {detail.date}
              </div>
              <h1 className="text-2xl font-serif font-semibold text-stone-900 mt-1">{detail.title}</h1>
            </div>

            <div className="bg-amber-50/40 border border-amber-200/70 rounded-xl p-4">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-amber-900">Survey Notes</span>
                <button
                  onClick={saveNotes}
                  className="text-xs px-2.5 py-1 rounded bg-amber-600 text-white hover:bg-amber-700"
                >
                  Save
                </button>
              </div>
              <textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                rows={2}
                placeholder="Add updates or open questions for this survey..."
                className="w-full rounded border border-amber-200 bg-white p-2 text-sm"
              />
            </div>

            {detail.papers?.length > 0 && (
              <div className="bg-white border border-stone-200 rounded-xl p-4">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <div className="text-xs font-semibold uppercase tracking-wider text-stone-500">
                    Cited Vault Papers ({detail.papers.length})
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

            <div className="bg-white border border-stone-200 rounded-xl p-6">
              <MarkdownView
                content={detail.body_md}
                onOpenPaper={onOpenPaper}
                onOpenConcept={onOpenConcept}
              />
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
