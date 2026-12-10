"""Packs and decks with per-user counts (due, new, mastery)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Card, CardState, Deck, DeckSection, Pack, UnlockMode, UserCardState
from app.schemas.study import DeckDetailOut, DeckOut, PackDetailOut, PackOut, SectionOut
from app.services.scheduling import MASTERY_STABILITY_DAYS
from app.services.study import (
    QUIZ_PASS,
    DeckQuizStats,
    daily_new_remaining,
    deck_quiz_stats,
    section_quiz_stats,
)

UNLOCK_MASTERY = 0.7


@dataclass
class _Counts:
    cards: int = 0
    due: int = 0
    new: int = 0
    mastered: int = 0


async def _deck_counts(
    session: AsyncSession, user_id: UUID, now: datetime, deck_ids: list[UUID]
) -> dict[UUID, _Counts]:
    s = UserCardState
    rows = await session.execute(
        select(
            Card.deck_id,
            func.count(Card.id),
            func.count(s.card_id).filter(s.due <= now),
            func.count(Card.id).filter(s.card_id.is_(None)),
            func.count(s.card_id).filter(
                and_(s.state == CardState.review, s.stability >= MASTERY_STABILITY_DAYS)
            ),
        )
        .outerjoin(s, and_(s.card_id == Card.id, s.user_id == user_id))
        .where(Card.deck_id.in_(deck_ids), Card.is_active.is_(True))
        .group_by(Card.deck_id)
    )
    return {deck_id: _Counts(*vals) for deck_id, *vals in rows.all()}


def _deck_out(
    deck: Deck,
    c: _Counts,
    prev_mastery: float | None,
    quiz: DeckQuizStats,
    names: dict[str, str],
    section_count: int,
) -> DeckOut:
    mastery = c.mastered / c.cards if c.cards else 0.0
    return DeckOut(
        id=deck.id,
        slug=deck.slug,
        name=deck.name,
        description=deck.description,
        section=deck.section,
        card_count=c.cards,
        due_count=c.due,
        new_count=c.new,
        mastery=round(mastery, 3),
        locked=prev_mastery is not None and prev_mastery < UNLOCK_MASTERY,
        has_lesson=bool(deck.lesson_md),
        lesson_style=deck.lesson_style.value,
        builds_on=[names[slug] for slug in deck.builds_on if slug in names],
        quiz_score=quiz.score,
        quiz_missed=quiz.missed,
        quiz_attempts=quiz.attempts,
        quiz_mastered=quiz.score >= QUIZ_PASS,
        section_count=section_count,
    )


async def _decks_out(
    session: AsyncSession, user_id: UUID, now: datetime, pack: Pack, decks: list[Deck]
) -> list[DeckOut]:
    counts = await _deck_counts(session, user_id, now, [d.id for d in decks])
    quiz = await deck_quiz_stats(session, user_id, [d.id for d in decks])
    names = {d.slug: d.name for d in decks}
    section_counts: dict[UUID, int] = {
        deck_id: n
        for deck_id, n in (
            await session.execute(
                select(DeckSection.deck_id, func.count(DeckSection.id))
                .where(DeckSection.deck_id.in_([d.id for d in decks]))
                .group_by(DeckSection.deck_id)
            )
        ).all()
    }
    open_pack = pack.unlock is UnlockMode.open
    by_id = {d.id: d for d in decks}
    out: list[DeckOut] = []
    mastery: dict[UUID, float] = {}
    for d in decks:
        c = counts.get(d.id, _Counts())
        mastery[d.id] = c.mastered / c.cards if c.cards else 0.0
    for d in decks:
        prev = (
            mastery.get(d.unlock_after_deck_id)
            if d.unlock_after_deck_id in by_id and not open_pack
            else None
        )
        out.append(
            _deck_out(
                d, counts.get(d.id, _Counts()), prev, quiz[d.id], names, section_counts.get(d.id, 0)
            )
        )
    return out


def _pack_out(pack: Pack, decks: list[DeckOut], new_remaining: int) -> PackOut:
    return PackOut(
        id=pack.id,
        slug=pack.slug,
        name=pack.name,
        description=pack.description,
        tagline=pack.tagline,
        features=list(pack.features),
        unlock=pack.unlock.value,
        deck_count=len(decks),
        due_count=sum(d.due_count for d in decks),
        new_count=sum(d.new_count for d in decks),
        new_today=min(new_remaining, sum(d.new_count for d in decks)),
    )


async def _pack_decks(session: AsyncSession, pack_id: UUID) -> list[Deck]:
    return list(
        await session.scalars(select(Deck).where(Deck.pack_id == pack_id).order_by(Deck.position))
    )


async def list_packs(session: AsyncSession, user_id: UUID, now: datetime) -> list[PackOut]:
    packs = await session.scalars(select(Pack).order_by(Pack.name))
    return [
        _pack_out(
            p,
            await _decks_out(session, user_id, now, p, await _pack_decks(session, p.id)),
            await daily_new_remaining(session, user_id, now, p.id),
        )
        for p in packs
    ]


async def get_pack(session: AsyncSession, user_id: UUID, now: datetime, slug: str) -> PackDetailOut:
    pack = await session.scalar(select(Pack).where(Pack.slug == slug))
    if pack is None:
        raise HTTPException(404, f"Pack '{slug}' not found")
    decks = await _decks_out(session, user_id, now, pack, await _pack_decks(session, pack.id))
    remaining = await daily_new_remaining(session, user_id, now, pack.id)
    return PackDetailOut(**_pack_out(pack, decks, remaining).model_dump(), decks=decks)


async def get_deck(
    session: AsyncSession, user_id: UUID, now: datetime, deck_id: UUID
) -> DeckDetailOut:
    deck = await session.get(Deck, deck_id)
    if deck is None:
        raise HTTPException(404, "Deck not found")
    pack = await session.get_one(Pack, deck.pack_id)
    siblings = await _pack_decks(session, deck.pack_id)
    out = next(
        d for d in await _decks_out(session, user_id, now, pack, siblings) if d.id == deck_id
    )
    return DeckDetailOut(
        **out.model_dump(),
        lesson_md=deck.lesson_md,
        pack_slug=pack.slug,
        sections=await _sections_out(session, user_id, deck.id),
    )


async def _sections_out(session: AsyncSession, user_id: UUID, deck_id: UUID) -> list[SectionOut]:
    sections = list(
        await session.scalars(
            select(DeckSection).where(DeckSection.deck_id == deck_id).order_by(DeckSection.position)
        )
    )
    if not sections:
        return []
    stats = await section_quiz_stats(session, user_id, deck_id)
    empty = DeckQuizStats(score=0.0, missed=0, attempts=0)
    sizes: dict[UUID | None, int] = {
        sid: n
        for sid, n in (
            await session.execute(
                select(Card.section_id, func.count(Card.id))
                .where(Card.deck_id == deck_id, Card.is_active.is_(True))
                .group_by(Card.section_id)
            )
        ).all()
    }
    return [
        SectionOut(
            id=sec.id,
            slug=sec.slug,
            title=sec.title,
            lesson_md=sec.lesson_md,
            question_count=sizes.get(sec.id, 0),
            quiz_score=stats.get(sec.id, empty).score,
            quiz_missed=stats.get(sec.id, empty).missed,
            quiz_attempts=stats.get(sec.id, empty).attempts,
            quiz_mastered=stats.get(sec.id, empty).score >= QUIZ_PASS,
        )
        for sec in sections
    ]
