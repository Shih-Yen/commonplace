import React, { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Globe,
  Loader2,
  NotebookPen,
  Pin,
  PinOff,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../../api'
import { AskExchange, AskHistory, AskStatus, PaperAskResponse } from '../../types'
import { MarkdownView } from '../MarkdownView'

export interface AskFocusContext {
  selection?: { page: number; text: string } | null
  figure?: { label: string; caption?: string; page: number } | null
}

interface Props {
  paperSlug: string
  pdfId: number
  currentPage: number
  focusContext: AskFocusContext | null
  onClearFocus: () => void
  onAppendNotes?: (block: string) => Promise<void>
}

const PROVIDER_LS_KEY = 'rf-ask-provider'
const WEB_LS_KEY = 'rf-ask-web'
const PROVIDER_NAMES: Record<string, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  gemini: 'Gemini',
  ollama: 'Ollama',
}

export const AskPanel: React.FC<Props> = ({
  paperSlug,
  pdfId,
  currentPage,
  focusContext,
  onClearFocus,
  onAppendNotes,
}) => {
  const [question, setQuestion] = useState('')
  const [scope, setScope] = useState<'all' | 'notes' | 'range'>('all')
  const [pageStart, setPageStart] = useState(Math.max(1, currentPage - 2))
  const [pageEnd, setPageEnd] = useState(Math.max(1, currentPage + 2))
  const [askStatus, setAskStatus] = useState<AskStatus | null>(null)
  const [providerChoice, setProviderChoice] = useState<string>(() => {
    try {
      return localStorage.getItem(PROVIDER_LS_KEY) || 'auto'
    } catch {
      return 'auto'
    }
  })
  // Off unless turned on: with it, the model may also search the web (billed per search).
  const [web, setWeb] = useState<boolean>(() => {
    try {
      return localStorage.getItem(WEB_LS_KEY) === '1'
    } catch {
      return false
    }
  })
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<PaperAskResponse | null>(null)
  // The conversation so far (oldest first), kept with the paper; each new question sends it along.
  const [thread, setThread] = useState<AskExchange[]>([])
  // Pinned Q&As from earlier chats (newest first): shown, not sent.
  const [pinnedEarlier, setPinnedEarlier] = useState<AskExchange[]>([])
  const [compaction, setCompaction] = useState<Record<string, unknown> | null>(null)
  // Folded/unfolded exchanges, by id (the latest answer is always open).
  const [openIds, setOpenIds] = useState<Set<number>>(new Set())
  const [copiedPrompt, setCopiedPrompt] = useState(false)
  const [savedNote, setSavedNote] = useState<number | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  // The last Discard, Unpin or New chat can be undone for a few seconds.
  const [undo, setUndo] = useState<{ label: string; run: () => Promise<AskHistory> } | null>(null)
  const undoTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    api
      .askStatus()
      .then((st: AskStatus) => {
        setAskStatus(st)
        setProviderChoice((curr) => {
          if (curr === 'auto' || curr === 'handoff') return curr
          const ok = st.providers?.some((p) => p.id === curr && p.configured)
          return ok ? curr : 'auto'
        })
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem(PROVIDER_LS_KEY, providerChoice)
    } catch {}
  }, [providerChoice])

  useEffect(() => {
    try {
      localStorage.setItem(WEB_LS_KEY, web ? '1' : '0')
    } catch {}
  }, [web])

  const configuredProviders = (askStatus?.providers || []).filter((p) => p.configured)
  // A provider without a key is listed once, by name.
  const unconfiguredProviders = (askStatus?.providers || []).filter((p) => !p.configured && p.default !== false)
  const nameOf = (p: { id: string; provider?: string }) => {
    const id = p.provider || p.id
    return PROVIDER_NAMES[id] || id
  }
  // The configured models grouped by provider, in the order the server lists them.
  const providerGroups = configuredProviders.reduce<{ name: string; options: typeof configuredProviders }[]>(
    (groups, p) => {
      const name = nameOf(p)
      const group = groups.find((g) => g.name === name)
      if (group) group.options.push(p)
      else groups.push({ name, options: [p] })
      return groups
    },
    [],
  )

  const effectiveProvider = (() => {
    if (providerChoice === 'handoff') return null
    if (providerChoice === 'auto') {
      return askStatus?.has_provider && askStatus.provider
        ? { id: askStatus.provider, name: nameOf({ id: askStatus.provider }), model: askStatus.model || '' }
        : null
    }
    const found = configuredProviders.find((p) => p.id === providerChoice)
    return found ? { id: found.provider || found.id, name: nameOf(found), model: found.model } : null
  })()
  // Web search needs a cloud model: Ollama and the $0 handoff answer from the paper only.
  const webAvailable = !!effectiveProvider && effectiveProvider.id !== 'ollama'
  const webOn = web && webAvailable

  const applyHistory = (h: AskHistory) => {
    setThread(h.chat)
    setPinnedEarlier(h.pinned)
    setCompaction(h.compaction ?? null)
  }

  const offerUndo = (label: string, run: () => Promise<AskHistory>) => {
    if (undoTimer.current) clearTimeout(undoTimer.current)
    setUndo({ label, run })
    undoTimer.current = setTimeout(() => setUndo(null), 8000)
  }

  const runUndo = async () => {
    if (!undo) return
    const run = undo.run
    setUndo(null)
    if (undoTimer.current) clearTimeout(undoTimer.current)
    try {
      applyHistory(await run())
    } catch {
      applyHistory(await api.askHistory(paperSlug)) // too late to undo: show what is saved
    }
  }

  // The conversation is kept with the paper: load it when the reader opens (or moves to another paper).
  useEffect(() => {
    let cancelled = false
    setResult(null)
    setThread([])
    setPinnedEarlier([])
    setCompaction(null)
    setOpenIds(new Set())
    setSavedNote(null)
    setUndo(null)
    api
      .askHistory(paperSlug)
      .then((h) => !cancelled && applyHistory(h))
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [paperSlug])

  useEffect(
    () => () => {
      if (undoTimer.current) clearTimeout(undoTimer.current)
    },
    [],
  )

  const newChat = async () => {
    const h = await api.newAskChat(paperSlug)
    applyHistory(h)
    setResult(null)
    setOpenIds(new Set())
    const cleared = h.undo?.cleared.length || 0
    if (h.undo && (cleared || h.undo.kept.length)) {
      const undoData = h.undo
      offerUndo(
        cleared ? `Cleared ${cleared} question${cleared === 1 ? '' : 's'}` : 'New chat started',
        () => api.undoNewAskChat(paperSlug, undoData),
      )
    }
  }

  const setPinned = async (ex: AskExchange, pinned: boolean) => {
    setBusyId(ex.id)
    try {
      applyHistory(await api.updateAskExchange(paperSlug, ex.id, { pinned }))
      // Unpinning a Q&A from an earlier chat removes it: offer Undo.
      if (!pinned && !ex.in_chat) {
        offerUndo('Unpinned and removed', () =>
          api.updateAskExchange(paperSlug, ex.id, { pinned: true, discarded: false }),
        )
      }
    } finally {
      setBusyId(null)
    }
  }

  const discard = async (ex: AskExchange) => {
    setBusyId(ex.id)
    try {
      applyHistory(await api.updateAskExchange(paperSlug, ex.id, { discarded: true }))
      offerUndo('Discarded', () => api.updateAskExchange(paperSlug, ex.id, { discarded: false }))
    } finally {
      setBusyId(null)
    }
  }

  const toggleOpen = (id: number) =>
    setOpenIds((s) => {
      const n = new Set(s)
      if (n.has(id)) n.delete(id)
      else n.add(id)
      return n
    })

  const historyPayload = () => thread.map((e) => ({ question: e.question, answer: e.answer || '' }))

  useEffect(() => {
    if (!focusContext) return
    setQuestion((prev) => {
      if (prev.trim()) return prev
      if (focusContext.figure) {
        return `Explain ${focusContext.figure.label} (p.${focusContext.figure.page}) and its key takeaway.`
      }
      if (focusContext.selection) {
        return `Explain this passage from p.${focusContext.selection.page} in the context of the paper.`
      }
      return prev
    })
  }, [focusContext])

  const submitAsk = async (opts?: {
    overrideScope?: 'all' | 'notes' | 'range'
    overrideRange?: [number, number]
    handoffOnly?: boolean
  }) => {
    const q = question.trim()
    if (!q) return
    const activeScope = opts?.overrideScope ?? scope
    const range = opts?.overrideRange ?? [Math.max(1, pageStart), Math.max(pageStart, pageEnd)]

    setLoading(true)
    try {
      const res: PaperAskResponse = await api.askPaper(paperSlug, {
        question: q,
        pdf_id: pdfId,
        notes_only: activeScope === 'notes',
        pages: activeScope === 'range' ? range : null,
        selection: focusContext?.selection ?? null,
        figure: focusContext?.figure ?? null,
        provider: providerChoice === 'handoff' ? 'auto' : providerChoice,
        mode: opts?.handoffOnly || providerChoice === 'handoff' ? 'handoff' : 'auto',
        web: webOn,
        history: historyPayload(),
        compaction,
      })
      setResult(res)
      if (res.mode === 'synthesized' && res.answer && res.exchange) {
        const saved = res.exchange
        setThread((t) => [...t, saved])
        setCompaction(res.compaction ?? null)
        setQuestion('')
        setUndo(null) // a New chat cannot be undone once the next question is asked
      }
    } finally {
      setLoading(false)
    }
  }

  const copyHandoff = async (promptText?: string) => {
    let text = promptText || result?.handoff_prompt
    if (!text) {
      const activeRange: [number, number] = [Math.max(1, pageStart), Math.max(pageStart, pageEnd)]
      const res: PaperAskResponse = await api.askPaper(paperSlug, {
        question: question.trim() || 'Summarize the key methodology and empirical limitations.',
        pdf_id: pdfId,
        notes_only: scope === 'notes',
        pages: scope === 'range' ? activeRange : null,
        selection: focusContext?.selection ?? null,
        figure: focusContext?.figure ?? null,
        mode: 'handoff',
        history: historyPayload(),
      })
      text = res.handoff_prompt
      setResult(res)
    }
    if (text) {
      await navigator.clipboard.writeText(text)
      setCopiedPrompt(true)
      setTimeout(() => setCopiedPrompt(false), 1800)
    }
  }

  const saveAnswerToNotes = async (ex: AskExchange) => {
    if (!onAppendNotes || !ex.answer) return
    const sources = (ex.sources || []).map((s) => `- [${s.title || s.url}](${s.url})`).join('\n')
    const block = `### Q: ${ex.question}\n${ex.answer}${sources ? `\n\nWeb sources:\n${sources}` : ''}`
    await onAppendNotes(block)
    setSavedNote(ex.id)
    setTimeout(() => setSavedNote((v) => (v === ex.id ? null : v)), 2000)
  }

  const renderExchange = (ex: AskExchange) => (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-indigo-300">
        <span>
          {ex.provider}
          {ex.web ? ' · web' : ''}
        </span>
        <span>{ex.included_pages?.length ? `${ex.included_pages.length}p sent` : 'notes'}</span>
      </div>

      {(ex.compacted || (ex.history_dropped || 0) > 0) && (
        <div className="text-[10px] text-stone-400 italic">
          {ex.compacted
            ? 'OpenAI compacted the earlier conversation to fit; the paper was sent in full.'
            : `The ${ex.history_dropped} oldest exchange${ex.history_dropped === 1 ? ' was' : 's were'} left out to fit the context budget.`}
        </div>
      )}

      {ex.unverifiable_pages && ex.unverifiable_pages.length > 0 && (
        <div className="rounded bg-amber-950/70 border border-amber-800 px-2 py-1 text-[10px] text-amber-200 flex items-center gap-1.5">
          <AlertTriangle className="w-3 h-3 shrink-0 text-amber-400" />
          Cited pages not in sent context: {ex.unverifiable_pages.map((p) => `p.${p}`).join(', ')}
        </div>
      )}

      <div className="text-stone-100 prose-invert text-xs leading-relaxed">
        <MarkdownView content={ex.answer || ''} />
      </div>

      {ex.sources && ex.sources.length > 0 && (
        <div className="border-t border-stone-800 pt-2 space-y-1">
          <div className="text-[10px] font-semibold text-sky-300 flex items-center gap-1">
            <Globe className="w-3 h-3" />
            Web sources
          </div>
          <ol className="list-decimal pl-4 space-y-0.5 text-[11px] text-stone-300">
            {ex.sources.map((s) => (
              <li key={s.url} className="break-words">
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-sky-300 hover:text-sky-200 underline">
                  {s.title || s.url}
                </a>
              </li>
            ))}
          </ol>
        </div>
      )}

      {onAppendNotes && (
        <button
          onClick={() => saveAnswerToNotes(ex)}
          className="w-full py-1.5 px-2.5 rounded bg-stone-800 hover:bg-stone-700 text-stone-200 inline-flex items-center justify-center gap-1.5 text-[11px]"
        >
          {savedNote === ex.id ? <Check className="w-3 h-3 text-emerald-400" /> : <NotebookPen className="w-3 h-3" />}
          {savedNote === ex.id ? 'Appended to Personal Notes' : 'Save Answer to Personal Notes'}
        </button>
      )}
    </div>
  )

  // One Q&A: the question (click to fold), Pin and Discard, then the answer when open.
  const renderCard = (ex: AskExchange, latest: boolean) => {
    const open = latest || openIds.has(ex.id)
    const busy = busyId === ex.id
    return (
      <div
        key={ex.id}
        className={`rounded-lg border p-3 space-y-2 ${ex.is_pinned ? 'bg-stone-900 border-amber-800/60' : 'bg-stone-900 border-stone-800'}`}
      >
        <div className="flex items-start gap-1.5">
          <button
            type="button"
            onClick={() => !latest && toggleOpen(ex.id)}
            className={`flex-1 min-w-0 text-left text-[11px] font-medium text-stone-200 flex items-start gap-1 ${latest ? 'cursor-default' : 'hover:text-white'}`}
          >
            {!latest &&
              (open ? (
                <ChevronDown className="w-3 h-3 mt-0.5 shrink-0" />
              ) : (
                <ChevronRight className="w-3 h-3 mt-0.5 shrink-0" />
              ))}
            <span>Q: {ex.question}</span>
          </button>
          {ex.in_chat ? (
            <>
              <button
                type="button"
                onClick={() => setPinned(ex, !ex.is_pinned)}
                disabled={busy}
                aria-pressed={ex.is_pinned}
                title={
                  ex.is_pinned
                    ? 'Unpin'
                    : 'Pin: keep it after New chat, show it on the paper page and include it in search'
                }
                className={`p-0.5 rounded disabled:opacity-40 ${ex.is_pinned ? 'text-amber-400 hover:text-amber-300' : 'text-stone-500 hover:text-stone-200'}`}
              >
                <Pin className="w-3 h-3" fill={ex.is_pinned ? 'currentColor' : 'none'} />
              </button>
              <button
                type="button"
                onClick={() => discard(ex)}
                disabled={busy || loading}
                title="Discard: delete this Q&A; it is no longer sent with follow-ups"
                className="p-0.5 rounded text-stone-500 hover:text-red-300 disabled:opacity-40"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => setPinned(ex, false)}
              disabled={busy}
              title="Unpin: removes this Q&A (it is not in the current conversation)"
              className="p-0.5 rounded text-amber-400 hover:text-red-300 disabled:opacity-40"
            >
              <PinOff className="w-3 h-3" />
            </button>
          )}
        </div>
        {open && renderExchange(ex)}
      </div>
    )
  }

  return (
    <div className="h-full flex flex-col p-3 gap-2.5 overflow-y-auto text-xs">
      {/* Scope selector */}
      <div className="space-y-1.5">
        <div className="flex items-center gap-1 bg-stone-900 p-0.5 rounded-lg border border-stone-800">
          {(
            [
              { id: 'all', label: 'Full PDF' },
              { id: 'notes', label: 'Notes Only' },
              { id: 'range', label: 'Pages' },
            ] as const
          ).map((s) => (
            <button
              key={s.id}
              onClick={() => setScope(s.id)}
              className={`flex-1 py-1 rounded-md text-[11px] font-medium transition ${
                scope === s.id ? 'bg-indigo-600 text-white' : 'text-stone-400 hover:text-stone-200'
              }`}
            >
              {s.label}
            </button>
          ))}
          {/* Web is not a fourth scope: it adds to whichever scope is picked. */}
          <span className="w-px self-stretch my-1 bg-stone-700" aria-hidden="true" />
          <button
            type="button"
            onClick={() => setWeb((w) => !w)}
            disabled={!webAvailable}
            aria-pressed={webOn}
            title={
              webAvailable
                ? 'Let the model search the web for what the paper does not cover. Each search is billed on top of tokens.'
                : 'Web search needs a cloud model (OpenAI, Anthropic or Gemini).'
            }
            className={`px-2.5 py-1 rounded-md text-[11px] font-medium inline-flex items-center gap-1 transition disabled:opacity-40 ${
              webOn ? 'bg-sky-700 text-white' : 'text-stone-400 hover:text-stone-200'
            }`}
          >
            <Globe className="w-3 h-3" />
            Web
          </button>
        </div>

        {scope === 'range' && (
          <div className="flex items-center gap-1.5 text-[11px] text-stone-300">
            <span>Pages</span>
            <input
              type="number"
              min={1}
              value={pageStart}
              onChange={(e) => setPageStart(Math.max(1, Number(e.target.value) || 1))}
              className="w-14 px-1.5 py-0.5 rounded bg-stone-900 border border-stone-700 text-center"
            />
            <span>to</span>
            <input
              type="number"
              min={1}
              value={pageEnd}
              onChange={(e) => setPageEnd(Math.max(pageStart, Number(e.target.value) || pageStart))}
              className="w-14 px-1.5 py-0.5 rounded bg-stone-900 border border-stone-700 text-center"
            />
          </div>
        )}
      </div>

      {/* Pre-filled focus chip (selection or figure) */}
      {(focusContext?.selection || focusContext?.figure) && (
        <div className="rounded-lg bg-indigo-950/60 border border-indigo-800/80 p-2 text-[11px] space-y-1">
          <div className="flex items-center justify-between gap-2 text-indigo-300 font-medium">
            <span>
              {focusContext.figure
                ? `Focused: ${focusContext.figure.label} (p.${focusContext.figure.page})`
                : `Passage on p.${focusContext.selection?.page}`}
            </span>
            <button onClick={onClearFocus} className="text-indigo-300 hover:text-white" title="Clear attached context">
              <X className="w-3 h-3" />
            </button>
          </div>
          <p className="text-stone-300 line-clamp-2 italic">
            {focusContext.figure ? focusContext.figure.caption : focusContext.selection?.text}
          </p>
        </div>
      )}

      {/* Explicit prompt box (never auto-sends) */}
      <textarea
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        placeholder={thread.length ? 'Ask a follow-up...' : 'Ask about methods, proofs, assumptions, or this figure...'}
        rows={3}
        className="w-full rounded-lg bg-stone-900 border border-stone-800 p-2 text-xs text-stone-100 placeholder:text-stone-500 focus:outline-none focus:border-indigo-500 resize-y"
      />

      {/* LLM provider selector + privacy disclosure */}
      <div className="space-y-1">
        <div className="flex items-center gap-2">
          <label htmlFor="rf-ask-provider" className="text-[11px] text-stone-400 shrink-0">
            Model
          </label>
          <select
            id="rf-ask-provider"
            aria-label="LLM provider"
            value={providerChoice}
            onChange={(e) => setProviderChoice(e.target.value)}
            className="flex-1 min-w-0 rounded-md bg-stone-900 border border-stone-800 px-2 py-1 text-[11px] text-stone-200 focus:outline-none focus:border-indigo-500"
          >
            <option value="auto">
              {askStatus?.has_provider && askStatus.provider
                ? `Auto — ${PROVIDER_NAMES[askStatus.provider] || askStatus.provider} (${askStatus.model})`
                : 'Auto — $0 Local Handoff'}
            </option>
            {providerGroups.map((g) => (
              <optgroup key={g.name} label={g.name}>
                {g.options.map((p) => (
                  <option key={p.id} value={p.id}>
                    {g.name} {p.model}
                    {p.default ? ' (default)' : ''}
                  </option>
                ))}
              </optgroup>
            ))}
            <option value="handoff">$0 Local Handoff (no API call)</option>
            {unconfiguredProviders.map((p) => (
              <option key={p.id} value={p.id} disabled>
                {nameOf(p)} — add key in .env
              </option>
            ))}
          </select>
        </div>

        <div className="text-[10px] text-stone-400">
          {effectiveProvider ? (
            <span>
              Sends {scope === 'notes' ? 'paper notes' : scope === 'range' ? `pages ${pageStart}–${pageEnd}` : 'full PDF'}
              {thread.length ? ` and the ${thread.length} earlier exchange${thread.length === 1 ? '' : 's'}` : ''} to{' '}
              <strong className="text-stone-300">
                {effectiveProvider.name} ({effectiveProvider.model})
              </strong>{' '}
              on click{webOn ? ', and lets it search the web' : ''}.
            </span>
          ) : (
            <span>$0 local handoff mode — no remote API call.</span>
          )}
        </div>
      </div>

      {/* Action buttons */}
      <div className="flex items-center gap-2">
        <button
          onClick={() => submitAsk()}
          disabled={loading || !question.trim()}
          className="flex-1 py-1.5 px-3 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white font-medium inline-flex items-center justify-center gap-1.5"
        >
          {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
          {effectiveProvider ? 'Ask' : 'Prepare $0 Prompt'}
        </button>
        <button
          onClick={() => copyHandoff()}
          disabled={loading}
          className="py-1.5 px-2.5 rounded-lg bg-stone-800 hover:bg-stone-700 disabled:opacity-40 text-stone-200 inline-flex items-center gap-1"
          title="Copy grounded context + question for Antigravity or Claude ($0)"
        >
          {copiedPrompt ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          $0 Copy
        </button>
      </div>

      {/* Results */}
      {result && result.mode === 'too_long' && (
        <div className="rounded-lg bg-amber-950/70 border border-amber-800 p-2.5 space-y-2 text-[11px] text-amber-100">
          <div className="font-semibold flex items-center gap-1.5 text-amber-300">
            <AlertTriangle className="w-3.5 h-3.5" />
            PDF exceeds token budget (~{result.estimate?.toLocaleString()} / {result.limit?.toLocaleString()} est. tokens)
          </div>
          <p className="text-amber-200/90">Nothing was truncated or sent. Narrow the scope or copy the full packet:</p>
          <div className="flex flex-wrap gap-1.5">
            <button
              onClick={() => {
                setScope('notes')
                submitAsk({ overrideScope: 'notes' })
              }}
              className="px-2 py-1 rounded bg-amber-700 hover:bg-amber-600 text-white"
            >
              Notes Only
            </button>
            <button
              onClick={() => {
                const s = Math.max(1, currentPage - 3)
                const e = Math.max(s, Math.min(result.total_pages || s + 6, currentPage + 3))
                setScope('range')
                setPageStart(s)
                setPageEnd(e)
                submitAsk({ overrideScope: 'range', overrideRange: [s, e] })
              }}
              className="px-2 py-1 rounded bg-amber-800 hover:bg-amber-700 text-amber-100"
            >
              Pages {Math.max(1, currentPage - 3)}–{Math.max(1, Math.min(result.total_pages || currentPage + 3, currentPage + 3))}
            </button>
            <button
              onClick={() => copyHandoff(result.handoff_prompt)}
              className="px-2 py-1 rounded bg-stone-800 hover:bg-stone-700 text-stone-100"
            >
              Copy Full Context ($0)
            </button>
          </div>
        </div>
      )}

      {result && result.error && (
        <div className="rounded-lg bg-amber-950/60 border border-amber-800 p-2 text-[11px] text-amber-200">
          Provider fell back to $0 handoff: <span className="font-mono">{result.error}</span>
        </div>
      )}

      {undo && (
        <div className="rounded-lg bg-stone-800 border border-stone-700 px-2.5 py-1.5 flex items-center justify-between text-[11px] text-stone-200">
          <span>{undo.label}</span>
          <button onClick={runUndo} className="font-semibold text-indigo-300 hover:text-indigo-200">
            Undo
          </button>
        </div>
      )}

      {pinnedEarlier.length > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1 text-[10px] text-amber-300/90">
            <Pin className="w-3 h-3" fill="currentColor" />
            Pinned · {pinnedEarlier.length}
            <span className="text-stone-500">· from earlier chats, not sent with questions</span>
          </div>
          {pinnedEarlier.map((ex) => renderCard(ex, false))}
        </div>
      )}

      {thread.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[10px] text-stone-400">
            <span>
              Conversation · {thread.length} question{thread.length === 1 ? '' : 's'}
            </span>
            <button
              onClick={newChat}
              disabled={loading}
              className="inline-flex items-center gap-1 text-stone-400 hover:text-stone-200 disabled:opacity-40"
              title="Start over: unpinned questions are cleared; pinned ones move to Pinned"
            >
              <RotateCcw className="w-3 h-3" />
              New chat
            </button>
          </div>
          {/* Newest first: the latest answer sits right under the question box; earlier ones fold. */}
          {[...thread].reverse().map((ex, i) => renderCard(ex, i === 0))}
        </div>
      )}

      {result && !result.answer && result.mode === 'handoff' && (
        <div className="rounded-lg bg-stone-900 border border-stone-800 p-2.5 space-y-2 text-[11px] text-stone-300">
          <div>
            Ready in <strong>$0 handoff mode</strong> ({result.included_pages?.length || 0} pages packaged).
          </div>
          <button
            onClick={() => copyHandoff(result.handoff_prompt)}
            className="w-full py-1.5 px-2.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-medium inline-flex items-center justify-center gap-1.5"
          >
            {copiedPrompt ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            {copiedPrompt ? 'Copied Context for Agent!' : 'Copy Context for Agent ($0)'}
          </button>
        </div>
      )}
    </div>
  )
}
