#!/bin/bash
# Daily analysis runner — invoked by cron at 8am.
# Writes a single dated report combining signal + whale analysis.
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

PYTHON="$REPO_DIR/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "✗ venv python missing at $PYTHON — has venv been created?"
    exit 1
fi

REPORT_DIR="$REPO_DIR/reports"
mkdir -p "$REPORT_DIR"
TS=$(date +%Y-%m-%d_%H%M)
REPORT="$REPORT_DIR/daily_${TS}.txt"

{
    echo "================================================================"
    echo "  Polymarket Latency Bot — Daily Report"
    echo "  Generated: $(date)"
    echo "================================================================"
    echo
    echo
    echo "########## SIGNAL ANALYSIS (first-only — trade opportunities) ##########"
    "$PYTHON" signal_analyze.py --first-only || echo "(signal_analyze --first-only failed: $?)"
    echo
    echo
    echo "########## SIGNAL ANALYSIS (full — includes continuations) ##########"
    "$PYTHON" signal_analyze.py || echo "(signal_analyze failed: $?)"
    echo
    echo
    echo "########## WHALE ANALYSIS (coinman2 only) ##########"
    "$PYTHON" whale_analyze.py --wallet coinman2 || echo "(whale_analyze failed: $?)"
    echo
    echo
    echo "########## WHALE ANALYSIS (all wallets) ##########"
    "$PYTHON" whale_analyze.py || echo "(whale_analyze failed: $?)"
} > "$REPORT" 2>&1

# Symlink "latest" for easy `cat reports/latest.txt`
ln -sf "daily_${TS}.txt" "$REPORT_DIR/latest.txt"

echo "Report written: $REPORT"
