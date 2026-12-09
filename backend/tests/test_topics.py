"""Topics (packs) as the unit of study, lesson-quiz decks and authored multiple choice."""

from collections.abc import AsyncIterator
from typing import Any, ClassVar
from uuid import UUID

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from pydantic import ValidationError
from sqlalchemy import delete, select

from app.content.loader import CardDef, PackDef, upsert_pack
from app.core.db import SessionLocal
from app.llm.tutor import DEFAULT_PERSONA, RULES, get_tutor_model, system_prompt
from app.main import app
from app.models import Card, Pack, ProblemInstance, UserCardState

API = "/api/v1"
SLUG = "test-cloud"


def _q(slug: str, difficulty: int, prompt: str, correct: int = 0) -> dict[str, Any]:
    return {
        "slug": slug,
        "kind": "static",
        "answer_type": "choice",
        "difficulty": difficulty,
        "target_ms": 20000,
        "front_md": prompt,
        "choices": ["Alpha", "Bravo", "Charlie", "Delta"],
        "correct": correct,
        "back_md": f"Because of {slug}.",
        "source": f"https://docs.example.com/{slug}",
    }


PACK: dict[str, Any] = {
    "slug": SLUG,
    "name": "Test Cloud",
    "tagline": "Cloud, tested.",
    "unlock": "open",
    "lesson_style": "lesson_quiz",
    "tutor_prompt": "You are a cloud tutor.",
    "decks": [
        {
            "slug": "networking",
            "section": 0,
            "name": "Networking",
            "lesson_md": "## VPCs\nShort theory.",
            # Authored out of order on purpose: the loader sorts easiest first.
            "cards": [
                _q("hard-one", 3, "Hard question", correct=2),
                _q("easy-one", 1, "Easy question", correct=1),
                _q("medium-one", 2, "Medium question", correct=3),
                _q("easy-two", 1, "Second easy question", correct=0),
            ],
        },
        {
            "slug": "databases",
            "section": 1,
            "name": "Databases",
            "builds_on": ["networking"],
            "cards": [_q("db-one", 1, "DB question"), _q("db-two", 2, "DB question two")],
        },
    ],
}


@pytest.fixture
async def cloud_pack() -> AsyncIterator[None]:
    async with SessionLocal() as session:
        await upsert_pack(session, PackDef.model_validate(PACK))
        await session.commit()
    yield
    async with SessionLocal() as session:
        await session.execute(delete(Pack).where(Pack.slug == SLUG))
        await session.commit()


async def _pack(client: httpx.AsyncClient, slug: str = SLUG) -> dict[str, Any]:
    r = await client.get(f"{API}/packs/{slug}")
    assert r.status_code == 200, r.text
    return dict(r.json())


async def _deck(client: httpx.AsyncClient, slug: str, pack: str = SLUG) -> dict[str, Any]:
    return next(d for d in (await _pack(client, pack))["decks"] if d["slug"] == slug)


async def _start(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    r = await client.post(f"{API}/sessions", json=body)
    assert r.status_code == 201, r.text
    return dict(r.json())


async def _correct_id(instance_id: str) -> int:
    async with SessionLocal() as session:
        inst = await session.get_one(ProblemInstance, UUID(instance_id))
        return int(inst.answer_key["response"])


async def _run_quiz(
    client: httpx.AsyncClient,
    sid: str,
    wrong: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Answer every question, getting the ones whose prompt is in `wrong` wrong."""
    seen: list[dict[str, Any]] = []
    while True:
        nxt = (await client.post(f"{API}/sessions/{sid}/next")).json()
        p = nxt["problem"]
        if p is None:
            return seen
        right = await _correct_id(p["instance_id"])
        response = right if p["prompt"] not in wrong else (right + 1) % len(p["choices"])
        r = await client.post(
            f"{API}/instances/{p['instance_id']}/answer",
            json={"response": response, "latency_ms": 4000},
        )
        assert r.status_code == 200, r.text
        seen.append({"problem": p, "queue": nxt["queue"], "grade": r.json()})


async def _end(client: httpx.AsyncClient, sid: str) -> dict[str, Any]:
    r = await client.post(f"{API}/sessions/{sid}/end")
    assert r.status_code == 200, r.text
    return dict(r.json())


# ---------------------------------------------------------------- loader
def test_choice_card_validation() -> None:
    ok = CardDef.model_validate(_q("fine", 1, "Q"))
    assert ok.stored_params()["correct"] == 0

    for patch in (
        {"correct": 4},
        {"correct": None},
        {"choices": ["Only one"]},
        {"choices": ["Same", "Same"]},
        {"choices": ["A", "B", "C", "D", "E", "F"]},
        {"back_md": None},
    ):
        with pytest.raises(ValidationError):
            CardDef.model_validate({**_q("bad", 1, "Q"), **patch})

    flip = {"slug": "f", "kind": "static", "target_ms": 1000, "front_md": "a", "back_md": "b"}
    CardDef.model_validate(flip)
    with pytest.raises(ValidationError):
        CardDef.model_validate({**flip, "choices": ["x", "y"], "correct": 0})
    with pytest.raises(ValidationError):
        CardDef.model_validate({**flip, "difficulty": 4})


def test_builds_on_must_name_a_deck_in_the_pack() -> None:
    bad = {**PACK, "decks": [{**PACK["decks"][1], "builds_on": ["nope"]}]}
    with pytest.raises(ValidationError, match="builds_on"):
        PackDef.model_validate(bad)


def test_cards_sorted_easiest_first_stably() -> None:
    deck = PackDef.model_validate(PACK).decks[0]
    assert [c.slug for c in deck.ordered_cards()] == [
        "easy-one",
        "easy-two",
        "medium-one",
        "hard-one",
    ]


def test_tutor_persona_from_pack() -> None:
    assert system_prompt(None).startswith(DEFAULT_PERSONA)
    custom = system_prompt("You are a cloud tutor.")
    assert custom.startswith("You are a cloud tutor.") and custom.endswith(RULES)


# ---------------------------------------------------------------- catalog
@pytest.mark.usefixtures("cloud_pack")
async def test_packs_listed_with_topic_fields(client: httpx.AsyncClient) -> None:
    packs = {p["slug"]: p for p in (await client.get(f"{API}/packs")).json()}
    assert {"poker-math", SLUG} <= set(packs)
    assert packs["poker-math"]["features"] == ["stakes_format"]
    assert packs["poker-math"]["unlock"] == "sequential"
    assert packs[SLUG]["features"] == [] and packs[SLUG]["unlock"] == "open"
    assert packs[SLUG]["tagline"] == "Cloud, tested."

    decks = (await _pack(client))["decks"]
    assert all(d["lesson_style"] == "lesson_quiz" and not d["locked"] for d in decks)
    assert decks[1]["builds_on"] == ["Networking"]
    assert decks[0]["quiz_score"] == 0 and decks[0]["quiz_attempts"] == 0
    assert decks[0]["quiz_missed"] == 0 and not decks[0]["quiz_mastered"]

    detail = (await client.get(f"{API}/decks/{decks[0]['id']}")).json()
    assert detail["pack_slug"] == SLUG and detail["lesson_md"].startswith("## VPCs")


# ---------------------------------------------------------------- scoping
@pytest.mark.usefixtures("cloud_pack")
async def test_session_scoped_to_pack(client: httpx.AsyncClient) -> None:
    cloud = await _pack(client)
    poker = await _pack(client, "poker-math")
    cloud_ids = {d["id"] for d in cloud["decks"]}

    s = await _start(client, pack_slug=SLUG)
    assert s["pack_slug"] == SLUG and set(s["deck_ids"]) == cloud_ids

    # deck_ids alone: pack inferred.
    s = await _start(client, deck_ids=[cloud["decks"][0]["id"]])
    assert s["pack_slug"] == SLUG

    mixed = [cloud["decks"][0]["id"], poker["decks"][0]["id"]]
    r = await client.post(f"{API}/sessions", json={"deck_ids": mixed})
    assert r.status_code == 422
    r = await client.post(
        f"{API}/sessions", json={"pack_slug": SLUG, "deck_ids": [poker["decks"][0]["id"]]}
    )
    assert r.status_code == 422
    r = await client.post(f"{API}/sessions", json={"pack_slug": "nope"})
    assert r.status_code == 404


@pytest.mark.usefixtures("cloud_pack")
async def test_everything_due_session_introduces_nothing_new(client: httpx.AsyncClient) -> None:
    s = await _start(client)
    assert s["pack_slug"] is None and s["new_count"] == 0
    assert (await client.post(f"{API}/sessions/{s['id']}/next")).json()["problem"] is None


@pytest.mark.usefixtures("cloud_pack", "static_only")
async def test_daily_new_limit_is_per_pack(client: httpx.AsyncClient) -> None:
    await client.patch(f"{API}/me/settings", json={"daily_new_limit": 1})
    s = await _start(client, pack_slug="poker-math")
    p = (await client.post(f"{API}/sessions/{s['id']}/next")).json()["problem"]
    await client.post(
        f"{API}/instances/{p['instance_id']}/answer",
        json={"self_rating": "good", "latency_ms": 3000},
    )
    assert (await _pack(client, "poker-math"))["new_today"] == 0
    assert (await _pack(client))["new_today"] == 1
    assert (await _start(client, pack_slug=SLUG))["new_count"] == 1


# ---------------------------------------------------------------- quiz
@pytest.mark.usefixtures("cloud_pack")
async def test_quiz_runs_easiest_first_and_masters_the_deck(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    assert s["new_count"] == 4

    seen = await _run_quiz(client, s["id"])
    assert [x["problem"]["prompt"] for x in seen] == [
        "Easy question",
        "Second easy question",
        "Medium question",
        "Hard question",
    ]
    # Progress reads as question N of M.
    assert [(x["queue"]["reviewed"], x["queue"]["new"]) for x in seen] == [
        (0, 4),
        (1, 3),
        (2, 2),
        (3, 1),
    ]
    first = seen[0]
    assert first["problem"]["answer_type"] == "choice"
    assert sorted(c["label"] for c in first["problem"]["choices"]) == [
        "Alpha",
        "Bravo",
        "Charlie",
        "Delta",
    ]
    labels = {c["id"]: c["label"] for c in first["problem"]["choices"]}
    assert labels[first["grade"]["correct_response"]] == "Bravo"  # authored correct = 1
    assert first["grade"]["is_correct"] is True
    assert first["grade"]["explanation_md"] == "Because of easy-one."
    assert first["grade"]["source_url"] == "https://docs.example.com/easy-one"
    assert first["grade"]["back_md"] is None

    summary = await _end(client, s["id"])
    quiz = summary["quiz"]
    assert quiz["total"] == 4 and quiz["correct"] == 4 and quiz["score"] == 1.0
    assert quiz["mastered"] and not quiz["missed_only"] and quiz["missed"] == []
    assert quiz["deck_score"] == 1.0
    assert quiz["next_deck_id"] == (await _deck(client, "databases"))["id"]

    deck = await _deck(client, "networking")
    assert deck["quiz_mastered"] and deck["quiz_attempts"] == 1 and deck["quiz_score"] == 1.0

    # Ending twice doesn't count a second attempt.
    await _end(client, s["id"])
    assert (await _deck(client, "networking"))["quiz_attempts"] == 1


@pytest.mark.usefixtures("cloud_pack")
async def test_every_quiz_answer_is_scheduled(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    await _run_quiz(client, s["id"])
    await _end(client, s["id"])

    async def states() -> dict[str, UserCardState]:
        async with SessionLocal() as session:
            rows = await session.execute(
                select(Card.slug, UserCardState).join(Card, Card.id == UserCardState.card_id)
            )
            return {slug: st for slug, st in rows}

    first = await states()
    assert len(first) == 4 and all(st.reps == 1 for st in first.values())

    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    await _run_quiz(client, s["id"], wrong=frozenset({"Easy question"}))
    await _end(client, s["id"])
    second = await states()
    assert all(st.reps == 2 for st in second.values())  # retakes count
    assert second["easy-one"].lapses == first["easy-one"].lapses + 1  # the miss is real signal
    assert second["easy-one"].due <= second["easy-two"].due


@pytest.mark.usefixtures("cloud_pack")
async def test_missed_only_retake_raises_the_deck_score(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    await _run_quiz(client, s["id"], wrong=frozenset({"Medium question"}))
    quiz = (await _end(client, s["id"]))["quiz"]
    assert quiz["score"] == 0.75 and quiz["deck_score"] == 0.75 and not quiz["mastered"]
    [missed] = quiz["missed"]
    assert missed["prompt"] == "Medium question"
    assert missed["correct_answer"] == "Delta"  # authored correct = 3
    assert missed["your_answer"] != "Delta"
    assert missed["explanation_md"] == "Because of medium-one."
    after = await _deck(client, "networking")
    assert after["quiz_missed"] == 1 and not after["quiz_mastered"]

    retake = await _start(client, mode="quiz", deck_ids=[deck["id"]], missed_only=True)
    assert retake["new_count"] == 1
    seen = await _run_quiz(client, retake["id"])
    assert [x["problem"]["prompt"] for x in seen] == ["Medium question"]
    quiz = (await _end(client, retake["id"]))["quiz"]
    assert quiz["missed_only"] and quiz["score"] == 1.0
    assert quiz["deck_score"] == 1.0 and quiz["mastered"]  # you know it now
    after = await _deck(client, "networking")
    assert after["quiz_score"] == 1.0 and after["quiz_mastered"]
    assert after["quiz_missed"] == 0 and after["quiz_attempts"] == 2

    # Nothing missed any more: nothing to retake.
    r = await client.post(
        f"{API}/sessions",
        json={"mode": "quiz", "deck_ids": [deck["id"]], "missed_only": True},
    )
    assert r.status_code == 409


@pytest.mark.usefixtures("cloud_pack")
async def test_a_later_miss_lowers_the_deck_score(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    for wrong in (frozenset[str](), frozenset({"Easy question", "Hard question"})):
        s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
        await _run_quiz(client, s["id"], wrong=wrong)
        quiz = (await _end(client, s["id"]))["quiz"]
    assert quiz["deck_score"] == 0.5 and not quiz["mastered"]
    assert (await _deck(client, "networking"))["quiz_missed"] == 2


@pytest.mark.usefixtures("cloud_pack")
async def test_abandoned_quiz_counts_the_answers_given(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    nxt = (await client.post(f"{API}/sessions/{s['id']}/next")).json()["problem"]
    right = await _correct_id(nxt["instance_id"])
    await client.post(
        f"{API}/instances/{nxt['instance_id']}/answer",
        json={"response": right, "latency_ms": 2000},
    )
    quiz = (await _end(client, s["id"]))["quiz"]
    assert quiz["answered"] == 1 and quiz["score"] == 0.25
    assert quiz["deck_score"] == 0.25 and not quiz["mastered"]
    after = await _deck(client, "networking")
    assert after["quiz_attempts"] == 1 and after["quiz_score"] == 0.25


@pytest.mark.usefixtures("cloud_pack")
async def test_quiz_request_validation(client: httpx.AsyncClient) -> None:
    cloud = await _pack(client)
    ids = [d["id"] for d in cloud["decks"]]
    for body in (
        {"mode": "quiz", "pack_slug": SLUG},
        {"mode": "quiz", "deck_ids": ids},
        {"mode": "review", "deck_ids": ids[:1], "missed_only": True},
    ):
        r = await client.post(f"{API}/sessions", json=body)
        assert r.status_code == 422, body
    r = await client.post(
        f"{API}/sessions", json={"mode": "quiz", "deck_ids": ids[:1], "missed_only": True}
    )
    assert r.status_code == 409  # no earlier quiz to retake


@pytest.mark.usefixtures("cloud_pack")
async def test_quiz_does_not_use_the_daily_new_allowance(client: httpx.AsyncClient) -> None:
    await client.patch(f"{API}/me/settings", json={"daily_new_limit": 2})
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    await _run_quiz(client, s["id"])
    await _end(client, s["id"])
    assert (await _pack(client))["new_today"] == 2  # databases' 2 cards still available


# ---------------------------------------------------------------- tutor + stats
class _Fake(FakeListChatModel):
    seen: ClassVar[list[Any]] = []

    async def _agenerate(self, messages: Any, *a: Any, **kw: Any) -> Any:
        _Fake.seen.append(messages)
        return await super()._agenerate(messages, *a, **kw)


@pytest.mark.usefixtures("cloud_pack")
async def test_tutor_uses_pack_persona(client: httpx.AsyncClient) -> None:
    model = _Fake(responses=["Security groups are stateful."])
    _Fake.seen = []
    app.dependency_overrides[get_tutor_model] = lambda: model
    try:
        deck = await _deck(client, "networking")
        s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
        p = (await client.post(f"{API}/sessions/{s['id']}/next")).json()["problem"]
        await client.post(
            f"{API}/instances/{p['instance_id']}/answer", json={"response": 0, "latency_ms": 10}
        )
        r = await client.post(f"{API}/instances/{p['instance_id']}/tutor", json={})
        assert r.status_code == 200, r.text
        system = _Fake.seen[0][0].content
        assert system.startswith("You are a cloud tutor.") and "poker" not in system
    finally:
        app.dependency_overrides.pop(get_tutor_model, None)


@pytest.mark.usefixtures("cloud_pack")
async def test_stats_filter_by_pack(client: httpx.AsyncClient) -> None:
    deck = await _deck(client, "networking")
    s = await _start(client, mode="quiz", deck_ids=[deck["id"]])
    await _run_quiz(client, s["id"])
    await _end(client, s["id"])

    cloud = (await client.get(f"{API}/stats/overview", params={"pack": SLUG})).json()
    assert [d["deck_name"] for d in cloud["decks"]] == ["Networking"]
    poker = (await client.get(f"{API}/stats/overview", params={"pack": "poker-math"})).json()
    assert poker["decks"] == [] and poker["reviews_today"] == 0
    everything = (await client.get(f"{API}/stats/overview")).json()
    assert everything["reviews_today"] == 4
    r = await client.get(f"{API}/stats/overview", params={"pack": "nope"})
    assert r.status_code == 404
