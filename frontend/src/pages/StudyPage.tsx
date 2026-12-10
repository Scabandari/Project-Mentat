import { Timer, TimerOff, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import {
  type NextOut,
  type SessionSummaryOut,
  useAnswerProblemMutation,
  useCreateSessionMutation,
  useEndSessionMutation,
  useGetSettingsQuery,
  useNextProblemMutation,
  useUpdateSettingsMutation,
} from '@/api'
import { useAppDispatch, useAppSelector } from '@/app/hooks'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import type { Response } from '@/features/study/AnswerInputs'
import { FlipCard, type SelfRating } from '@/features/study/FlipCard'
import { GeneratedCard } from '@/features/study/GeneratedCard'
import { QuizSummary } from '@/features/study/QuizSummary'
import { SessionSummary } from '@/features/study/SessionSummary'
import {
  answerRevealed,
  answerSelected,
  gradeReceived,
  gradingStarted,
  nextRequested,
  problemShown,
  queueEmptied,
  selectFlipLatency,
  sessionStarted,
} from '@/features/study/studySlice'

export function StudyPage() {
  const { sessionId = '' } = useParams()
  const navigate = useNavigate()
  const dispatch = useAppDispatch()
  const study = useAppSelector((s) => s.study)
  const latency = useAppSelector(selectFlipLatency)
  const { data: settings } = useGetSettingsQuery()
  const [updateSettings] = useUpdateSettingsMutation()
  const showTimer = settings?.show_timer ?? true
  const toggleTimer = () => void updateSettings({ settingsIn: { show_timer: !showTimer } })

  const [createSession, { isLoading: restarting }] = useCreateSessionMutation()
  const [nextProblem] = useNextProblemMutation()
  const [answerProblem] = useAnswerProblemMutation()
  const [endSession] = useEndSessionMutation()
  const [current, setCurrent] = useState<NextOut | null>(null)
  const [summary, setSummary] = useState<SessionSummaryOut | null>(null)
  const [error, setError] = useState<string | null>(null)

  const finish = useCallback(async () => {
    const s = await endSession({ sessionId }).unwrap()
    dispatch(queueEmptied())
    setSummary(s)
  }, [dispatch, endSession, sessionId])

  const loadNext = useCallback(async () => {
    dispatch(nextRequested())
    try {
      const res = await nextProblem({ sessionId }).unwrap()
      setCurrent(res)
      if (res.problem) {
        dispatch(problemShown({ instanceId: res.problem.instance_id, at: performance.now() }))
      } else {
        await finish()
      }
    } catch {
      setError('Couldn’t load the next card.')
    }
  }, [dispatch, finish, nextProblem, sessionId])

  useEffect(() => {
    dispatch(sessionStarted(sessionId))
    // Fetching the first card is the external sync this effect exists for. `next` is
    // idempotent server-side, so StrictMode's double-run returns the same card.
    // oxlint-disable-next-line react/set-state-in-effect
    void loadNext()
  }, [dispatch, loadNext, sessionId])

  async function rate(self_rating: SelfRating) {
    const problem = current?.problem
    if (!problem || study.phase !== 'revealed') return
    dispatch(gradingStarted())
    const grade = await answerProblem({
      instanceId: problem.instance_id,
      answerIn: { self_rating, latency_ms: latency },
    }).unwrap()
    dispatch(gradeReceived(grade))
    await loadNext()
  }

  async function choose(response: Response) {
    const problem = current?.problem
    if (!problem || study.phase !== 'question' || study.shownAt === null) return
    const at = performance.now()
    dispatch(answerSelected({ response, at }))
    try {
      const grade = await answerProblem({
        instanceId: problem.instance_id,
        answerIn: { response, latency_ms: Math.round(at - study.shownAt) },
      }).unwrap()
      dispatch(gradeReceived(grade))
    } catch {
      setError('Couldn’t submit your answer.')
    }
  }

  async function quit() {
    if (summary) return navigate('/')
    await finish()
  }

  if (error) {
    return (
      <Shell onClose={() => navigate('/')}>
        <p className="text-destructive">{error}</p>
      </Shell>
    )
  }

  if (summary?.quiz) {
    const quiz = summary.quiz
    const retake = async (missed_only: boolean) => {
      const s = await createSession({
        sessionIn: quiz.section_id
          ? { mode: 'quiz', section_id: quiz.section_id, missed_only }
          : { mode: 'quiz', deck_ids: [quiz.deck_id], missed_only },
      }).unwrap()
      navigate(`/study/${s.id}`)
    }
    const deckUrl = `/t/${quiz.pack_slug}/decks/${quiz.deck_id}`
    const backUrl = quiz.section_id ? `${deckUrl}/chapters/${quiz.section_id}` : deckUrl
    const next = quiz.section_id
      ? quiz.next_section_id
        ? { to: `${deckUrl}/chapters/${quiz.next_section_id}`, label: 'Next chapter' }
        : { to: deckUrl, label: 'Back to deck' }
      : quiz.next_deck_id
        ? { to: `/decks/${quiz.next_deck_id}`, label: 'Next deck' }
        : { to: deckUrl, label: 'Done' }
    return (
      <Shell onClose={() => navigate(backUrl)}>
        <QuizSummary quiz={quiz} />
        <div className="mt-6 grid grid-cols-2 gap-2">
          <Button
            size="lg"
            variant="secondary"
            disabled={restarting}
            onClick={() => void retake(false)}
          >
            Retake
          </Button>
          {quiz.missed.length > 0 ? (
            <Button
              size="lg"
              variant="secondary"
              disabled={restarting}
              onClick={() => void retake(true)}
            >
              Missed only
            </Button>
          ) : (
            <Button asChild size="lg" variant="secondary">
              <Link to={backUrl}>{quiz.section_id ? 'Back to chapter' : 'Back to deck'}</Link>
            </Button>
          )}
          <Button asChild size="lg" className="col-span-2">
            <Link to={next.to}>{next.label}</Link>
          </Button>
        </div>
      </Shell>
    )
  }

  if (summary) {
    return (
      <Shell onClose={() => navigate('/')}>
        <SessionSummary summary={summary} />
        <Button asChild size="lg" className="mt-6 w-full">
          <Link to="/">Done</Link>
        </Button>
      </Shell>
    )
  }

  const q = current?.queue
  const remaining = q ? q.due + q.new : 0
  const total = q ? q.reviewed + remaining : 0
  const drill = Boolean(q && current?.problem && remaining === 0 && total === q.reviewed)
  const problem = current?.problem

  return (
    <Shell
      onClose={() => void quit()}
      progress={drill ? undefined : total ? (q!.reviewed / total) * 100 : 0}
      counter={q ? (drill ? `${q.reviewed} done` : `${q.reviewed} / ${total}`) : undefined}
      timer={{ shown: showTimer, onToggle: toggleTimer }}
    >
      {problem?.answer_type === 'flip' ? (
        <FlipCard
          key={problem.instance_id}
          problem={problem}
          revealed={study.phase === 'revealed' || study.phase === 'grading'}
          busy={study.phase === 'grading' || study.phase === 'loading'}
          showTimer={showTimer}
          onReveal={() => dispatch(answerRevealed({ at: performance.now() }))}
          onRate={(r) => void rate(r)}
        />
      ) : problem ? (
        <GeneratedCard
          key={problem.instance_id}
          problem={problem}
          selected={study.selected}
          grade={study.lastGrade}
          busy={study.phase === 'loading' || study.phase === 'grading'}
          showTimer={showTimer}
          onAnswer={(r) => void choose(r)}
          onContinue={() => void loadNext()}
        />
      ) : (
        <p className="text-muted-foreground">Loading…</p>
      )}
    </Shell>
  )
}

function Shell({
  children,
  onClose,
  progress,
  counter,
  timer,
}: {
  children: React.ReactNode
  onClose: () => void
  progress?: number
  counter?: string
  timer?: { shown: boolean; onToggle: () => void }
}) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col gap-4 p-5">
      <div className="flex items-center gap-3">
        <Button size="icon" variant="ghost" aria-label="End session" onClick={onClose}>
          <X />
        </Button>
        {progress !== undefined ? (
          <Progress value={progress} className="flex-1" />
        ) : (
          <div className="flex-1" />
        )}
        {counter && <span className="text-muted-foreground text-xs tabular-nums">{counter}</span>}
        {timer && (
          <Button
            size="icon"
            variant="ghost"
            aria-label={timer.shown ? 'Hide timer' : 'Show timer'}
            aria-pressed={timer.shown}
            title={timer.shown ? 'Hide timer' : 'Show timer'}
            onClick={timer.onToggle}
          >
            {timer.shown ? <Timer /> : <TimerOff />}
          </Button>
        )}
      </div>
      <div className="flex flex-1 flex-col">{children}</div>
    </main>
  )
}
