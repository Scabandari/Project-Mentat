import { isValidElement } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { cn } from '@/lib/utils'

import { Mermaid } from './Mermaid'

// Content images (road signs) are drawn for light backgrounds, so give them one.
const components: Components = {
  pre: ({ children }) => {
    if (isValidElement<{ className?: string; children?: unknown }>(children)) {
      const { className, children: code } = children.props
      if (className?.includes('language-mermaid')) return <Mermaid chart={String(code).trim()} />
    }
    return <pre>{children}</pre>
  },
  // Wide tables scroll by themselves instead of pushing the page sideways.
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
  img: ({ src, alt }) => (
    <img
      src={src}
      alt={alt ?? ''}
      referrerPolicy="no-referrer"
      className="my-1 inline-block h-28 w-auto max-w-full rounded-md bg-white object-contain p-2"
    />
  ),
}

export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div
      className={cn(
        'prose prose-invert prose-p:my-2 prose-strong:text-foreground prose-ol:my-2 prose-ul:my-2 max-w-none',
        className,
      )}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children}
      </ReactMarkdown>
    </div>
  )
}
