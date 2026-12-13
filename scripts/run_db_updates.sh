#!/bin/bash
# Daily (1-Day) Database Update Wrapper — TradeCraft
# Delegates to the hardened batch in this repo's scripts/ directory, which runs
# the four sp1500_1d updaters (technical, metadata, fundamentals) from
# backend/scripts/. Scheduled daily at 6:00 PM via launchd
# (com.tradecraft.db-updater).
#
# Credentials come from the repository .env (see backend/scripts/db_env.py).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$HOME/Library/Logs/StockScreener"
HARDENED_SCRIPT="$SCRIPT_DIR/run_db_updates_hardened.sh"

mkdir -p "$LOG_DIR"
TIMESTAMP=$(date +"%Y-%m-%d_%H-%M-%S")
LOG_FILE="$LOG_DIR/db_update_wrapper_$TIMESTAMP.log"

echo "========================================" | tee -a "$LOG_FILE"
echo "[$(date)] Starting daily (1d) database update (TradeCraft, $PROJECT_DIR)" | tee -a "$LOG_FILE"
echo "========================================" | tee -a "$LOG_FILE"

if [ ! -x "$HARDENED_SCRIPT" ]; then
    echo "[$(date)] ERROR: hardened script not found/executable: $HARDENED_SCRIPT" | tee -a "$LOG_FILE"
    osascript -e 'display notification "Daily DB Update FAILED: hardened script missing" with title "TradeCraft"' 2>/dev/null
    exit 1
fi

if "$HARDENED_SCRIPT" 2>&1 | tee -a "$LOG_FILE"; then
    echo "[$(date)] Daily update completed successfully" | tee -a "$LOG_FILE"
    osascript -e 'display notification "Daily DB Updated" with title "TradeCraft"' 2>/dev/null
    exit 0
else
    echo "[$(date)] Daily update FAILED" | tee -a "$LOG_FILE"
    osascript -e 'display notification "Daily DB Update FAILED" with title "TradeCraft"' 2>/dev/null
    exit 1
fi
