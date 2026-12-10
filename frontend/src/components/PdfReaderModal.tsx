import React, { useState } from 'react'
import { ClassicPdfReader } from './ClassicPdfReader'
import { ReaderShell } from './reader/ReaderShell'
import { ReaderProps } from './reader/readerProps'

export type ReaderVersion = 'classic' | 'v2'

const READER_VERSION_KEY = 'rf-reader-version'

function readReaderVersion(): ReaderVersion {
  try {
    return localStorage.getItem(READER_VERSION_KEY) === 'v2' ? 'v2' : 'classic'
  } catch {
    return 'classic'
  }
}

/**
 * In-app PDF reader. Classic stays the default; Reader v2 is opt-in (a local
 * preference toggled from either reader's toolbar) until it graduates.
 */
export const PdfReaderModal: React.FC<ReaderProps> = (props) => {
  const [version, setVersion] = useState<ReaderVersion>(readReaderVersion)

  const switchTo = (next: ReaderVersion) => {
    try {
      localStorage.setItem(READER_VERSION_KEY, next)
    } catch {
      // preference just won't persist
    }
    setVersion(next)
  }

  // The reader is rendered inside the host modal's click-to-close backdrop, and React
  // events bubble through the component tree: without this, any click in the reader's
  // toolbar or panel would also close the host (PaperModal).
  return (
    <div onClick={(e) => e.stopPropagation()}>
      {version === 'v2' ? (
        <ReaderShell {...props} onSwitchVersion={() => switchTo('classic')} />
      ) : (
        <ClassicPdfReader {...props} onSwitchVersion={() => switchTo('v2')} />
      )}
    </div>
  )
}
