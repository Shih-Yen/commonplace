import React, { useState } from 'react'
import { Plus, X } from 'lucide-react'

export type AdvOp = 'and' | 'or' | 'not'
export interface AdvRow {
  op: AdvOp
  field: string
  value: string
}

// Keep in step with backend/db/advanced_search.py::FIELD_LABELS.
export const ADV_FIELDS: { id: string; label: string; placeholder: string }[] = [
  { id: 'any', label: 'Any field', placeholder: 'words anywhere: title, abstract, notes, highlights…' },
  { id: 'title', label: 'Title', placeholder: 'e.g. foundation model' },
  { id: 'author', label: 'Author', placeholder: 'e.g. Mahmood' },
  { id: 'affiliation', label: 'Affiliation', placeholder: 'e.g. Brigham' },
  { id: 'venue', label: 'Venue', placeholder: 'e.g. Nature Medicine' },
  { id: 'year', label: 'Year', placeholder: '2021 · 2019-2023 · >=2020 · <2015' },
  { id: 'abstract', label: 'Abstract', placeholder: 'e.g. "multiple instance learning"' },
  { id: 'deep_read', label: 'Deep-read notes', placeholder: 'summary, claims, limitations, takeaway, lemma' },
  { id: 'notes', label: 'Notes & highlights', placeholder: 'your notes and PDF highlights' },
  { id: 'dataset', label: 'Dataset', placeholder: 'e.g. TCGA' },
  { id: 'identifier', label: 'DOI / arXiv / PMID', placeholder: 'e.g. 10.1038/s41591 or 2401.01234' },
]
export const ADV_MAX_ROWS = 12

const fieldLabel = (id: string) => ADV_FIELDS.find((f) => f.id === id)?.label || id

export const parseAdv = (raw: unknown): AdvRow[] => {
  if (!raw) return []
  try {
    const rows = typeof raw === 'string' ? JSON.parse(raw) : raw
    return Array.isArray(rows)
      ? rows
          .filter((r) => r && typeof r === 'object')
          .map((r: any) => ({ op: (r.op || 'and') as AdvOp, field: r.field || 'any', value: String(r.value || '') }))
      : []
  } catch {
    return []
  }
}

/** "Author: mahmood AND Year: 2020-2024" */
export const describeAdv = (rows: AdvRow[]) =>
  rows
    .filter((r) => r.value.trim())
    .map((r, i) => {
      const text = `${fieldLabel(r.field)}: ${r.value.trim()}`
      if (i === 0) return r.op === 'not' ? `NOT ${text}` : text
      return `${r.op.toUpperCase()} ${text}`
    })
    .join(' ')

interface Props {
  initial: AdvRow[]
  onApply: (rows: AdvRow[]) => void
  onClose: () => void
}

const blankRow = (op: AdvOp = 'and'): AdvRow => ({ op, field: 'any', value: '' })

/** Fielded (EndNote-style) search rows; rows combine left to right. */
export const AdvancedSearchPanel: React.FC<Props> = ({ initial, onApply, onClose }) => {
  const [rows, setRows] = useState<AdvRow[]>(() =>
    initial.length ? initial : [{ ...blankRow(), field: 'author' }, { ...blankRow(), field: 'year' }],
  )

  const update = (i: number, patch: Partial<AdvRow>) =>
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  const remove = (i: number) =>
    setRows((prev) => {
      const next = prev.filter((_, j) => j !== i)
      if (next.length && i === 0 && next[0].op === 'or') next[0] = { ...next[0], op: 'and' }
      return next.length ? next : [blankRow()]
    })

  const apply = () => onApply(rows.filter((r) => r.value.trim()).map((r) => ({ ...r, value: r.value.trim() })))

  return (
    <div className="bg-white border border-stone-200 rounded-xl p-3 shadow-sm space-y-2 text-xs">
      <div className="flex items-center justify-between">
        <div className="font-semibold text-stone-700">Advanced search</div>
        <button onClick={onClose} className="text-stone-400 hover:text-stone-700" aria-label="Close advanced search">
          <X className="w-4 h-4" />
        </button>
      </div>
      {rows.map((r, i) => {
        const field = ADV_FIELDS.find((f) => f.id === r.field) || ADV_FIELDS[0]
        return (
          <div key={i} className="flex items-center gap-1.5">
            <select
              value={r.op}
              onChange={(e) => update(i, { op: e.target.value as AdvOp })}
              aria-label={`Row ${i + 1} operator`}
              className="w-20 border border-stone-200 rounded-md px-1.5 py-1 bg-stone-50 text-stone-700"
            >
              {i === 0 ? (
                <>
                  <option value="and">Where</option>
                  <option value="not">Not</option>
                </>
              ) : (
                <>
                  <option value="and">AND</option>
                  <option value="or">OR</option>
                  <option value="not">NOT</option>
                </>
              )}
            </select>
            <select
              value={r.field}
              onChange={(e) => update(i, { field: e.target.value })}
              aria-label={`Row ${i + 1} field`}
              className="w-40 border border-stone-200 rounded-md px-1.5 py-1 bg-stone-50 text-stone-700"
            >
              {ADV_FIELDS.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.label}
                </option>
              ))}
            </select>
            <input
              value={r.value}
              onChange={(e) => update(i, { value: e.target.value })}
              onKeyDown={(e) => {
                if (e.key === 'Enter') apply()
              }}
              placeholder={field.placeholder}
              aria-label={`Row ${i + 1} value`}
              maxLength={200}
              className="flex-1 min-w-0 border border-stone-200 rounded-md px-2 py-1 text-stone-800"
            />
            <button
              onClick={() => remove(i)}
              aria-label={`Remove row ${i + 1}`}
              className="p-1 text-stone-400 hover:text-stone-700"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )
      })}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <button
          onClick={() => setRows((prev) => [...prev, blankRow()])}
          disabled={rows.length >= ADV_MAX_ROWS}
          className="inline-flex items-center gap-1 text-indigo-600 hover:text-indigo-800 disabled:opacity-40"
        >
          <Plus className="w-3.5 h-3.5" /> Add row
        </button>
        <div className="text-[11px] text-stone-400 flex-1 min-w-[200px]">
          All words must appear; "quote a phrase". Rows combine top to bottom, and the sidebar filters still apply.
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => {
              setRows([blankRow()])
              onApply([])
            }}
            className="px-2.5 py-1 rounded-md border border-stone-200 text-stone-600 hover:bg-stone-50"
          >
            Clear
          </button>
          <button onClick={apply} className="px-3 py-1 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium">
            Search
          </button>
        </div>
      </div>
    </div>
  )
}
