import React, { useEffect } from 'react'
import { ReaderShell } from './reader/ReaderShell'
import { ReaderProps } from './reader/readerProps'

/** Preference key of the retired Classic/v2 reader switch; removed on first open. */
const LEGACY_READER_VERSION_KEY = 'rf-reader-version'

/** In-app PDF reader (the Classic reader was retired on 2026-12-10). */
export const PdfReaderModal: React.FC<ReaderProps> = (props) => {
  useEffect(() => {
    try {
      localStorage.removeItem(LEGACY_READER_VERSION_KEY)
    } catch {
      // storage unavailable: nothing to clean up
    }
  }, [])

  // The reader is rendered inside the host modal's click-to-close backdrop, and React
  // events bubble through the component tree: without this, any click in the reader's
  // toolbar or panel would also close the host (PaperModal).
  return (
    <div onClick={(e) => e.stopPropagation()}>
      <ReaderShell {...props} />
    </div>
  )
}
