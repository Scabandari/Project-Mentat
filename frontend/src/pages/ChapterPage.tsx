import {
  ArrowLeft,
  BookOpen,
  ChevronRight,
  CircleCheck,
  ClipboardCheck,
  RotateCcw,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { type SessionIn, useCreateSessionMutation, useGetDeckQuery } from '@/api'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { chapterStatus } from '@/features/study/quizStatus'

/** One chapter of a lesson-quiz deck: read it, then quiz it. */
export function ChapterPage() {
  const { packSlug = '', deckId = '', sectionId = '' } = useParams()
  const navigate = useNavigate()
  const { data: deck, isLoading, isError } = useGetDeckQuery({ deckId })
  const [createSession, { isLoading: starting }] = useCreateSessionMutation()
  const [error, setError] = useState<string | null>(null)

  const index = deck?.sections.findIndex((s) => s.id === sectionId) ?? -1
  const chapter = deck?.sections[index]
  const next = deck?.sections[index + 1]
  const deckUrl = `/t/${packSlug}/decks/${deckId}`

  async function start(sessionIn: Partial<SessionIn>) {
    setError(null)
    try {
      const s = await createSession({
        sessionIn: { mode: 'quiz', section_id: sectionId, ...sessionIn },
      }).unwrap()
      navigate(`/study/${s.id}`)
    } catch {
      setError(
        sessionIn.missed_only ? 'Nothing was missed in this chapter.' : 'Couldn’t start the quiz.',
      )
    }
  }

  if (isError) return <p className="text-destructive p-6">Deck not found.</p>
  if (isLoading || !deck) return <p className="text-muted-foreground p-6">Loading…</p>
  if (!chapter) return <p className="text-destructive p-6">Chapter not found.</p>

  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col gap-5 p-5 pb-32">
      <header className="flex items-start gap-2">
        <Button asChild size="icon" variant="ghost" aria-label="Back to deck">
          <Link to={deckUrl}>
            <ArrowLeft />
          </Link>
        </Button>
        <div className="flex-1">
          <p className="text-muted-foreground text-xs tracking-wide uppercase">
            {deck.name} · Chapter {index + 1} of {deck.sections.length}
          </p>
          <h1 className="text-2xl font-bold tracking-tight">{chapter.title}</h1>
          <p className="text-muted-foreground mt-1 flex items-center gap-1.5 text-sm tabular-nums">
            {chapter.quiz_mastered && <CircleCheck className="size-4 text-emerald-400" />}
            {chapter.question_count} questions · {chapterStatus(chapter)}
          </p>
        </div>
      </header>

      <article className="bg-card rounded-2xl border p-5">
        <div className="text-muted-foreground mb-2 flex items-center gap-2 text-sm">
          <BookOpen className="size-4" /> Read first
        </div>
        <Markdown className="prose-sm prose-table:text-sm">{chapter.lesson_md}</Markdown>
      </article>

      {next && (
        <Link
          to={`${deckUrl}/chapters/${next.id}`}
          className="text-muted-foreground flex items-center justify-between rounded-xl border p-4 text-sm"
        >
          <span>
            Next: <span className="text-foreground font-medium">{next.title}</span>
          </span>
          <ChevronRight className="size-4" />
        </Link>
      )}

      {error && <p className="text-destructive text-sm">{error}</p>}

      <div className="bg-background/95 fixed inset-x-0 bottom-0 border-t p-4 backdrop-blur">
        <div className="mx-auto grid max-w-md grid-cols-3 gap-2">
          <Button
            size="lg"
            className={chapter.quiz_missed > 0 ? 'col-span-2' : 'col-span-3'}
            disabled={starting || chapter.question_count === 0}
            onClick={() => void start({})}
          >
            <ClipboardCheck /> {chapter.quiz_attempts ? 'Retake chapter quiz' : 'Quiz this chapter'}
          </Button>
          {chapter.quiz_missed > 0 && (
            <Button
              size="lg"
              variant="secondary"
              disabled={starting}
              onClick={() => void start({ missed_only: true })}
            >
              <RotateCcw /> Missed
            </Button>
          )}
        </div>
      </div>
    </main>
  )
}
