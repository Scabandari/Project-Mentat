# Content packs

Each folder here is a **topic**: `<folder>/pack.yaml` (the folder name is free-form; the
pack's `slug` is what the app uses). Add a folder, open a PR, merge. That's the whole flow:

1. **CI validates it.** `tests/test_content.py` loads every pack, so schema errors, duplicate
   slugs, bad `correct` indexes and missing sources fail the PR. Lesson-quiz decks are also
   held to the authoring bar below.
2. **Deploy seeds it.** The API container runs `alembic upgrade head && python -m
   app.scripts.seed` on start, and seeding is an idempotent upsert by slug. Locally:
   `make seed`.

Editing is safe: cards are matched by slug, so reworded questions keep their review history,
and cards removed from YAML are deactivated, never deleted. **Don't rename a slug** unless you
want it treated as a new card.

## Pack fields

```yaml
slug: cloud-infra
name: "Cloud Architecture: AWS + Terraform"
tagline: AWS and Terraform, one system at a time.
unlock: open                # or sequential (advisory lock after the previous deck)
lesson_style: lesson_quiz   # default for decks; or drill
tutor_prompt: |             # optional tutor persona
  You are a senior cloud engineer...
features: []                # e.g. [stakes_format] for poker's Live/Online toggle
decks: [...]
```

## Lesson-quiz decks: chapters

A lesson-quiz deck is split into chapters (`sections`). Each chapter is a
reading followed by questions on it, both only as long as the material needs; the loader
sorts each chapter's questions easiest first. A deck has `cards` *or* `sections`, never both.

```yaml
- slug: s3-storage
  section: 3                  # suggested order
  name: S3
  description: One line.
  builds_on: [iam-essentials] # soft prerequisite, shown as a hint
  reviewed: 2026-12-10        # last checked against the sources
  sections:
    - slug: event-notifications
      title: Event notifications
      lesson_md: |            # teaches everything its questions test
        ## ...
      cards:
        - slug: multipart-event-missed
          kind: static
          answer_type: choice
          difficulty: 3       # 1 recall, 2 apply, 3 scenario/HCL
          target_ms: 60000
          front_md: |
            Question, Markdown; HCL in fenced code blocks.
          choices: [Right answer, Plausible mistake, Plausible mistake, Plausible mistake]
          correct: 0          # index; the app shuffles choices every time
          back_md: |
            Why the right answer is right, and why the tempting wrong one is wrong.
          source: https://docs.aws.amazon.com/...
```

Images work anywhere Markdown does: `![alt](https://...)`. In a question, keep the alt text
neutral ("Road sign"), since it shows if the image fails to load.

Diagrams are [Mermaid](https://mermaid.js.org) code blocks (` ```mermaid `). Use one where the
idea is a path, a layout or a decision; lookups read better as tables. Give each an `accTitle`, and
keep it at most two or three boxes wide, since lessons are read on a phone. CI checks that every
diagram parses.

## Authoring bar (before merging)

- Write for a junior engineer: define each term once, and work through a concrete example.
- **Closed-book rule:** every fact a question tests is taught in its chapter or an earlier
  one. A reviewer that sees only the chapter text must be able to answer its questions.
- Every question has a `source` URL that actually backs its answer.
- Exactly one defensible answer; wrong answers are believable mistakes, not filler.
- **No tells:** someone who hasn't learned the material shouldn't beat guessing. Give all
  choices the same length, structure and level of detail, and keep the justification in
  `back_md`, not in the right answer. CI fails a deck where the right answer is usually the
  longest or shortest choice.
- Version-sensitive facts say which version they assume; prefer stable behavior over
  numbers that change (quotas, timeouts).
- An independent reviewer (a person, or an agent that didn't write the deck) checks it
  against the sources; anything unconfirmed is listed in the PR.
