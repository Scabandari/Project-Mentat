import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { DeckDetailOut, DeckOut, PackDetailOut, PackOut, QuizResultOut } from '@/api'
import { QuizSummary } from '@/features/study/QuizSummary'
import { mockApi } from '@/test/mockApi'
import { renderWithStore } from '@/test/renderWithStore'

import { DeckPage } from './DeckPage'
import { PackPage } from './PackPage'
import { TopicsPage } from './TopicsPage'

afterEach(() => vi.restoreAllMocks())

const deck = (over: Partial<DeckOut> = {}): DeckOut => ({
  id: 'd1',
  slug: 'networking',
  name: 'Networking',
  description: '',
  section: 2,
  card_count: 20,
  due_count: 0,
  new_count: 20,
  mastery: 0,
  locked: false,
  has_lesson: true,
  lesson_style: 'lesson_quiz',
  builds_on: [],
  quiz_score: 0,
  quiz_missed: 0,
  quiz_attempts: 0,
  quiz_mastered: false,
  section_count: 0,
  ...over,
})

const pack = (over: Partial<PackOut> = {}): PackOut => ({
  id: 'p-cloud',
  slug: 'cloud-infra',
  name: 'Cloud Architecture',
  description: '',
  tagline: 'AWS and Terraform, together.',
  features: [],
  unlock: 'open',
  deck_count: 12,
  due_count: 4,
  new_count: 200,
  new_today: 10,
  ...over,
})

const poker = pack({
  id: 'p-poker',
  slug: 'poker-math',
  name: 'Poker Math',
  tagline: 'Poker math, at the speed of thought.',
  features: ['stakes_format'],
  unlock: 'sequential',
  due_count: 3,
})

function at(path: string, routes: React.ReactNode) {
  return renderWithStore(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        {routes}
        <Route path="/study/:sessionId" element={<p>study page</p>} />
        <Route path="/t/:packSlug" element={<p>pack page</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('TopicsPage', () => {
  it('lists topics and starts per-topic or cross-topic reviews', async () => {
    const { calls } = mockApi({
      'GET /api/v1/packs': [pack(), poker],
      'POST /api/v1/sessions': { id: 's1' },
    })
    const user = userEvent.setup()
    at('/', <Route path="/" element={<TopicsPage />} />)

    expect(await screen.findByText('Cloud Architecture')).toBeInTheDocument()
    expect(screen.getByText('Poker Math')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument() // 4 + 3 due across topics

    await user.click(screen.getByRole('button', { name: 'Review all' }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'review',
    })
  })

  it('starts a review scoped to one topic', async () => {
    const { calls } = mockApi({
      'GET /api/v1/packs': [pack(), poker],
      'POST /api/v1/sessions': { id: 's1' },
    })
    const user = userEvent.setup()
    at('/', <Route path="/" element={<TopicsPage />} />)
    await user.click(await screen.findByRole('button', { name: 'Study Cloud Architecture' }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'review',
      pack_slug: 'cloud-infra',
    })
  })

  it('skips the picker when there is only one topic', async () => {
    mockApi({ 'GET /api/v1/packs': [poker] })
    at('/', <Route path="/" element={<TopicsPage />} />)
    expect(await screen.findByText('pack page')).toBeInTheDocument()
  })
})

describe('PackPage', () => {
  const cloud: PackDetailOut = {
    ...pack(),
    decks: [
      deck({ quiz_score: 1, quiz_attempts: 2, quiz_mastered: true }),
      deck({ id: 'd2', slug: 'databases', name: 'Databases', section: 5 }),
    ],
  }

  it('shows quiz status for lesson-quiz decks and hides poker-only controls', async () => {
    mockApi({
      'GET /api/v1/packs/cloud-infra': cloud,
      'GET /api/v1/packs': [pack(), poker],
      'GET /api/v1/me/settings': { stakes_format: 'online' },
    })
    at('/t/cloud-infra', <Route path="/t/:packSlug" element={<PackPage />} />)

    expect(await screen.findByText('Cloud Architecture')).toBeInTheDocument()
    expect(screen.getByText('mastered · 100%')).toBeInTheDocument()
    expect(screen.getByText('not started')).toBeInTheDocument()
    expect(screen.getByLabelText('Networking mastered')).toBeInTheDocument()
    expect(screen.queryByRole('radiogroup', { name: 'Stakes format' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Networking' })).toHaveAttribute(
      'href',
      '/t/cloud-infra/decks/d1',
    )
    expect(screen.getByRole('link', { name: 'All topics' })).toBeInTheDocument()
  })

  it('draws the quiz score it prints, not long-term mastery', async () => {
    mockApi({
      'GET /api/v1/packs/cloud-infra': {
        ...cloud,
        decks: [deck({ mastery: 0.6, quiz_score: 0.89, quiz_attempts: 1, quiz_mastered: true })],
      },
      'GET /api/v1/packs': [pack(), poker],
      'GET /api/v1/me/settings': {},
    })
    at('/t/cloud-infra', <Route path="/t/:packSlug" element={<PackPage />} />)
    expect(await screen.findByText('mastered · 89%')).toBeInTheDocument()
    const bar = screen.getByRole('progressbar', { name: 'Networking quiz score' })
    expect(bar).toHaveAttribute('aria-valuenow', '89')
    expect(bar.firstElementChild).toHaveStyle({ width: '89%' })
  })

  it('scopes the Study button to the topic', async () => {
    const { calls } = mockApi({
      'GET /api/v1/packs/cloud-infra': cloud,
      'GET /api/v1/packs': [pack(), poker],
      'GET /api/v1/me/settings': {},
      'POST /api/v1/sessions': { id: 's1' },
    })
    const user = userEvent.setup()
    at('/t/cloud-infra', <Route path="/t/:packSlug" element={<PackPage />} />)
    await screen.findByText('Networking')
    const study = screen.getByRole('button', { name: /Study/ })
    await waitFor(() => expect(study).toBeEnabled())
    await user.click(study)
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'review',
      pack_slug: 'cloud-infra',
    })
  })
})

describe('DeckPage (lesson quiz)', () => {
  const detail = (over: Partial<DeckOut> = {}): DeckDetailOut => ({
    ...deck({ builds_on: ['Identity'], ...over }),
    lesson_md: '## Subnets\nA subnet lives in one AZ.',
    pack_slug: 'cloud-infra',
    sections: [],
  })

  function renderDeck() {
    return at(
      '/t/cloud-infra/decks/d1',
      <Route path="/t/:packSlug/decks/:deckId" element={<DeckPage />} />,
    )
  }

  it('shows the theory first and starts a quiz on this deck', async () => {
    const { calls } = mockApi({
      'GET /api/v1/decks/d1': detail(),
      'GET /api/v1/packs/cloud-infra': { ...pack(), decks: [] },
      'GET /api/v1/stats/decks/d1': { deck_id: 'd1', deck_name: 'Networking', cards: [] },
      'POST /api/v1/sessions': { id: 's9' },
    })
    const user = userEvent.setup()
    renderDeck()

    expect(await screen.findByText('Subnets')).toBeInTheDocument()
    expect(screen.getByText('Theory')).toBeInTheDocument()
    expect(screen.getByText('Builds on: Identity')).toBeInTheDocument()
    expect(screen.getByText('Quiz not taken yet')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Start quiz' }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'quiz',
      pack_slug: 'cloud-infra',
      deck_ids: ['d1'],
    })
  })

  it('offers a retake and a missed-only retake after an imperfect quiz', async () => {
    const { calls } = mockApi({
      'GET /api/v1/decks/d1': detail({ quiz_attempts: 1, quiz_score: 0.75, quiz_missed: 1 }),
      'GET /api/v1/packs/cloud-infra': { ...pack(), decks: [] },
      'GET /api/v1/stats/decks/d1': { deck_id: 'd1', deck_name: 'Networking', cards: [] },
      'POST /api/v1/sessions': { id: 's9' },
    })
    const user = userEvent.setup()
    renderDeck()

    expect(await screen.findByText('75% · 1 missed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retake quiz' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'Missed' }))
    await screen.findByText('study page')
    expect(calls.find((c) => c.key === 'POST /api/v1/sessions')?.body).toEqual({
      mode: 'quiz',
      missed_only: true,
      pack_slug: 'cloud-infra',
      deck_ids: ['d1'],
    })
  })
})

describe('QuizSummary', () => {
  const result = (over: Partial<QuizResultOut> = {}): QuizResultOut => ({
    pack_slug: 'cloud-infra',
    section_id: null,
    section_title: null,
    section_score: null,
    section_mastered: false,
    next_section_id: null,
    deck_id: 'd1',
    deck_name: 'Networking',
    total: 4,
    answered: 4,
    correct: 4,
    score: 1,
    missed_only: false,
    deck_score: 1,
    mastered: true,
    missed: [],
    next_deck_id: 'd2',
    ...over,
  })

  it('marks a mastered deck', () => {
    render(<QuizSummary quiz={result()} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
    expect(screen.getByText('Mastered · deck 100%')).toBeInTheDocument()
  })

  it('lists missed questions with the right answer and explanation', () => {
    render(
      <QuizSummary
        quiz={result({
          correct: 3,
          score: 0.75,
          deck_score: 0.75,
          mastered: false,
          missed: [
            {
              card_id: 'c3',
              prompt: 'Replies never arrive. Why?',
              your_answer: 'Security group outbound rule',
              correct_answer: 'NACL blocks ephemeral ports',
              explanation_md: 'NACLs are stateless.',
            },
          ],
        })}
      />,
    )
    expect(screen.getByText('75%')).toBeInTheDocument()
    expect(screen.getByText(/Deck score 75%\. 80% marks it mastered/)).toBeInTheDocument()
    expect(screen.getByText(/retake the missed questions/)).toBeInTheDocument()
    expect(screen.getByText('Security group outbound rule')).toBeInTheDocument()
    expect(screen.getByText('NACL blocks ephemeral ports')).toBeInTheDocument()
    expect(screen.getByText('NACLs are stateless.')).toBeInTheDocument()
  })

  it('credits a missed-only retake to the deck score', () => {
    render(
      <QuizSummary
        quiz={result({ missed_only: true, total: 1, correct: 1, deck_score: 1, mastered: true })}
      />,
    )
    expect(screen.getByText(/missed questions/)).toBeInTheDocument()
    expect(screen.getByText('Mastered · deck 100%')).toBeInTheDocument()
  })

  it('shows unanswered questions on an abandoned quiz', () => {
    render(
      <QuizSummary
        quiz={result({ answered: 1, correct: 1, score: 0.25, deck_score: 0.25, mastered: false })}
      />,
    )
    expect(screen.getByText(/3 unanswered/)).toBeInTheDocument()
    expect(screen.getByText(/Deck score 25%/)).toBeInTheDocument()
  })
})
