import React from 'react'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'

interface Props {
  content: string
  onOpenPaper?: (slug: string) => void
  onOpenConcept?: (slug: string) => void
  className?: string
}

// Convert Obsidian [[slug]] and [[concepts/slug|Label]] into internal markdown links
function transformWikilinks(md: string): string {
  if (!md) return ''
  return md
    .replace(/!\[\[([^\]]+)\]\]/g, (_, target: string) => {
      const clean = target.split('|')[0].trim()
      if (clean.startsWith('pdfs/')) return `![figure](/${clean})`
      return ''
    })
    .replace(/\[\[([^\]]+)\]\]/g, (_, raw: string) => {
      const parts = raw.split('\\|')
      const splitPipe = parts.length > 1 ? parts : raw.split('|')
      const target = splitPipe[0].trim()
      const label = (splitPipe[1] || target.replace(/^concepts\//, '')).trim()
      if (target.startsWith('concepts/')) {
        const slug = target.replace(/^concepts\//, '').replace(/\.md$/, '')
        return `[${label}](rf-concept://${slug})`
      }
      if (target.startsWith('pdfs/')) {
        return `[${label}](/${target})`
      }
      if (target.startsWith('surveys/') || target.startsWith('by-topic/') || target.startsWith('Clippings/')) {
        return `\`${label}\``
      }
      const slug = target.replace(/^entities\//, '').replace(/\.md$/, '')
      return `[${label}](rf-paper://${slug})`
    })
}

// react-markdown drops links with unknown protocols, which turned every [[paper]] and [[concepts/x]]
// link into an empty href (clicking reloaded the app). Keep our internal schemes; sanitize the rest.
const keepInternalLinks = (url: string) =>
  url.startsWith('rf-paper://') || url.startsWith('rf-concept://') ? url : defaultUrlTransform(url)

export const MarkdownView: React.FC<Props> = ({ content, onOpenPaper, onOpenConcept, className = '' }) => {
  const transformed = React.useMemo(() => transformWikilinks(content), [content])

  return (
    <div className={`prose-academic ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex]}
        urlTransform={keepInternalLinks}
        components={{
          a: ({ href, children, ...props }) => {
            if (href?.startsWith('rf-paper://')) {
              const slug = href.replace('rf-paper://', '')
              return (
                <button
                  type="button"
                  onClick={() => onOpenPaper?.(slug)}
                  className="text-indigo-700 hover:text-indigo-900 font-medium underline decoration-indigo-300 underline-offset-2 text-left"
                >
                  {children}
                </button>
              )
            }
            if (href?.startsWith('rf-concept://')) {
              const slug = href.replace('rf-concept://', '')
              return (
                <button
                  type="button"
                  onClick={() => onOpenConcept?.(slug)}
                  className="text-emerald-700 hover:text-emerald-900 font-medium bg-emerald-50 px-1.5 py-0.5 rounded text-[13px] border border-emerald-200/70"
                >
                  {children}
                </button>
              )
            }
            return (
              <a href={href} target="_blank" rel="noreferrer" {...props}>
                {children}
              </a>
            )
          },
          img: ({ src, alt }) => (
            <img
              src={src}
              alt={alt || 'Figure'}
              className="max-w-full rounded-lg border border-stone-200 shadow-sm my-3"
              loading="lazy"
            />
          ),
        }}
      >
        {transformed}
      </ReactMarkdown>
    </div>
  )
}
