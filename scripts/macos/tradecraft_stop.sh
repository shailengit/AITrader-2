#!/bin/bash
# Stop the TradeCraft servers started by the TradeCraft.app launcher.
set -u

if [ "$(uname -m)" = "x86_64" ] && /usr/bin/arch -arm64 /usr/bin/true >/dev/null 2>&1; then
    exec /usr/bin/arch -arm64 /bin/bash "$0" "$@"
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STATE_DIR="$ROOT/.dev-logs"
PIDFILE="$STATE_DIR/dev.pid"
LAUNCHD_LABEL="com.tradecraft.alpaca-backend"
LAUNCHD_MARKER="$STATE_DIR/launchd-$LAUNCHD_LABEL.stopped"
LAUNCHD_PLIST="$HOME/Library/LaunchAgents/$LAUNCHD_LABEL.plist"

notify() {
    /usr/bin/osascript -e "display notification \"$1\" with title \"TradeCraft\"" >/dev/null 2>&1 || true
}

pid_alive() {
    [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null
}

pids=""
if [ -f "$PIDFILE" ]; then
    saved_pid="$(cat "$PIDFILE" 2>/dev/null || true)"
    if pid_alive "$saved_pid"; then
        pids="$saved_pid"
    fi
fi

# Fallback if the PID file was lost: find dev.sh processes rooted in this repo.
if [ -z "$pids" ]; then
    pids="$(pgrep -f "$ROOT/dev.sh" 2>/dev/null || true)"
fi

if [ -z "$pids" ]; then
    rm -f "$PIDFILE"
    notify "TradeCraft is not running."
    exit 0
fi

# SIGTERM lets dev.sh run its cleanup trap, which stops both servers and
# restores the launchd backend agent.
for pid in $pids; do
    if ps -p "$pid" -o command= 2>/dev/null | grep -F "$ROOT/dev.sh" >/dev/null 2>&1; then
        kill -TERM "$pid" 2>/dev/null || true
    fi
done

for _ in $(seq 1 60); do
    still_running=0
    for pid in $pids; do
        if pid_alive "$pid"; then
            still_running=1
            break
        fi
    done
    [ "$still_running" -eq 0 ] && break
    sleep 1
done

for pid in $pids; do
    if pid_alive "$pid"; then
        kill -KILL "$pid" 2>/dev/null || true
    fi
done
rm -f "$PIDFILE"

# If dev.sh was force-killed before its EXIT trap could restore launchd,
# restore the original backend agent deliberately.
if [ -f "$LAUNCHD_MARKER" ] && [ -f "$LAUNCHD_PLIST" ]; then
    launchctl bootstrap "gui/$(id -u)" "$LAUNCHD_PLIST" >/dev/null 2>&1 || true
    rm -f "$LAUNCHD_MARKER"
fi

notify "TradeCraft stopped."
