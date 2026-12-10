"""Load and validate content packs from YAML, and upsert them into the DB by slug."""

from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

import app.generators  # noqa: F401  (registers generators)
from app.generators.registry import is_registered
from app.models import (
    AnswerType,
    Card,
    CardKind,
    Deck,
    DeckSection,
    LessonStyle,
    Pack,
    UnlockMode,
)

CONTENT_DIR = Path(__file__).parent
Slug = str


class CardDef(BaseModel):
    slug: Slug = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    kind: Literal["static", "generator"]
    answer_type: Literal["bucket", "choice", "action", "flip"] = "flip"
    generator_key: str | None = None
    params: dict[str, Any] = {}
    front_md: str | None = None
    back_md: str | None = None  # flip: the answer side; static choice: the explanation
    target_ms: int = Field(gt=0, le=120_000)
    difficulty: Literal[1, 2, 3] | None = None  # 1 recall, 2 apply, 3 scenario
    choices: list[str] | None = None  # static choice only
    correct: int | None = None  # static choice only: zero-based index into choices
    source: str | None = None  # URL backing the answer

    @model_validator(mode="after")
    def check_kind(self) -> Self:
        if self.kind == "static":
            if not (self.front_md and self.back_md):
                raise ValueError(f"{self.slug}: static cards need front_md and back_md")
            if self.answer_type == "choice":
                self._check_choices()
            elif self.answer_type != "flip":
                raise ValueError(f"{self.slug}: static cards are flip or choice")
            elif self.choices is not None or self.correct is not None:
                raise ValueError(f"{self.slug}: choices/correct are for choice cards")
        elif not self.generator_key:
            raise ValueError(f"{self.slug}: generator cards need generator_key")
        return self

    def _check_choices(self) -> None:
        cs = self.choices or []
        if not 2 <= len(cs) <= 5:
            raise ValueError(f"{self.slug}: choice cards need 2-5 choices")
        if len({c.strip() for c in cs}) != len(cs) or any(not c.strip() for c in cs):
            raise ValueError(f"{self.slug}: choices must be unique and non-empty")
        if self.correct is None or not 0 <= self.correct < len(cs):
            raise ValueError(f"{self.slug}: correct must index into choices")

    def stored_params(self) -> dict[str, Any]:
        if self.kind == "static" and self.answer_type == "choice":
            return {"choices": self.choices, "correct": self.correct, "source": self.source}
        return {**self.params, **({"source": self.source} if self.source else {})}


LessonStyleName = Literal["drill", "lesson_quiz"]

# A chapter quiz should be short enough to finish in one sitting and long enough to ramp.
SECTION_CARDS = (5, 7)


def _easiest_first(cards: list[CardDef]) -> list[CardDef]:
    """Stable, so authored order holds within a level; unlevelled cards sort with level 1."""
    return sorted(cards, key=lambda c: c.difficulty or 1)


class SectionDef(BaseModel):
    """A chapter: a reading (`lesson_md`) and the questions on it."""

    slug: Slug = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str
    lesson_md: str
    cards: list[CardDef]

    @model_validator(mode="after")
    def check_size(self) -> Self:
        lo, hi = SECTION_CARDS
        if not lo <= len(self.cards) <= hi:
            raise ValueError(f"section {self.slug}: needs {lo}-{hi} cards, has {len(self.cards)}")
        return self


class DeckDef(BaseModel):
    slug: Slug
    section: int = Field(ge=0)
    name: str
    description: str = ""
    lesson_md: str | None = None
    lesson_style: LessonStyleName | None = None  # None = the pack's default
    builds_on: list[Slug] = []  # soft prerequisites, shown as a hint; never enforced
    reviewed: str | None = None  # YYYY-MM-DD the content was last checked against sources
    cards: list[CardDef] = []  # a flat deck...
    sections: list[SectionDef] = []  # ...or chapters, each with its own cards

    @model_validator(mode="after")
    def unique_cards(self) -> Self:
        if bool(self.cards) == bool(self.sections):
            raise ValueError(f"deck {self.slug}: give either cards or sections")
        slugs = [c.slug for c in self.all_cards()]
        dupes = {s for s in slugs if slugs.count(s) > 1}
        if dupes:
            raise ValueError(f"deck {self.slug}: duplicate card slugs {sorted(dupes)}")
        sec = [s.slug for s in self.sections]
        if len(sec) != len(set(sec)):
            raise ValueError(f"deck {self.slug}: duplicate section slugs")
        return self

    def all_cards(self) -> list[CardDef]:
        return [c for s in self.sections for c in s.cards] or list(self.cards)

    def ordered_cards(self) -> list[CardDef]:
        """Easiest first: across a flat deck, or within each chapter in chapter order."""
        return [c for _, c in self.placed_cards()]

    def placed_cards(self) -> list[tuple[str | None, CardDef]]:
        """(section slug or None, card) in deck order."""
        if self.sections:
            return [(s.slug, c) for s in self.sections for c in _easiest_first(s.cards)]
        return [(None, c) for c in _easiest_first(self.cards)]


class PackDef(BaseModel):
    slug: Slug
    name: str
    description: str = ""
    version: int = 1
    tagline: str = ""
    tutor_prompt: str | None = None  # system prompt for the tutor; generic if absent
    features: list[Literal["stakes_format"]] = []
    unlock: Literal["sequential", "open"] = "sequential"
    lesson_style: LessonStyleName = "drill"  # default for decks that don't set one
    decks: list[DeckDef]

    @model_validator(mode="after")
    def unique_decks(self) -> Self:
        slugs = [d.slug for d in self.decks]
        if len(slugs) != len(set(slugs)):
            raise ValueError(f"pack {self.slug}: duplicate deck slugs")
        known = set(slugs)
        for d in self.decks:
            unknown = [b for b in d.builds_on if b not in known or b == d.slug]
            if unknown:
                raise ValueError(f"deck {d.slug}: builds_on unknown decks {unknown}")
        return self


def load_packs(root: Path = CONTENT_DIR) -> list[PackDef]:
    return [
        PackDef.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted(root.glob("*/pack.yaml"))
    ]


async def upsert_pack(session: AsyncSession, pdef: PackDef) -> Pack:
    """Idempotent: match on slugs, update in place. Cards removed from YAML are deactivated,
    never deleted, so review history survives."""
    pack = await session.scalar(
        select(Pack)
        .where(Pack.slug == pdef.slug)
        .options(
            selectinload(Pack.decks).selectinload(Deck.cards),
            selectinload(Pack.decks).selectinload(Deck.sections),
        )
    )
    if pack is None:
        pack = Pack(slug=pdef.slug, name=pdef.name, decks=[])
        session.add(pack)
    pack.name, pack.description, pack.version = pdef.name, pdef.description, pdef.version
    pack.tagline, pack.tutor_prompt = pdef.tagline, pdef.tutor_prompt
    pack.features, pack.unlock = list(pdef.features), UnlockMode(pdef.unlock)

    decks_by_slug = {d.slug: d for d in pack.decks}
    prev: Deck | None = None
    for pos, ddef in enumerate(pdef.decks):
        deck = decks_by_slug.get(ddef.slug)
        if deck is None:
            deck = Deck(
                slug=ddef.slug,
                section=ddef.section,
                position=pos,
                name=ddef.name,
                cards=[],
                sections=[],
            )
            pack.decks.append(deck)
        deck.name, deck.description, deck.lesson_md = ddef.name, ddef.description, ddef.lesson_md
        deck.section, deck.position = ddef.section, pos
        deck.lesson_style = LessonStyle(ddef.lesson_style or pdef.lesson_style)
        deck.builds_on = list(ddef.builds_on)
        await session.flush()
        sequential = pdef.unlock == "sequential"
        deck.unlock_after_deck_id = prev.id if prev and sequential else None
        prev = deck

        sections_by_slug = {s.slug: s for s in deck.sections}
        for spos, sdef in enumerate(ddef.sections):
            sec = sections_by_slug.pop(sdef.slug, None)
            if sec is None:
                sec = DeckSection(slug=sdef.slug, position=spos, title=sdef.title, lesson_md="")
                deck.sections.append(sec)
            sec.position, sec.title, sec.lesson_md = spos, sdef.title, sdef.lesson_md
        for gone in sections_by_slug.values():  # chapter removed: its cards fall back to the deck
            deck.sections.remove(gone)
        await session.flush()
        section_ids = {s.slug: s.id for s in deck.sections}

        cards_by_slug = {c.slug: c for c in deck.cards}
        seen: set[str] = set()
        for cpos, (section_slug, cdef) in enumerate(ddef.placed_cards()):
            seen.add(cdef.slug)
            card = cards_by_slug.get(cdef.slug)
            if card is None:
                card = Card(slug=cdef.slug)
                deck.cards.append(card)
            card.kind = CardKind(cdef.kind)
            card.answer_type = AnswerType(cdef.answer_type)
            card.generator_key = cdef.generator_key
            card.params = cdef.stored_params()
            card.difficulty = cdef.difficulty
            card.front_md, card.back_md = cdef.front_md, cdef.back_md
            card.target_ms = cdef.target_ms
            card.position = cpos
            card.section_id = section_ids[section_slug] if section_slug else None
            card.is_active = cdef.kind == "static" or is_registered(cdef.generator_key or "")
        for slug, card in cards_by_slug.items():
            if slug not in seen:
                card.is_active = False

    await session.flush()
    return pack
