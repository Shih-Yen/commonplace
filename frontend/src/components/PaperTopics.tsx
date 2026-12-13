import React, { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { api } from '../api'
import { PaperLabels, TagChip } from '../types'
import { AddPicker, LabelRow, PickerItem } from './AddPicker'
import { apiErrorText } from './CollectionManager'

export interface TopicChoice {
  slug: string
  name: string
  description?: string
  paper_count?: number
}

interface Props {
  paperSlug: string
  topics: TagChip[]
  plans: TagChip[]
  /** Active topics and plans, for the add box. */
  allTopics: TopicChoice[]
  allPlans: TopicChoice[]
  /** Open Search & Library filtered to a topic or plan. */
  onOpenTopic: (slug: string) => void
  onOpenPlan: (slug: string) => void
  onChange: (labels: PaperLabels) => void
}

type Target = { kind: 'topic' | 'plan'; slug: string; name: string }

const matches = (t: TopicChoice, q: string) =>
  !q || `${t.name} ${t.description || ''}`.toLowerCase().includes(q.toLowerCase())

const count = (n?: number) => (n === undefined ? '' : `${n} ${n === 1 ? 'paper' : 'papers'}`)

/** "Remove … from this paper?" under a chip. Esc, Cancel or clicking elsewhere keeps it. */
const ConfirmRemove: React.FC<{ target: Target; onConfirm: () => void; onCancel: () => void }> = ({
  target,
  onConfirm,
  onCancel,
}) => {
  const ref = useRef<HTMLDivElement>(null)
  return (
    <div
      ref={ref}
      role="alertdialog"
      aria-label={`Remove ${target.name} from this paper?`}
      onBlur={(e) => {
        if (!ref.current?.contains(e.relatedTarget as Node | null)) onCancel()
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          e.stopPropagation()
          onCancel()
        }
      }}
      className="absolute left-0 top-full mt-1 z-30 w-64 rounded-lg border border-stone-200 bg-white shadow-lg p-2.5 text-xs font-normal text-stone-700 whitespace-normal"
    >
      <p>
        Remove {target.kind === 'plan' ? 'the plan' : 'the topic'} <b>{target.name}</b> from this paper? Agents
        won’t add it back to this paper.
      </p>
      <div className="mt-2 flex justify-end gap-1.5">
        <button autoFocus onClick={onCancel} className="px-2 py-0.5 rounded border border-stone-200 hover:bg-stone-50">
          Cancel
        </button>
        <button onClick={onConfirm} className="px-2 py-0.5 rounded bg-rose-600 text-white hover:bg-rose-700">
          Remove
        </button>
      </div>
    </div>
  )
}

/**
 * The paper's topics and plans: a chip opens Search & Library filtered to it, × removes it after a
 * confirmation (agents will not add it back), + adds an active topic or plan.
 */
export const PaperTopics: React.FC<Props> = ({
  paperSlug,
  topics,
  plans,
  allTopics,
  allPlans,
  onOpenTopic,
  onOpenPlan,
  onChange,
}) => {
  const [confirming, setConfirming] = useState<Target | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setConfirming(null)
    setError(null)
  }, [paperSlug])

  const remove = async (t: Target) => {
    setConfirming(null)
    setError(null)
    try {
      onChange(
        t.kind === 'topic'
          ? await api.removePaperTopic(paperSlug, t.slug)
          : await api.removePaperPlan(paperSlug, t.slug),
      )
    } catch (e) {
      setError(apiErrorText(e))
    }
  }

  const load = async (q: string) => {
    const onTopics = new Set(topics.map((t) => t.slug))
    const onPlans = new Set(plans.map((p) => p.slug))
    const items: PickerItem[] = [
      ...allTopics
        .filter((t) => !onTopics.has(t.slug) && matches(t, q))
        .map((t) => ({ key: `topic:${t.slug}`, label: t.name, meta: count(t.paper_count), description: t.description })),
      ...allPlans
        .filter((p) => !onPlans.has(p.slug) && matches(p, q))
        .map((p) => ({
          key: `plan:${p.slug}`,
          label: p.name,
          meta: ['Plan', count(p.paper_count)].filter(Boolean).join(' · '),
          description: p.description,
        })),
    ]
    return {
      items,
      emptyText: q
        ? 'No matching topic or plan. New topics are made in Topics & Plans.'
        : 'This paper already has every active topic and plan.',
    }
  }

  const chip = (t: TagChip, kind: 'topic' | 'plan') => {
    const target: Target = { kind, slug: t.slug, name: t.name }
    const open = confirming?.kind === kind && confirming.slug === t.slug
    const isTopic = kind === 'topic'
    return (
      <span
        key={`${kind}:${t.slug}`}
        className={`group relative inline-flex items-center rounded-full text-xs ${
          isTopic ? 'font-medium text-white' : 'border border-indigo-200 bg-indigo-50/70 text-indigo-700'
        }`}
        style={isTopic ? { backgroundColor: t.color || '#4f46e5' } : undefined}
      >
        <button
          onClick={() => (isTopic ? onOpenTopic(t.slug) : onOpenPlan(t.slug))}
          title={`${t.description ? `${t.description}\n\n` : ''}Click to see the papers ${
            isTopic ? 'in this topic' : 'linked to this plan'
          }.`}
          className="pl-2.5 pr-1 py-0.5 rounded-l-full hover:underline underline-offset-2"
        >
          {isTopic ? t.name : `Plan: ${t.name}`}
        </button>
        <button
          // While the question is open, keep focus in it so this click closes it instead of reopening.
          onMouseDown={(e) => open && e.preventDefault()}
          onClick={() => setConfirming(open ? null : target)}
          title="Remove from this paper"
          aria-label={`Remove ${t.name} from this paper`}
          className={`pr-1.5 pl-0.5 py-0.5 rounded-r-full ${
            isTopic ? 'text-white/80 hover:text-white' : 'text-indigo-400 hover:text-rose-600'
          } ${open ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus:opacity-100'}`}
        >
          <X size={12} />
        </button>
        {open && <ConfirmRemove target={target} onConfirm={() => remove(target)} onCancel={() => setConfirming(null)} />}
      </span>
    )
  }

  return (
    <LabelRow label="Topics">
      {topics.length === 0 && plans.length === 0 && <span className="text-xs text-stone-400">No topics yet</span>}
      {topics.map((t) => chip(t, 'topic'))}
      {plans.map((p) => chip(p, 'plan'))}
      <AddPicker
        title="Add a topic or plan to this paper"
        placeholder="Search topics and plans"
        listId={`paper-topic-options-${paperSlug}`}
        load={load}
        reloadKey={`${paperSlug}:${topics.map((t) => t.slug).join(',')}:${plans.map((p) => p.slug).join(',')}`}
        onPick={async (pick) => {
          if (!('item' in pick)) return
          const cut = pick.item.key.indexOf(':')
          const [kind, slug] = [pick.item.key.slice(0, cut), pick.item.key.slice(cut + 1)]
          onChange(kind === 'topic' ? await api.addPaperTopic(paperSlug, slug) : await api.addPaperPlan(paperSlug, slug))
        }}
      />
      {error && <span className="text-xs text-rose-600">{error}</span>}
    </LabelRow>
  )
}
