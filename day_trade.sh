#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Daily wrapper for the day-trading paper lab. Runs AFTER the US close
#   (16:10 ET weekdays via launchd com.andy.polymarket-daytrade) and replays the finished
#   session bar-by-bar into day_books/ + day_trade_summary.json for PolyDesk.
# @jarvis-warning: PAPER ONLY. Public Yahoo chart reads, local JSON state. No broker, no
#   orders, no wallet, no keys. Nothing is posted to Discord from here — the 14:15 digest
#   reads day_trade_brief.txt on its own (so its line always describes the PREVIOUS session).
# @jarvis-verify: bash ~/code/polymarket-bot/day_trade.sh && tail -20 ~/code/polymarket-bot/day_trade.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
cd "$BOT_DIR"
{
  # NB: '+%F %T' exactly — PolyDesk/Sources/DeskData/RunlogReader.swift matches
  # ^=== .*: (\d{4}-\d{2}-\d{2}) \d{2}:\d{2}:\d{2} ===$ and a trailing " EDT" breaks it.
  echo "=== day_trade cron: $(date '+%F %T') ==="

  # Forward paper trading — this is the only step that produces evidence.
  timeout 300s "$PYTHON" "$BOT_DIR/day_trade_lab.py" run \
    || echo "day_trade_lab.py run failed or timed out (non-fatal)"

  # Firewalled replay: refreshes the hypothesis panel only. Never writes trials.db.
  # Weekly on Sundays — 60d of 5m bars barely moves day to day, and re-ranking daily
  # invites exactly the retune-until-it-looks-good habit the config-hash guards against.
  if [ "$(date +%u)" -eq 7 ]; then
    timeout 600s "$PYTHON" "$BOT_DIR/day_trade_lab.py" --backtest \
      || echo "day_trade_lab.py --backtest failed or timed out (non-fatal)"
  fi

  # Learning loop — descriptive only; trials.py remains the sole thing that may call an edge.
  timeout 120s "$PYTHON" "$BOT_DIR/day_trade_learn.py" \
    || echo "day_trade_learn.py failed or timed out (non-fatal)"

  # Bridge the RADAR scans (SEC filings, sector trend pulse) into bot-side ledgers.
  timeout 120s "$PYTHON" "$BOT_DIR/radar_bridge.py" \
    || echo "radar_bridge.py failed or timed out (non-fatal)"

  # Reflex fleet health — surfaces degraded polls nothing else reports.
  timeout 120s "$PYTHON" "$BOT_DIR/reflex_health.py" \
    || echo "reflex_health.py failed or timed out (non-fatal)"

  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/day_trade.runlog" 2>&1
