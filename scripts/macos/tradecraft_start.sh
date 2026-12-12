#!/bin/bash
# Start TradeCraft from a Finder-launched .app.
#
# The app bundle has a minimal PATH, so this script restores the common Node
# locations before handing control to dev.sh. It also keeps a PID file so the
# companion Stop app can shut the servers down cleanly.
set -u

# Finder can launch a script-based app under Rosetta. The backend venv contains
# native arm64 wheels, so switch back to the native architecture when available.
if [ "$(uname -m)" = "x86_64" ] && /usr/bin/arch -arm64 /usr/bin/true >/dev/null 2>&1; then
    exec /usr/bin/arch -arm64 /bin/bash "$0" "$@"
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STATE_DIR="$ROOT/.dev-logs"
PIDFILE="$STATE_DIR/dev.pid"
LAUNCH_LOG="$STATE_DIR/launcher.log"
FRONTEND_PORT="${VITE_PORT:-5173}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_URL="http://localhost:$FRONTEND_PORT"

mkdir -p "$STATE_DIR"

# Finder-launched processes do not inherit the interactive shell PATH.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/Applications/Postgres.app/Contents/Versions/18/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
for node_bin in "$HOME"/.nvm/versions/node/*/bin; do
    [ -d "$node_bin" ] && PATH="$node_bin:$PATH"
done
export PATH

notify() {
    /usr/bin/osascript -e "display notification \"$1\" with title \"TradeCraft\"" >/dev/null 2>&1 || true
}

open_frontend() {
    /usr/bin/open "$FRONTEND_URL" >/dev/null 2>&1 || true
}

pid_alive() {
    [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null
}

port_open() {
    /usr/sbin/lsof -tiTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}

# Idempotent start: a second click just focuses the running app.
if [ -f "$PIDFILE" ]; then
    existing_pid="$(cat "$PIDFILE" 2>/dev/null || true)"
    if pid_alive "$existing_pid" && ps -p "$existing_pid" -o command= 2>/dev/null | grep -F "$ROOT/dev.sh" >/dev/null 2>&1; then
        open_frontend
        notify "TradeCraft is already running."
        exit 0
    fi
    rm -f "$PIDFILE"
fi

if port_open "$FRONTEND_PORT"; then
    open_frontend
    notify "TradeCraft is already running."
    exit 0
fi

if ! command -v npm >/dev/null 2>&1; then
    notify "TradeCraft cannot start: npm was not found. Check your Node installation."
    exit 1
fi

if [ ! -x "$ROOT/dev.sh" ]; then
    chmod +x "$ROOT/dev.sh" 2>/dev/null || true
fi

cd "$ROOT" || {
    notify "TradeCraft cannot start: project directory is missing."
    exit 1
}

: > "$LAUNCH_LOG"
/usr/bin/nohup "$ROOT/dev.sh" >> "$LAUNCH_LOG" 2>&1 &
dev_pid=$!
printf '%s\n' "$dev_pid" > "$PIDFILE"

# Wait for the UI to become reachable. Backend startup can take ~90s.
for _ in $(seq 1 180); do
    if port_open "$FRONTEND_PORT"; then
        open_frontend
        notify "TradeCraft is running."
        exit 0
    fi
    if ! pid_alive "$dev_pid"; then
        rm -f "$PIDFILE"
        notify "TradeCraft failed to start. See .dev-logs/launcher.log"
        exit 1
    fi
    sleep 1
done

notify "TradeCraft is taking longer than expected. See .dev-logs/launcher.log"
exit 1
