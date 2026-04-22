#!/bin/bash
# Polymarket Daily Paper Trade Loop
# ===================================
# Run this every day to check for arb opportunities.
# Takes ~6 minutes. No arguments needed.
#
# Usage:
#   chmod +x ~/Documents/polymarket-bot/paper_trade.sh
#   ~/Documents/polymarket-bot/paper_trade.sh

set -euo pipefail

PYTHON=/opt/homebrew/bin/python3.11
BOT_DIR="$HOME/Documents/polymarket-bot"
LOG_FILE="$BOT_DIR/scan.log"
RUN_OUT="$BOT_DIR/scan_last_run.txt"
SUMMARY_FILE="$BOT_DIR/scan_summary.txt"
DATA_DIR="${POLYMARKET_DATA_DIR:-$HOME/Library/Application Support/polymarket-bot}"
COLLECT_SECONDS="${POLYMARKET_COLLECT_SECONDS:-300}"

{
echo "======================================"
echo " Polymarket Paper Trader — $(date '+%Y-%m-%d %H:%M')"
echo "======================================"

# Step 1: Collect fresh prices
echo ""
echo "[1/3] Collecting live prices (${COLLECT_SECONDS} sec)..."
POLYMARKET_DATA_DIR="$DATA_DIR" timeout 360s "$PYTHON" "$BOT_DIR/collector_ws.py" &
COLLECTOR_PID=$!
sleep "$COLLECT_SECONDS"
kill "$COLLECTOR_PID" 2>/dev/null || true
wait "$COLLECTOR_PID" 2>/dev/null || true
echo "      Collector stopped."

# Step 2: Scan for opportunities
echo ""
echo "[2/3] Scanning for arbitrage..."
POLYMARKET_DATA_DIR="$DATA_DIR" timeout 60s "$PYTHON" "$BOT_DIR/optimizer.py" || {
  echo "optimizer.py timed out or failed (60s budget)."
  exit 1
}

echo ""
echo "[3/3] Building summary..."
"$PYTHON" "$BOT_DIR/scan_summary.py" || {
  echo "scan_summary.py failed — writing fallback summary."
  {
    echo "Polymarket paper trade scan — $(date '+%Y-%m-%d %H:%M:%S')"
    echo ""
    echo "Status: ERROR"
    echo "scan_summary.py failed. See scan.log for optimizer output."
  } > "$SUMMARY_FILE"
}

echo ""
echo "Done. Results saved to $BOT_DIR/trades.json"
echo "If you saw a 🚨 above — it's time to build executor.py (Month 5)."
} | tee -a "$LOG_FILE" | tee "$RUN_OUT"
