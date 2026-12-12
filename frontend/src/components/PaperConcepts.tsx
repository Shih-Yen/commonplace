import React, { useEffect, useRef, useState } from 'react'
import { Plus, X } from 'lucide-react'
import { api } from '../api'
import { PaperConcept, PaperConceptOption } from '../types'
import { apiErrorText } from './CollectionManager'

interface Props {
  paperSlug: string
  concepts: PaperConcept[]
  onOpenConcept: (slug: string) => void
  /** Called with the paper's concepts after an add or a remove. */
  onChange: (concepts: PaperConcept[]) => void
}

type Row = { kind: 'concept'; option: PaperConceptOption } | { kind: 'create'; name: string }

const reasonFor = (c: PaperConcept) =>
  c.contribution_note?.trim() || (c.source === 'user' ? 'Added by you' : 'Added by an agent')

/**
 * The paper's concepts: chips that open the concept, × to remove one from this paper (agents will
 * not add it back), and + to add one: suggestions from similar papers, a search of the concept
 * bank as you type, and "Create concept" last (docs/plans/paper-concepts.md).
 */
export const PaperConcepts: React.FC<Props> = ({ paperSlug, concepts, onOpenConcept, onChange }) => {
  const [adding, setAdding] = useState(false)
  const [query, setQuery] = useState('')
  const [options, setOptions] = useState<PaperConceptOption[]>([])
  const [createName, setCreateName] = useState<string | null>(null)
  const [alreadyLinked, setAlreadyLinked] = useState<string | null>(null)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  const [active, setActive] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    setAdding(false)
    setQuery('')
    setError(null)
  }, [paperSlug])

  // Suggestions when the field is empty, bank matches while typing (debounced).
  useEffect(() => {
    if (!adding) return
    const q = query.trim()
    let cancelled = false
    const timer = setTimeout(
      async () => {
        try {
          const res = await api.paperConceptOptions(paperSlug, q)
          if (cancelled) return
          setOptions(res.options || [])
          setCreateName(res.create)
          setAlreadyLinked(res.already_linked)
          setLoadedFor(q)
          setActive(0)
        } catch (e) {
          if (!cancelled) setError(apiErrorText(e))
        }
      },
      q ? 150 : 0,
    )
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [adding, query, paperSlug, concepts])

  const rows: Row[] = [
    ...options.map((option) => ({ kind: 'concept' as const, option })),
    ...(createName ? [{ kind: 'create' as const, name: createName }] : []),
  ]
  const stale = loadedFor !== query.trim()

  const close = () => {
    setAdding(false)
    setQuery('')
    setOptions([])
    setCreateName(null)
    setAlreadyLinked(null)
    setLoadedFor(null)
  }

  const pick = async (row: Row) => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const res = await api.addPaperConcept(
        paperSlug,
        row.kind === 'concept' ? { concept_slug: row.option.slug } : { name: row.name },
      )
      onChange(res.concepts)
      close()
    } catch (e) {
      setError(apiErrorText(e))
    } finally {
      setBusy(false)
    }
  }

  const remove = async (c: PaperConcept) => {
    setError(null)
    try {
      const res = await api.removePaperConcept(paperSlug, c.slug)
      onChange(res.concepts)
    } catch (e) {
      setError(apiErrorText(e))
    }
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      close()
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(a + 1, Math.max(rows.length - 1, 0)))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(a - 1, 0))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (!stale && rows[active]) pick(rows[active])
    }
  }

  const emptyText = alreadyLinked
    ? `“${alreadyLinked}” is already on this paper.`
    : query.trim()
      ? 'No matching concept.'
      : 'No suggestions for this paper yet. Type to search your concepts.'

  return (
    <div>
      <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500 mb-2">
        Concepts ({concepts.length})
      </h2>
      <div className="flex flex-wrap gap-2 items-center">
        {concepts.length === 0 && !adding && <span className="text-xs text-stone-400">No concepts yet</span>}
        {concepts.map((c) => (
          <span
            key={c.slug}
            className="group inline-flex items-center rounded-lg bg-emerald-50 border border-emerald-200/80 text-emerald-800 text-xs"
          >
            <button
              onClick={() => onOpenConcept(c.slug)}
              title={reasonFor(c)}
              className="pl-2.5 pr-1.5 py-1 rounded-l-lg hover:bg-emerald-100 flex items-center gap-1.5"
            >
              <span className="font-medium">{c.canonical_name}</span>
              <span className="text-emerald-600 text-[11px]">({c.paper_count})</span>
            </button>
            <button
              onClick={() => remove(c)}
              title="Remove from this paper"
              aria-label={`Remove ${c.canonical_name} from this paper`}
              className="pr-1.5 pl-0.5 py-1 rounded-r-lg text-emerald-500 hover:text-rose-600 opacity-0 group-hover:opacity-100 focus:opacity-100"
            >
              <X size={12} />
            </button>
          </span>
        ))}

        {!adding ? (
          <button
            onClick={() => {
              setAdding(true)
              setError(null)
            }}
            title="Add a concept to this paper"
            className="text-xs px-2 py-1 rounded-lg border border-dashed border-stone-300 text-stone-500 hover:text-stone-800 hover:border-stone-400 inline-flex items-center gap-1"
          >
            <Plus size={12} /> Add
          </button>
        ) : (
          <div
            ref={boxRef}
            className="relative"
            onBlur={(e) => {
              if (!boxRef.current?.contains(e.relatedTarget as Node | null)) close()
            }}
          >
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Search or name a concept"
              aria-label="Add a concept to this paper"
              role="combobox"
              aria-expanded="true"
              aria-controls="paper-concept-options"
              aria-activedescendant={rows[active] ? `paper-concept-option-${active}` : undefined}
              maxLength={120}
              disabled={busy}
              className="text-xs w-64 px-2 py-1 rounded-lg border border-stone-300 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-300"
            />
            <ul
              id="paper-concept-options"
              role="listbox"
              className="absolute left-0 top-full mt-1 z-20 w-80 max-h-72 overflow-y-auto rounded-lg border border-stone-200 bg-white shadow-lg py-1"
            >
              {loadedFor === null ? (
                <li className="px-3 py-2 text-xs text-stone-400">Loading…</li>
              ) : rows.length === 0 ? (
                <li className="px-3 py-2 text-xs text-stone-500">{emptyText}</li>
              ) : (
                <>
                  {!query.trim() && (
                    <li className="px-3 pt-1 pb-1.5 text-[11px] uppercase tracking-wider text-stone-400">
                      Suggested
                    </li>
                  )}
                  {rows.map((row, i) => (
                    <li
                      key={row.kind === 'concept' ? row.option.slug : `create:${row.name}`}
                      id={`paper-concept-option-${i}`}
                      role="option"
                      aria-selected={i === active}
                      tabIndex={-1}
                      onMouseDown={(e) => e.preventDefault()}
                      onMouseEnter={() => setActive(i)}
                      onClick={() => pick(row)}
                      className={`px-3 py-1.5 text-xs cursor-pointer ${i === active ? 'bg-emerald-50' : ''} ${
                        row.kind === 'create' ? 'border-t border-stone-100 mt-1 pt-2' : ''
                      }`}
                    >
                      {row.kind === 'concept' ? (
                        <>
                          <div className="font-medium text-stone-800">{row.option.canonical_name}</div>
                          <div className="text-[11px] text-stone-400">
                            {row.option.paper_count} {row.option.paper_count === 1 ? 'paper' : 'papers'}
                            {row.option.why ? ` · ${row.option.why}` : ''}
                          </div>
                        </>
                      ) : (
                        <span className="text-stone-700 inline-flex items-center gap-1">
                          <Plus size={12} /> Create concept “{row.name}”
                        </span>
                      )}
                    </li>
                  ))}
                </>
              )}
            </ul>
          </div>
        )}
      </div>
      {error && <p className="text-xs text-rose-600 mt-1.5">{error}</p>}
    </div>
  )
}
