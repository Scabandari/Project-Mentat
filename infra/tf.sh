#!/usr/bin/env bash
# Runs terraform in infra/terraform with secrets from the repo's .env exported as TF_VAR_*.
# .env must be shell-sourceable: quote values containing $ or spaces (HTPASSWD='ryan:$apr1$...').
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.env"
  set +a
fi
export TF_VAR_api_upstream_host="${API_UPSTREAM_HOST:-}"
export TF_VAR_gate_secret="${MENTAT_GATE_SECRET:-}"
export TF_VAR_htpasswd="${HTPASSWD:-}"
cd "$ROOT/infra/terraform"
exec terraform "$@"
