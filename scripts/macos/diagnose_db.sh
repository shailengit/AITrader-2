#!/bin/bash
# Read-only diagnostic for the TradeCraft PostgreSQL setup.
#
# Added 2026-12-12 after the projects folder was consolidated/moved and the app
# stopped returning data. It changes nothing: it reports which Postgres is
# listening, which containers/volumes/compose projects exist, whether the
# databases actually contain tables, and what the launchd agent is doing.
#
# Usage:
#   ./scripts/macos/diagnose_db.sh
#   ./scripts/macos/diagnose_db.sh 2>&1 | tee /tmp/tradecraft_db_diag.txt

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

# Same PATH restore the Finder launcher uses, so psql/pg_isready resolve.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/Applications/Postgres.app/Contents/Versions/18/bin:/Applications/Postgres.app/Contents/Versions/latest/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

# Pull DB settings from the root .env the same way the backend does.
DB_USER="postgres"; DB_PASSWORD=""; DB_HOST="127.0.0.1"; DB_PORT="5431"; DB_NAME="sp1500_1d"
if [ -f "$ROOT/.env" ]; then
    while IFS='=' read -r key value; do
        case "$key" in
            DB_USER)     DB_USER="$value" ;;
            DB_PASSWORD) DB_PASSWORD="$value" ;;
            DB_HOST)     DB_HOST="$value" ;;
            DB_PORT)     DB_PORT="$value" ;;
            DB_NAME)     DB_NAME="$value" ;;
        esac
    done < <(grep -E '^DB_(USER|PASSWORD|HOST|PORT|NAME)=' "$ROOT/.env" | sed 's/[[:space:]]*$//')
fi

hr() { printf '\n%s\n' "------------------------------------------------------------"; }
say() { printf '%s\n' "$*"; }

say "TradeCraft database diagnostic  ($(date))"
say "Project: $ROOT"
say "Configured target: ${DB_USER}@${DB_HOST}:${DB_PORT}/${DB_NAME}"

hr
say "[1] .env presence"
if [ -f "$ROOT/.env" ]; then
    say "root .env: present"
    grep -cE '^DB_PASSWORD=' "$ROOT/.env" | xargs -I{} echo "DB_PASSWORD lines: {}"
else
    say "root .env: MISSING (backend raises ValueError without it)"
fi
[ -f "$ROOT/backend/.env" ] && say "backend/.env: present (fallback only)"

hr
say "[2] Processes listening on the Postgres ports"
found_port=0
for p in 5431 5432 5433; do
    line="$(/usr/sbin/lsof -nP -iTCP:"$p" -sTCP:LISTEN 2>/dev/null | tail -n +2)"
    if [ -n "$line" ]; then
        found_port=1
        say "port $p LISTENING:"
        printf '%s\n' "$line" | awk '{print "   " $1, $2, $9}'
    else
        say "port $p: nothing listening"
    fi
done
[ "$found_port" -eq 0 ] && say "=> No Postgres is listening at all. The app cannot connect until this is started."

hr
say "[3] Docker"
if command -v docker >/dev/null 2>&1; then
    if docker info >/dev/null 2>&1; then
        say "docker daemon: running"
        say ""
        say "containers (all):"
        docker ps -a --format '  {{.Names}}  {{.Image}}  {{.Status}}  {{.Ports}}' 2>/dev/null | grep -iE 'postgres|tradecraft|db' || say "  (none matching postgres/tradecraft/db)"
        say ""
        say "volumes:"
        docker volume ls --format '  {{.Name}}' 2>/dev/null | grep -iE 'postgres|tradecraft|aitrader' || say "  (none matching postgres/tradecraft/aitrader)"
        say ""
        say "compose projects:"
        docker compose ls -a 2>/dev/null | sed 's/^/  /' || say "  (docker compose ls unavailable)"
        say ""
        say "published port mappings for postgres containers:"
        for c in $(docker ps -a --format '{{.Names}}' 2>/dev/null | grep -iE 'postgres|tradecraft|db'); do
            say "  $c: $(docker inspect -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}}->{{range $b}}{{.HostPort}}{{end}} {{end}}' "$c" 2>/dev/null)"
            say "        mounts: $(docker inspect -f '{{range .Mounts}}{{.Type}}:{{.Name}}{{.Source}}->{{.Destination}} {{end}}' "$c" 2>/dev/null)"
            say "        exit:   $(docker inspect -f '{{.State.Status}} restarts={{.RestartCount}}' "$c" 2>/dev/null)"
        done
    else
        say "docker CLI present but the daemon is NOT running (open Docker Desktop)."
    fi
else
    say "docker CLI not installed / not on PATH"
fi

hr
say "[4] Can we log in, and what is inside"
if command -v psql >/dev/null 2>&1; then
    export PGPASSWORD="$DB_PASSWORD"
    if psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -tAc "select 'ok'" >/dev/null 2>&1; then
        say "login: ok"
        say "databases:"
        psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -tAc \
            "select datname from pg_database where datistemplate = false order by 1" 2>/dev/null | sed 's/^/  /'
        for db in "$DB_NAME" sp1500_1m; do
            n=$(psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$db" -tAc \
                "select count(*) from information_schema.tables where table_schema='public'" 2>/dev/null)
            say "  $db: ${n:-<cannot query>} public tables"
        done
        say "row counts (daily db):"
        psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -tAc \
            "select 'stock_metadata=' || count(*) from stock_metadata" 2>/dev/null | sed 's/^/  /'
        psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -tAc \
            "select 'aapl max date=' || coalesce(max(\"Date\")::text,'none') from aapl" 2>/dev/null | sed 's/^/  /'
        psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -tAc \
            "select 'tables named aapl/msft=' || count(*) from information_schema.tables where table_schema='public' and table_name in ('aapl','msft')" 2>/dev/null | sed 's/^/  /'
    else
        say "login FAILED to ${DB_USER}@${DB_HOST}:${DB_PORT}: $(psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -tAc 'select 1' 2>&1 | head -3)"
    fi
    unset PGPASSWORD
else
    say "psql not found on PATH"
fi

hr
say "[5] launchd backend agent"
LABEL="com.tradecraft.alpaca-backend"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
if [ -f "$PLIST" ]; then
    say "plist: $PLIST"
    /usr/bin/plutil -p "$PLIST" 2>/dev/null | sed -n '1,40p' | sed 's/^/  /'
    say ""
    say "paths referenced by the plist that do not exist:"
    refs=$(/usr/bin/plutil -convert xml1 -o - "$PLIST" 2>/dev/null | grep -oE '/[^<]+' | grep -E "^/Users|^/opt|^/Applications" | sort -u)
    missing=0
    for r in $refs; do
        if [ ! -e "$r" ]; then say "  MISSING: $r"; missing=1; fi
    done
    [ "$missing" -eq 0 ] && say "  (all exist)"
else
    say "plist not installed at $PLIST"
fi
if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    say "agent loaded: yes"
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state =|pid =|last exit" | sed 's/^/  /'
else
    say "agent loaded: no"
fi
say "recent agent errors:"
tail -c 1200 "$ROOT/backend/logs/launchd_backend.err.log" 2>/dev/null | tr '\r' '\n' | tail -6 | sed 's/^/  /'

hr
say "[6] Python side"
VENV_PY="$ROOT/backend/venv/bin/python"
if [ -x "$VENV_PY" ]; then
    say "venv python: $("$VENV_PY" -V 2>&1)"
    "$VENV_PY" - <<'PY' 2>&1 | sed 's/^/  /'
import importlib.metadata as m
for pkg in ("uvicorn", "websockets", "psycopg2-binary", "sqlalchemy", "asyncpg"):
    try:
        print(f"{pkg}={m.version(pkg)}")
    except Exception:
        print(f"{pkg}=<not installed>")
try:
    from websockets.server import ServerProtocol  # noqa: F401
    print("websockets.ServerProtocol: importable (uvicorn ws ok)")
except Exception as exc:
    print(f"websockets.ServerProtocol: MISSING -> uvicorn will crash ({exc.__class__.__name__})")
PY
    say "venv console scripts pointing at an old path:"
    bad=0
    for f in "$ROOT"/backend/venv/bin/*; do
        [ -f "$f" ] || continue
        head -1 "$f" 2>/dev/null | grep -q '^#!' || continue
        shebang=$(head -1 "$f")
        case "$shebang" in
            *"$ROOT"*) ;;
            *"/Users/"*) say "  STALE: $(basename "$f") -> ${shebang#\#!}"; bad=1 ;;
        esac
    done
    [ "$bad" -eq 0 ] && say "  (none)"
else
    say "venv python missing at $VENV_PY"
fi

hr
say "Done. Send the whole output back."
