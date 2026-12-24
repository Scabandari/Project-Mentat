"""Every pack under app/content is validated here, so a new topic only needs its pack.yaml."""

import re
from datetime import date

import httpx
import pytest

from app.content.loader import DeckDef, PackDef, load_packs
from app.generators.registry import REGISTRY

PACKS = load_packs()
BY_SLUG = {p.slug: p for p in PACKS}
CHAPTER_MIN_WORDS = 350
QUIZ_DECKS = [
    (p, d) for p in PACKS for d in p.decks if (d.lesson_style or p.lesson_style) == "lesson_quiz"
]


def _active(p: PackDef) -> int:
    return sum(
        1
        for d in p.decks
        for c in d.all_cards()
        if c.kind == "static" or c.generator_key in REGISTRY
    )


def test_packs_validate() -> None:
    assert {"poker-math", "cloud-infra"} <= set(BY_SLUG)
    for p in PACKS:
        sections = [d.section for d in p.decks]
        assert sections == sorted(sections), p.slug


def test_every_registered_generator_is_used_by_a_card() -> None:
    keys = {
        c.generator_key for p in PACKS for d in p.decks for c in d.all_cards() if c.generator_key
    }
    assert set(REGISTRY) <= keys


@pytest.mark.parametrize("slug", sorted(BY_SLUG))
async def test_cards_active_iff_static_or_generator_registered(
    client: httpx.AsyncClient, slug: str
) -> None:
    pack = (await client.get(f"/api/v1/packs/{slug}")).json()
    active = _active(BY_SLUG[slug])
    assert sum(d["card_count"] for d in pack["decks"]) == active
    assert pack["new_count"] == active
    assert pack["new_today"] == min(10, active)  # default daily limit, per pack
    assert pack["due_count"] == 0


@pytest.mark.parametrize(
    ("pack", "deck"), QUIZ_DECKS, ids=[f"{p.slug}/{d.slug}" for p, d in QUIZ_DECKS]
)
def test_lesson_quiz_decks_meet_the_authoring_bar(pack: PackDef, deck: DeckDef) -> None:
    """The review checklist from the spec, as far as a machine can check it."""
    if deck.sections:
        # Chapters: each teaches enough to answer its own 5-7 questions (closed-book rule).
        for sec in deck.sections:
            words = len(sec.lesson_md.split())
            assert words >= CHAPTER_MIN_WORDS, f"{deck.slug}/{sec.slug}: {words} words"
    else:
        assert deck.lesson_md and len(deck.lesson_md.split()) >= 150, "needs a theory section"
        assert len(deck.cards) >= 5
    assert deck.reviewed and date.fromisoformat(deck.reviewed), "needs a reviewed date"
    for c in deck.all_cards():
        where = f"{pack.slug}/{deck.slug}/{c.slug}"
        assert c.kind == "static" and c.answer_type == "choice", where
        assert c.difficulty in (1, 2, 3), f"{where}: needs a difficulty"
        assert c.source and re.match(r"https://", c.source), f"{where}: needs a source URL"
        assert c.back_md and len(c.back_md.split()) >= 8, f"{where}: explanation too thin"
    levels = {c.difficulty for c in deck.all_cards()}
    assert 3 in levels, f"{deck.slug}: every quiz should reach scenario level"


# Below this many characters (commands, numbers, service names) length gives nothing away.
SHORT_CHOICE = 25


@pytest.mark.parametrize(
    ("pack", "deck"), QUIZ_DECKS, ids=[f"{p.slug}/{d.slug}" for p, d in QUIZ_DECKS]
)
def test_answer_length_does_not_give_the_answer_away(pack: PackDef, deck: DeckDef) -> None:
    """Picking the longest (or shortest) option must not beat guessing by much."""
    longest = shortest = 0
    cards = [c for c in deck.all_cards() if c.answer_type == "choice"]
    for c in cards:
        assert c.choices is not None and c.correct is not None
        right = len(c.choices[c.correct])
        wrong = [len(x) for i, x in enumerate(c.choices) if i != c.correct]
        longest += right > max(wrong)
        shortest += right < min(wrong)
        if right > SHORT_CHOICE:
            where = f"{pack.slug}/{deck.slug}/{c.slug}: right {right}, wrong {wrong}"
            assert right <= 1.25 * max(wrong), f"{where}: right answer stands out as longest"
            assert right >= 0.75 * min(wrong), f"{where}: right answer stands out as shortest"
    assert longest <= 0.45 * len(cards), f"{deck.slug}: longest is right {longest}/{len(cards)}"
    assert shortest <= 0.45 * len(cards), f"{deck.slug}: shortest is right {shortest}/{len(cards)}"
