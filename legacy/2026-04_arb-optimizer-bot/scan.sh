#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Polymarket daily Frank-Wolfe scan — collect 5min of WS prices, run optimizer, emit deterministic summary for OpenClaw cron → Discord delivery.
# @jarvis-warning: Do NOT embed an openclaw CLI send in this script. Delivery is owned by the OpenClaw cron job that wraps this script (it reads scan_summary.txt and announces to Discord). Keeping send logic out of bash is what makes the morning brief deterministic.
# @jarvis-why: Prior scan.sh routed to the wrong channel (1475170408750649386) and asked Jarvis to "interpret and maybe post" via a freeform prompt. Replaced with fixed channel 1475170467475230883 in the cron layer and a deterministic summary file produced here.
# @jarvis-next: After first successful cron run, promote @jarvis-status to stable.
# @jarvis-verify: bash ~/Documents/polymarket-bot/scan.sh && test -s ~/Documents/polymarket-bot/scan_summary.txt && head -20 ~/Documents/polymarket-bot/scan_summary.txt

set -euo pipefail

PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/Documents/polymarket-bot"
LOG_FILE="$BOT_DIR/scan.log"
RUN_OUT="$BOT_DIR/scan_last_run.txt"
SUMMARY_FILE="$BOT_DIR/scan_summary.txt"
DATA_DIR="${POLYMARKET_DATA_DIR:-$HOME/Library/Application Support/polymarket-bot}"
COLLECT_SECONDS="${POLYMARKET_COLLECT_SECONDS:-300}"
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

{
  echo "======================================"
  echo "Polymarket scan start: $STAMP"
  echo "======================================"
  cd "$BOT_DIR"

  mkdir -p "$DATA_DIR"

  echo "[1/4] Collecting live prices for ${COLLECT_SECONDS} seconds..."
  POLYMARKET_DATA_DIR="$DATA_DIR" timeout 360s "$PYTHON" "$BOT_DIR/collector_ws.py" &
  COLLECTOR_PID=$!
  sleep "$COLLECT_SECONDS"
  kill "$COLLECTOR_PID" 2>/dev/null || true
  wait "$COLLECTOR_PID" 2>/dev/null || true
  echo "Collector stopped."

  echo "[2/4] Running optimizer..."
  POLYMARKET_DATA_DIR="$DATA_DIR" timeout 60s "$PYTHON" "$BOT_DIR/optimizer.py" || {
    echo "optimizer.py timed out or failed (60s budget)."
    exit 1
  }

  echo "[3/4] Building summary..."
  "$PYTHON" "$BOT_DIR/scan_summary.py" || {
    echo "scan_summary.py failed — writing fallback summary."
    {
      echo "Polymarket morning scan — $STAMP"
      echo ""
      echo "Status: ERROR"
      echo "scan_summary.py failed. See scan.log for the optimizer output."
    } > "$SUMMARY_FILE"
  }

  echo "[4/4] Running paper-trade sim (bankroll-tracking; appends to scan_summary.txt)..."
  timeout 30s "$PYTHON" "$BOT_DIR/paper_sim.py" || echo "paper_sim.py failed or timed out (non-fatal)"

  echo "Scan finished at $(date '+%Y-%m-%d %H:%M:%S')"
  echo ""
} | tee -a "$LOG_FILE" | tee "$RUN_OUT"

# Deterministic: no openclaw send here. Cron wrapper reads $SUMMARY_FILE.
exit 0
