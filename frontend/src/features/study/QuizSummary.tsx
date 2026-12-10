import { CircleCheck, CircleX } from 'lucide-react'

import type { QuizResultOut } from '@/api'
import { Markdown } from '@/components/Markdown'
import { cn } from '@/lib/utils'

export const QUIZ_PASS = 0.8

export function QuizSummary({ quiz }: { quiz: QuizResultOut }) {
  const pct = Math.round(quiz.score * 100)
  const unfinished = quiz.answered < quiz.total
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col items-center gap-2 text-center">
        <p className="text-muted-foreground text-sm">
          {quiz.section_title ? `${quiz.deck_name} · ${quiz.section_title}` : quiz.deck_name}
        </p>
        <div
          className={cn(
            'text-5xl font-bold tabular-nums',
            quiz.score >= QUIZ_PASS ? 'text-emerald-400' : 'text-amber-400',
          )}
        >
          {pct}%
        </div>
        <p className="text-muted-foreground text-sm tabular-nums">
          {quiz.correct} of {quiz.total} correct
          {quiz.missed_only && ' (missed questions)'}
          {unfinished && ` · ${quiz.total - quiz.answered} unanswered`}
        </p>
        <Verdict quiz={quiz} />
      </div>

      {quiz.missed.length > 0 && (
        <section className="flex flex-col gap-3">
          <h3 className="text-muted-foreground text-sm font-medium">Review what you missed</h3>
          <ul className="flex flex-col gap-3">
            {quiz.missed.map((m) => (
              <li key={m.card_id} className="bg-card flex flex-col gap-2 rounded-xl border p-4">
                <Markdown className="prose-sm font-medium">{m.prompt}</Markdown>
                {m.your_answer && (
                  <p className="flex items-start gap-1.5 text-sm text-red-300">
                    <CircleX className="mt-0.5 size-4 shrink-0" /> {m.your_answer}
                  </p>
                )}
                <p className="flex items-start gap-1.5 text-sm text-emerald-300">
                  <CircleCheck className="mt-0.5 size-4 shrink-0" /> {m.correct_answer}
                </p>
                <Markdown className="prose-sm text-muted-foreground">{m.explanation_md}</Markdown>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

function Verdict({ quiz }: { quiz: QuizResultOut }) {
  const deck = `deck ${Math.round(quiz.deck_score * 100)}%`
  const pass = `${Math.round(QUIZ_PASS * 100)}%`
  if (quiz.section_id) {
    const chapter = `Chapter ${Math.round((quiz.section_score ?? 0) * 100)}%`
    if (quiz.section_mastered) {
      return (
        <p className="text-sm font-medium text-emerald-400">
          {chapter} ✓ · {quiz.mastered ? `Mastered · ${deck}` : deck}
        </p>
      )
    }
    return (
      <p className="text-sm">
        {chapter} · {deck}. {pass} marks it done
        {quiz.missed.length > 0 ? ': retake the missed questions to close the gap.' : '.'}
      </p>
    )
  }
  if (quiz.mastered) {
    return <p className="text-sm font-medium text-emerald-400">Mastered · {deck}</p>
  }
  return (
    <p className="text-sm">
      Deck score {Math.round(quiz.deck_score * 100)}%. {pass} marks it mastered
      {quiz.missed.length > 0 ? ': retake the missed questions to close the gap.' : '.'}
    </p>
  )
}
