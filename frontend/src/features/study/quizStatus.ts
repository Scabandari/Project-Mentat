import type { DeckOut } from '@/api'

/** Lesson-quiz decks report their quiz score instead of due/new counts. */
export function quizStatus(deck: DeckOut) {
  if (deck.quiz_attempts === 0) return 'not started'
  const pct = `${Math.round(deck.quiz_score * 100)}%`
  if (deck.quiz_mastered) return `mastered · ${pct}`
  return deck.quiz_missed ? `${pct} · ${deck.quiz_missed} missed` : pct
}
