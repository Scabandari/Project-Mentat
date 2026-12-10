"""Study sessions: queue selection, problem instances, grading, FSRS updates, summaries."""

import random
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import Select, and_, func, literal_column, select
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.generators.base import GenContext, generate
from app.models import (
    AnswerType,
    Card,
    CardKind,
    CardState,
    Deck,
    DeckSection,
    Pack,
    ProblemInstance,
    Review,
    StudyMode,
    StudySession,
    UserCardState,
)
from app.schemas.study import (
    AnswerIn,
    DeckStat,
    GradeOut,
    MissedQuestion,
    NextOut,
    ProblemOut,
    QueueCounts,
    QuizResultOut,
    SessionIn,
    SessionOut,
    SessionSummaryOut,
)
from app.services.scheduling import (
    LEARN_AHEAD_SECONDS,
    RATING_VALUE,
    RatingName,
    auto_rating,
    schedule,
    snapshot,
)
from app.services.settings import get_settings

LEARN_DEFAULT_NEW = 5
# Don't introduce new cards while this many are still being (re)learned.
MAX_IN_FLIGHT = 3
# A full-deck lesson quiz at or above this score marks the deck as passed ("Mastered").
QUIZ_PASS = 0.8
_problem_adapter: TypeAdapter[Any] = TypeAdapter(ProblemOut)


# ---------------------------------------------------------------- helpers
def _start_of_day_utc(now: datetime, tz: str) -> datetime:
    local = now.astimezone(ZoneInfo(tz))
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(now.tzinfo)


async def daily_new_remaining(
    session: AsyncSession, user_id: UUID, now: datetime, pack_id: UUID | None = None
) -> int:
    """New cards a review/learn session may still introduce today. Each pack has its own
    allowance (`daily_new_limit` each), so one topic never starves another. Cards first met
    in a quiz don't count: a quiz always covers the whole deck."""
    settings = await get_settings(session, user_id)
    q = (
        select(func.count(Review.id))
        .join(StudySession, StudySession.id == Review.session_id)
        .where(
            Review.user_id == user_id,
            Review.counted_for_srs.is_(True),
            Review.state_before.is_(None),
            Review.created_at >= _start_of_day_utc(now, settings.timezone),
            StudySession.mode != StudyMode.quiz,
        )
    )
    if pack_id is not None:
        q = (
            q.join(Card, Card.id == Review.card_id)
            .join(Deck, Deck.id == Card.deck_id)
            .where(Deck.pack_id == pack_id)
        )
    introduced = await session.scalar(q)
    return max(0, settings.daily_new_limit - (introduced or 0))


def _active_cards(deck_ids: list[UUID]) -> Select[Card]:
    return select(Card).where(Card.deck_id.in_(deck_ids), Card.is_active.is_(True))


def _with_state(q: Select[Card], user_id: UUID) -> Select[Card]:
    return q.join(
        UserCardState, and_(UserCardState.card_id == Card.id, UserCardState.user_id == user_id)
    )


def _without_state(q: Select[Card], user_id: UUID) -> Select[Card]:
    return q.outerjoin(
        UserCardState, and_(UserCardState.card_id == Card.id, UserCardState.user_id == user_id)
    ).where(UserCardState.card_id.is_(None))


async def _count(session: AsyncSession, q: Select[Card]) -> int:
    return (await session.scalar(select(func.count()).select_from(q.subquery()))) or 0


async def _get_session(session: AsyncSession, user_id: UUID, session_id: UUID) -> StudySession:
    s = await session.get(StudySession, session_id)
    if s is None or s.user_id != user_id:
        raise HTTPException(404, "Session not found")
    return s


async def _new_served(session: AsyncSession, s: StudySession) -> int:
    """New cards already *answered* in this session. The pending card still counts as
    remaining, so queue counts include the card on screen."""
    n = await session.scalar(
        select(func.count(ProblemInstance.id)).where(
            ProblemInstance.session_id == s.id,
            ProblemInstance.is_new.is_(True),
            ProblemInstance.answered_at.is_not(None),
        )
    )
    return n or 0


# ---------------------------------------------------------------- create
async def _resolve_scope(session: AsyncSession, body: SessionIn) -> tuple[Pack | None, list[UUID]]:
    pack: Pack | None = None
    if body.pack_slug:
        pack = await session.scalar(select(Pack).where(Pack.slug == body.pack_slug))
        if pack is None:
            raise HTTPException(404, f"Pack '{body.pack_slug}' not found")

    if body.deck_ids:
        rows = (
            await session.execute(select(Deck.id, Deck.pack_id).where(Deck.id.in_(body.deck_ids)))
        ).all()
        missing = set(body.deck_ids) - {r.id for r in rows}
        if missing:
            raise HTTPException(404, f"Unknown deck ids: {sorted(map(str, missing))}")
        pack_ids = {r.pack_id for r in rows}
        if pack is not None and pack_ids != {pack.id}:
            raise HTTPException(422, f"Decks must belong to pack '{pack.slug}'")
        if pack is None:
            if len(pack_ids) > 1:
                raise HTTPException(422, "Decks span several packs; start one session per pack")
            pack = await session.get_one(Pack, next(iter(pack_ids)))
        return pack, list(dict.fromkeys(body.deck_ids))

    q = select(Deck.id).join(Pack, Pack.id == Deck.pack_id).order_by(Pack.name, Deck.position)
    if pack is not None:
        q = q.where(Deck.pack_id == pack.id)
    return pack, list(await session.scalars(q))


async def _scope_card_ids(
    session: AsyncSession, deck_id: UUID, section_id: UUID | None = None
) -> list[UUID]:
    """Active cards of a deck, or of one of its chapters, in quiz order."""
    q = select(Card.id).where(Card.deck_id == deck_id, Card.is_active.is_(True))
    if section_id is not None:
        q = q.where(Card.section_id == section_id)
    return list(await session.scalars(q.order_by(Card.position)))


@dataclass(frozen=True)
class DeckQuizStats:
    score: float  # share of the deck's active questions whose latest quiz answer was right
    missed: int  # questions whose latest quiz answer was wrong
    attempts: int  # quiz sessions with at least one answer


async def _latest_quiz_answers(
    session: AsyncSession, user_id: UUID, deck_ids: list[UUID]
) -> dict[UUID, tuple[UUID, UUID | None, bool]]:
    """card_id -> (deck_id, section_id, is_correct) of the card's most recent quiz answer."""
    rows = (
        await session.execute(
            select(Review.card_id, Card.deck_id, Card.section_id, Review.is_correct)
            .join(StudySession, StudySession.id == Review.session_id)
            .join(Card, Card.id == Review.card_id)
            .where(
                Review.user_id == user_id,
                StudySession.mode == StudyMode.quiz,
                Card.deck_id.in_(deck_ids),
                Card.is_active.is_(True),
            )
            .ext(distinct_on(Review.card_id))
            # uuid7 ids are time-ordered: the tie-breaker for answers in the same instant.
            .order_by(Review.card_id, Review.created_at.desc(), Review.id.desc())
        )
    ).all()
    return {r.card_id: (r.deck_id, r.section_id, bool(r.is_correct)) for r in rows}


async def deck_quiz_stats(
    session: AsyncSession, user_id: UUID, deck_ids: list[UUID]
) -> dict[UUID, DeckQuizStats]:
    if not deck_ids:
        return {}
    latest = await _latest_quiz_answers(session, user_id, deck_ids)
    sizes: dict[UUID, int] = {
        deck_id: n
        for deck_id, n in (
            await session.execute(
                select(Card.deck_id, func.count(Card.id))
                .where(Card.deck_id.in_(deck_ids), Card.is_active.is_(True))
                .group_by(Card.deck_id)
            )
        ).all()
    }
    # A quiz has exactly one deck. Postgres arrays are 1-based.
    first_deck = literal_column("study_sessions.deck_ids[1]", type_=PG_UUID(as_uuid=True))
    attempts: dict[UUID, int] = {
        deck_id: n
        for deck_id, n in (
            await session.execute(
                select(first_deck, func.count(func.distinct(StudySession.id)))
                .join(Review, Review.session_id == StudySession.id)
                .where(
                    StudySession.user_id == user_id,
                    StudySession.mode == StudyMode.quiz,
                    first_deck.in_(deck_ids),
                )
                .group_by(first_deck)
            )
        ).all()
    }
    out = {}
    for deck_id in deck_ids:
        answers = [ok for d, _, ok in latest.values() if d == deck_id]
        size = sizes.get(deck_id, 0)
        out[deck_id] = DeckQuizStats(
            score=round(sum(answers) / size, 3) if size else 0.0,
            missed=answers.count(False),
            attempts=attempts.get(deck_id, 0),
        )
    return out


async def section_quiz_stats(
    session: AsyncSession, user_id: UUID, deck_id: UUID
) -> dict[UUID, DeckQuizStats]:
    """Per-chapter quiz stats for one deck (same rule as the deck score)."""
    latest = await _latest_quiz_answers(session, user_id, [deck_id])
    sizes: dict[UUID, int] = {
        section_id: n
        for section_id, n in (
            await session.execute(
                select(Card.section_id, func.count(Card.id))
                .where(
                    Card.deck_id == deck_id,
                    Card.is_active.is_(True),
                    Card.section_id.is_not(None),
                )
                .group_by(Card.section_id)
            )
        ).all()
        if section_id is not None
    }
    attempts: dict[UUID, int] = {
        section_id: n
        for section_id, n in (
            await session.execute(
                select(StudySession.section_id, func.count(func.distinct(StudySession.id)))
                .join(Review, Review.session_id == StudySession.id)
                .where(
                    StudySession.user_id == user_id,
                    StudySession.mode == StudyMode.quiz,
                    StudySession.section_id.in_(list(sizes)),
                )
                .group_by(StudySession.section_id)
            )
        ).all()
        if section_id is not None
    }
    out = {}
    for section_id, size in sizes.items():
        answers = [ok for _, sec, ok in latest.values() if sec == section_id]
        out[section_id] = DeckQuizStats(
            score=round(sum(answers) / size, 3) if size else 0.0,
            missed=answers.count(False),
            attempts=attempts.get(section_id, 0),
        )
    return out


async def _quiz_card_ids(
    session: AsyncSession,
    user_id: UUID,
    deck_id: UUID,
    missed_only: bool,
    section_id: UUID | None = None,
) -> list[UUID]:
    scope = await _scope_card_ids(session, deck_id, section_id)
    if not missed_only:
        return scope
    latest = await _latest_quiz_answers(session, user_id, [deck_id])
    return [c for c in scope if c in latest and not latest[c][2]]


async def create_session(
    session: AsyncSession, user_id: UUID, now: datetime, body: SessionIn
) -> SessionOut:
    section: DeckSection | None = None
    if body.section_id is not None:
        if body.mode != "quiz":
            raise HTTPException(422, "section_id applies to quiz sessions")
        section = await session.get(DeckSection, body.section_id)
        if section is None:
            raise HTTPException(404, "Chapter not found")
        if body.deck_ids and body.deck_ids != [section.deck_id]:
            raise HTTPException(422, "The chapter belongs to a different deck")
        body = body.model_copy(update={"deck_ids": [section.deck_id]})
    pack, deck_ids = await _resolve_scope(session, body)
    mode = StudyMode(body.mode)
    if body.missed_only and mode is not StudyMode.quiz:
        raise HTTPException(422, "missed_only applies to quiz sessions")

    card_ids: list[UUID] | None = None
    if mode is StudyMode.quiz:
        if not body.deck_ids or len(deck_ids) != 1:
            raise HTTPException(422, "A quiz covers exactly one deck")
        card_ids = await _quiz_card_ids(
            session, user_id, deck_ids[0], body.missed_only, body.section_id
        )
        if not card_ids:
            raise HTTPException(409, "Nothing to quiz")
        new_limit = len(card_ids)
    elif mode is StudyMode.review:
        # A cross-topic review only clears what's due: new material is a per-topic choice.
        allowance = (
            await daily_new_remaining(session, user_id, now, pack.id) if pack is not None else 0
        )
        new_limit = min(body.new_limit if body.new_limit is not None else allowance, allowance)
    elif mode is StudyMode.learn:
        new_limit = body.new_limit if body.new_limit is not None else LEARN_DEFAULT_NEW
    else:
        new_limit = 0

    s = StudySession(
        user_id=user_id,
        mode=mode,
        pack_id=pack.id if pack is not None else None,
        deck_ids=deck_ids,
        card_ids=card_ids,
        section_id=body.section_id,
        new_limit=new_limit,
        started_at=now,
    )
    session.add(s)
    await session.commit()
    q = await _queue_counts(session, user_id, now, s)
    return SessionOut(
        id=s.id,
        mode=s.mode.value,
        pack_slug=pack.slug if pack is not None else None,
        deck_ids=deck_ids,
        section_id=body.section_id,
        started_at=now,
        due_count=q.due,
        new_count=q.new,
    )


# ---------------------------------------------------------------- queue
async def _queue_counts(
    session: AsyncSession, user_id: UUID, now: datetime, s: StudySession
) -> QueueCounts:
    reviewed = (
        await session.scalar(select(func.count(Review.id)).where(Review.session_id == s.id))
    ) or 0
    if s.mode is StudyMode.drill:
        return QueueCounts(due=0, new=0, reviewed=reviewed)
    if s.mode is StudyMode.quiz:  # progress = question N of M
        return QueueCounts(due=0, new=max(0, len(s.card_ids or []) - reviewed), reviewed=reviewed)
    due = 0
    if s.mode is StudyMode.review:
        due = await _count(
            session,
            _with_state(_active_cards(s.deck_ids), user_id).where(UserCardState.due <= now),
        )
    available_new = await _count(session, _without_state(_active_cards(s.deck_ids), user_id))
    new = max(0, min(s.new_limit - await _new_served(session, s), available_new))
    return QueueCounts(due=due, new=new, reviewed=reviewed)


async def _pick_card(
    session: AsyncSession, user_id: UUID, now: datetime, s: StudySession
) -> tuple[Card, bool] | None:
    if s.mode is StudyMode.quiz:
        return await _pick_quiz_card(session, user_id, s)

    base = _active_cards(s.deck_ids)
    learning_states = [CardState.learning, CardState.relearning]

    if s.mode is StudyMode.drill:
        last = await session.scalar(
            select(ProblemInstance.card_id)
            .where(ProblemInstance.session_id == s.id)
            .order_by(ProblemInstance.created_at.desc())
            .limit(1)
        )
        q = base.where(Card.id != last) if last else base
        card = await session.scalar(q.order_by(func.random()).limit(1))
        card = card or await session.scalar(base.limit(1))
        return (card, False) if card else None

    # 1. Cards just missed / still being learned, once due: always first.
    learning_due = await session.scalar(
        _with_state(base, user_id)
        .where(UserCardState.state.in_(learning_states), UserCardState.due <= now)
        .order_by(UserCardState.due)
        .limit(1)
    )
    if learning_due:
        return learning_due, False

    # 2. Regular due reviews.
    if s.mode is StudyMode.review:
        due = await session.scalar(
            _with_state(base, user_id)
            .where(UserCardState.state == CardState.review, UserCardState.due <= now)
            .order_by(UserCardState.due)
            .limit(1)
        )
        if due:
            return due, False

    # 3. New cards, only while few cards are still unsettled.
    in_flight = await _count(
        session, _with_state(base, user_id).where(UserCardState.state.in_(learning_states))
    )
    if in_flight < MAX_IN_FLIGHT and await _new_served(session, s) < s.new_limit:
        new = await session.scalar(
            _without_state(base, user_id)
            .join(Deck, Deck.id == Card.deck_id)
            .order_by(Deck.position, Card.position)
            .limit(1)
        )
        if new:
            return new, True

    # 4. Nothing else to do: pull learning cards forward instead of ending.
    ahead = await session.scalar(
        _with_state(base, user_id)
        .where(
            UserCardState.state.in_(learning_states),
            UserCardState.due <= now + timedelta(seconds=LEARN_AHEAD_SECONDS),
        )
        .order_by(UserCardState.due)
        .limit(1)
    )
    return (ahead, False) if ahead else None


async def _pick_quiz_card(
    session: AsyncSession, user_id: UUID, s: StudySession
) -> tuple[Card, bool] | None:
    """Quiz: each planned card once, in planned order (easiest first)."""
    asked = set(
        await session.scalars(
            select(ProblemInstance.card_id).where(ProblemInstance.session_id == s.id)
        )
    )
    for card_id in s.card_ids or []:
        if card_id in asked:
            continue
        card = await session.get(Card, card_id)
        if card is None or not card.is_active:
            continue
        return card, await session.get(UserCardState, (user_id, card.id)) is None
    return None


def _render_static(card: Card) -> tuple[dict[str, Any], dict[str, Any]]:
    return {"prompt": card.front_md or ""}, {"back_md": card.back_md or ""}


def _render_static_choice(
    card: Card, seed: int
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Authored multiple choice. The order is shuffled from the stored seed, so position is
    never a tell and the instance is reproducible."""
    labels: list[str] = list(card.params["choices"])
    order = list(range(len(labels)))
    random.Random(seed).shuffle(order)
    choices = [{"id": i, "label": labels[j]} for i, j in enumerate(order)]
    key = {
        "response": order.index(int(card.params["correct"])),
        "exact": None,
        "shortcut": "",
        "explanation_md": card.back_md or "",
        "source_url": card.params.get("source"),
    }
    return {"prompt": card.front_md or ""}, key, choices


def level_for(state: UserCardState | None) -> int:
    """Difficulty ramp: L1 until FSRS expects ~3 days' retention, L3 from ~3 weeks."""
    if state is None or state.stability is None or state.state is not CardState.review:
        return 1
    return 1 if state.stability < 3 else 2 if state.stability < 21 else 3


def _render_generator(
    card: Card, seed: int, ctx: GenContext
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]] | None]:
    inst = generate(card.generator_key or "", seed, card.params, ctx)
    scene = dict(inst.scene) if inst.scene else None
    if scene and scene.get("pot") is not None:
        scene["money_format"] = ctx.stakes_format
    prompt: dict[str, Any] = {"prompt": inst.prompt, "scene": scene}
    if inst.unit:
        prompt["unit"] = inst.unit
    if inst.actions:
        prompt["actions"] = inst.actions
    key = {
        "response": inst.correct,
        "exact": inst.exact,
        "shortcut": inst.shortcut,
        "explanation_md": inst.explanation_md,
        "level": ctx.level,
        "stakes_format": ctx.stakes_format,
    }
    return prompt, key, inst.buckets or inst.choices


def _problem_out(inst: ProblemInstance, card: Card, deck_slug: str) -> Any:
    payload: dict[str, Any] = {
        "answer_type": card.answer_type.value,
        "instance_id": inst.id,
        "card_id": card.id,
        "deck_slug": deck_slug,
        "target_ms": card.target_ms,
        "is_new": inst.is_new,
        **inst.prompt,
    }
    if card.answer_type is AnswerType.flip:
        payload["back_md"] = inst.answer_key.get("back_md", "")
    if inst.choices is not None:
        payload["choices" if card.answer_type is AnswerType.choice else "buckets"] = inst.choices
    return _problem_adapter.validate_python(payload)


async def next_problem(
    session: AsyncSession, user_id: UUID, now: datetime, session_id: UUID
) -> NextOut:
    s = await _get_session(session, user_id, session_id)
    if s.ended_at is not None:
        raise HTTPException(409, "Session has ended")

    pending = await session.scalar(
        select(ProblemInstance).where(
            ProblemInstance.session_id == s.id, ProblemInstance.answered_at.is_(None)
        )
    )
    if pending is None:
        picked = await _pick_card(session, user_id, now, s)
        if picked is None:
            return NextOut(problem=None, queue=await _queue_counts(session, user_id, now, s))
        card, is_new = picked
        seed = random.getrandbits(62)
        choices: list[dict[str, Any]] | None = None
        if card.kind is CardKind.static and card.answer_type is AnswerType.choice:
            prompt, key, choices = _render_static_choice(card, seed)
        elif card.kind is CardKind.static:
            prompt, key = _render_static(card)
        else:
            state = await session.get(UserCardState, (user_id, card.id))
            settings = await get_settings(session, user_id)
            ctx = GenContext(stakes_format=settings.stakes_format, level=level_for(state))
            prompt, key, choices = _render_generator(card, seed, ctx)
        pending = ProblemInstance(
            created_at=now,
            user_id=user_id,
            card_id=card.id,
            session_id=s.id,
            seed=seed,
            is_new=is_new,
            prompt=prompt,
            answer_key=key,
            choices=choices,
        )
        session.add(pending)
        await session.commit()

    card = await session.get_one(Card, pending.card_id)
    deck = await session.get_one(Deck, card.deck_id)
    queue = await _queue_counts(session, user_id, now, s)
    return NextOut(problem=_problem_out(pending, card, deck.slug), queue=queue)


# ---------------------------------------------------------------- answer
async def answer(
    session: AsyncSession, user_id: UUID, now: datetime, instance_id: UUID, body: AnswerIn
) -> GradeOut:
    inst = await session.scalar(
        select(ProblemInstance).where(ProblemInstance.id == instance_id).with_for_update()
    )
    if inst is None or inst.user_id != user_id:
        raise HTTPException(404, "Problem not found")
    if inst.answered_at is not None:
        raise HTTPException(409, "Problem already answered")
    s = await _get_session(session, user_id, inst.session_id)
    if s.ended_at is not None:
        raise HTTPException(409, "Session has ended")
    card = await session.get_one(Card, inst.card_id)

    rating: RatingName
    is_correct: bool | None
    correct_response = inst.answer_key.get("response")
    if card.answer_type is AnswerType.flip:
        if body.self_rating is None:
            raise HTTPException(422, "Flip cards require self_rating")
        rating, is_correct = body.self_rating, None
    else:
        if body.response is None:
            raise HTTPException(422, "This card requires a response")
        is_correct = body.response == correct_response
        rating = auto_rating(is_correct, body.latency_ms, card.target_ms)

    row = await session.scalar(
        select(UserCardState)
        .where(UserCardState.user_id == user_id, UserCardState.card_id == card.id)
        .with_for_update()
    )
    # Drill never schedules. Every quiz answer does, retakes included: a miss is real signal,
    # and FSRS gives little extra stability to a right answer minutes after the last one.
    counted = s.mode is not StudyMode.drill
    before = snapshot(row)
    next_due: datetime | None = None
    if counted:
        result = schedule(row, rating, now)
        if row is None:
            row = UserCardState(user_id=user_id, card_id=card.id, reps=0, lapses=0, level=1)
            session.add(row)
        elif row.state is CardState.review and rating == "again":
            row.lapses += 1
        row.state, row.step = result.state, result.step
        row.stability, row.difficulty = result.stability, result.difficulty
        row.due, row.last_review = result.due, result.last_review
        row.reps += 1
        next_due = result.due

    session.add(
        Review(
            user_id=user_id,
            card_id=card.id,
            instance_id=inst.id,
            session_id=s.id,
            response={"response": body.response, "self_rating": body.self_rating},
            is_correct=is_correct if is_correct is not None else rating != "again",
            rating=RATING_VALUE[rating],
            latency_ms=body.latency_ms,
            counted_for_srs=counted,
            state_before=before,
            state_after=snapshot(row) if counted else before,
            created_at=now,
        )
    )
    inst.answered_at = now
    await session.commit()

    return GradeOut(
        instance_id=inst.id,
        is_correct=is_correct,
        rating=rating,
        correct_response=correct_response,
        exact_answer=inst.answer_key.get("exact"),
        back_md=inst.answer_key.get("back_md"),
        shortcut=inst.answer_key.get("shortcut", ""),
        explanation_md=inst.answer_key.get("explanation_md", ""),
        source_url=inst.answer_key.get("source_url"),
        latency_ms=body.latency_ms,
        target_ms=card.target_ms,
        next_due=next_due,
    )


# ---------------------------------------------------------------- end
async def end_session(
    session: AsyncSession, user_id: UUID, now: datetime, session_id: UUID
) -> SessionSummaryOut:
    s = await _get_session(session, user_id, session_id)
    if s.ended_at is None:
        s.ended_at = now
        await session.commit()
    quiz = await _quiz_result(session, user_id, s) if (s.mode is StudyMode.quiz) else None

    rows = (
        await session.execute(
            select(Deck.id, Deck.name, Review.is_correct, Review.latency_ms)
            .join(Card, Card.id == Review.card_id)
            .join(Deck, Deck.id == Card.deck_id)
            .where(Review.session_id == s.id)
            .order_by(Deck.position)
        )
    ).all()

    by_deck: dict[UUID, list[tuple[str, bool, int]]] = {}
    for deck_id, name, ok, lat in rows:
        by_deck.setdefault(deck_id, []).append((name, bool(ok), lat))

    def stat(items: list[tuple[str, bool, int]]) -> tuple[int, int, float, int]:
        n = len(items)
        correct = sum(1 for _, ok, _ in items if ok)
        median = int(statistics.median(lat for *_, lat in items)) if items else 0
        return n, correct, (correct / n if n else 0.0), median

    all_items = [i for items in by_deck.values() for i in items]
    n, correct, acc, median = stat(all_items)
    return SessionSummaryOut(
        session_id=s.id,
        mode=s.mode.value,
        reviewed=n,
        correct=correct,
        accuracy=round(acc, 3),
        median_latency_ms=median,
        duration_s=int(((s.ended_at or now) - s.started_at).total_seconds()),
        by_deck=[
            DeckStat(
                deck_id=deck_id,
                deck_name=items[0][0],
                reviews=stat(items)[0],
                accuracy=round(stat(items)[2], 3),
                median_latency_ms=stat(items)[3],
            )
            for deck_id, items in by_deck.items()
        ],
        quiz=quiz,
    )


def _choice_label(choices: list[dict[str, Any]] | None, value: Any) -> str | None:
    for c in choices or []:
        if c["id"] == value:
            return str(c["label"])
    return None if value is None else str(value)


async def _quiz_result(session: AsyncSession, user_id: UUID, s: StudySession) -> QuizResultOut:
    deck = await session.get_one(Deck, s.deck_ids[0])
    pack = await session.get_one(Pack, deck.pack_id)
    section = await session.get(DeckSection, s.section_id) if s.section_id else None
    planned = s.card_ids or []
    full = await _scope_card_ids(session, deck.id, s.section_id)
    missed_only = set(planned) != set(full)

    rows = (
        await session.execute(
            select(ProblemInstance, Review)
            .join(Review, Review.instance_id == ProblemInstance.id)
            .where(ProblemInstance.session_id == s.id)
        )
    ).all()
    by_card = {inst.card_id: (inst, rev) for inst, rev in rows}
    correct = sum(1 for _, rev in by_card.values() if rev.is_correct)
    total = len(planned)

    missed = []
    for card_id in planned:
        if card_id not in by_card or by_card[card_id][1].is_correct:
            continue
        inst, rev = by_card[card_id]
        missed.append(
            MissedQuestion(
                card_id=card_id,
                prompt=str(inst.prompt.get("prompt", "")),
                your_answer=_choice_label(inst.choices, rev.response.get("response")),
                correct_answer=_choice_label(inst.choices, inst.answer_key.get("response"))
                or str(inst.answer_key.get("back_md", "")),
                explanation_md=str(
                    inst.answer_key.get("explanation_md") or inst.answer_key.get("back_md") or ""
                ),
            )
        )

    stats = (await deck_quiz_stats(session, user_id, [deck.id]))[deck.id]
    section_stats = (
        (await section_quiz_stats(session, user_id, deck.id)).get(section.id)
        if section is not None
        else None
    )
    next_section_id = (
        await session.scalar(
            select(DeckSection.id)
            .where(DeckSection.deck_id == deck.id, DeckSection.position > section.position)
            .order_by(DeckSection.position)
            .limit(1)
        )
        if section is not None
        else None
    )
    next_deck_id = await session.scalar(
        select(Deck.id)
        .where(Deck.pack_id == deck.pack_id, Deck.position > deck.position)
        .order_by(Deck.position)
        .limit(1)
    )
    return QuizResultOut(
        pack_slug=pack.slug,
        deck_id=deck.id,
        deck_name=deck.name,
        section_id=section.id if section else None,
        section_title=section.title if section else None,
        section_score=section_stats.score if section_stats else None,
        section_mastered=bool(section_stats and section_stats.score >= QUIZ_PASS),
        next_section_id=next_section_id,
        total=total,
        answered=len(by_card),
        correct=correct,
        score=round(correct / total, 3) if total else 0.0,
        missed_only=missed_only,
        deck_score=stats.score,
        mastered=stats.score >= QUIZ_PASS,
        missed=missed,
        next_deck_id=next_deck_id,
    )
