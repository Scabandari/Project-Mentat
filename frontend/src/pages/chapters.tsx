import { ChevronRight, CircleCheck } from 'lucide-react'
import { Link } from 'react-router'

import type { SectionOut } from '@/api'
import { chapterStatus } from '@/features/study/quizStatus'

/** The deck page's table of contents for lesson-quiz decks. */
export function ChapterList({ chapters, deckUrl }: { chapters: SectionOut[]; deckUrl: string }) {
  return (
    <ol className="flex flex-col gap-2" aria-label="Chapters">
      {chapters.map((c, i) => (
        <li key={c.id}>
          <Link
            to={`${deckUrl}/chapters/${c.id}`}
            className="bg-card flex items-center gap-3 rounded-xl border p-4"
          >
            <span className="text-muted-foreground w-5 shrink-0 text-sm tabular-nums">{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">{c.title}</span>
              <span className="text-muted-foreground text-xs tabular-nums">
                {c.question_count} questions · {chapterStatus(c)}
              </span>
            </span>
            {c.quiz_mastered && (
              <CircleCheck className="size-5 text-emerald-400" aria-label={`${c.title} mastered`} />
            )}
            <ChevronRight className="text-muted-foreground size-4" aria-hidden />
          </Link>
        </li>
      ))}
    </ol>
  )
}
