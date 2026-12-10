import { BarChart3, ChevronRight, Play } from 'lucide-react'
import { Link, Navigate, useNavigate } from 'react-router'

import { type PackOut, type SessionIn, useCreateSessionMutation, useListPacksQuery } from '@/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'

export function TopicsPage() {
  const navigate = useNavigate()
  const { data: packs, isLoading, isError } = useListPacksQuery()
  const [createSession, { isLoading: starting }] = useCreateSessionMutation()

  async function start(sessionIn: SessionIn) {
    const s = await createSession({ sessionIn }).unwrap()
    navigate(`/study/${s.id}`)
  }

  // One topic: skip the picker so the app behaves as it did before topics existed.
  const only = packs?.length === 1 ? packs[0] : undefined
  if (only) return <Navigate to={`/t/${only.slug}`} replace />

  const totalDue = packs?.reduce((n, p) => n + p.due_count, 0) ?? 0

  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col gap-5 p-5 pb-10">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Mentat</h1>
          <p className="text-muted-foreground text-sm">Pick a topic.</p>
        </div>
        <Button asChild size="icon" variant="ghost" aria-label="Progress">
          <Link to="/stats">
            <BarChart3 />
          </Link>
        </Button>
      </header>

      {isError && (
        <p className="border-destructive/40 text-destructive rounded-lg border p-4 text-sm">
          Can’t reach the API.
        </p>
      )}
      {isLoading && <p className="text-muted-foreground">Loading…</p>}

      {packs && packs.length > 1 && (
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>All due</CardTitle>
            <CardDescription>
              {totalDue
                ? 'Clear reviews across every topic. No new cards.'
                : 'Nothing due anywhere. Pick a topic to learn something new.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex items-end justify-between gap-4">
            <div className="text-3xl font-semibold text-sky-400 tabular-nums">{totalDue}</div>
            <Button
              size="lg"
              disabled={!totalDue || starting}
              onClick={() => void start({ mode: 'review' })}
            >
              <Play /> Review all
            </Button>
          </CardContent>
        </Card>
      )}

      <section className="flex flex-col gap-2">
        {packs?.map((p) => (
          <TopicRow
            key={p.id}
            pack={p}
            disabled={starting}
            onStudy={() => void start({ mode: 'review', pack_slug: p.slug })}
          />
        ))}
      </section>
    </main>
  )
}

function TopicRow({
  pack,
  disabled,
  onStudy,
}: {
  pack: PackOut
  disabled: boolean
  onStudy: () => void
}) {
  const studyable = pack.due_count + pack.new_today > 0
  return (
    <div className="bg-card relative flex items-center gap-3 rounded-xl border p-4 [&_button]:relative [&_button]:z-10">
      <div className="min-w-0 flex-1">
        <Link to={`/t/${pack.slug}`} className="block font-medium after:absolute after:inset-0">
          {pack.name}
        </Link>
        {pack.tagline && <p className="text-muted-foreground truncate text-sm">{pack.tagline}</p>}
        <p className="text-muted-foreground mt-1 text-xs tabular-nums">
          {pack.due_count} due · {pack.new_today} new today · {pack.deck_count} decks
        </p>
      </div>
      <Button
        size="icon"
        variant="secondary"
        aria-label={`Study ${pack.name}`}
        disabled={!studyable || disabled}
        onClick={onStudy}
      >
        <Play />
      </Button>
      <ChevronRight className="text-muted-foreground size-4" aria-hidden />
    </div>
  )
}
