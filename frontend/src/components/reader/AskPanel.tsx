import React, { useEffect, useState } from 'react'
import { AlertTriangle, Check, Copy, Loader2, NotebookPen, Sparkles, X } from 'lucide-react'
import { api } from '../../api'
import { AskStatus, PaperAskResponse } from '../../types'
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
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<PaperAskResponse | null>(null)
  const [copiedPrompt, setCopiedPrompt] = useState(false)
  const [savedNote, setSavedNote] = useState(false)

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

  const configuredProviders = (askStatus?.providers || []).filter((p) => p.configured)
  const fastProviders = configuredProviders.filter((p) => !p.strong)
  const strongProviders = configuredProviders.filter((p) => p.strong)
  // A provider without a key is listed once, under its default model.
  const unconfiguredProviders = (askStatus?.providers || []).filter((p) => !p.configured && !p.strong)
  const nameOf = (p: { id: string; provider?: string }) => {
    const id = p.provider || p.id
    return PROVIDER_NAMES[id] || id
  }

  const effectiveProvider = (() => {
    if (providerChoice === 'handoff') return null
    if (providerChoice === 'auto') {
      return askStatus?.has_provider && askStatus.provider
        ? { name: nameOf({ id: askStatus.provider }), model: askStatus.model || '', strong: false }
        : null
    }
    const found = configuredProviders.find((p) => p.id === providerChoice)
    return found ? { name: nameOf(found), model: found.model, strong: !!found.strong } : null
  })()

  useEffect(() => {
    setResult(null)
  }, [paperSlug, pdfId])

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
    setSavedNote(false)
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
      })
      setResult(res)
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

  const saveAnswerToNotes = async () => {
    if (!onAppendNotes || !result?.answer) return
    const block = `### Q: ${result.question}\n${result.answer}`
    await onAppendNotes(block)
    setSavedNote(true)
    setTimeout(() => setSavedNote(false), 2000)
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
        placeholder="Ask about methods, proofs, assumptions, or this figure..."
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
            {fastProviders.length > 0 && (
              <optgroup label="Fast">
                {fastProviders.map((p) => (
                  <option key={p.id} value={p.id}>
                    {nameOf(p)} ({p.model})
                  </option>
                ))}
              </optgroup>
            )}
            {strongProviders.length > 0 && (
              <optgroup label="Stronger: slower, costs more">
                {strongProviders.map((p) => (
                  <option key={p.id} value={p.id}>
                    {nameOf(p)} ({p.model})
                  </option>
                ))}
              </optgroup>
            )}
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
              Sends {scope === 'notes' ? 'paper notes' : scope === 'range' ? `pages ${pageStart}–${pageEnd}` : 'full PDF'} to{' '}
              <strong className="text-stone-300">
                {effectiveProvider.name} ({effectiveProvider.model})
              </strong>{' '}
              on click.{effectiveProvider.strong && ' An answer can take a minute or two.'}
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

      {result && result.answer && (
        <div className="rounded-lg bg-stone-900 border border-stone-800 p-3 space-y-2.5">
          <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-indigo-300">
            <span>{result.provider}</span>
            <span>{result.included_pages?.length ? `${result.included_pages.length}p sent` : 'notes'}</span>
          </div>

          {result.unverifiable_pages && result.unverifiable_pages.length > 0 && (
            <div className="rounded bg-amber-950/70 border border-amber-800 px-2 py-1 text-[10px] text-amber-200 flex items-center gap-1.5">
              <AlertTriangle className="w-3 h-3 shrink-0 text-amber-400" />
              Cited pages not in sent context: {result.unverifiable_pages.map((p) => `p.${p}`).join(', ')}
            </div>
          )}

          <div className="text-stone-100 prose-invert text-xs leading-relaxed">
            <MarkdownView content={result.answer} />
          </div>

          {onAppendNotes && (
            <button
              onClick={saveAnswerToNotes}
              className="w-full py-1.5 px-2.5 rounded bg-stone-800 hover:bg-stone-700 text-stone-200 inline-flex items-center justify-center gap-1.5 text-[11px]"
            >
              {savedNote ? <Check className="w-3 h-3 text-emerald-400" /> : <NotebookPen className="w-3 h-3" />}
              {savedNote ? 'Appended to Personal Notes' : 'Save Answer to Personal Notes'}
            </button>
          )}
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
