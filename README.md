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

Override the bind address/port with `HTTP_BIND` / `HTTP_PORT` in `.env`.

## Remote access (learn.reportnote.app)

The frontend runs on Cloud Run behind a single basic-auth login. `/api` goes through the
existing ngrok tunnel and `reports_nginx` on the home server (smart-build-ai `reports-stage`
stack, route `/mentat/`) to a gate on Mentat's prod nginx, which rejects anything without the shared secret.
Design and cost controls: SPEC §11.

```
learn.reportnote.app ─▶ Cloud Run mentat-web (nginx: basic auth + SPA)
   /api ─▶ https://<ngrok domain>/mentat/api ─▶ reports_nginx ─▶ mentat_nginx:8081 (gate) ─▶ api
```

**To deploy an update**, run `make deploy` on the home server. It pulls `main`, updates the home server,
then deploys Cloud Run if anything it uses has changed (Terraform shows the plan; type yes). After
changing a secret in `.env`, run `make deploy FORCE=1`. The commands below are the separate steps.

**Home server:** `make prod-up-remote` replaces `make prod-up`. It's the same stack plus the gate,
on the `mentat_edge` network shared with `reports_nginx`. LAN access on :8473 is unchanged. Don't
switch back to plain `make prod-up` or the gate goes away (remote `/api` then returns 502).

**Deploy machine** (needs Docker, gcloud and Terraform >= 1.5):

```bash
make cloud-init        # once per machine: terraform init + create the image registry
make cloud-deploy      # build + push :<git sha>, terraform apply (shows the plan; type yes)
make cloud-plan        # preview infra changes without a new image
make cloud-url         # URLs + the DNS record for the domain mapping
make cloud-password    # new HTPASSWD line for .env (then make cloud-deploy)
```

Terraform (`infra/terraform`, state in `gs://sbai-398819-terraform-state/project-mentat/`) is the
only deploy path. Images are tagged with the git SHA, so rolling back means running
`make cloud-deploy` from an older commit. Secrets live in `.env` and reach Terraform through
`infra/tf.sh`. `.env` must be shell-sourceable, so keep the single quotes around `HTPASSWD`.

### One-time setup (only you can do these)

1. **Porkbun DNS** for `reportnote.app`: add `CNAME learn → ghs.googlehosted.com`, TTL 600. Don't
   change any other record.
2. **Search Console:** confirm `reportnote.app` is verified under the Google account you'll run
   Terraform as. It already is if that's the account that mapped `reportnote.app`. If it isn't,
   the domain-mapping apply fails with a verification error.
3. **gcloud** on the deploy machine: `gcloud auth login` (for `docker push`) and
   `gcloud auth application-default login` (for Terraform).
4. **Gate secret:** `openssl rand -hex 32`. Put it in `.env` as `MENTAT_GATE_SECRET` on **both**
   the home server and the deploy machine.
5. **Password:** `make cloud-password`, then put the `HTPASSWD='…'` line in the deploy
   machine's `.env`.
6. **ReportNote stack** (smart-build-ai, home server): pull the `/mentat/` route on
   `reports_nginx` (smart-build-ai PR #18) and recreate only that container so it joins
   `mentat_edge`:
   ```bash
   docker network create mentat_edge 2>/dev/null || true
   cd ~/stage/smart-build-ai && git pull
   docker compose -p reports-stage -f reports/docker-compose.stage.yml up -d --no-deps reports_nginx
   ```
7. **Mentat** (home server): `git pull && make prod-up-remote`. Then check from anywhere:
   `curl -s -o /dev/null -w '%{http_code}\n' https://<ngrok domain>/mentat/api/v1/health` should
   print **403**, which means the gate is up and blocking requests without the secret.
8. **Deploy machine:** set `API_UPSTREAM_HOST` to the ReportNote stack's `NGROK_PERMANENT_DOMAIN` (bare
   hostname), then `make cloud-init && make cloud-deploy`. The certificate for
   `learn.reportnote.app` can take 15–60 minutes after the CNAME resolves. Until then the
   `run_app_url` from `make cloud-url` works.
9. **Commit `infra/terraform/.terraform.lock.hcl`** after the first `make cloud-init`.

**Troubleshooting**

| Symptom | Likely cause |
|---|---|
| 502 on `/api` from Cloud Run | `reports_nginx` can't reach `mentat_nginx` (not on `mentat_edge`, or Mentat started with plain `prod-up`), or the ngrok tunnel is down |
| 403 on `/api` from Cloud Run | `MENTAT_GATE_SECRET` differs between the home `.env` and the deploy `.env`; fix it, then `make cloud-deploy` and/or `make prod-up-remote` |
| Login prompt rejects your password | `HTPASSWD` lost its single quotes in `.env`; regenerate with `make cloud-password` |
| Domain shows a certificate error | Managed cert still provisioning; check the CNAME with `dig learn.reportnote.app CNAME` |
