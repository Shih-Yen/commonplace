import { PaperPdfAnnotation } from '../types'

/** `"quote" (p. N)` — the citation style used everywhere highlights are copied or appended. */
export function formatQuote(text: string, page: number): string {
  return `"${text.trim()}" (p. ${page})`
}

/** One highlight as a Markdown block: quoted text, then the note as a bullet. */
export function formatAnnotation(a: PaperPdfAnnotation): string {
  const q = a.quote ? `> ${formatQuote(a.quote, a.page)}` : `(p. ${a.page})`
  return a.note ? `${q}\n- ${a.note}` : q
}

/** All highlights of one PDF as a "### PDF Highlights (label)" section. */
export function formatAnnotationsBlock(label: string, annotations: PaperPdfAnnotation[]): string {
  return `\n\n### PDF Highlights (${label})\n` + annotations.map(formatAnnotation).join('\n\n')
}

/** A single selected passage as a Markdown quote block. */
export function formatSelectionBlock(text: string, page: number): string {
  return `\n\n> ${formatQuote(text.replace(/\s+/g, ' '), page)}`
}

/** Append a block to existing Personal Notes. */
export function appendToNotes(notes: string, block: string): string {
  return (notes.trim() + block).trim()
}
