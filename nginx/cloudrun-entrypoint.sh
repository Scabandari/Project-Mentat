#!/bin/sh
# Cloud Run entrypoint: write the basic-auth file from $HTPASSWD, check required env,
# then hand off to the stock nginx entrypoint (which renders /etc/nginx/templates).
set -eu
: "${HTPASSWD:?HTPASSWD is required (make cloud-password)}"
: "${API_UPSTREAM_HOST:?API_UPSTREAM_HOST is required}"
: "${MENTAT_GATE_SECRET:?MENTAT_GATE_SECRET is required}"

printf '%s\n' "$HTPASSWD" > /etc/nginx/htpasswd
chown root:nginx /etc/nginx/htpasswd
chmod 640 /etc/nginx/htpasswd

exec /docker-entrypoint.sh "$@"
