from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

Rating = Literal["again", "hard", "good", "easy"]
Mode = Literal["review", "drill", "learn", "quiz"]
LessonStyle = Literal["drill", "lesson_quiz"]
Unlock = Literal["sequential", "open"]
Action = Literal["fold", "call", "raise"]
StakesFormat = Literal["live", "online"]


# ---------- Settings ----------
class SettingsOut(BaseModel):
    stakes_format: StakesFormat = "online"
    daily_new_limit: int = 10
    show_timer: bool = True
    timezone: str = "America/Toronto"


class SettingsIn(BaseModel):
    stakes_format: StakesFormat | None = None
    daily_new_limit: int | None = Field(default=None, ge=0, le=100)
    show_timer: bool | None = None
    timezone: str | None = None


# ---------- Content ----------
class DeckOut(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str
    section: int
    card_count: int
    due_count: int
    new_count: int
    mastery: float  # 0-1: share of cards with FSRS stability ≥ mastery threshold
    locked: (
        bool  # advisory: previous deck < 70% mastery. Never enforced; always false in open packs.
    )
    has_lesson: bool
    lesson_style: LessonStyle
    builds_on: list[str]  # names of soft-prerequisite decks (hint only)
    # Lesson quiz: share of the deck's questions whose latest quiz answer was right (0-1).
    quiz_score: float
    quiz_missed: int  # questions whose latest quiz answer was wrong ("Missed only" retake)
    quiz_attempts: int  # quiz sessions with at least one answer
    quiz_mastered: bool  # quiz_score ≥ QUIZ_PASS; gates nothing
    section_count: int  # chapters; 0 for flat decks


class PackOut(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str
    tagline: str
    features: list[str]
    unlock: Unlock
    deck_count: int
    due_count: int
    new_count: int  # unseen cards in the pack
    new_today: int  # new cards a review session would introduce today (this pack's daily limit)


class PackDetailOut(PackOut):
    decks: list[DeckOut]


class SectionOut(BaseModel):
    """A chapter of a lesson-quiz deck. Scores use the deck rule (latest answer per question)."""

    id: UUID
    slug: str
    title: str
    lesson_md: str
    question_count: int
    quiz_score: float
    quiz_missed: int
    quiz_attempts: int
    quiz_mastered: bool


class DeckDetailOut(DeckOut):
    lesson_md: str | None
    pack_slug: str
    sections: list[SectionOut]  # empty for decks without chapters


# ---------- Sessions ----------
class SessionIn(BaseModel):
    mode: Mode = "review"
    # The topic. None with no deck_ids = an "everything due" review across all packs (no new
    # cards). None with deck_ids = inferred from the decks, which must share one pack.
    pack_slug: str | None = None
    deck_ids: list[UUID] | None = None  # None = every deck in the pack; quiz: exactly one
    new_limit: int | None = Field(default=None, ge=0, le=100)  # None = remaining daily allowance
    missed_only: bool = False  # quiz: re-ask the questions whose latest quiz answer was wrong
    section_id: UUID | None = None  # quiz one chapter; deck_ids may be omitted


class SessionOut(BaseModel):
    id: UUID
    mode: Mode
    pack_slug: str | None
    deck_ids: list[UUID]
    section_id: UUID | None = None
    started_at: datetime
    due_count: int
    new_count: int


# ---------- Problems (discriminated on answer_type) ----------
class Scene(BaseModel):
    hero: list[str] = []
    villain: list[str] = []
    board: list[str] = []
    pot: float | None = None
    bet: float | None = None
    hero_stack: float | None = None
    villain_stack: float | None = None
    street: Literal["preflop", "flop", "turn", "river"] | None = None
    money_format: StakesFormat | None = None  # how to label pot/bet: $ (live) or bb (online)


class ProblemBase(BaseModel):
    instance_id: UUID
    card_id: UUID
    deck_slug: str
    prompt: str
    scene: Scene | None = None
    target_ms: int
    is_new: bool


class Bucket(BaseModel):
    id: int
    label: str
    lo: float
    hi: float


class Choice(BaseModel):
    id: int
    label: str


class BucketProblem(ProblemBase):
    answer_type: Literal["bucket"]
    unit: Literal["percent", "count", "ratio", "chips"]
    buckets: list[Bucket] = Field(min_length=5, max_length=5)


class ChoiceProblem(ProblemBase):
    answer_type: Literal["choice"]
    choices: list[Choice]


class ActionProblem(ProblemBase):
    answer_type: Literal["action"]
    actions: list[Action]


class FlipProblem(ProblemBase):
    answer_type: Literal["flip"]
    # Self-graded, so nothing to hide: the client needs the back to reveal before rating.
    back_md: str


ProblemOut = Annotated[
    BucketProblem | ChoiceProblem | ActionProblem | FlipProblem,
    Field(discriminator="answer_type"),
]


class QueueCounts(BaseModel):
    due: int
    new: int
    reviewed: int


class NextOut(BaseModel):
    problem: ProblemOut | None  # None = session queue is empty
    queue: QueueCounts


# ---------- Answering ----------
class AnswerIn(BaseModel):
    response: int | Action | None = None  # bucket/choice id or action; None for flip
    self_rating: Rating | None = None  # flip only
    latency_ms: int = Field(ge=0, le=3_600_000)


class GradeOut(BaseModel):
    instance_id: UUID
    is_correct: bool | None  # None for self-graded flip cards
    rating: Rating
    correct_response: int | Action | None
    exact_answer: float | str | None
    back_md: str | None
    shortcut: str
    explanation_md: str
    source_url: str | None = None  # documentation backing the answer (authored cards)
    latency_ms: int
    target_ms: int
    next_due: datetime | None  # None when the review didn't touch the schedule (drill)


# ---------- Summary ----------
class DeckStat(BaseModel):
    deck_id: UUID
    deck_name: str
    reviews: int
    accuracy: float
    median_latency_ms: int


class MissedQuestion(BaseModel):
    card_id: UUID
    prompt: str
    your_answer: str | None
    correct_answer: str
    explanation_md: str


class QuizResultOut(BaseModel):
    pack_slug: str
    deck_id: UUID
    deck_name: str
    section_id: UUID | None  # set for a chapter quiz
    section_title: str | None
    section_score: float | None  # the chapter after this session
    section_mastered: bool
    next_section_id: UUID | None  # next chapter in the deck
    total: int
    answered: int
    correct: int
    score: float  # this session: correct / total
    missed_only: bool
    deck_score: float  # the deck after this session: latest answer per question
    mastered: bool  # deck_score ≥ QUIZ_PASS
    missed: list[MissedQuestion]
    next_deck_id: UUID | None  # next deck in the pack's suggested order


class SessionSummaryOut(BaseModel):
    session_id: UUID
    mode: Mode
    reviewed: int
    correct: int
    accuracy: float
    median_latency_ms: int
    duration_s: int
    by_deck: list[DeckStat]
    quiz: QuizResultOut | None = None  # set for quiz sessions


# ---------- Tutor / config ----------
class TutorIn(BaseModel):
    question: str | None = Field(default=None, max_length=500)


class TutorOut(BaseModel):
    message_md: str


class ConfigOut(BaseModel):
    tutor_enabled: bool


# ---------- Stats ----------
class DayStat(BaseModel):
    date: str  # YYYY-MM-DD in the user's timezone
    reviews: int
    correct: int


class DeckStatRow(BaseModel):
    deck_id: UUID
    deck_name: str
    section: int
    reviews: int
    accuracy: float
    median_latency_ms: int
    on_time: float  # share of reviews answered within the card's target time
    mastery: float


class StatsOverviewOut(BaseModel):
    streak_days: int
    reviews_today: int
    due_now: int
    reviews_7d: int
    accuracy_7d: float | None
    median_latency_ms_7d: int | None
    daily: list[DayStat]  # last 14 days, oldest first
    decks: list[DeckStatRow]  # decks with reviews in the last 30 days
    weakest: list[DeckStatRow]  # up to 3, worst first (min 5 reviews)


class CardStatRow(BaseModel):
    card_id: UUID
    slug: str
    label: str
    answer_type: str
    reviews: int
    accuracy: float | None
    median_latency_ms: int | None
    target_ms: int
    state: str  # new | learning | review | relearning
    due: datetime | None
    stability_days: float | None


class DeckStatsOut(BaseModel):
    deck_id: UUID
    deck_name: str
    cards: list[CardStatRow]
