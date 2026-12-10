import { Navigate, useParams } from 'react-router'

import { useGetDeckQuery } from '@/api'

/** `/decks/:deckId` predates topics: look up the deck's pack and move to its URL. */
export function LegacyDeckRedirect() {
  const { deckId = '' } = useParams()
  const { data: deck, isError } = useGetDeckQuery({ deckId })
  if (isError) return <p className="text-destructive p-6">Deck not found.</p>
  if (!deck) return <p className="text-muted-foreground p-6">Loading…</p>
  return <Navigate to={`/t/${deck.pack_slug}/decks/${deck.id}`} replace />
}
