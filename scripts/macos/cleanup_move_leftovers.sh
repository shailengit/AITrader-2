#!/bin/bash
# Remove the two leftovers from the 2026-12-12 folder move.
#
#   1. The empty decoy volume `aitrader-2_postgres_data` (~48 MB), created when
#      `docker compose up` ran from the new folder name. Nothing uses it. The real
#      database lives in the volume mounted into tradecraft-db.
#   2. The crash-looping `shailendrakaushik-postgres-1` container from ~/compose.yaml,
#      which cannot bind port 5432 because stock_screener_db already owns it.
#
# Deliberately refuses to delete a volume that is mounted by any container, is the
# volume tradecraft-db uses, or is larger than 500 MB. Those three checks exist so a
# typo cannot take the price history with it.
#
# Usage:
#   bash scripts/macos/cleanup_move_leftovers.sh          # asks before each step
#   bash scripts/macos/cleanup_move_leftovers.sh --yes    # no prompts

set -u

DECOY_VOLUME="${DECOY_VOLUME:-aitrader-2_postgres_data}"
STUCK_CONTAINER="${STUCK_CONTAINER:-shailendrakaushik-postgres-1}"
ASSUME_YES=0
[ "${1:-}" = "--yes" ] && ASSUME_YES=1

export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

say()  { printf '%s\n' "$*"; }
ok()   { printf 'ok: %s\n' "$*"; }
warn() { printf 'skip: %s\n' "$*"; }
bad()  { printf 'ERROR: %s\n' "$*" >&2; }

confirm() {
    [ "$ASSUME_YES" -eq 1 ] && return 0
    local answer
    read -r -p "$1 [y/N] " answer
    case "$answer" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

if ! docker info >/dev/null 2>&1; then
    bad "Docker Desktop is not running."
    exit 1
fi

REAL_VOLUME="$(docker inspect -f '{{range .Mounts}}{{.Name}}{{end}}' tradecraft-db 2>/dev/null | tr -d '\r')"
say "Live data volume (tradecraft-db): ${REAL_VOLUME:-<container not found>}"
say ""

# ---------------------------------------------------------------- decoy volume
say "[1] Volume $DECOY_VOLUME"
if ! docker volume inspect "$DECOY_VOLUME" >/dev/null 2>&1; then
    ok "does not exist, nothing to remove"
else
    if [ -n "$REAL_VOLUME" ] && [ "$DECOY_VOLUME" = "$REAL_VOLUME" ]; then
        bad "$DECOY_VOLUME IS the live data volume. Refusing to delete it."
        exit 1
    fi
    users="$(docker ps -aq --filter "volume=$DECOY_VOLUME" 2>/dev/null)"
    if [ -n "$users" ]; then
        bad "in use by container(s): $users. Refusing to delete."
        exit 1
    fi
    size="$(docker system df -v 2>/dev/null | awk -v v="$DECOY_VOLUME" '$1==v {print $3; exit}')"
    size="${size:-0B}"
    mb="$(awk -v s="$size" 'BEGIN{
        t=toupper(s); gsub(/[^0-9.KMGB]/,"",t);
        if (match(t,/[0-9.]+/)) n=substr(t,RSTART,RLENGTH); else n=0;
        if (t ~ /GB/) m=n*1024;
        else if (t ~ /KB/) m=n/1024;
        else if (t ~ /MB/) m=n;
        else m=n/1048576;
        printf "%d", m }')"
    say "    size $size, mounted by no container"
    if [ "${mb:-0}" -gt 500 ]; then
        bad "size ${mb} MB exceeds the 500 MB safety limit for an empty schema."
        bad "This looks like real data. Refusing. Inspect it with:"
        bad "  docker run --rm -v $DECOY_VOLUME:/v alpine ls /v"
        exit 1
    fi
    if confirm "    Delete $DECOY_VOLUME ($size)?"; then
        docker volume rm "$DECOY_VOLUME" >/dev/null && ok "deleted"
    else
        warn "kept at your request"
    fi
fi
say ""

# ------------------------------------------------------- crash-looping container
say "[2] Container $STUCK_CONTAINER"
if ! docker inspect "$STUCK_CONTAINER" >/dev/null 2>&1; then
    ok "does not exist, nothing to remove"
else
    state="$(docker inspect -f '{{.State.Status}} restarts={{.RestartCount}}' "$STUCK_CONTAINER" 2>/dev/null)"
    source_path="$(docker inspect -f '{{range .Mounts}}{{if eq .Type "bind"}}{{.Source}}{{end}}{{end}}' "$STUCK_CONTAINER" 2>/dev/null)"
    say "    state: $state"
    [ -n "$source_path" ] && say "    bind source: $source_path"
    if [ -n "$source_path" ] && [ ! -d "$source_path" ]; then
        say "    the bind source directory is missing (that alone explains the loop)"
    fi
    say "    last log lines:"
    docker logs --tail 8 "$STUCK_CONTAINER" 2>&1 | sed 's/^/      /'
    if confirm "    Stop and remove $STUCK_CONTAINER?"; then
        docker stop "$STUCK_CONTAINER" >/dev/null 2>&1 || true
        docker rm "$STUCK_CONTAINER" >/dev/null 2>&1 && ok "removed"
    else
        warn "kept at your request"
    fi
    say ""
    say "    It will be recreated the next time that Compose project starts (~/compose.yaml)."
    say "    To stop it permanently, either give its postgres service a free host port"
    say "    (5432 is owned by stock_screener_db) or remove that service from the file."
fi
say ""

# ---------------------------------------------------------------------- verify
say "[3] State after cleanup"
docker ps -a --format '    {{.Names}}  {{.Status}}  {{.Ports}}' 2>/dev/null | grep -iE 'postgres|tradecraft' || say "    (none)"
say ""
docker volume ls --format '    {{.Name}}' 2>/dev/null | grep -iE 'postgres|tradecraft|aitrader' || say "    (none)"
say ""
say "tradecraft-db must still be running on 5431. Re-check with: make db"
