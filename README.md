# Project Mentat

A learning app built to learn anything, starting with the mathematics of No-Limit Hold'em.
See [SPEC.md](SPEC.md) for the product and technical spec.

## Stack

FastAPI · SQLAlchemy 2 (async) · Alembic · Postgres 16 · React 19 · TypeScript · Tailwind + shadcn/ui · Redux Toolkit + RTK Query · Docker Compose · nginx

## Prerequisites

Docker (with Compose v2), [uv](https://docs.astral.sh/uv/), [pnpm](https://pnpm.io/) 10, Node 22.

## Quick start

```bash
make setup   # local deps (for IDE/lint), .env, pre-commit hooks
make up      # db + api + web; migrations and seed run on api start
```

Host ports default to **5442** (Postgres), **8474** (API) and **5474** (web) so Mentat runs alongside other projects. Override `DB_PORT` / `API_PORT` / `WEB_PORT` in `.env`.

| URL | What |
|---|---|
| http://localhost:5474 | Frontend (Vite, hot reload) |
| http://localhost:8474/api/docs | API docs (Swagger) |
| http://localhost:8474/api/v1/health | Health check |

## On your phone (same Wi-Fi)

Set `WEB_BIND=0.0.0.0` in `.env`, run `make up`, then open `http://<laptop-ip>:5474` on the phone
(`ipconfig getifaddr en0` on macOS, `hostname -I` on Linux). Only the web port is exposed; Vite
proxies `/api` to the API. For prod, the equivalent is `HTTP_BIND=0.0.0.0` → port 8473.
No auth yet, so only do this on a network you trust.

## Common commands

```bash
make help                     # everything
make logs s=api               # tail a service
make migration m="add decks"  # autogenerate migration
make migrate                  # apply migrations
make gen-api                  # backend changed? regenerate the typed frontend client
make check                    # lint + typecheck + tests (stack must be up for api tests)
make psql                     # DB shell
```

**Tutor (optional):** set `ANTHROPIC_API_KEY` in `.env` to enable "Explain differently" on results (model: `TUTOR_MODEL`, default `claude-haiku-5-5`). Without a key the button is hidden.

**API contract workflow:** change Pydantic schemas or routes → `make gen-api` → commit
`frontend/openapi.json` and `frontend/src/api/generated.ts`. CI fails if they drift.

## Production (self-hosted)

```bash
make prod-up      # db + api + nginx on http://localhost:8473
make backup       # pg_dump to ./backups (14-day retention), cron this nightly
make restore f=backups/mentat-YYYYMMDD-HHMMSS.dump
```

Override the bind address/port with `HTTP_BIND` / `HTTP_PORT` in `.env`. Public access via a
Cloudflare Tunnel subdomain is planned (see SPEC §3); auth must land first.
