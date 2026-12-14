#!/bin/bash
# TradeCraft Daily (1-Day) Database Update Batch (hardened)
#
# Runs the four sp1500_1d updaters in order, with one retry per script, a PID
# guard against overlapping runs, a JSON status file for the freshness monitor,
# and macOS notifications on completion/failure.
#
# Scheduled daily at 6:00 PM via launchd (com.tradecraft.db-updater), which
# calls ../run_db_updates.sh.
#
# Logs and status files deliberately stay in ~/Library/Logs/StockScreener:
# the freshness monitor and existing tooling read db_update_status.json from
# there, and changing the path would silently detach them.
#
# Credentials come from the repository .env (via backend/scripts/db_env.py);
# nothing is hard-coded in this script.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PY_DIR="$PROJECT_DIR/backend/scripts"
VENV_PYTHON="$PROJECT_DIR/backend/venv/bin/python"

LOG_DIR="$HOME/Library/Logs/StockScreener"
STATUS_DIR="$LOG_DIR"
TIMESTAMP=$(date +"%Y-%m-%d_%H-%M-%S")
LOG_FILE="$LOG_DIR/update_$TIMESTAMP.log"
STATUS_FILE="$STATUS_DIR/db_update_status.json"
LAST_RUN_FILE="$STATUS_DIR/db_update_last_run.txt"
PID_FILE="$STATUS_DIR/db_update.pid"

mkdir -p "$LOG_DIR" "$STATUS_DIR"

if [ ! -x "$VENV_PYTHON" ]; then
    echo "[$(date)] ERROR: virtualenv Python not found: $VENV_PYTHON" | tee -a "$LOG_FILE"
    osascript -e 'display notification "Daily DB Update FAILED: venv Python missing" with title "TradeCraft"' 2>/dev/null || true
    exit 1
fi

# Prevent concurrent update runs (e.g. daily + freshness monitor)
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null || echo "")
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "[$(date)] Another update is already running (PID $OLD_PID). Exiting." | tee -a "$LOG_FILE"
        exit 0
    fi
fi
echo $$ > "$PID_FILE"
trap 'rm -f "$PID_FILE"' EXIT INT TERM

# Scripts to run in order
SCRIPTS=(
    "sp1500_database_technical.py"
    "sp1500_database_metadata.py"
    "sp1500_database_fundamental_qtrly.py"
    "sp1500_database_fundamental_yearly.py"
)

send_notification() {
    local title="$1"
    local message="$2"
    osascript -e "display notification \"$message\" with title \"$title\"" 2>/dev/null || true
}

write_status() {
    local overall="$1"
    local details="$2"
    local aapl_max_date="$3"
    cat > "$STATUS_FILE" <<EOF
{
  "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "local_time": "$(date +%Y-%m-%dT%H:%M:%S%z)",
  "overall": "$overall",
  "log_file": "$LOG_FILE",
  "aapl_max_date": "$aapl_max_date",
  "details": "$details"
}
EOF
    date +"%Y-%m-%d %H:%M:%S" > "$LAST_RUN_FILE"
}

run_script() {
    local script="$1"
    local script_path="$PY_DIR/$script"
    local max_retries=1
    local attempt=0

    if [ ! -f "$script_path" ]; then
        echo "[$(date)] ERROR: script not found: $script_path" | tee -a "$LOG_FILE"
        return 1
    fi

    while [ "$attempt" -le "$max_retries" ]; do
        attempt=$((attempt + 1))

        echo "========================================" | tee -a "$LOG_FILE"
        echo "[$(date)] Running $script (attempt $attempt of $((max_retries + 1)))" | tee -a "$LOG_FILE"
        echo "========================================" | tee -a "$LOG_FILE"

        # yfinance calls use a per-request timeout, so a hung ticker cannot
        # block the batch forever.
        if ( cd "$PY_DIR" && "$VENV_PYTHON" "$script" ) 2>&1 | tee -a "$LOG_FILE"; then
            echo "[$(date)] $script completed successfully" | tee -a "$LOG_FILE"
            return 0
        fi

        echo "[$(date)] $script failed on attempt $attempt" | tee -a "$LOG_FILE"
        if [ "$attempt" -le "$max_retries" ]; then
            echo "[$(date)] Retrying in 10 seconds..." | tee -a "$LOG_FILE"
            sleep 10
        fi
    done

    echo "[$(date)] $script failed after $((max_retries + 1)) attempts" | tee -a "$LOG_FILE"
    return 1
}

# Main execution
echo "========================================" | tee -a "$LOG_FILE"
echo "[$(date)] Starting database update batch" | tee -a "$LOG_FILE"
echo "[$(date)] Project: $PROJECT_DIR" | tee -a "$LOG_FILE"
echo "[$(date)] Log: $LOG_FILE" | tee -a "$LOG_FILE"
echo "========================================" | tee -a "$LOG_FILE"

FAILED_SCRIPTS=()
SUCCESS_COUNT=0

for script in "${SCRIPTS[@]}"; do
    if run_script "$script"; then
        SUCCESS_COUNT=$((SUCCESS_COUNT + 1))
    else
        FAILED_SCRIPTS+=("$script")
        echo "[$(date)] Stopping due to failure in $script" | tee -a "$LOG_FILE"
        break
    fi
done

# Summary
echo "" | tee -a "$LOG_FILE"
echo "========================================" | tee -a "$LOG_FILE"
echo "[$(date)] Batch complete: $SUCCESS_COUNT/${#SCRIPTS[@]} succeeded" | tee -a "$LOG_FILE"
echo "========================================" | tee -a "$LOG_FILE"

# Capture AAPL max date as a freshness proxy (credentials from .env).
# Run from backend/scripts so `import db_env` resolves: a script fed on stdin
# only finds modules in the current directory, not next to this shell script.
AAPL_MAX_DATE=$(cd "$PY_DIR" && "$VENV_PYTHON" - <<'PY' 2>/dev/null
try:
    from sqlalchemy import create_engine, text
    from db_env import database_url
    engine = create_engine(database_url())
    with engine.connect() as conn:
        result = conn.execute(text('SELECT MAX("Date") FROM aapl')).fetchone()
        print(result[0].strftime('%Y-%m-%d') if result and result[0] else 'unknown')
except Exception as e:
    print(f'error:{e}')
PY
)
[ -z "$AAPL_MAX_DATE" ] && AAPL_MAX_DATE="unknown"
echo "[$(date)] AAPL max date captured: $AAPL_MAX_DATE" | tee -a "$LOG_FILE"

if [ ${#FAILED_SCRIPTS[@]} -eq 0 ]; then
    send_notification "Database Update" "All ${#SCRIPTS[@]} scripts completed (AAPL: $AAPL_MAX_DATE)"
    write_status "success" "All ${#SCRIPTS[@]} scripts completed" "$AAPL_MAX_DATE"
else
    send_notification "Database Update Failed" "Failed: ${FAILED_SCRIPTS[*]} (AAPL: $AAPL_MAX_DATE)"
    write_status "failed" "Failed scripts: ${FAILED_SCRIPTS[*]}" "$AAPL_MAX_DATE"
    exit 1
fi

exit 0
