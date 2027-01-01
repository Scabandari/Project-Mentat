import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { cn } from '@/lib/utils'

// Content images (road signs) are drawn for light backgrounds, so give them one.
const components: Components = {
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
