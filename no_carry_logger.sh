#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Cron wrapper for the NO-carry forward logger. resolve DAILY (catch market closes);
#   snapshot on MONDAYS (log new long-tail markets). Quiet — only writes the ledger + runlog, posts nothing.
# @jarvis-warning: PAPER. No orders. Accrues the (entry,outcome) dataset over months. Delivery (if ever
#   wanted) is owned by the OpenClaw layer; this never posts. Mirrors scan.sh / crypto_taker_tripwire.sh.
# @jarvis-changelog: 2026-07-16 (Claude) — added edge-flip tripwire step: no_carry_edge_alert.py recomputes
#   the >=$10k Wilson split daily and poly_alert_post.sh posts to #poly-tripwires ONLY on a transition
#   into/out of 'edge' (QUIET otherwise). Backup at .bak/no_carry_logger.sh.pre-edgealert-2026-07-16.
# @jarvis-verify: bash ~/code/polymarket-bot/no_carry_logger.sh && tail ~/code/polymarket-bot/no_carry_logger.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
TRIP_CHANNEL=1510838213621715015   # #poly-tripwires (same channel as crypto_taker_tripwire.sh)
cd "$BOT_DIR"
{
  echo "=== no_carry_logger cron: $(date '+%F %T') ==="
  "$PYTHON" "$BOT_DIR/no_carry_logger.py" resolve
  # Daily since 2026-10-16 (was Mondays only): genome_replay learns from every resolved row, and
  # snapshot dedupes by slug so daily runs only add markets listed since yesterday.
  echo "--- snapshot new long-tail markets ---"
  "$PYTHON" "$BOT_DIR/no_carry_logger.py" snapshot
  "$PYTHON" "$BOT_DIR/no_carry_logger.py" report
  "$PYTHON" "$BOT_DIR/no_carry_edge_alert.py" \
    || echo "no_carry_edge_alert.py failed (non-fatal)"
  bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/no_carry_edge.txt" "$TRIP_CHANNEL" \
    || echo "edge alert post failed (non-fatal)"
  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/no_carry_logger.runlog" 2>&1
