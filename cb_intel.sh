#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Daily CB/powers intel wrapper — cb_doc_analyst.py (find + read new central-bank
#   PDFs via docai + PolyLLM), post each generated card to #central-banks, then cb_patterns.py
#   (daily/weekly/monthly rollups → cb_patterns_brief.txt). Runs 12:45 via launchd
#   com.andy.polymarket-cbintel — after the 12:20 macro reflex sense cycle, before the 13:20
#   digest (which reads both briefs for its 🏛️ line).
# @jarvis-warning: PAPER/INTEL ONLY. Card posts are deterministic shim sends (poly_alert_post.sh),
#   one per new document, none when quiet. Every step non-fatal.
# @jarvis-verify: bash ~/code/polymarket-bot/cb_intel.sh && tail -10 ~/code/polymarket-bot/cb_intel.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
CB_CHANNEL=1510533142979805244   # #central-banks
cd "$BOT_DIR"
{
  echo "=== cb_intel cron: $(date '+%F %T') ==="
  timeout 900s "$PYTHON" "$BOT_DIR/cb_doc_analyst.py" \
    || echo "cb_doc_analyst.py failed or timed out (non-fatal)"
  for card in "$BOT_DIR"/cb_doc_cards/card_*.txt; do
    [ -e "$card" ] || continue
    bash "$BOT_DIR/poly_alert_post.sh" "$card" "$CB_CHANNEL" \
      || echo "card post failed (non-fatal): $card"
  done
  timeout 120s "$PYTHON" "$BOT_DIR/cb_patterns.py" \
    || echo "cb_patterns.py failed or timed out (non-fatal)"
  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/cb_intel.runlog" 2>&1
