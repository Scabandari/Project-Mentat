import { render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { Markdown } from './Markdown'

// A plain function, so a rejected render isn't also reported by the mock itself.
const fake = vi.hoisted(() => ({ charts: [] as string[], fail: false }))
vi.mock('mermaid', () => ({
  default: {
    initialize: () => {},
    render: async (_id: string, chart: string) => {
      fake.charts.push(chart)
      if (fake.fail) throw new Error('parse error')
      return { svg: '<svg><title>Round trip</title></svg>' }
    },
  },
}))

beforeEach(() => {
  fake.charts = []
  fake.fail = false
})

it('renders images, including inside tables', () => {
  render(
    <Markdown>
      {
        '![Road sign](https://example.com/a.png)\n\n| Sign |\n|---|\n| ![Yield](https://example.com/b.png) |'
      }
    </Markdown>,
  )
  expect(screen.getByAltText('Road sign')).toHaveAttribute('src', 'https://example.com/a.png')
  expect(screen.getByAltText('Yield')).toHaveAttribute('src', 'https://example.com/b.png')
})

it('draws mermaid blocks as diagrams', async () => {
  render(<Markdown>{'```mermaid\nflowchart TB\n  a --> b\n```'}</Markdown>)
  expect(await screen.findByTitle('Round trip')).toBeInTheDocument()
  expect(fake.charts).toContain('flowchart TB\n  a --> b')
})

it('shows the source of a diagram that fails to draw', async () => {
  fake.fail = true
  render(<Markdown>{'```mermaid\nnot a diagram\n```'}</Markdown>)
  expect(await screen.findByText('not a diagram')).toBeInTheDocument()
})

it('leaves other code blocks alone', () => {
  render(<Markdown>{'```hcl\nresource "x" "y" {}\n```'}</Markdown>)
  expect(screen.getByText('resource "x" "y" {}')).toBeInTheDocument()
  expect(fake.charts).toEqual([])
})
