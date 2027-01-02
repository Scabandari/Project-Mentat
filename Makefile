SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE      := docker compose
COMPOSE_PROD := docker compose -f docker-compose.yml -f docker-compose.prod.yml
COMPOSE_REMOTE := $(COMPOSE_PROD) -f docker-compose.remote.yml
API          := $(COMPOSE) exec api
DB_USER      ?= mentat
DB_NAME      ?= mentat

.PHONY: help setup up down restart build ps logs prod-up prod-down prod-logs prod-up-remote \
        cloud-init cloud-plan cloud-deploy cloud-url cloud-password \
        migrate migration downgrade seed psql db-reset backup restore \
        test test-api test-web lint fmt typecheck check gen-api \
        shell-api shell-web clean

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-14s\033[0m %s\n", $$1, $$2}'

# ---------- Setup ----------
setup: ## Install local deps (uv, pnpm), create .env, install pre-commit
	@test -f .env || cp .env.example .env
	cd backend && uv sync
	cd frontend && pnpm install
	uvx pre-commit install

# ---------- Dev stack ----------
up: ## Start dev stack (db, api, web) and wait until healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop dev stack
	$(COMPOSE) down

restart: ## Restart a service: make restart s=api
	$(COMPOSE) restart $(s)

build: ## Rebuild images
	$(COMPOSE) build

ps: ## List running services
	$(COMPOSE) ps

logs: ## Tail logs (all, or s=api)
	$(COMPOSE) logs -f $(s)

# ---------- Prod stack ----------
prod-up: ## Start prod stack (db, api, nginx)
	$(COMPOSE_PROD) up -d --build --wait

prod-down: ## Stop prod stack
	$(COMPOSE_PROD) down

prod-logs: ## Tail prod logs (s=service)
	$(COMPOSE_PROD) logs -f $(s)

prod-up-remote: ## Prod stack + remote-access gate on the shared router network (SPEC §11)
	@grep -qE '^MENTAT_GATE_SECRET=.{32,}' .env || (echo "Set MENTAT_GATE_SECRET in .env (openssl rand -hex 32)"; exit 1)
	@docker network inspect mentat_edge >/dev/null 2>&1 || docker network create mentat_edge
	$(COMPOSE_REMOTE) up -d --build --wait

# ---------- Cloud Run frontend (SPEC §11) ----------
# Terraform (infra/terraform) is the only deploy path. Images are tagged with the git SHA;
# rollback = make cloud-deploy from an older commit. Secrets come from .env via infra/tf.sh.
CLOUD_REGION  := us-east1
CLOUD_PROJECT := sbai-398819
CLOUD_IMAGE   := $(CLOUD_REGION)-docker.pkg.dev/$(CLOUD_PROJECT)/mentat-images/mentat-web
SHA           := $(shell git rev-parse --short HEAD 2>/dev/null)
TF            := infra/tf.sh
# Tag for plans without a new build: IMAGE_TAG, else the deployed tag, else HEAD's SHA.
CURRENT_TAG    = $${IMAGE_TAG:-$$($(TF) output -raw image_tag 2>/dev/null || echo $(SHA))}

cloud-init: ## Once per machine: terraform init + create the image registry
	$(TF) init
	$(TF) apply -target=google_artifact_registry_repository.images -var image_tag=bootstrap

cloud-plan: ## Plan Cloud Run infra changes (keeps the deployed image)
	$(TF) plan -var image_tag=$(CURRENT_TAG)

cloud-deploy: ## Build + push the frontend image (:<git sha>) and terraform apply
	@git diff --quiet HEAD -- frontend nginx || (echo "Uncommitted changes in frontend/ or nginx/; commit first so the image tag matches the code"; exit 1)
	gcloud auth configure-docker $(CLOUD_REGION)-docker.pkg.dev --quiet
	docker build --platform linux/amd64 --target cloudrun --build-context nginxconf=nginx -t $(CLOUD_IMAGE):$(SHA) frontend
	docker push $(CLOUD_IMAGE):$(SHA)
	$(TF) apply -var image_tag=$(SHA)

cloud-url: ## Print the frontend URLs and the DNS record to create
	@$(TF) output

cloud-password: ## Generate the HTPASSWD line for .env (prompts for a password)
	@read -rp "Username [ryan]: " u >&2; u=$${u:-ryan}; \
	read -rsp "Password: " p1 >&2; echo >&2; read -rsp "Repeat password: " p2 >&2; echo >&2; \
	if [ -z "$$p1" ]; then echo "Password can't be empty" >&2; exit 1; fi; \
	if [ "$$p1" != "$$p2" ]; then echo "Passwords don't match" >&2; exit 1; fi; \
	hash=$$(printf '%s' "$$p1" | openssl passwd -apr1 -stdin) || exit 1; \
	echo "Add this line to .env (single quotes matter):" >&2; echo "HTPASSWD='$$u:$$hash'"

# ---------- Database ----------
migrate: ## Apply all migrations
	$(API) uv run alembic upgrade head

migration: ## Autogenerate a migration: make migration m="add cards"
	@test -n "$(m)" || (echo 'usage: make migration m="message"'; exit 1)
	$(API) uv run alembic revision --autogenerate -m "$(m)"

downgrade: ## Roll back one migration
	$(API) uv run alembic downgrade -1

seed: ## Upsert content packs into the DB
	$(API) uv run python -m app.scripts.seed

psql: ## Open psql shell
	$(COMPOSE) exec db psql -U $(DB_USER) -d $(DB_NAME)

db-reset: ## Destroy DB volume, then migrate + seed
	$(COMPOSE) down -v
	$(COMPOSE) up -d --build --wait
	$(MAKE) migrate seed

backup: ## pg_dump to ./backups (prod stack), keep 14 days
	@mkdir -p backups
	$(COMPOSE_PROD) exec -T db pg_dump -U $(DB_USER) -d $(DB_NAME) -Fc > backups/mentat-$$(date +%Y%m%d-%H%M%S).dump
	find backups -name 'mentat-*.dump' -mtime +14 -delete

restore: ## Restore a dump into prod DB: make restore f=backups/x.dump
	@test -n "$(f)" || (echo 'usage: make restore f=backups/file.dump'; exit 1)
	$(COMPOSE_PROD) exec -T db pg_restore -U $(DB_USER) -d $(DB_NAME) --clean --if-exists < $(f)

# ---------- Quality ----------
test: test-api test-web ## Run all tests

test-api: ## Backend tests (inside api container, uses db)
	$(API) uv run pytest $(args)

test-web: ## Frontend tests
	cd frontend && pnpm vitest run

lint: ## Lint backend + frontend
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && pnpm lint && pnpm format:check

fmt: ## Auto-format backend + frontend
	cd backend && uv run ruff check --fix . && uv run ruff format .
	cd frontend && pnpm format

typecheck: ## mypy + tsc
	cd backend && uv run mypy app tests
	cd frontend && pnpm typecheck

check: lint typecheck test ## Everything CI runs

gen-api: ## Export OpenAPI and regenerate RTK Query client
	cd backend && uv run python -m app.scripts.export_openapi > ../frontend/openapi.json
	cd frontend && pnpm gen:api

# ---------- Shells ----------
shell-api: ## Shell into api container
	$(API) bash

shell-web: ## Shell into web container
	$(COMPOSE) exec web sh

clean: ## Remove caches and build output
	find backend -type d \( -name __pycache__ -o -name .pytest_cache -o -name .mypy_cache -o -name .ruff_cache \) -prune -exec rm -rf {} +
	rm -rf frontend/dist frontend/node_modules/.vite
