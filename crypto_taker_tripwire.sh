#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Cron wrapper for the crypto-taker tripwire. Mirrors scan.sh: runs the python,
#   which writes crypto_taker_tripwire.txt (one line, prefixed QUIET or ALERT). Daily lineup entry.
# @jarvis-warning: Posts to Discord ONLY on ALERT, deterministically, via poly_alert_post.sh (which is
#   silent when crypto_taker_tripwire.txt starts with "QUIET"). The agent-relay cron approach was removed
#   2026-05-31 because an empty agent response posts a "couldn't generate a response" failure to the channel.
# @jarvis-verify: bash ~/code/polymarket-bot/crypto_taker_tripwire.sh && cat ~/code/polymarket-bot/crypto_taker_tripwire.txt
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
TRIP_CHANNEL=1510838213621715015   # #poly-tripwires
STAMP=$(date '+%Y-%m-%d %H:%M:%S')
cd "$BOT_DIR"
{
  echo "=== crypto-taker tripwire run: $STAMP ==="
  "$PYTHON" "$BOT_DIR/crypto_taker_tripwire.py"
  echo "=== done: $(date '+%H:%M:%S') ==="
} >> "$BOT_DIR/crypto_taker_tripwire.runlog" 2>&1
# ALERT-only Discord delivery (silent on QUIET)
bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/crypto_taker_tripwire.txt" "$TRIP_CHANNEL" \
    >> "$BOT_DIR/crypto_taker_tripwire.runlog" 2>&1 || true
