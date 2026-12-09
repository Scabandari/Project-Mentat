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
        <p className="text-muted-foreground text-sm">{quiz.deck_name}</p>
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
  if (quiz.missed_only) {
    return <p className="text-sm">Missed-question retake. Your best full score is unchanged.</p>
  }
  if (quiz.answered < quiz.total) {
    return <p className="text-sm">Quiz ended early, so it wasn’t recorded.</p>
  }
  if (quiz.passed) {
    return <p className="text-sm font-medium text-emerald-400">Mastered</p>
  }
  return (
    <p className="text-sm">
      {Math.round(QUIZ_PASS * 100)}% marks the deck mastered. Re-read the theory and try again.
    </p>
  )
}
