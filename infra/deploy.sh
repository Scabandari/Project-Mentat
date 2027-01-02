#!/usr/bin/env bash
# `make deploy`: update the home server, then Cloud Run if its image or infra changed.
# Run it on the home server. FORCE=1 redeploys Cloud Run anyway (e.g. after a .env change).
set -euo pipefail
cd "$(dirname "$0")/.."

# Everything that ends up in the Cloud Run image or its Terraform config.
CLOUD_PATHS=(frontend nginx/cloudrun.conf.template nginx/cloudrun-entrypoint.sh infra/terraform)

die() { echo "deploy: $*" >&2; exit 1; }

# Check everything first, so a missing login can't leave a half-finished deploy.
for cmd in docker gcloud terraform; do
  command -v "$cmd" >/dev/null || die "$cmd isn't installed on this machine"
done
[ "$(git branch --show-current)" = main ] || die "not on main (run: git checkout main)"
git diff --quiet HEAD || die "there are uncommitted changes (see: git status)"
live="$(infra/tf.sh output -raw image_tag)" ||
  die "can't read the live Cloud Run version. Log in again (gcloud auth application-default login), or run 'make cloud-init && make cloud-deploy' if this machine has never deployed"

git pull --ff-only

echo "==> Home server"
make prod-up-remote

echo "==> Cloud Run (live: $live)"
if [ -z "${FORCE:-}" ] && git diff --quiet "$live" HEAD -- "${CLOUD_PATHS[@]}" 2>/dev/null; then
  echo "Nothing changed for Cloud Run; skipping. (FORCE=1 to deploy anyway)"
else
  make cloud-deploy
  live="$(infra/tf.sh output -raw image_tag)"
fi

echo "==> Done. Home server: $(git rev-parse --short HEAD), Cloud Run: $live"
