import React, { useState } from 'react'
import { Eye, EyeOff, Plus, Trash2 } from 'lucide-react'
import { api } from '../api'

export interface CollectionFacet {
  slug: string
  name: string
  color: string
  paper_count?: number
  /** Hidden from the paper page's Collections row (unless the paper is in it). */
  is_hidden?: number | boolean
}

export const COLLECTION_COLORS = [
  '#10b981',
  '#f59e0b',
  '#3b82f6',
  '#ef4444',
  '#8b5cf6',
  '#ec4899',
  '#14b8a6',
  '#f97316',
  '#64748b',
  '#84cc16',
]

// The first palette color no collection uses yet (so a new one is easy to tell apart).
export const nextCollectionColor = (collections: { color: string }[]) => {
  const used = new Set(collections.map((c) => (c.color || '').toLowerCase()))
  return COLLECTION_COLORS.find((c) => !used.has(c)) || COLLECTION_COLORS[collections.length % COLLECTION_COLORS.length]
}

// The server answers errors as {"detail": "..."}; show just the sentence.
export const apiErrorText = (e: unknown) => {
  const raw = e instanceof Error ? e.message : String(e)
  try {
    const parsed = JSON.parse(raw)
    if (typeof parsed?.detail === 'string') return parsed.detail
  } catch {
    /* not JSON */
  }
  return raw
}

interface Props {
  collections: CollectionFacet[]
  onChanged: () => void
  onDeleted?: (slug: string) => void
}

/** Create, rename, recolor, hide and delete collections (Search & Library sidebar, paper page). */
export const CollectionManager: React.FC<Props> = ({ collections, onChanged, onDeleted }) => {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [paletteFor, setPaletteFor] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [newColor, setNewColor] = useState<string | null>(null)
  // Remount the name inputs after a failed rename so they show the saved name again.
  const [inputsKey, setInputsKey] = useState(0)

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      onChanged()
      return true
    } catch (e) {
      setError(apiErrorText(e))
      setInputsKey((k) => k + 1)
      return false
    } finally {
      setBusy(false)
    }
  }

  const rename = (c: CollectionFacet, value: string) => {
    const name = value.trim()
    if (!name || name === c.name) {
      if (!name) setInputsKey((k) => k + 1)
      return
    }
    run(() => api.updateCollection(c.slug, { name }))
  }

  const recolor = (c: CollectionFacet, color: string) => {
    setPaletteFor(null)
    if (color !== c.color) run(() => api.updateCollection(c.slug, { color }))
  }

  const toggleHidden = (c: CollectionFacet) => run(() => api.updateCollection(c.slug, { is_hidden: !c.is_hidden }))

  const remove = (c: CollectionFacet) => {
    const n = c.paper_count || 0
    const ok = window.confirm(
      `Delete the collection "${c.name}"?\n\n` +
        (n === 1 ? 'Its paper stays in your library; it just leaves this collection.\n\n' : '') +
        (n > 1 ? `Its ${n} papers stay in your library; they just leave this collection.\n\n` : '') +
        'This cannot be undone.',
    )
    if (!ok) return
    run(async () => {
      await api.deleteCollection(c.slug)
      onDeleted?.(c.slug)
    })
  }

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    const name = newName.trim()
    if (!name) return
    const color = newColor || nextCollectionColor(collections)
    if (await run(() => api.createCollection({ name, color }))) {
      setNewName('')
      setNewColor(null)
    }
  }

  const swatchRow = (current: string, pick: (color: string) => void) => (
    <div className="flex flex-wrap gap-1 pl-6 py-0.5">
      {COLLECTION_COLORS.map((color) => (
        <button
          key={color}
          type="button"
          onClick={() => pick(color)}
          title={color}
          aria-label={`Use color ${color}`}
          className={`w-4 h-4 rounded-full border ${
            color === current.toLowerCase() ? 'border-stone-800 ring-1 ring-stone-800' : 'border-white'
          }`}
          style={{ backgroundColor: color }}
        />
      ))}
    </div>
  )

  const draftColor = newColor || nextCollectionColor(collections)

  return (
    <div className="rounded-md border border-stone-200 bg-stone-50/70 p-2 space-y-1.5" key={inputsKey}>
      {collections.length === 0 && <div className="text-stone-400 text-[11px]">No collections yet.</div>}
      {collections.map((c) => (
        <div key={c.slug}>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setPaletteFor(paletteFor === c.slug ? null : c.slug)}
              title="Change color"
              aria-label={`Change color of ${c.name}`}
              className="w-4 h-4 rounded-full shrink-0 border border-white shadow-sm"
              style={{ backgroundColor: c.color }}
            />
            <input
              defaultValue={c.name}
              aria-label={`Rename ${c.name}`}
              maxLength={80}
              disabled={busy}
              onBlur={(e) => rename(c, e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
                if (e.key === 'Escape') {
                  ;(e.target as HTMLInputElement).value = c.name
                  ;(e.target as HTMLInputElement).blur()
                }
              }}
              className={`min-w-0 flex-1 border border-transparent hover:border-stone-200 focus:border-stone-300 rounded px-1 py-0.5 bg-transparent focus:bg-white ${c.is_hidden ? 'text-stone-400' : 'text-stone-700'}`}
            />
            <button
              type="button"
              onClick={() => toggleHidden(c)}
              disabled={busy}
              title={
                c.is_hidden
                  ? 'Hidden from paper pages (shown on papers already in it). Click to show it again.'
                  : 'Shown on every paper page. Click to hide it there (it stays in Search & Library).'
              }
              aria-label={c.is_hidden ? `Show ${c.name} on paper pages` : `Hide ${c.name} from paper pages`}
              aria-pressed={!!c.is_hidden}
              className={`p-0.5 disabled:opacity-40 ${c.is_hidden ? 'text-stone-300 hover:text-stone-600' : 'text-stone-400 hover:text-stone-700'}`}
            >
              {c.is_hidden ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => remove(c)}
              disabled={busy}
              title="Delete this collection (its papers stay in your library)"
              aria-label={`Delete ${c.name}`}
              className="p-0.5 text-stone-400 hover:text-red-600 disabled:opacity-40"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
          {paletteFor === c.slug && swatchRow(c.color, (color) => recolor(c, color))}
        </div>
      ))}

      <form onSubmit={create} className="pt-1 border-t border-stone-200/70">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setPaletteFor(paletteFor === '__new__' ? null : '__new__')}
            title="Pick a color"
            aria-label="Pick a color for the new collection"
            className="w-4 h-4 rounded-full shrink-0 border border-white shadow-sm"
            style={{ backgroundColor: draftColor }}
          />
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="New collection…"
            aria-label="New collection name"
            maxLength={80}
            className="min-w-0 flex-1 border border-stone-200 rounded px-1 py-0.5 bg-white text-stone-700"
          />
          <button
            type="submit"
            disabled={busy || !newName.trim()}
            title="Add this collection"
            aria-label="Add collection"
            className="p-0.5 text-emerald-700 hover:text-emerald-900 disabled:opacity-30"
          >
            <Plus className="w-4 h-4" />
          </button>
        </div>
        {paletteFor === '__new__' &&
          swatchRow(draftColor, (color) => {
            setNewColor(color)
            setPaletteFor(null)
          })}
      </form>
      {error && <div className="text-red-600 text-[11px]">{error}</div>}
    </div>
  )
}
