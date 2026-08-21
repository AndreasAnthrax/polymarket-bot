#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Cron wrapper for paper strategy v2 (OBSERVER-divergence selective betting).
#   Daily at 11:45 (after the 11:00 OBSERVER forecast job lands fresh forecasts): resolve pending
#   paper positions, decide on fresh candidates, refresh the brief. Quiet — writes ledger + brief +
#   runlog, posts nothing (poly_digest reads strategy_v2_brief.txt).
# @jarvis-warning: PAPER. No orders, no Discord. Mirrors no_carry_logger.sh. scan.sh also runs a
#   `daily` pass at 08:05 as a catch-up/settlement net — double runs are safe (decisions dedup on
#   (slug, forecasted_at); resolve is idempotent).
# @jarvis-verify: bash ~/code/polymarket-bot/strategy_v2.sh && tail -30 ~/code/polymarket-bot/strategy_v2.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
cd "$BOT_DIR"
{
  echo "=== strategy_v2 cron: $(date '+%F %T') ==="
  "$PYTHON" "$BOT_DIR/paper_strategy_v2.py" daily
  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/strategy_v2.runlog" 2>&1
