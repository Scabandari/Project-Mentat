import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { DeckDetailOut, QuizResultOut, SectionOut } from '@/api'
import { QuizSummary } from '@/features/study/QuizSummary'
import { mockApi } from '@/test/mockApi'
import { renderWithStore } from '@/test/renderWithStore'

import { ChapterPage } from './ChapterPage'
import { DeckPage } from './DeckPage'

afterEach(() => vi.restoreAllMocks())

const chapter = (over: Partial<SectionOut> = {}): SectionOut => ({
  id: 's1',
  slug: 'buckets',
  title: 'Buckets and keys',
  lesson_md: '## Keys are flat\nPrefixes only look like folders.',
  question_count: 6,
  quiz_score: 0,
  quiz_missed: 0,
  quiz_attempts: 0,
  quiz_mastered: false,
  ...over,
})

const deck = (sections: SectionOut[]): DeckDetailOut => ({
  id: 'd1',
  slug: 's3-storage',
  name: 'S3',
  description: '',
  section: 3,
  card_count: 12,
  due_count: 0,
  new_count: 12,
  mastery: 0,
  locked: false,
  has_lesson: false,
  lesson_style: 'lesson_quiz',
  builds_on: [],
  quiz_score: 0.5,
  quiz_missed: 1,
  quiz_attempts: 1,
  quiz_mastered: false,
  section_count: sections.length,
  lesson_md: null,
  pack_slug: 'cloud-infra',
  sections,
})

const twoChapters = [
  chapter({ quiz_score: 1, quiz_attempts: 1, quiz_mastered: true }),
  chapter({
    id: 's2',
    slug: 'events',
    title: 'Event notifications',
    quiz_missed: 2,
    quiz_attempts: 1,
    quiz_score: 0.667,
  }),
]

const common = {
  'GET /api/v1/packs/cloud-infra': { id: 'p', slug: 'cloud-infra', name: 'Cloud', decks: [] },
  'GET /api/v1/stats/decks/d1': { deck_id: 'd1', deck_name: 'S3', cards: [] },
  'POST /api/v1/sessions': { id: 's9' },
}

function at(path: string) {
  return renderWithStore(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/t/:packSlug/decks/:deckId" element={<DeckPage />} />
        <Route path="/t/:packSlug/decks/:deckId/chapters/:sectionId" element={<ChapterPage />} />
        <Route path="/study/:sessionId" element={<p>study page</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('DeckPage with chapters', () => {
  it('lists chapters with their status and offers a full deck quiz', async () => {
    const { calls } = mockApi({ ...common, 'GET /api/v1/decks/d1': deck(twoChapters) })
    const user = userEvent.setup()
    at('/t/cloud-infra/decks/d1')

    expect(await screen.findByRole('list', { name: 'Chapters' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Buckets and keys/ })).toHaveAttribute(
      'href',
      '/t/cloud-infra/decks/d1/chapters/s1',
    )
    expect(screen.getByText('6 questions · 100%')).toBeInTheDocument()
    expect(screen.getByText('6 questions · 67% · 2 missed')).toBeInTheDocument()
    expect(screen.getByLabelText('Buckets and keys mastered')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Full deck quiz/ }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'quiz',
      pack_slug: 'cloud-infra',
      deck_ids: ['d1'],
    })
  })
})

describe('ChapterPage', () => {
  it('shows the reading, then quizzes just this chapter', async () => {
    const { calls } = mockApi({
      ...common,
      'GET /api/v1/decks/d1': deck([chapter(), twoChapters[1]!]),
    })
    const user = userEvent.setup()
    at('/t/cloud-infra/decks/d1/chapters/s1')

    expect(await screen.findByText('Keys are flat')).toBeInTheDocument()
    expect(screen.getByText(/Chapter 1 of 2/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Next: Event notifications/ })).toHaveAttribute(
      'href',
      '/t/cloud-infra/decks/d1/chapters/s2',
    )
    expect(screen.queryByRole('button', { name: /Missed/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Quiz this chapter/ }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'quiz',
      section_id: 's1',
    })
  })

  it('offers a missed-only retake for the chapter', async () => {
    const { calls } = mockApi({ ...common, 'GET /api/v1/decks/d1': deck(twoChapters) })
    const user = userEvent.setup()
    at('/t/cloud-infra/decks/d1/chapters/s2')

    expect(await screen.findByRole('button', { name: /Retake chapter quiz/ })).toBeEnabled()
    expect(screen.queryByRole('link', { name: /Next:/ })).not.toBeInTheDocument() // last chapter
    await user.click(screen.getByRole('button', { name: /Missed/ }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'quiz',
      section_id: 's2',
      missed_only: true,
    })
  })
})

describe('QuizSummary for a chapter', () => {
  const result = (over: Partial<QuizResultOut>): QuizResultOut => ({
    pack_slug: 'cloud-infra',
    deck_id: 'd1',
    deck_name: 'S3',
    section_id: 's1',
    section_title: 'Buckets and keys',
    section_score: 1,
    section_mastered: true,
    next_section_id: 's2',
    total: 6,
    answered: 6,
    correct: 6,
    score: 1,
    missed_only: false,
    deck_score: 0.5,
    mastered: false,
    missed: [],
    next_deck_id: null,
    ...over,
  })

  it('reports the chapter and the deck', () => {
    render(<QuizSummary quiz={result({})} />)
    expect(screen.getByText('S3 · Buckets and keys')).toBeInTheDocument()
    expect(screen.getByText('Chapter 100% ✓ · deck 50%')).toBeInTheDocument()
  })

  it('nudges toward a retake when the chapter is under 80%', () => {
    render(
      <QuizSummary
        quiz={result({
          correct: 4,
          score: 0.667,
          section_score: 0.667,
          section_mastered: false,
          missed: [
            {
              card_id: 'c1',
              prompt: 'Q',
              your_answer: 'A',
              correct_answer: 'B',
              explanation_md: 'Because.',
            },
          ],
        })}
      />,
    )
    expect(screen.getByText(/Chapter 67% · deck 50%\. 80% marks it done/)).toBeInTheDocument()
  })
})
