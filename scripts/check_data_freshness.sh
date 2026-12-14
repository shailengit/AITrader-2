#!/bin/bash
# TradeCraft freshness monitor
#
# Checks three datasets in sp1500_1d:
#   * daily prices  (max Date across all per-ticker tables)
#   * VIX           (max Date in vix)
#   * fundamentals  (how many tickers have a report in the last 150 days)
#
# If daily prices are stale it triggers the hardened daily update. If VIX is
# stale it runs the VIX sync. Stale fundamentals only raise an alert; the
# nightly batch refreshes them.
#
# Scheduled at 9:00 and 12:00 by launchd (com.tradecraft.freshness-monitor).
# Paths resolve from this script's location; credentials come from the repo
# .env via backend/scripts/db_env.py.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$HOME/Library/Logs/StockScreener"
VENV_PYTHON="$PROJECT_DIR/backend/venv/bin/python"
CHECKER="$PROJECT_DIR/backend/scripts/check_freshness.py"
UPDATE_SCRIPT="$PROJECT_DIR/scripts/run_db_updates_hardened.sh"
VIX_SCRIPT="$PROJECT_DIR/scripts/sync_vix.sh"
PID_FILE="$LOG_DIR/db_update.pid"

mkdir -p "$LOG_DIR"

TODAY=$(date +%Y-%m-%d)
LOG_FILE="$LOG_DIR/freshness_check_${TODAY}.log"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$LOG_FILE"
}

# Do not trigger an update if one is already running
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null || echo "")
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        log "Update already running (PID $OLD_PID). Skipping freshness trigger."
        exit 0
    fi
fi

STATUS=$(cd "$PROJECT_DIR/backend/scripts" && "$VENV_PYTHON" "$CHECKER" 2>/dev/null)

if [ -z "$STATUS" ]; then
    log "ERROR: freshness check returned no data"
    osascript -e 'display notification "Could not check database freshness" with title "TradeCraft Alert"' 2>/dev/null || true
    exit 1
fi

value() {
    printf '%s\n' "$STATUS" | awk -F= -v key="$1" '$1 == key {print $2}'
}

THRESHOLD=$(value THRESHOLD)
PRICES=$(value PRICES)
STALE_TICKERS=$(value STALE_TICKERS)
TOTAL_TICKERS=$(value TOTAL_TICKERS)
VIX=$(value VIX)
FUND_RECENT=$(value FUND_RECENT)
FUND_TOTAL=$(value FUND_TOTAL)

log "Trading-day threshold: $THRESHOLD"
log "Daily prices: max $PRICES ($STALE_TICKERS/$TOTAL_TICKERS tickers stale)"
log "VIX: max $VIX"
log "Fundamentals: $FUND_RECENT/$FUND_TOTAL tickers have a report in the last 150 days"

if [[ "$VIX" < "$THRESHOLD" ]]; then
    log "STALE: VIX data ($VIX) is older than threshold ($THRESHOLD). Running VIX sync."
    "$VIX_SCRIPT" >/dev/null 2>&1 || log "ERROR: VIX sync failed"
fi

if [ "$FUND_TOTAL" -gt 0 ] && [ $((FUND_RECENT * 100 / FUND_TOTAL)) -lt 80 ]; then
    log "STALE: fewer than 80% of tickers have a recent quarterly report."
    osascript -e 'display notification "Fundamentals are stale - check the nightly update" with title "TradeCraft Alert"' 2>/dev/null || true
fi

if [[ "$PRICES" < "$THRESHOLD" ]]; then
    log "STALE: daily prices ($PRICES) are older than threshold ($THRESHOLD). Triggering update."
    osascript -e 'display notification "Daily price data is stale - starting update" with title "TradeCraft Alert"' 2>/dev/null || true
    exec "$UPDATE_SCRIPT"
fi

log "OK: price, VIX and fundamentals checks complete."
exit 0
