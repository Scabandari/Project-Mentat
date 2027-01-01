import { useEffect, useId, useState } from 'react'

type MermaidApi = (typeof import('mermaid'))['default']

let loader: Promise<MermaidApi> | undefined

/** Mermaid is large, so it's only downloaded when a page actually has a diagram. */
function loadMermaid(): Promise<MermaidApi> {
  loader ??= import('mermaid')
    .then(({ default: mermaid }) => {
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        suppressErrorRendering: true,
        theme: 'dark',
        // A real font name: Mermaid measures text before the diagram is on the page.
        fontFamily: getComputedStyle(document.body).fontFamily,
        themeVariables: {
          noteBkgColor: '#3f3f46',
          noteTextColor: '#fafafa',
          noteBorderColor: '#71717a',
        },
        // Lessons are read on a phone, so keep diagrams narrow.
        flowchart: { nodeSpacing: 20, rankSpacing: 36, padding: 8 },
        sequence: { actorMargin: 24, width: 84, mirrorActors: false },
      })
      return mermaid
    })
    .catch((e: unknown) => {
      loader = undefined // let the next diagram retry a failed download
      throw e
    })
  return loader
}

/** A ```mermaid block. Shows the diagram's source if it can't be drawn. */
export function Mermaid({ chart }: { chart: string }) {
  const id = `mermaid-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const [result, setResult] = useState<{ chart: string; svg: string | null } | null>(null)

  useEffect(() => {
    let cancelled = false
    loadMermaid()
      .then((mermaid) => mermaid.render(id, chart))
      .then(({ svg }) => !cancelled && setResult({ chart, svg }))
      .catch(() => !cancelled && setResult({ chart, svg: null }))
    return () => {
      cancelled = true
    }
  }, [chart, id])

  if (result?.chart !== chart) {
    return <p className="text-muted-foreground text-sm">Loading diagram…</p>
  }
  if (result.svg === null) {
    return (
      <pre>
        <code>{chart}</code>
      </pre>
    )
  }
  return (
    <div
      className="not-prose my-4 flex justify-center overflow-x-auto"
      // Mermaid sanitizes its output (securityLevel: strict).
      dangerouslySetInnerHTML={{ __html: result.svg }}
    />
  )
}
