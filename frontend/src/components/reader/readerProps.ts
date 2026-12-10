import { PaperPdfAttachment } from '../../types'

/** Props of the in-app PDF reader (PdfReaderModal -> ReaderShell). */
export interface ReaderProps {
  paperSlug: string
  paperTitle: string
  pdfs: PaperPdfAttachment[]
  initialPdfId: number
  onClose: () => void
  onSaved: () => void
  /**
   * Append a Markdown block to the paper's Personal Notes (explicit click only).
   * Optional: without it, the reader hides its "Add to Notes" actions.
   */
  onAppendNotes?: (block: string) => Promise<void>
  /** Open another library paper from References / CitationCard (optional). */
  onOpenPaper?: (slug: string) => void
}
