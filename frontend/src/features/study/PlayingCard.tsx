import { cn } from '@/lib/utils'

const RED = 'text-red-600'
const BLACK = 'text-zinc-900'

// U+FE0E forces text presentation; without it some platforms draw ♥/♦ as colour emoji.
const VS15 = '\uFE0E'

const SUIT: Record<string, { symbol: string; ink: string; name: string }> = {
  s: { symbol: '♠' + VS15, ink: BLACK, name: 'spades' },
  h: { symbol: '♥' + VS15, ink: RED, name: 'hearts' },
  d: { symbol: '♦' + VS15, ink: RED, name: 'diamonds' },
  c: { symbol: '♣' + VS15, ink: BLACK, name: 'clubs' },
}

const RANK: Record<string, string> = { T: '10' }

const SIZE = {
  md: { card: 'h-16 w-11', rank: 'text-sm', corner: 'text-[10px]', pip: 'text-2xl' },
  sm: { card: 'h-12 w-8', rank: 'text-xs', corner: 'text-[8px]', pip: 'text-base' },
} as const

/**
 * Classic playing card: white face, red hearts/diamonds, black spades/clubs.
 * Stays white in dark mode, like a real card on a dark table.
 */
export function PlayingCard({ card, size = 'md' }: { card: string; size?: 'sm' | 'md' }) {
  const rawRank = card[0] ?? '?'
  const rank = RANK[rawRank] ?? rawRank
  const suit = SUIT[card[1] ?? ''] ?? SUIT.s!
  const s = SIZE[size]
  return (
    <div
      role="img"
      aria-label={`${rank} of ${suit.name}`}
      className={cn(
        'relative rounded-md bg-white [font-family:ui-sans-serif,system-ui,sans-serif] font-semibold shadow-sm ring-1 ring-zinc-300 select-none',
        s.card,
        suit.ink,
      )}
    >
      <div aria-hidden className="absolute top-0.5 left-1 flex flex-col items-center leading-none">
        <span className={cn('tracking-tighter', s.rank)}>{rank}</span>
        <span className={s.corner}>{suit.symbol}</span>
      </div>
      <span aria-hidden className={cn('absolute right-1 bottom-0.5 leading-none', s.pip)}>
        {suit.symbol}
      </span>
    </div>
  )
}

export function CardRow({
  cards,
  label,
  size,
}: {
  cards: string[]
  label: string
  size?: 'sm' | 'md'
}) {
  return (
    <div className="flex flex-col items-center gap-1">
      <div className="flex gap-1" aria-label={label}>
        {cards.map((c) => (
          <PlayingCard key={c} card={c} size={size} />
        ))}
      </div>
      <span className="text-muted-foreground text-[10px] tracking-wider uppercase">{label}</span>
    </div>
  )
}
