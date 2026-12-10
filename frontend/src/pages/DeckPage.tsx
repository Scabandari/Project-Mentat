import {
  ArrowLeft,
  BookOpen,
  CircleCheck,
  ClipboardCheck,
  Dumbbell,
  Play,
  RotateCcw,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import {
  type DeckDetailOut,
  type SessionIn,
  useCreateSessionMutation,
  useGetDeckQuery,
  useGetPackQuery,
} from '@/api'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { CardStats } from '@/features/stats/CardStats'
import { quizStatus } from '@/features/study/quizStatus'

import { ChapterList } from './chapters'

export function DeckPage() {
  const { packSlug = '', deckId = '' } = useParams()
  const navigate = useNavigate()
  const { data: deck, isLoading, isError } = useGetDeckQuery({ deckId })
  const { data: pack } = useGetPackQuery({ slug: packSlug })
  const [createSession, { isLoading: starting }] = useCreateSessionMutation()
  const [error, setError] = useState<string | null>(null)

  async function start(sessionIn: SessionIn) {
    setError(null)
    try {
      const s = await createSession({
        sessionIn: { ...sessionIn, pack_slug: packSlug, deck_ids: [deckId] },
      }).unwrap()
      navigate(`/study/${s.id}`)
    } catch {
      setError(sessionIn.missed_only ? 'Nothing was missed in your last quiz.' : 'Couldn’t start.')
    }
  }

  if (isError) return <p className="text-destructive p-6">Deck not found.</p>
  if (isLoading || !deck) return <p className="text-muted-foreground p-6">Loading…</p>

  const quiz = deck.lesson_style === 'lesson_quiz'
  const newToday = Math.min(deck.new_count, pack?.new_today ?? 0)

  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col gap-5 p-5 pb-32">
      <header className="flex items-start gap-2">
        <Button asChild size="icon" variant="ghost" aria-label="Back">
          <Link to={`/t/${packSlug}`}>
            <ArrowLeft />
          </Link>
        </Button>
        <div className="flex-1">
          <p className="text-muted-foreground text-xs tracking-wide uppercase">
            {pack?.name ?? ''} · {quiz ? 'Deck' : 'Section'} {deck.section}
          </p>
          <h1 className="text-2xl font-bold tracking-tight">{deck.name}</h1>
          <p className="text-muted-foreground text-sm">{deck.description}</p>
          {deck.builds_on.length > 0 && (
            <p className="text-muted-foreground mt-1 text-xs">
              Builds on: {deck.builds_on.join(', ')}
            </p>
          )}
        </div>
      </header>

      {quiz ? <QuizProgress deck={deck} /> : <MasteryProgress deck={deck} />}

      {deck.sections.length > 0 ? (
        <>
          {deck.lesson_md && <Markdown className="prose-sm">{deck.lesson_md}</Markdown>}
          <ChapterList chapters={deck.sections} deckUrl={`/t/${packSlug}/decks/${deckId}`} />
        </>
      ) : deck.lesson_md ? (
        <article className="bg-card rounded-2xl border p-5">
          <div className="text-muted-foreground mb-2 flex items-center gap-2 text-sm">
            <BookOpen className="size-4" /> {quiz ? 'Theory' : 'Lesson'}
          </div>
          <Markdown className="prose-sm prose-table:text-sm">{deck.lesson_md}</Markdown>
        </article>
      ) : (
        <p className="text-muted-foreground text-sm">Lesson coming soon.</p>
      )}

      {error && <p className="text-destructive text-sm">{error}</p>}

      <CardStats deckId={deckId} />

      <div className="bg-background/95 fixed inset-x-0 bottom-0 border-t p-4 backdrop-blur">
        {quiz ? (
          <div className="mx-auto grid max-w-md grid-cols-3 gap-2">
            <Button
              size="lg"
              className="col-span-2"
              disabled={starting || deck.card_count === 0}
              onClick={() => void start({ mode: 'quiz' })}
            >
              <ClipboardCheck />{' '}
              {deck.sections.length > 0
                ? 'Full deck quiz'
                : deck.quiz_attempts
                  ? 'Retake quiz'
                  : 'Start quiz'}
            </Button>
            {deck.quiz_missed > 0 ? (
              <Button
                size="lg"
                variant="secondary"
                disabled={starting}
                onClick={() => void start({ mode: 'quiz', missed_only: true })}
              >
                <RotateCcw /> Missed
              </Button>
            ) : (
              <Button
                size="lg"
                variant="secondary"
                disabled={starting || deck.due_count === 0}
                onClick={() => void start({ mode: 'review' })}
              >
                <Play /> Review
              </Button>
            )}
          </div>
        ) : (
          <div className="mx-auto grid max-w-md grid-cols-3 gap-2">
            <Button
              size="lg"
              disabled={starting || deck.new_count === 0}
              onClick={() => void start({ mode: 'learn' })}
            >
              <BookOpen /> Learn
            </Button>
            <Button
              size="lg"
              variant="secondary"
              disabled={starting || deck.due_count + newToday === 0}
              onClick={() => void start({ mode: 'review' })}
            >
              <Play /> Review
            </Button>
            <Button
              size="lg"
              variant="secondary"
              disabled={starting || deck.card_count === 0}
              onClick={() => void start({ mode: 'drill' })}
            >
              <Dumbbell /> Drill
            </Button>
          </div>
        )}
      </div>
    </main>
  )
}

function MasteryProgress({ deck }: { deck: DeckDetailOut }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="text-muted-foreground flex justify-between text-sm tabular-nums">
        <span>{Math.round(deck.mastery * 100)}% mastered</span>
        <span>
          {deck.card_count} cards · {deck.due_count} due · {deck.new_count} new
        </span>
      </div>
      <Progress value={deck.mastery * 100} />
    </div>
  )
}

function QuizProgress({ deck }: { deck: DeckDetailOut }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="text-muted-foreground flex items-center justify-between text-sm tabular-nums">
        <span className="flex items-center gap-1.5">
          {deck.quiz_mastered && <CircleCheck className="size-4 text-emerald-400" />}
          {deck.quiz_attempts === 0 ? 'Quiz not taken yet' : quizStatus(deck)}
        </span>
        <span>
          {deck.card_count} questions · {deck.due_count} due
        </span>
      </div>
      <Progress value={deck.quiz_score * 100} />
    </div>
  )
}
