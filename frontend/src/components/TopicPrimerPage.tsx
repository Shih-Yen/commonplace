import React, { useEffect, useState } from 'react'
import { ArrowLeft, BookOpen, Clipboard, Clock, Sparkles, X } from 'lucide-react'
import { api } from '../api'
import { PrimerProviderStatus, TopicItem, TopicPrimer } from '../types'
import { MarkdownView } from './MarkdownView'
import { apiErrorText } from './CollectionManager'

interface Props {
  topic: TopicItem
  onBack: () => void
  onOpenPaper: (slug: string) => void
  onOpenLibraryFiltered?: (filters: { topic?: string }) => void
  onChanged: () => void
}

const sourceText = (p: TopicPrimer) => {
  if (p.source === 'agent') return 'Written by the daily agent run'
  if (p.source === 'api') return `Written with ${p.model || 'an API model'}`
  if (p.source === 'emerging-signal') return 'Carried over from its Emerging Signal'
  return p.source ? `Written by ${p.source}` : 'Primer'
}

/** A topic's primer: read it, or get one from the daily agent run, an API model now, or a $0 prompt. */
export const TopicPrimerPage: React.FC<Props> = ({ topic, onBack, onOpenPaper, onOpenLibraryFiltered, onChanged }) => {
  const [primer, setPrimer] = useState<TopicPrimer | null>(null)
  const [providers, setProviders] = useState<PrimerProviderStatus | null>(null)
  // Fetched up front so "Copy prompt" copies inside the click (some browsers block a later copy).
  const [prompt, setPrompt] = useState('')
  const [promptFallback, setPromptFallback] = useState<string | null>(null)
  const [busy, setBusy] = useState<'queue' | 'cancel' | 'synth' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    Promise.all([api.topicPrimer(topic.slug), api.primerStatus(), api.primerPrompt(topic.slug)])
      .then(([p, st, pr]) => {
        if (!alive) return
        setPrimer(p)
        setProviders(st)
        setPrompt(pr.prompt)
      })
      .catch((e) => alive && setError(apiErrorText(e)))
    return () => {
      alive = false
    }
  }, [topic.slug])

  const run = async (kind: 'queue' | 'cancel' | 'synth', fn: () => Promise<TopicPrimer>, done: (p: TopicPrimer) => string) => {
    setBusy(kind)
    setError(null)
    setNotice(null)
    try {
      const p = await fn()
      setPrimer(p)
      setNotice(done(p))
      onChanged()
    } catch (e) {
      setError(apiErrorText(e))
    } finally {
      setBusy(null)
    }
  }

  const synthesize = () => {
    if (!providers?.available) return
    const ok = window.confirm(
      `Synthesize the primer for "${topic.name}" now?\n\n` +
        `This makes a paid API call to ${providers.provider} (${providers.model}, newest matching model) with web search, ` +
        'and can take a minute or two. The daily agent run writes primers at no API cost.',
    )
    if (!ok) return
    run('synth', () => api.synthesizePrimer(topic.slug), (p) => {
      const dead = p.dead_links_removed?.length || 0
      const parts = [`Primer written with ${p.model}.`]
      if (p.web_search === false) parts.push('Web search was not available, so it is based on your library only.')
      if (dead) parts.push(`${dead} dead link${dead === 1 ? ' was' : 's were'} unlinked.`)
      return parts.join(' ')
    })
  }

  const copyPrompt = async () => {
    if (!prompt) return
    try {
      await navigator.clipboard.writeText(prompt)
      setNotice('Prompt copied. Paste it into Antigravity or Claude Code to write the primer now ($0).')
    } catch {
      setPromptFallback(prompt)
    }
  }

  const words = (primer?.primer_md || '').split(/\s+/).filter(Boolean).length
  const readMin = Math.max(1, Math.round(words / 220))
  const hasPrimer = !!primer?.primer_md.trim()
  const synthLabel = providers?.available ? `${hasPrimer ? 'Synthesize again' : 'Synthesize Now'} · ${providers.model}` : 'Synthesize Now'

  return (
    <main className="h-full overflow-y-auto bg-stone-50">
      <div className="sticky top-0 z-10 bg-white/95 backdrop-blur border-b border-stone-200 px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <button onClick={onBack} className="text-xs font-medium text-stone-600 hover:text-stone-900 flex items-center gap-1.5">
          <ArrowLeft className="w-4 h-4" /> Back to Topics & Plans
        </button>
        {primer && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {primer.queued ? (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-800">
                <Clock className="w-3.5 h-3.5" />
                {hasPrimer ? 'Refresh queued for the daily agent run' : 'Queued for the daily agent run'}
                <button
                  onClick={() => run('cancel', () => api.cancelPrimerQueue(topic.slug), () => 'Removed from the queue.')}
                  disabled={busy !== null}
                  className="ml-1 underline hover:text-amber-950 disabled:opacity-40"
                >
                  Cancel
                </button>
              </span>
            ) : (
              <button
                onClick={() =>
                  run('queue', () => api.queuePrimer(topic.slug), () => 'Queued: the next daily agent run writes it (up to 2 primers per run).')
                }
                disabled={busy !== null}
                title="The scheduled deep-read sweep writes queued primers with web research, at no API cost"
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-medium flex items-center gap-1 disabled:opacity-40"
              >
                <Clock className="w-3.5 h-3.5" /> {hasPrimer ? 'Refresh in daily agent run' : 'Queue for daily agent run'}
              </button>
            )}
            <button
              onClick={synthesize}
              disabled={busy !== null || !providers?.available}
              title={
                providers?.available
                  ? `Write it now with ${providers.provider} (${providers.model}) and web search: a paid API call`
                  : 'Needs an OpenAI or Gemini API key in .env'
              }
              className="px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-800 font-medium flex items-center gap-1 disabled:opacity-40"
            >
              <Sparkles className="w-3.5 h-3.5" /> {synthLabel}
            </button>
            <button
              onClick={copyPrompt}
              disabled={!prompt}
              title="A prompt for Antigravity or Claude Code to write this primer now with the same skill ($0)"
              className="px-3 py-1.5 rounded-lg border border-stone-200 bg-white hover:bg-stone-50 text-stone-700 flex items-center gap-1 disabled:opacity-40"
            >
              <Clipboard className="w-3.5 h-3.5" /> Copy prompt ($0)
            </button>
          </div>
        )}
      </div>

      <article className="max-w-3xl mx-auto px-6 py-10 pb-24">
        <div className="flex flex-wrap items-center gap-2 text-xs mb-4 text-stone-500">
          <span className="uppercase font-semibold px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-800">Topic primer</span>
          {hasPrimer && primer && (
            <>
              <span className="text-stone-400">·</span>
              <span>{sourceText(primer)}</span>
              {primer.generated_at && (
                <>
                  <span className="text-stone-400">·</span>
                  <span>{primer.generated_at.slice(0, 10)}</span>
                </>
              )}
              <span className="text-stone-400">·</span>
              <span>{readMin} min read</span>
            </>
          )}
        </div>
        <h1 className="text-3xl font-serif font-semibold text-stone-900 leading-tight tracking-tight">{topic.name}</h1>
        {topic.description && (
          <p className="text-sm text-stone-500 leading-relaxed mt-3 pb-6 border-b border-stone-200">{topic.description}</p>
        )}

        {notice && (
          <div className="mt-6 text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">{notice}</div>
        )}
        {error && <div className="mt-6 text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">{error}</div>}
        {!error && primer?.last_error && busy === null && (
          <div className="mt-6 text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
            Last attempt failed: {primer.last_error}
          </div>
        )}

        {busy === 'synth' && (
          <div className="mt-8 bg-white border border-indigo-200 rounded-2xl p-6 text-sm text-indigo-900 flex items-center gap-3">
            <Sparkles className="w-4 h-4 animate-pulse" />
            Writing the primer with {providers?.model} and web search, then checking its links. This can take a minute or two.
          </div>
        )}

        {primer && hasPrimer ? (
          <div className="mt-8 bg-white border border-stone-200/80 rounded-2xl p-8 shadow-sm">
            <MarkdownView content={primer.primer_md} onOpenPaper={onOpenPaper} />
          </div>
        ) : (
          primer &&
          busy !== 'synth' && (
            <div className="mt-8 bg-white border border-stone-200 rounded-2xl p-6 space-y-3 text-sm text-stone-600">
              <div className="flex items-center gap-2 font-semibold text-stone-800">
                <BookOpen className="w-4 h-4" /> No primer yet
              </div>
              <p>
                A primer is a ~2-minute introduction: the mental models and trade-offs that matter, why the topic matters to your
                work, 3–5 papers in your library to start with, and a few explainers worth your time, grounded in 2–3 vetted
                sources.
              </p>
              <ul className="list-disc pl-5 space-y-1 text-xs">
                <li>
                  <strong>Daily agent run</strong> (no API cost): {primer.queued ? 'this topic is queued; ' : 'queue it and '}the next
                  scheduled deep-read sweep writes it with web research, up to 2 primers per run.
                </li>
                <li>
                  <strong>Synthesize Now</strong>: right away with a heavier API model and web search
                  {providers?.available ? ` (${providers.model} on ${providers.provider})` : ' (needs an OpenAI or Gemini key in .env)'}.
                </li>
                <li>
                  <strong>Copy prompt ($0)</strong>: paste it into Antigravity or Claude Code to write it now with the same skill.
                </li>
              </ul>
            </div>
          )
        )}

        {onOpenLibraryFiltered && topic.paper_count > 0 && (
          <button
            onClick={() => onOpenLibraryFiltered({ topic: topic.slug })}
            className="mt-6 text-xs text-indigo-600 hover:text-indigo-800 hover:underline"
          >
            All {topic.paper_count} papers in this topic →
          </button>
        )}
      </article>

      {promptFallback !== null && (
        <div className="fixed inset-0 z-50 bg-black/30 flex items-center justify-center p-6" onClick={() => setPromptFallback(null)}>
          <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl p-4 space-y-2" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-stone-800">Primer prompt ($0)</div>
              <button onClick={() => setPromptFallback(null)} aria-label="Close" className="text-stone-400 hover:text-stone-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs text-stone-500">The browser did not allow copying automatically. Select the text and copy it.</div>
            <textarea
              readOnly
              value={promptFallback}
              onFocus={(e) => e.currentTarget.select()}
              aria-label="Primer prompt"
              className="w-full h-56 text-xs font-mono border border-stone-200 rounded-md p-2 bg-stone-50"
            />
          </div>
        </div>
      )}
    </main>
  )
}
