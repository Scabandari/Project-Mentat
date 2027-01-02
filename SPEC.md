# Project Mentat — Spec (v0.2 draft)

> A learning app built to learn anything, starting with **poker mathematics (No-Limit Texas Hold'em)**.
> The goal is fluency: getting the right number in your head, quickly, at the table.

---

## 1. Principles

1. **Generic engine, domain packs.** The core (cards, decks, scheduling, review, stats) knows nothing about poker. Poker is the first *content pack*.
2. **Generated problems beat static cards.** Static cards are fine for facts ("How many combos of AK?"). Computation skills need *procedurally generated* problems: new numbers every time, so you learn the method instead of memorising answers.
3. **Speed is part of correctness.** Every review records latency, and mastery requires accuracy *and* speed.
4. **Approximate answers are valid.** Mental math is about estimates. The default numeric answer is a **5-choice bucket** (e.g. "30–35%"), not typed input.
5. **Deterministic answer keys.** Every math answer comes from tested code. LLMs never compute or grade answers.
6. **Server is the source of truth.** Problems are generated and graded server-side; the client never sees the answer key of an auto-graded card before answering. (Self-graded `flip` cards ship their back with the problem, because there is nothing to protect.)

---

## 2. Decisions

| Area | Decision |
|---|---|
| Game scope | NLHE only (cash + generic). No ICM/PLO in v1. |
| Users | Single user in v1. **Every user-owned row has `user_id`** (one seeded default user), so adding logins later is additive, not a migration nightmare. |
| Answer input | 5 buckets by default; `choice`, `action`, `flip` also supported. |
| Player level | Beginner. Every deck has a **lesson** (Learn mode), and each card has a **difficulty ramp** (L1–L3) that rises with FSRS stability. |
| Stakes format | **User toggle: `live` / `online`**, stored in `users.settings.stakes_format`. Generators render $ amounts with chip-rounded, uneven sizes (live) or bb + pot-% sizes (online). Same math, different presentation. |
| Preflop ranges | **Separate pack** (`preflop-ranges`), v2, needs the `range` answer type. |
| Offline | Not in v1. PWA shell + offline queue can come later. |
| Hosting | Self-hosted on Ryan's home server via `make prod-up`, served on `http://localhost:8473` (nginx; override with `HTTP_PORT`). Remote access: the frontend on **Cloud Run at `learn.reportnote.app`** (password-protected), proxying `/api` to the home server (see §11). |

---

## 3. Stack

### Backend
| Concern | Choice |
|---|---|
| Runtime / deps | Python 3.12, **uv** |
| API | **FastAPI** |
| Validation / settings | **Pydantic v2**, `pydantic-settings` |
| ORM | **SQLAlchemy 2.0 (async)** + `asyncpg` |
| Migrations | **Alembic** (autogenerate) |
| DB | **Postgres 16** |
| Scheduling | `fsrs` (py-fsrs) |
| Poker eval | `eval7` (Cython, fast exact enumeration / Monte Carlo) |
| LLM | **LangChain** (`langchain-anthropic`), isolated in `app/llm/` |
| Quality | `ruff` (lint + format), `mypy`, `pytest` + `pytest-asyncio`, `httpx` test client |
| Logging | `structlog`, JSON in prod |

### Frontend
| Concern | Choice |
|---|---|
| Build / deps | **Vite**, **pnpm** |
| UI | **React 19 + TypeScript 7 (strict)** |
| Components | **shadcn/ui** (Radix primitives) |
| Styling | **Tailwind CSS**. shadcn is built on Tailwind; adding runtime CSS-in-JS (styled-components/emotion) would fight it. Use `cva` + `cn()` for variants. |
| State | **Redux Toolkit slices** for client/UI state (session flow, timer, settings) |
| Server state | **RTK Query**, with endpoints **generated from FastAPI's OpenAPI** (`@rtk-query/codegen-openapi`). No hand-written API types. |
| Routing | React Router |
| Quality | oxlint, Prettier (+ tailwind plugin), Vitest + Testing Library |

### Infra
| Concern | Choice |
|---|---|
| Orchestration | **Docker Compose**: `docker-compose.yml` (dev) + `docker-compose.prod.yml` (override) |
| Dev | `db`, `api` (uvicorn `--reload`, source mounted), `web` (Vite dev server, proxies `/api` → `api`) |
| Prod | `db`, `api` (uvicorn workers), `nginx` (serves built SPA, proxies `/api`, gzip, cache headers). Runs on the home server, bound to `localhost:8473`; Postgres not exposed outside the compose network. `restart: unless-stopped` on all services. |
| Remote access | **Cloud Run frontend (basic auth) → existing ngrok tunnel + `reports_nginx` (smart-build-ai `reports-stage`) → home API**, deployed with Terraform from the Makefile. See §11. |
| Backups | Nightly `pg_dump` to a mounted host dir (`make backup` / `make restore f=`), keep 14 days. |
| Config | `.env` (gitignored) + `.env.example` |
| Tasks | **Makefile** (`make help`) |
| CI | GitHub Actions: backend (ruff, mypy, pytest vs Postgres, OpenAPI drift check), frontend (oxlint, prettier, tsc, vitest, build), prod-stack smoke test |
| Hooks | `pre-commit` (ruff, prettier, oxlint) |

### Repo layout
```
.
├── backend/
│   ├── app/
│   │   ├── api/v1/          # routers
│   │   ├── core/            # settings, db session, logging
│   │   ├── models/          # SQLAlchemy models
│   │   ├── schemas/         # Pydantic request/response models
│   │   ├── services/        # scheduling, grading, sessions
│   │   ├── generators/      # generator registry + poker generators
│   │   ├── content/         # pack definitions (YAML + md explanations)
│   │   ├── llm/             # LangChain chains (tutor, deck builder)
│   │   └── scripts/         # seed, export_openapi
│   ├── alembic/
│   ├── tests/
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
│   ├── src/{app,features,components/ui,api,lib}
│   ├── package.json
│   └── Dockerfile
├── nginx/nginx.conf
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
└── Makefile
```

---

## 4. Core Engine

### 4.1 Concepts
- **Pack**: a topic you study (`poker-math`, `cloud-infra`). Everything is scoped by pack: sessions, the daily new-card allowance, the tutor persona, stats. See §4.6.
- **Deck**: a skill within a pack ("Pot Odds"). Each deck has a lesson style (§4.6).
- **Card**: the unit of scheduling.
  - **Static**: fixed front/back.
  - **Generator**: references a registered generator (`generator_key`) plus difficulty `params`. Produces a fresh **problem instance** each review. FSRS schedules the card (the skill), not the instance.
- **Problem instance**: one rendered problem, with its seed, prompt payload and hidden answer key.
- **Review**: one graded attempt on an instance.
- **Session**: a sitting (Review / Drill / Learn / Quiz), scoped to one pack, or to none for an "everything due" review.

### 4.2 Generators
```python
@register("pot_odds_required_equity")
class PotOddsRequiredEquity(Generator):
    answer_type = "bucket"
    def generate(self, rng: Random, params: Params, ctx: GenContext) -> Instance: ...
    # ctx.stakes_format: "live" | "online";  ctx.level: 1–3
```
- Pure, seeded, deterministic: same seed + params → same instance (reproducible bugs, testable).
- Each generator ships property tests that check the answer key against an independent brute-force computation where possible.
- Each generator provides a `shortcut` (one-liner) and an `explanation_md` (worked solution) built from the instance.

### 4.3 Answer types & grading
| Type | Input | Grading |
|---|---|---|
| `bucket` | 5 contiguous buckets | Correct bucket only |
| `choice` | N options | Exact |
| `action` | Fold / Call / Raise | Against EV-maximising action |
| `flip` | Reveal → self-rate | User picks Again/Hard/Good/Easy |

**Bucket construction:** counts use exact values (width 1). Money amounts use "nice" steps ($5, $10, $25…) sized to the problem, with boundaries on multiples of the step for readable labels. Percentages use even widths by level (L1 10 pts, L2 6, L3 4); the correct bucket is centred on the exact answer, so the tolerance is ±width/2. The correct slot is drawn uniformly from the slots that keep all five buckets inside 0–100%; near an edge (e.g. a 20% answer at L1) only some slots are feasible, which is unavoidable with contiguous buckets and shrinks as the level rises.

**Rating (auto-graded types):**
| Result | Rating |
|---|---|
| Wrong | Again |
| Correct, latency > 2× target | Hard |
| Correct, latency ≤ 2× target | Good |
| Correct, latency ≤ 0.5× target | Easy |

### 4.4 Study modes
- **Review**: FSRS due queue + capped new cards per day.
- **Drill**: rapid-fire on chosen decks, timer visible, **logged but does not update FSRS** (prevents cramming from distorting intervals).
- **Learn**: introduces new cards with the worked example first.
- **Quiz**: one lesson-quiz deck, every question once, easiest first; scored (§4.6).

### 4.5 LLM usage (LangChain)
Scoped and optional; the app works fully without it.
- **Tutor** (M2): "Explain differently" on a result. The chain receives the deterministic solution + user's answer and only *rephrases or teaches*; it never recomputes.
- **Deck builder** (M5): turn pasted notes/URL into static cards for non-poker topics, then a review screen before saving.

### 4.6 Topics and lesson styles

**Topics.** A pack is a topic. `content/<slug>/pack.yaml` sets, besides its decks:

| Field | Meaning |
|---|---|
| `tagline` | Subtitle on the topic card |
| `tutor_prompt` | Tutor persona; a generic one if absent. Shared rules (never contradict the solution, ≤150 words) always apply |
| `features` | Opt-in UI, e.g. `[stakes_format]` for poker's Live/Online toggle |
| `unlock` | `sequential` (advisory lock after the previous deck, poker) or `open` (every deck available) |
| `lesson_style` | Default for decks that don't set one |

- Sessions take `pack_slug`. With `deck_ids` only, the pack is inferred (decks must share one). With neither, the session reviews due cards across every pack and introduces **no new cards**.
- The daily new-card limit applies **per pack** and is a ceiling, not a quota: at most `daily_new_limit` new cards per topic per day, and unused days don't roll over. Quiz sessions ignore it and don't consume it.
- Decks may declare `builds_on: [deck-slug]`: a soft prerequisite shown as a hint, never enforced.

**Lesson styles** (per deck):

| Style | Flow |
|---|---|
| `drill` | Optional lesson; cards repeat via FSRS; generated problems re-randomize (poker) |
| `lesson_quiz` | Short theory (`lesson_md`, 3–5 min read), then a **quiz**: every question in the deck once, easiest first, feedback after each, score at the end |

- **Difficulty**: cards carry `difficulty: 1 | 2 | 3` (recall, apply, scenario). The loader sorts each deck's cards by difficulty, keeping authored order within a level.
- **Quiz mode** (`mode: quiz`, exactly one deck): ignores the daily cap. Every answer, retakes included, is an FSRS review, so a miss comes back sooner and the questions then live in normal Review. FSRS gives little extra stability to a correct answer minutes after the last one, so retakes can't inflate intervals. `missed_only: true` re-asks the questions whose latest quiz answer was wrong.
- **Deck score / Mastered**: the share of a deck's active questions whose latest quiz answer was right, across every quiz, retake and abandoned quiz. ≥ 80% marks the deck mastered. It gates nothing. Computed from reviews; no progress table.

**Chapters.** Lesson-quiz decks are split into chapters (`sections` in YAML): a 4–6 minute read (about 500–800 words) followed by 5–7 questions on that chapter, easiest first. A deck has `cards` or `sections`, not both.

- Storage: `deck_sections` (deck, slug, position, title, lesson_md); `cards.section_id`; `study_sessions.section_id` for chapter quizzes.
- `SessionIn.section_id` starts a chapter quiz (deck inferred); `missed_only` works per chapter or per deck. Full-deck quizzes remain as a cumulative review.
- Chapter and deck scores use the same rule (latest quiz answer per question); a chapter at ≥ 80% gets a check, the deck is Mastered at ≥ 80% across all its questions.
- **Closed-book rule:** every fact a question tests must be taught in its chapter or an earlier one. Review includes a reviewer that sees only the chapter text and must be able to answer its questions. CI enforces 5–7 questions and a minimum length per chapter.

**Authored multiple choice.** Static cards may be `answer_type: choice`:

```yaml
- slug: sg-vs-nacl
  kind: static
  answer_type: choice
  difficulty: 2
  target_ms: 30000
  front_md: An instance accepts SSH but replies never reach the client. Why?
  choices: [SG lacks an outbound rule, NACL blocks outbound ephemeral ports, No IGW route, No public IP]
  correct: 1                 # zero-based
  back_md: Security groups are stateful; NACLs are stateless, so replies need outbound 1024-65535.
  source: https://docs.aws.amazon.com/vpc/latest/userguide/vpc-network-acls.html
```

2–5 unique choices, `back_md` is the explanation, `source` links the docs that back the answer. Choices are shuffled per instance from the stored seed and graded like generated choice cards. Decks carry `reviewed: YYYY-MM-DD` for spotting stale content.

---

## 5. Data Model (Postgres)

All PKs `uuid` (v7 via `uuid-utils` for index locality). All tables have `created_at`; mutable ones have `updated_at`. JSONB for polymorphic payloads, validated by Pydantic at the boundary.

```
users
  id PK, email NULL UNIQUE, display_name, settings JSONB, created_at

packs
  id PK, slug UNIQUE, name, description, version, created_at, updated_at

decks
  id PK, pack_id FK→packs, slug, name, description, lesson_md,
  section SMALLINT, position SMALLINT, unlock_after_deck_id FK NULL
  UNIQUE(pack_id, slug)

cards
  id PK, deck_id FK→decks, slug, kind ENUM(static, generator),
  answer_type ENUM(bucket, choice, action, flip),
  generator_key NULL, params JSONB,          -- generator cards
  front_md NULL, back_md NULL,               -- static cards
  target_ms INT, is_active BOOL, position SMALLINT
  UNIQUE(deck_id, slug)

user_card_states                              -- FSRS state per user×card
  user_id FK, card_id FK, PK(user_id, card_id)
  state ENUM(new, learning, review, relearning), stability FLOAT, difficulty FLOAT,
  due TIMESTAMPTZ, last_review TIMESTAMPTZ NULL, reps INT, lapses INT,
  level SMALLINT DEFAULT 1                    -- difficulty ramp L1–L3
  INDEX(user_id, due)

study_sessions
  id PK, user_id FK, mode ENUM(review, drill, learn), deck_ids UUID[],
  started_at, ended_at NULL

problem_instances
  id PK, user_id FK, card_id FK, session_id FK, seed BIGINT,
  prompt JSONB,          -- what the client renders
  answer_key JSONB,      -- never serialised to client before answer
  choices JSONB NULL, answered_at NULL, created_at

reviews
  id PK, user_id FK, card_id FK, instance_id FK UNIQUE, session_id FK,
  response JSONB, is_correct BOOL, rating SMALLINT(1–4),
  latency_ms INT, counted_for_srs BOOL,
  state_before JSONB, state_after JSONB,     -- FSRS snapshots, allows optimiser + undo
  created_at
  INDEX(user_id, created_at), INDEX(card_id, created_at)
```

Content (packs/decks/cards) is **seeded idempotently** from `app/content/` via upsert on slug (`make seed`), so content lives in git, not hand-edited in the DB.

---

## 6. REST API (`/api/v1`)

Conventions: plain resources (no success envelope); errors are `{"error": {"code", "message", "details"}}`; cursor pagination `{"items": [...], "next_cursor"}` only on history endpoints; timestamps ISO-8601 UTC.

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{status, db}` |
| GET | `/me/settings` | `SettingsOut` |
| PATCH | `/me/settings` | `SettingsOut`. Body: `SettingsIn` (partial) |
| GET | `/packs` | `PackOut[]` |
| GET | `/packs/{slug}` | `PackDetailOut` (with decks) |
| GET | `/decks/{id}` | `DeckOut` |
| POST | `/sessions` | `SessionOut`. Body: `{mode, deck_ids?, new_limit?}` |
| POST | `/sessions/{id}/next` | `NextOut`: `{problem: ProblemOut \| null, queue: {due, new, reviewed}}`. `problem: null` = queue empty. Idempotent until the pending problem is answered. |
| POST | `/instances/{id}/answer` | `GradeOut`. Body: `AnswerIn` |
| POST | `/sessions/{id}/end` | `SessionSummaryOut` |
| GET | `/stats/overview` | `StatsOverviewOut`: streak, today, due, 7-day accuracy and median time, 14-day activity, per-deck accuracy / on-time share / mastery, weakest 3 decks |
| GET | `/stats/decks/{id}` | `DeckStatsOut`: per-card reviews, accuracy, median time, FSRS state |
| GET | `/reviews?cursor=` | `Page[ReviewOut]` |
| POST | `/instances/{id}/tutor` | `TutorOut`. Body `{question?}`. 409 until the problem is answered (never leaks the key); 503 if no API key. |
| GET | `/config` | `{tutor_enabled}` |

`next` is a POST because it creates an instance. It returns a wrapper (not `204`) so the client always gets queue counts for the progress bar.

### Response models (Pydantic)
```python
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, Field

Rating = Literal["again", "hard", "good", "easy"]
Mode = Literal["review", "drill", "learn"]
Action = Literal["fold", "call", "raise"]

class DeckOut(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str
    section: int
    locked: bool
    card_count: int
    due_count: int
    new_count: int
    mastery: float  # 0–1, share of cards in review state with stability > threshold

class SettingsOut(BaseModel):
    stakes_format: Literal["live", "online"] = "online"
    daily_new_limit: int = 10
    show_timer: bool = True

class SettingsIn(BaseModel):
    stakes_format: Literal["live", "online"] | None = None
    daily_new_limit: int | None = Field(default=None, ge=0, le=100)
    show_timer: bool | None = None

class PackOut(BaseModel):
    id: UUID
    slug: str
    name: str
    description: str
    deck_count: int

class PackDetailOut(PackOut):
    decks: list[DeckOut]

class SessionOut(BaseModel):
    id: UUID
    mode: Mode
    deck_ids: list[UUID]
    started_at: datetime
    due_count: int
    new_count: int

# --- Problems: discriminated on answer_type ---
class Scene(BaseModel):
    hero: list[str] = []          # ["Ah", "Kd"]
    board: list[str] = []         # ["Qs", "Jh", "2c"]
    pot: float | None = None
    bet: float | None = None
    hero_stack: float | None = None
    villain_stack: float | None = None
    street: Literal["preflop", "flop", "turn", "river"] | None = None

class ProblemBase(BaseModel):
    instance_id: UUID
    card_id: UUID
    deck_slug: str
    prompt: str                   # short markdown question
    scene: Scene | None = None    # rendered visually when present
    target_ms: int
    is_new: bool

class Bucket(BaseModel):
    id: int                       # 0–4
    label: str                    # "30–35%"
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

ProblemOut = Annotated[
    BucketProblem | ChoiceProblem | ActionProblem | FlipProblem,
    Field(discriminator="answer_type"),
]

# --- Answering ---
class AnswerIn(BaseModel):
    response: int | Action | None = None  # bucket/choice id, action; None for flip
    self_rating: Rating | None = None      # flip only
    latency_ms: int = Field(ge=0)

class GradeOut(BaseModel):
    instance_id: UUID
    is_correct: bool | None               # None for flip
    rating: Rating
    correct_response: int | Action | None
    exact_answer: float | str | None      # e.g. 31.8 (shown alongside bucket)
    back_md: str | None                   # flip cards
    shortcut: str
    explanation_md: str
    latency_ms: int
    target_ms: int
    next_due: datetime | None             # None in drill mode

# --- Stats ---
class DeckStat(BaseModel):
    deck_id: UUID
    deck_name: str
    reviews: int
    accuracy: float
    median_latency_ms: int

class SessionSummaryOut(BaseModel):
    session_id: UUID
    reviewed: int
    correct: int
    accuracy: float
    median_latency_ms: int
    by_deck: list[DeckStat]

class StatsOverviewOut(BaseModel):
    streak_days: int
    reviews_today: int
    due_now: int
    accuracy_7d: float
    median_latency_ms_7d: int
    weakest: list[DeckStat]               # feeds Drill suggestions

class TutorOut(BaseModel):
    message_md: str
```

---

## 7. Poker Math Pack (v1 content)

Full card-by-card curriculum in **[CURRICULUM.md](CURRICULUM.md)**: 11 sections (hand basics → number fluency → combinatorics → outs → pot odds → preflop → betting math → implied odds → stack geometry → EV → range vs. range) plus a mixed-spot capstone. 58 cards, ~45 generated.

## 8. UI (mobile-first)
- **Home**: due count, streak, Review / Drill, weakest decks, **Live / Online toggle**.
- **Card**: rendered cards + board, pot/bet chips, **5 large bucket buttons** (thumb-reachable), timer bar against target.
- **Result**: correct bucket highlighted, exact value, time, shortcut, expandable explanation, "Explain differently" (tutor).
- **Decks**, **Stats**.
- Dark mode default.

---

## 9. Milestones

| Milestone | Scope |
|---|---|
| **M0: Infra** ✅ | Compose (db/api/web), Makefile, Alembic baseline, health check, OpenAPI → RTK Query codegen, CI. |
| **M1: Engine** ✅ | Models, seeding, FSRS, sessions, static `flip` cards end-to-end. |
| **M2: Generators** ✅ | Generator registry, `bucket` grading, live/online rendering, sections 0–4, lessons, result/explain screen, tutor chain. |
| **M3: Betting math** ✅ | Sections 5–9, capstone, Drill mode, stats. |
| **M4: Topics** | Packs as topics, per-pack limits, lesson-quiz decks, authored multiple choice, `cloud-infra` pack (AWS + Terraform). |
| **M5: Generic learning** | LLM deck builder, CSV import, user-created decks. |
| **M6: Remote access** ✅ | Cloud Run frontend at `learn.reportnote.app` with basic auth, `/mentat/` route on the existing ngrok tunnel's nginx (`reports_nginx`) to the home API with a shared-secret gate, Terraform + Makefile deploy (§11). |
| **v2** | Multi-user auth, PWA/offline, section 10, `preflop-ranges` pack. |

---

## 10. Open Questions
1. LLM provider for the tutor: Anthropic by default?
2. Daily new-card limit default (proposal: 10).

---

## 11. Remote access (Cloud Run)

**Goal:** use Mentat from anywhere at `https://learn.reportnote.app` for Ryan only (single user). Cost and complexity match the ReportNote client in smart-build-ai: one Cloud Run service, Artifact Registry, a domain mapping and Terraform state in GCS. No IAP, no Secret Manager, no Cloudflare, no load balancer. The home deploy (`make prod-up`, LAN on :8473) stays unchanged.

### 11.1 Architecture

```
Browser ──HTTPS──▶ learn.reportnote.app (Cloud Run domain mapping, Google-managed cert)
                     ▼
                   Cloud Run `mentat-web` (nginx: basic auth, SPA, /api proxy)
                     │  /api/* ──HTTPS──▶ https://<NGROK_PERMANENT_DOMAIN>/mentat/api/*
                     │  adds header  X-Mentat-Gate: <secret>
                     ▼
Home server (existing):  ngrok ─▶ reports_nginx (smart-build-ai reports-stage)
                                    ├─ /stage/reports/ ─▶ ReportNote API   (unchanged)
                                    └─ /mentat/  ─▶ Mentat nginx :8081 "gate" ─▶ api:8000 ─▶ Postgres
                                                     403 unless X-Mentat-Gate matches
```

- **Frontend:** the same SPA build, served by nginx on Cloud Run. `/api` stays same-origin, so there's no CORS work and no frontend code change.
- **Access:** a single nginx **basic auth** credential (Ryan's) on Cloud Run, which the browser remembers. There are no user accounts. It exists only because the app is public on the internet and the tutor spends Anthropic credits, so anyone who finds the URL would otherwise be using them.
- **Route to the API:** **reuse the existing ngrok tunnel and its nginx (`reports_nginx`)** that already expose ReportNote's API from the home server. That means no new tunnel, no static IP, no port forwarding and no extra ngrok domain. `reports_nginx` gets a `/mentat/` location that strips the prefix and proxies to Mentat's nginx on a shared Docker network. The ngrok domain is public, so Mentat's nginx listens on a dedicated **gate** server (`:8081`, not published to the LAN). It returns 403 unless `X-Mentat-Gate` equals `MENTAT_GATE_SECRET`. Only Cloud Run's nginx sends that header, and it also sends `ngrok-skip-browser-warning`.
- **Considered and rejected for now:**
  - **IAP:** free, and it stops bots before they reach the container. But it needs `google-beta`, a one-time manual console setup because the project has no organization, and per-identity IAM bindings, which is more setup than a single-user app needs.
  - **Tailscale Funnel:** a second tunnel when one already exists.
  - **Cloudflare Tunnel:** it means moving `reportnote.app`'s nameservers off Porkbun.
  - **Port forward + static IP:** exposes your home IP.

### 11.2 Repo changes

**Project-Mentat**

| Path | Change |
|---|---|
| `infra/terraform/versions.tf` | `google` provider. GCS backend in bucket `sbai-398819-terraform-state`, with its **own prefix `project-mentat`** so it never shares state with another stack. |
| `infra/terraform/main.tf` | Artifact Registry `mentat-images` (us-east1, cleanup policy: keep the 5 newest images, delete the rest after 30 days). Cloud Run v2 `mentat-web`: public invoker (`allUsers`, as on ReportNote), `cpu_idle = true`, min 0 / max 1 instance, 256Mi, port 8080, env `API_UPSTREAM_HOST`, `MENTAT_GATE_SECRET`, `HTPASSWD`. Domain mapping `learn.reportnote.app`. |
| `infra/terraform/variables.tf`, `outputs.tf`, `terraform.tfvars` | Non-secret values are committed (project, region `us-east1`, domain). Secrets are `sensitive = true` variables passed from `.env` as `TF_VAR_*` by `infra/tf.sh`. They end up in the private state bucket, which is acceptable at this scale. Outputs: the run.app URL and the DNS record to create. |
| `frontend/Dockerfile` | New `cloudrun` stage: `nginx:1.27-alpine` with `dist`, `nginx/cloudrun.conf.template`, and a 3-line entrypoint that writes `$HTPASSWD` to a file and then hands off to the stock entrypoint, which runs envsubst on the templates. The existing `prod` stage is untouched. |
| `nginx/cloudrun.conf.template` | `listen 8080`, `auth_basic` using that htpasswd file. `/api/` proxies to `https://${API_UPSTREAM_HOST}/mentat/api/` resolved at request time (`resolver`, Cloud Run metadata DNS), upstream certificate verified (`proxy_ssl_verify on`), with `proxy_ssl_server_name on`, `Host ${API_UPSTREAM_HOST}`, `X-Mentat-Gate ${MENTAT_GATE_SECRET}`, `ngrok-skip-browser-warning: 1`. Same security headers and caching as `nginx/nginx.conf`, plus the bot rules in §11.4. |
| `nginx/gate.conf.template` | `:8081` server: returns 403 unless the header matches, otherwise proxies to `api:8000`. Only loaded by the remote override below. |
| `docker-compose.remote.yml` (new) | Override used only by `make prod-up-remote`. It mounts the gate template with `MENTAT_GATE_SECRET` and puts nginx on the external network **`mentat_edge`** under the alias `mentat_nginx`. Plain `make prod-up` behaves exactly as today. |
| `frontend/public/robots.txt` | `User-agent: *` / `Disallow: /` |
| `Makefile` | `cloud-init` (terraform init + targeted apply of the registry, so the first push has somewhere to go), `cloud-plan`, `cloud-deploy` (build with `--platform linux/amd64`, push `:$(git sha)`, then `terraform apply -var image_tag=<sha>`), `cloud-url`, `cloud-password` (prompts for your password and prints the `HTPASSWD` line), `prod-up-remote` (creates the `mentat_edge` network if missing, then starts prod plus the remote override). `deploy` (`infra/deploy.sh`) runs both on the home server: pull, `prod-up-remote`, then `cloud-deploy` if the image or Terraform config changed. Auth is your gcloud login, with no key files. Terraform is the only deploy path. |
| `.env.example` | `MENTAT_GATE_SECRET`, `API_UPSTREAM_HOST`, `HTPASSWD`. |
| `README.md` | New "Remote access" section covering how to deploy and the manual checklist in §11.5. |
| CI | `terraform fmt -check` + `validate` (no cloud credentials), a gate smoke test (403 without the secret, 200 with it), and a Cloud Run image smoke test (401 / 200 / bot 404s). |

**smart-build-ai (`reports/`, stack `reports-stage`)**, separate PRs #17/#18 (the route first landed in the unused `router/` stack, then moved to `reports_nginx`):

| Path | Change |
|---|---|
| `reports/nginx.reports-stage.conf` | Add a `location /mentat/` block: `set $mentat_upstream http://mentat_nginx:8081` with the Docker DNS resolver, and strip the prefix. Because the upstream is resolved per request, `reports_nginx` still starts when Mentat is down. |
| `reports/docker-compose.stage.yml` | `reports_nginx` joins the external `mentat_edge` network, and `reports-build-deploy.sh` creates the network if it's missing. `router/` is marked unused (`router/README.md`): starting it would put a second ngrok agent on the same domain. |

### 11.3 Deploy flow

```bash
make cloud-init            # once per machine
make cloud-deploy          # build, push :<sha>, terraform apply
```

Each deploy is a Terraform plan whose diff is the image tag. To roll back, run `make cloud-deploy` from an older commit. To change your password, run `make cloud-password`, update `HTPASSWD` in `.env`, and run `make cloud-deploy`.

### 11.4 Bot-traffic and cost controls

These are the same fixes as the ReportNote client in smart-build-ai (Nov 2026):

1. `cpu_idle = true`: request-based billing, so CPU is charged only while a request is being handled.
2. nginx returns 404 for scanner probes: `wp-admin`, `wp-login`, `wp-content`, `wp-includes`, `xmlrpc`, `.git`, `.env`, `*.php`.
3. Missing files with an extension (`xml txt map json ico png jpe?g svg js css`) get a real 404 instead of the SPA shell.
4. `robots.txt` disallows everything.

Additions for Mentat:

5. `min_instance_count = 0`, `max_instance_count = 1`: nothing runs when idle, and the single instance caps the worst-case bill.
6. Basic auth returns 401 to everyone without a login straight from nginx, so bots never get the app or reach the API.
7. On the home side, the ngrok domain is already public and gets scanned. The `/mentat/` gate returns 403 in nginx, so scans never reach FastAPI or the tutor's Anthropic key, and you only pay a few bytes of ngrok traffic each time.

### 11.5 Manual steps only Ryan can do (these go in the README)

1. **Porkbun DNS:** add a CNAME record `learn` → `ghs.googlehosted.com`, TTL 600. Don't change any other records.
2. **Domain verification:** `reportnote.app` is already mapped in project `sbai-398819`, so it's verified. Confirm it's verified under the Google account that runs Terraform (Search Console). If it isn't, the domain-mapping apply fails.
3. **gcloud on the deploy machine:** run `gcloud auth login` and `gcloud auth application-default login`.
4. **Gate secret:** generate it with `openssl rand -hex 32` and put it in `.env` as `MENTAT_GATE_SECRET` on **both** the home server and the deploy machine.
5. **Password:** run `make cloud-password`, then put the output in the deploy machine's `.env` as `HTPASSWD`.
6. **Home server, Mentat:** run `git pull && make prod-up-remote`.
7. **Home server, ReportNote stack:** in `~/stage/smart-build-ai`, run `git pull`, then `docker compose -p reports-stage -f reports/docker-compose.stage.yml up -d --no-deps reports_nginx`. Then `curl -s -o /dev/null -w '%{http_code}' https://<NGROK_PERMANENT_DOMAIN>/mentat/api/v1/health` should return **403**, which means the gate is working.
8. **Deploy machine:** set `API_UPSTREAM_HOST` in `.env` to your `NGROK_PERMANENT_DOMAIN` (from the ReportNote stack's environment), then run `make cloud-deploy`. The managed certificate for `learn.reportnote.app` can take 15–60 minutes after the CNAME resolves.
