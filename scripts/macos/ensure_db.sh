#!/bin/bash
# Bring up (never recreate) the TradeCraft PostgreSQL container and verify it has data.
#
# Why this exists (2026-12-12):
#   The projects folder was consolidated/moved, which changed the Docker Compose
#   project name from the old folder name to "AITrader-2". `docker compose up` from
#   the new path therefore created a brand-new empty volume (aitrader-2_postgres_data)
#   and would have started an EMPTY sp1500_1d on port 5431 — the app connects fine and
#   every page has no data, which reads like "Postgres is broken".
#
#   The real data lives in a long-lived container named tradecraft-db, image
#   timescale/timescaledb:latest-pg18, with an anonymous volume at
#   /var/lib/postgresql. This script starts THAT container when it is stopped and
#   refuses to touch its storage in any other way. It is safe to run repeatedly.
#
# Exit codes: 0 = database reachable and populated, 1 = not usable (message explains).

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CONTAINER="${TRADECRAFT_DB_CONTAINER:-tradecraft-db}"
WAIT_SECONDS="${TRADECRAFT_DB_WAIT:-60}"

export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

DB_USER="postgres"; DB_NAME="sp1500_1d"; DB_PORT="5431"
if [ -f "$ROOT/.env" ]; then
    while IFS='=' read -r key value; do
        case "$key" in
            DB_USER) DB_USER="$value" ;;
            DB_NAME) DB_NAME="$value" ;;
            DB_PORT) DB_PORT="$value" ;;
        esac
    done < <(grep -E '^DB_(USER|NAME|PORT)=' "$ROOT/.env" | sed 's/[[:space:]]*$//')
fi

say() { printf '%s\n' "$*"; }
bad() { printf 'ERROR: %s\n' "$*" >&2; }

if ! command -v docker >/dev/null 2>&1; then
    bad "docker CLI not found on PATH. Install Docker Desktop or start it."
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    bad "Docker Desktop is not running. Open Docker Desktop and try again."
    exit 1
fi

if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
    bad "container '$CONTAINER' does not exist."
    say "This container holds your price history and is normally never removed."
    say "Before doing anything else, look for the data volume it used:"
    say "    docker volume ls"
    say "    docker run --rm -v <volume-name>:/v alpine du -sh /v"
    say "The real one is several GB (about 6.7 GB); anything under 100 MB is an"
    say "empty schema created by a stray 'docker compose up' and is not your data."
    exit 1
fi

status="$(docker inspect -f '{{.State.Status}}' "$CONTAINER" 2>/dev/null)"
if [ "$status" != "running" ]; then
    say "Container '$CONTAINER' is $status; starting it (storage is untouched)…"
    docker start "$CONTAINER" >/dev/null || { bad "docker start $CONTAINER failed."; exit 1; }
else
    say "Container '$CONTAINER' already running."
fi

# Wait for the server to accept connections.
i=0
until docker exec "$CONTAINER" pg_isready -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge "$WAIT_SECONDS" ]; then
        bad "Postgres in '$CONTAINER' did not become ready within ${WAIT_SECONDS}s."
        say "Recent container output:"
        docker logs --tail 20 "$CONTAINER" 2>&1 | sed 's/^/    /'
        exit 1
    fi
    sleep 1
done
say "Postgres accepting connections on 127.0.0.1:${DB_PORT}."

# Verify the data is actually there. An empty database is the failure mode that
# looks like a healthy connection.
tables="$(docker exec "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
    "select count(*) from information_schema.tables where table_schema='public'" 2>/dev/null | tr -dc '0-9')"
tables="${tables:-0}"
maxticker="$(docker exec "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
    "select coalesce(max(\"Date\")::text,'none') from aapl" 2>/dev/null | tr -d '\r' | sed 's/[[:space:]]*$//')"

say "Database '$DB_NAME': ${tables} tables, aapl latest date ${maxticker:-unknown}."

if [ "$tables" -lt 1000 ]; then
    bad "'$DB_NAME' has only ${tables} tables — this is an empty or partial database."
    say "You are probably connected to a volume created after the folder move."
    say "The live container and its data volume:"
    docker inspect -f '    {{.Name}} image={{.Config.Image}} volume={{range .Mounts}}{{.Name}}{{end}}' "$CONTAINER" 2>/dev/null
    say "Point Compose at that volume (see docker-compose.yml's TRADECRAFT_DATA_VOLUME)"
    say "instead of letting it create a new one."
    exit 1
fi

say "Database looks populated. Nothing was changed."
exit 0
