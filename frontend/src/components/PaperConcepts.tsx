import React from 'react'
import { X } from 'lucide-react'
import { api } from '../api'
import { PaperConcept, PaperConceptOption } from '../types'
import { AddPicker, LabelRow, PickerItem } from './AddPicker'
import { apiErrorText } from './CollectionManager'

interface Props {
  paperSlug: string
  concepts: PaperConcept[]
  onOpenConcept: (slug: string) => void
  /** Called with the paper's concepts after an add or a remove. */
  onChange: (concepts: PaperConcept[]) => void
}

// Hover text of a chip: why this paper has the concept, then what the concept is.
const tooltipFor = (c: PaperConcept) => {
  const note = c.contribution_note?.trim()
  const why = note ? `This paper: ${note}` : c.source === 'user' ? 'Added by you' : 'Added by an agent'
  return c.description ? `${why}\n\n${c.description}` : why
}

const toItem = (o: PaperConceptOption): PickerItem => ({
  key: o.slug,
  label: o.canonical_name,
  meta: `${o.paper_count} ${o.paper_count === 1 ? 'paper' : 'papers'}${o.why ? ` · ${o.why}` : ''}`,
  description: o.description,
})

/**
 * The paper's concepts: chips that open the concept, × to remove one from this paper (agents will
 * not add it back), and + to add one: suggestions from similar papers, then as you type "Create
 * concept" first (Enter picks it) and the matching concepts below it (docs/plans/paper-concepts.md).
 */
export const PaperConcepts: React.FC<Props> = ({ paperSlug, concepts, onOpenConcept, onChange }) => {
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => setError(null), [paperSlug])

  const load = async (q: string) => {
    const res = await api.paperConceptOptions(paperSlug, q)
    return {
      items: (res.options || []).map(toItem),
      create: res.create,
      header: q ? undefined : 'Suggested',
      // Why an exact name has no "Create" row, shown even when similar concepts are listed.
      notice: res.already_linked
        ? `“${res.already_linked}” is already on this paper.`
        : res.hidden
          ? `“${res.hidden}” is hidden. Show it again from its concept page to add it.`
          : undefined,
      emptyText: q ? 'No matching concept.' : 'No suggestions for this paper yet. Type to search your concepts.',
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

  return (
    <LabelRow label={`Concepts (${concepts.length})`}>
      {concepts.length === 0 && <span className="text-xs text-stone-400">No concepts yet</span>}
      {concepts.map((c) => (
        <span
          key={c.slug}
          className="group inline-flex items-center rounded-lg bg-emerald-50 border border-emerald-200/80 text-emerald-800 text-xs"
        >
          <button
            onClick={() => onOpenConcept(c.slug)}
            title={tooltipFor(c)}
            className="pl-2.5 pr-1.5 py-0.5 rounded-l-lg hover:bg-emerald-100 flex items-center gap-1.5"
          >
            <span className="font-medium">{c.canonical_name}</span>
            <span className="text-emerald-600 text-[11px]">({c.paper_count})</span>
          </button>
          <button
            onClick={() => remove(c)}
            title="Remove from this paper"
            aria-label={`Remove ${c.canonical_name} from this paper`}
            className="pr-1.5 pl-0.5 py-0.5 rounded-r-lg text-emerald-500 hover:text-rose-600 opacity-0 group-hover:opacity-100 focus:opacity-100"
          >
            <X size={12} />
          </button>
        </span>
      ))}
      <AddPicker
        title="Add a concept to this paper"
        placeholder="Search or name a concept"
        listId={`paper-concept-options-${paperSlug}`}
        load={load}
        reloadKey={`${paperSlug}:${concepts.map((c) => c.slug).join(',')}`}
        createLabel={(name) => `Create concept “${name}”`}
        createHint="A new concept with this name only; the daily deep-read run writes its description."
        createFirst
        onPick={async (pick) => {
          const res = await api.addPaperConcept(
            paperSlug,
            'item' in pick ? { concept_slug: pick.item.key } : { name: pick.create },
          )
          onChange(res.concepts)
        }}
      />
      {error && <span className="text-xs text-rose-600">{error}</span>}
    </LabelRow>
  )
}
