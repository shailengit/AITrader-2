#!/bin/bash
# Read-only live probe of the TradeCraft stack.
#
# Answers two questions the file logs cannot:
#   1. Is anything serving the API on :8000, and does it return data?
#   2. Does the running tradecraft-db container actually hold sp1500_1d's tables?
#
# Changes nothing. Safe to run while the app is up or down.
#
# Usage: ./scripts/macos/probe_live.sh

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

TOKEN="$(grep -m1 '^API_AUTH_TOKEN=' "$ROOT/.env" 2>/dev/null | cut -d= -f2-)"
DB_USER="$(grep -m1 '^DB_USER=' "$ROOT/.env" 2>/dev/null | cut -d= -f2-)"; DB_USER="${DB_USER:-postgres}"
DB_NAME="$(grep -m1 '^DB_NAME=' "$ROOT/.env" 2>/dev/null | cut -d= -f2-)"; DB_NAME="${DB_NAME:-sp1500_1d}"

hr() { printf '\n%s\n' "------------------------------------------------------------"; }
say() { printf '%s\n' "$*"; }

say "TradeCraft live probe  ($(date))"

hr
say "[1] Listening sockets"
for p in 8000 8001 5173 5174; do
    line="$(/usr/sbin/lsof -nP -iTCP:"$p" -sTCP:LISTEN 2>/dev/null | tail -n +2 | head -1)"
    if [ -n "$line" ]; then
        say "  $p up: $(printf '%s' "$line" | awk '{print $1 " pid " $2}')"
    else
        say "  $p down"
    fi
done

hr
say "[2] API responses (HTTP code + first 300 chars)"
probe() {
    local path="$1"
    local out
    out="$(curl -s -m 20 -o /tmp/tc_probe_body -w '%{http_code}' \
        -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8000$path" 2>/dev/null)"
    say "  GET $path -> HTTP ${out:-no-response}"
    head -c 300 /tmp/tc_probe_body 2>/dev/null | tr '\n' ' '; say ""
}
if /usr/sbin/lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
    probe /api/health
    probe /api/db-status
    probe /api/latest-date
    probe /api/sectors
else
    say "  backend not listening on 8000, skipping"
fi

hr
say "[3] What is inside the tradecraft-db container"
C=tradecraft-db
if docker inspect "$C" >/dev/null 2>&1; then
    say "  image: $(docker inspect -f '{{.Config.Image}}' "$C")"
    say "  status: $(docker inspect -f '{{.State.Status}}' "$C")"
    say "  data dir: $(docker inspect -f '{{range .Mounts}}{{.Destination}} ({{.Type}} {{.Name}}){{end}}' "$C")"
    say "  databases:"
    docker exec "$C" psql -U "$DB_USER" -d postgres -tAc \
        "select datname from pg_database where datistemplate=false order by 1" 2>&1 | sed 's/^/    /'
    for db in "$DB_NAME" sp1500_1m; do
        n=$(docker exec "$C" psql -U "$DB_USER" -d "$db" -tAc \
            "select count(*) from information_schema.tables where table_schema='public'" 2>&1 | tr -d ' \r')
        say "  $db public tables: ${n:-query-failed}"
    done
    say "  key rows in $DB_NAME:"
    docker exec "$C" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
        "select 'stock_metadata=' || count(*) from stock_metadata" 2>&1 | sed 's/^/    /'
    docker exec "$C" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
        "select 'aapl rows=' || count(*) || ', max date=' || coalesce(max(\"Date\")::text,'none') from aapl" 2>&1 | sed 's/^/    /'
else
    say "  container $C does not exist"
fi

hr
say "[4] Volume sizes (a real data dir is hundreds of MB or more)"
docker system df -v 2>/dev/null | awk '/VOLUME NAME/{f=1;next} f&&/^ *[a-f0-9]{20,}|postgres/{print "  " $0}' | head -12

hr
say "[5] Verdict hints"
say "  - :8000 down + :5173 up  -> the UI loads from Vite, but every API call fails (no data)."
say "  - :8000 up and /api/sectors empty/500 -> database content problem, not process."
say "  - aitrader-2_postgres_data is large -> someone ran compose from the new folder and the real volume may be duplicated."

say ""
say "Done."
