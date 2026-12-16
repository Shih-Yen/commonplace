import React, { useEffect, useRef, useState } from 'react'
import { Plus } from 'lucide-react'
import { apiErrorText } from './CollectionManager'

/** One labelled row of the paper page (Topics, Collections, Concepts): label left, chips right. */
export const LabelRow: React.FC<{ label: React.ReactNode; children: React.ReactNode }> = ({ label, children }) => (
  <div className="flex items-start gap-3">
    <div className="w-28 shrink-0 pt-1 text-[11px] font-semibold uppercase tracking-wider text-stone-500">{label}</div>
    <div className="flex-1 min-w-0 flex flex-wrap items-center gap-1.5">{children}</div>
  </div>
)

export interface PickerItem {
  key: string
  label: string
  /** Second line, e.g. "25 papers · alias: CBM". */
  meta?: string
  /** Shown under the list while the item is highlighted (mouse or arrow keys). */
  description?: string
}

export interface PickerList {
  items: PickerItem[]
  /** Offer "Create …" for this text (the last row, or the first with `createFirst`). */
  create?: string | null
  /** A small heading above the items, e.g. "Suggested". */
  header?: string
  /** What to say when there is nothing to list. */
  emptyText?: string
  /** A note above the list, e.g. why the typed name has no "Create" row; replaces emptyText. */
  notice?: string
}

interface Props {
  /** Tooltip of the "+ Add" button. */
  title: string
  placeholder: string
  listId: string
  /** Fetch or filter the list for the typed text ('' = nothing typed). */
  load: (q: string) => Promise<PickerList>
  /** Re-run load when any of these change (e.g. the paper's current links). */
  reloadKey?: unknown
  createLabel?: (name: string) => string
  createHint?: string
  /** List "Create …" first, highlighted, so Enter creates; the matches follow. */
  createFirst?: boolean
  /** Throw to show an error; the box closes after a pick that succeeds. */
  onPick: (pick: { item: PickerItem } | { create: string }) => Promise<void>
  /** Keep the "+ Add" button closed while something else is busy. */
  disabled?: boolean
}

type Row = { kind: 'item'; item: PickerItem } | { kind: 'create'; name: string }

/**
 * "+ Add" that opens a search box with a list: arrow keys or the mouse highlight a row (its
 * description shows under the list), Enter or a click picks it, Esc or leaving the box closes it.
 */
export const AddPicker: React.FC<Props> = ({
  title,
  placeholder,
  listId,
  load,
  reloadKey,
  createLabel = (name) => `Create “${name}”`,
  createHint,
  createFirst = false,
  onPick,
  disabled,
}) => {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [list, setList] = useState<PickerList | null>(null)
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  const [active, setActive] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => {
    if (!open) return
    const q = query.trim()
    let cancelled = false
    const timer = setTimeout(
      async () => {
        try {
          const res = await loadRef.current(q)
          if (cancelled) return
          setList(res)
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
  }, [open, query, reloadKey])

  const itemRows: Row[] = (list?.items || []).map((item) => ({ kind: 'item' as const, item }))
  const createRows: Row[] = list?.create ? [{ kind: 'create' as const, name: list.create }] : []
  const rows: Row[] = createFirst ? [...createRows, ...itemRows] : [...itemRows, ...createRows]
  const firstItem = rows.findIndex((r) => r.kind === 'item')
  const stale = loadedFor !== query.trim()
  const current = rows[active]

  const close = () => {
    setOpen(false)
    setQuery('')
    setList(null)
    setLoadedFor(null)
  }

  const pick = async (row: Row) => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await onPick(row.kind === 'item' ? { item: row.item } : { create: row.name })
      close()
    } catch (e) {
      setError(apiErrorText(e))
    } finally {
      setBusy(false)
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
      if (!stale && current) pick(current)
    }
  }

  if (!open) {
    return (
      <>
        <button
          onClick={() => {
            setOpen(true)
            setError(null)
          }}
          disabled={disabled}
          title={title}
          className="text-xs px-2 py-0.5 rounded-lg border border-dashed border-stone-300 text-stone-500 hover:text-stone-800 hover:border-stone-400 inline-flex items-center gap-1 disabled:opacity-40"
        >
          <Plus size={12} /> Add
        </button>
        {error && <span className="text-xs text-rose-600">{error}</span>}
      </>
    )
  }

  const description =
    current?.kind === 'item'
      ? current.item.description?.trim() || 'No description yet.'
      : current?.kind === 'create'
        ? createHint
        : undefined

  return (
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
        placeholder={placeholder}
        aria-label={title}
        role="combobox"
        aria-expanded="true"
        aria-controls={listId}
        aria-activedescendant={current ? `${listId}-${active}` : undefined}
        maxLength={120}
        disabled={busy}
        className="text-xs w-72 px-2 py-1 rounded-lg border border-stone-300 bg-white focus:outline-none focus:ring-2 focus:ring-indigo-200"
      />
      <div className="absolute left-0 top-full mt-1 z-30 w-72 rounded-lg border border-stone-200 bg-white shadow-lg">
        <ul id={listId} role="listbox" className="max-h-64 overflow-y-auto py-1">
          {loadedFor !== null && list?.notice && (
            <li className="px-3 py-2 text-xs text-stone-600 bg-stone-50 border-b border-stone-100">{list.notice}</li>
          )}
          {loadedFor === null ? (
            <li className="px-3 py-2 text-xs text-stone-400">Loading…</li>
          ) : rows.length === 0 ? (
            list?.notice ? null : (
              <li className="px-3 py-2 text-xs text-stone-500">{list?.emptyText || 'Nothing to add.'}</li>
            )
          ) : (
            <>
              {rows.map((row, i) => (
                <React.Fragment key={row.kind === 'item' ? row.item.key : `create:${row.name}`}>
                  {i === firstItem && list?.header && (
                    <li className="px-3 pt-1 pb-1.5 text-[11px] uppercase tracking-wider text-stone-400">{list.header}</li>
                  )}
                  <li
                    id={`${listId}-${i}`}
                    role="option"
                    aria-selected={i === active}
                    tabIndex={-1}
                    onMouseDown={(e) => e.preventDefault()}
                    onMouseEnter={() => setActive(i)}
                    onClick={() => pick(row)}
                    className={`px-3 py-1.5 text-xs cursor-pointer ${i === active ? 'bg-indigo-50' : ''} ${
                      row.kind !== 'create'
                        ? ''
                        : !createFirst
                          ? 'border-t border-stone-100 mt-1 pt-2'
                          : rows.length > 1
                            ? 'border-b border-stone-100 mb-1 pb-2'
                            : ''
                    }`}
                  >
                    {row.kind === 'item' ? (
                      <>
                        <div className="font-medium text-stone-800">{row.item.label}</div>
                        {row.item.meta && <div className="text-[11px] text-stone-400">{row.item.meta}</div>}
                      </>
                    ) : (
                      <span className="text-stone-700 inline-flex items-center gap-1">
                        <Plus size={12} /> {createLabel(row.name)}
                      </span>
                    )}
                  </li>
                </React.Fragment>
              ))}
            </>
          )}
        </ul>
        {description && !stale && (
          <div className="border-t border-stone-100 bg-stone-50/70 px-3 py-2 text-[11px] leading-snug text-stone-600 max-h-32 overflow-y-auto rounded-b-lg">
            {description}
          </div>
        )}
      </div>
      {error && <p className="text-xs text-rose-600 mt-1">{error}</p>}
    </div>
  )
}
