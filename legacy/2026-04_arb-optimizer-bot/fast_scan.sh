#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Polymarket FAST scan — collect 60s of WS prices then immediately run optimizer.
#   Use this instead of scan.sh when you want sub-minute latency on mispricing detection.
#   Mispricings open and close in seconds; 5-min collection wastes the window.
#
# @jarvis-why: scan.sh uses COLLECT_SECONDS=300 (5 min) by default. fast_scan.sh hardcodes 60s
#   so each run completes in ~90 seconds total (60s collect + ~30s optimizer + paper log).
#   Schedule this more frequently than scan.sh for tighter coverage.
#
# @jarvis-warning: Do NOT embed an openclaw CLI send in this script. Delivery is owned by the
#   OpenClaw cron job that wraps this script (it reads scan_summary.txt).
#
# @jarvis-next: After first successful run, promote @jarvis-status to stable.
# @jarvis-verify: bash ~/Documents/polymarket-bot/fast_scan.sh && \
#   test -s ~/Documents/polymarket-bot/scan_summary.txt && \
#   head -20 ~/Documents/polymarket-bot/scan_summary.txt

set -euo pipefail

PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/Documents/polymarket-bot"
LOG_FILE="$BOT_DIR/scan.log"
RUN_OUT="$BOT_DIR/scan_last_run.txt"
SUMMARY_FILE="$BOT_DIR/scan_summary.txt"
DATA_DIR="${POLYMARKET_DATA_DIR:-$HOME/Library/Application Support/polymarket-bot}"
COLLECT_SECONDS=60   # ← fast mode: 60s instead of scan.sh's 300s
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

{
  echo "======================================"
  echo "Polymarket FAST scan start: $STAMP"
  echo "  (60-second collection window)"
  echo "======================================"
  cd "$BOT_DIR"

  mkdir -p "$DATA_DIR"

  echo "[1/3] Collecting live prices for ${COLLECT_SECONDS} seconds..."
  POLYMARKET_DATA_DIR="$DATA_DIR" "$PYTHON" "$BOT_DIR/collector_ws.py" &
  COLLECTOR_PID=$!
  sleep "$COLLECT_SECONDS"
  kill "$COLLECTOR_PID" 2>/dev/null || true
  wait "$COLLECTOR_PID" 2>/dev/null || true
  echo "Collector stopped."

  echo "[2/3] Running optimizer (YES + NO arb scan)..."
  POLYMARKET_DATA_DIR="$DATA_DIR" "$PYTHON" "$BOT_DIR/optimizer.py"

  echo "[2.5/3] Logging paper trades..."
  "$PYTHON" "$BOT_DIR/executor.py" --paper || echo "executor.py --paper failed (non-fatal)"

  echo "[3/3] Building summary..."
  "$PYTHON" "$BOT_DIR/scan_summary.py" || {
    echo "scan_summary.py failed — writing fallback summary."
    {
      echo "Polymarket fast scan — $STAMP"
      echo ""
      echo "Status: ERROR"
      echo "scan_summary.py failed. See scan.log for optimizer output."
    } > "$SUMMARY_FILE"
  }

  echo "Fast scan finished at $(date '+%Y-%m-%d %H:%M:%S')"
  echo ""
} | tee -a "$LOG_FILE" | tee "$RUN_OUT"

# Deterministic: no openclaw send here. Cron wrapper reads $SUMMARY_FILE.
exit 0
