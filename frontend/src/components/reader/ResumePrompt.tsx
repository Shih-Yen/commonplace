import React, { useEffect } from 'react'
import { BookOpen, X } from 'lucide-react'

export interface ResumeState {
  page: number
  top?: number | null
  /** 'auto': already restored (recent position); 'prompt': ask first (older than 30 days). */
  mode: 'auto' | 'prompt'
  when?: Date | null
}

interface Props {
  resume: ResumeState
  onResume: () => void
  onStartOver: () => void
  onDismiss: () => void
}

export const ResumePrompt: React.FC<Props> = ({ resume, onResume, onStartOver, onDismiss }) => {
  useEffect(() => {
    if (resume.mode !== 'auto') return
    const t = window.setTimeout(onDismiss, 6000)
    return () => window.clearTimeout(t)
  }, [resume, onDismiss])

  const when = resume.when ? resume.when.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : ''

  return (
    <div
      role="status"
      className="absolute top-3 left-1/2 -translate-x-1/2 z-10 px-3 py-1.5 rounded-full bg-stone-950/95 border border-stone-700 shadow-xl text-[11px] text-stone-200 inline-flex items-center gap-2"
    >
      <BookOpen className="w-3.5 h-3.5 text-indigo-300" />
      {resume.mode === 'auto' ? (
        <>
          <span>Resumed at p. {resume.page}</span>
          <button onClick={onStartOver} className="text-indigo-300 hover:text-indigo-200 underline-offset-2 hover:underline">
            Start from p. 1
          </button>
        </>
      ) : (
        <>
          <span>
            Resume at p. {resume.page}?{when && <span className="text-stone-400"> (last read {when})</span>}
          </span>
          <button
            onClick={onResume}
            className="px-2 py-0.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-medium"
          >
            Resume
          </button>
        </>
      )}
      <button onClick={onDismiss} className="p-0.5 rounded-full hover:bg-stone-800 text-stone-400" title="Dismiss">
        <X className="w-3 h-3" />
      </button>
    </div>
  )
}
