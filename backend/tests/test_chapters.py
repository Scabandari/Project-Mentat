"""Chapters (deck sections): loader rules, catalog, chapter quizzes and their scores."""

import copy
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import delete, select

from app.content.loader import DeckDef, PackDef, upsert_pack
from app.core.db import SessionLocal
from app.models import Card, Pack, ProblemInstance

API = "/api/v1"
SLUG = "test-chapters"


def _q(slug: str, difficulty: int) -> dict[str, Any]:
    return {
        "slug": slug,
        "kind": "static",
        "answer_type": "choice",
        "difficulty": difficulty,
        "target_ms": 20000,
        "front_md": f"Question {slug}",
        "choices": ["Right", "Wrong A", "Wrong B"],
        "correct": 0,
        "back_md": f"Because {slug}.",
        "source": f"https://docs.example.com/{slug}",
    }


def _section(slug: str, n: int = 5) -> dict[str, Any]:
    # Authored hardest first on purpose: the loader sorts easiest first within the chapter.
    return {
        "slug": slug,
        "title": slug.replace("-", " ").title(),
        "lesson_md": f"## {slug}\nThe theory for {slug}.",
        "cards": [_q(f"{slug}-q{i}", 3 - min(i, 2)) for i in range(n)],
    }


PACK: dict[str, Any] = {
    "slug": SLUG,
    "name": "Test Chapters",
    "unlock": "open",
    "lesson_style": "lesson_quiz",
    "decks": [
        {
            "slug": "storage",
            "section": 0,
            "name": "Storage",
            "lesson_md": "Deck intro.",
            "sections": [_section("basics"), _section("events", n=6)],
        },
        {
            "slug": "other",
            "section": 1,
            "name": "Other",
            "sections": [_section("intro")],
        },
    ],
}


async def _load(pack: dict[str, Any]) -> None:
    async with SessionLocal() as session:
        await upsert_pack(session, PackDef.model_validate(pack))
        await session.commit()


@pytest.fixture
async def chapters_pack() -> AsyncIterator[None]:
    await _load(PACK)
    yield
    async with SessionLocal() as session:
        await session.execute(delete(Pack).where(Pack.slug == SLUG))
        await session.commit()


async def _deck(client: httpx.AsyncClient, slug: str = "storage") -> dict[str, Any]:
    pack = (await client.get(f"{API}/packs/{SLUG}")).json()
    deck_id = next(d["id"] for d in pack["decks"] if d["slug"] == slug)
    r = await client.get(f"{API}/decks/{deck_id}")
    assert r.status_code == 200, r.text
    return dict(r.json())


async def _start(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    r = await client.post(f"{API}/sessions", json=body)
    assert r.status_code == 201, r.text
    return dict(r.json())


async def _run(
    client: httpx.AsyncClient, sid: str, wrong: frozenset[str] = frozenset()
) -> list[str]:
    prompts: list[str] = []
    while True:
        p = (await client.post(f"{API}/sessions/{sid}/next")).json()["problem"]
        if p is None:
            return prompts
        async with SessionLocal() as session:
            inst = await session.get_one(ProblemInstance, UUID(p["instance_id"]))
            right = int(inst.answer_key["response"])
        response = right if p["prompt"] not in wrong else (right + 1) % len(p["choices"])
        r = await client.post(
            f"{API}/instances/{p['instance_id']}/answer",
            json={"response": response, "latency_ms": 3000},
        )
        assert r.status_code == 200, r.text
        prompts.append(p["prompt"])


async def _end(client: httpx.AsyncClient, sid: str) -> dict[str, Any]:
    return dict((await client.post(f"{API}/sessions/{sid}/end")).json()["quiz"])


# ---------------------------------------------------------------- loader
def test_deck_needs_cards_or_sections_not_both() -> None:
    base = {"slug": "d", "section": 0, "name": "D"}
    with pytest.raises(ValidationError, match="either cards or sections"):
        DeckDef.model_validate(base)
    with pytest.raises(ValidationError, match="either cards or sections"):
        DeckDef.model_validate({**base, "cards": [_q("x", 1)], "sections": [_section("s")]})


@pytest.mark.parametrize("n", [4, 8])
def test_chapter_size_is_five_to_seven(n: int) -> None:
    with pytest.raises(ValidationError, match="5-7 cards"):
        DeckDef.model_validate(
            {"slug": "d", "section": 0, "name": "D", "sections": [_section("s", n=n)]}
        )


def test_card_slugs_unique_across_chapters() -> None:
    a, b = _section("a"), _section("b")
    b["cards"][0]["slug"] = a["cards"][0]["slug"]
    with pytest.raises(ValidationError, match="duplicate card slugs"):
        DeckDef.model_validate({"slug": "d", "section": 0, "name": "D", "sections": [a, b]})


def test_cards_sorted_easiest_first_within_each_chapter() -> None:
    deck = PackDef.model_validate(PACK).decks[0]
    placed = deck.placed_cards()
    assert [s for s, _ in placed] == ["basics"] * 5 + ["events"] * 6
    assert [c.difficulty for _, c in placed[:5]] == [1, 1, 1, 2, 3]


# ---------------------------------------------------------------- catalog
@pytest.mark.usefixtures("chapters_pack")
async def test_deck_detail_lists_chapters(client: httpx.AsyncClient) -> None:
    deck = await _deck(client)
    assert deck["section_count"] == 2 and deck["card_count"] == 11
    assert [s["slug"] for s in deck["sections"]] == ["basics", "events"]
    basics = deck["sections"][0]
    assert basics["title"] == "Basics" and basics["lesson_md"].startswith("## basics")
    assert basics["question_count"] == 5 and basics["quiz_attempts"] == 0
    assert not basics["quiz_mastered"]


# ---------------------------------------------------------------- chapter quizzes
@pytest.mark.usefixtures("chapters_pack")
async def test_chapter_quiz_scores_the_chapter_and_the_deck(client: httpx.AsyncClient) -> None:
    deck = await _deck(client)
    basics, events = deck["sections"]
    s = await _start(client, mode="quiz", section_id=basics["id"])  # deck and pack inferred
    assert s["pack_slug"] == SLUG and s["deck_ids"] == [deck["id"]]
    assert s["section_id"] == basics["id"] and s["new_count"] == 5

    prompts = await _run(client, s["id"])
    assert len(prompts) == 5 and all(p.startswith("Question basics-") for p in prompts)
    assert prompts[-1] == "Question basics-q0"  # the level-3 question comes last

    quiz = await _end(client, s["id"])
    assert quiz["section_id"] == basics["id"] and quiz["section_title"] == "Basics"
    assert quiz["score"] == 1.0 and quiz["section_score"] == 1.0 and quiz["section_mastered"]
    assert not quiz["missed_only"]
    assert quiz["deck_score"] == round(5 / 11, 3) and not quiz["mastered"]
    assert quiz["next_section_id"] == events["id"] and quiz["pack_slug"] == SLUG

    after = await _deck(client)
    assert after["sections"][0]["quiz_mastered"] and after["sections"][0]["quiz_attempts"] == 1
    assert after["sections"][1]["quiz_attempts"] == 0
    assert after["quiz_attempts"] == 1


@pytest.mark.usefixtures("chapters_pack")
async def test_last_chapter_has_no_next(client: httpx.AsyncClient) -> None:
    events = (await _deck(client))["sections"][1]
    s = await _start(client, mode="quiz", section_id=events["id"])
    await _run(client, s["id"])
    assert (await _end(client, s["id"]))["next_section_id"] is None


@pytest.mark.usefixtures("chapters_pack")
async def test_missed_only_per_chapter(client: httpx.AsyncClient) -> None:
    deck = await _deck(client)
    basics, events = deck["sections"]
    for sec, wrong in ((basics, "Question basics-q1"), (events, "Question events-q2")):
        s = await _start(client, mode="quiz", section_id=sec["id"])
        await _run(client, s["id"], wrong=frozenset({wrong}))
        await _end(client, s["id"])

    after = await _deck(client)
    assert [x["quiz_missed"] for x in after["sections"]] == [1, 1]
    assert after["quiz_missed"] == 2

    retake = await _start(client, mode="quiz", section_id=basics["id"], missed_only=True)
    assert await _run(client, retake["id"]) == ["Question basics-q1"]
    quiz = await _end(client, retake["id"])
    assert quiz["missed_only"] and quiz["section_score"] == 1.0
    assert (await _deck(client))["sections"][1]["quiz_missed"] == 1  # other chapter untouched

    # A full-deck missed-only retake picks up what's left anywhere in the deck.
    deck_retake = await _start(client, mode="quiz", deck_ids=[deck["id"]], missed_only=True)
    assert await _run(client, deck_retake["id"]) == ["Question events-q2"]


@pytest.mark.usefixtures("chapters_pack")
async def test_full_deck_quiz_covers_every_chapter(client: httpx.AsyncClient) -> None:
    deck = await _deck(client)
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    assert s["section_id"] is None and s["new_count"] == 11
    prompts = await _run(client, s["id"])
    assert prompts[0].startswith("Question basics-") and prompts[-1].startswith("Question events-")
    quiz = await _end(client, s["id"])
    assert quiz["section_id"] is None and quiz["mastered"] and quiz["next_section_id"] is None
    assert all(x["quiz_mastered"] for x in (await _deck(client))["sections"])


@pytest.mark.usefixtures("chapters_pack")
async def test_chapter_quiz_validation(client: httpx.AsyncClient) -> None:
    deck = await _deck(client)
    other = await _deck(client, "other")
    sid = deck["sections"][0]["id"]
    for body, code in (
        ({"mode": "review", "section_id": sid}, 422),
        ({"mode": "quiz", "section_id": sid, "deck_ids": [other["id"]]}, 422),
        ({"mode": "quiz", "section_id": "00000000-0000-0000-0000-000000000000"}, 404),
        ({"mode": "quiz", "section_id": sid, "missed_only": True}, 409),
    ):
        r = await client.post(f"{API}/sessions", json=body)
        assert r.status_code == code, (body, r.text)


# ---------------------------------------------------------------- reseeding
@pytest.mark.usefixtures("chapters_pack")
async def test_reseed_moves_cards_between_chapters_keeping_identity(
    client: httpx.AsyncClient,
) -> None:
    async def card_ids() -> dict[str, tuple[UUID, UUID | None]]:
        async with SessionLocal() as session:
            rows = await session.execute(select(Card.slug, Card.id, Card.section_id))
            return {slug: (cid, sec) for slug, cid, sec in rows}

    before = await card_ids()
    moved = copy.deepcopy(PACK)
    basics, events = moved["decks"][0]["sections"]
    events["cards"].append(basics["cards"].pop())  # basics-q4 moves to events (5 -> 4 fails)
    basics["cards"].append(_q("basics-new", 1))
    await _load(moved)

    after = await card_ids()
    assert after["basics-q4"][0] == before["basics-q4"][0]  # same card, history kept
    assert after["basics-q4"][1] == after["events-q0"][1] != before["basics-q4"][1]

    deck = await _deck(client)
    assert [s["question_count"] for s in deck["sections"]] == [5, 7]
