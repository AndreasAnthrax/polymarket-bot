#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Cron wrapper for the directional-lane forecaster. Runs forecaster.py (generates
#   independent forecasts for uncertain markets → brier_ledger.jsonl). Two passes per run: (1) the
#   single-model PolyLLM baseline (127.0.0.1:8765, cloud-routed free tiers, the established series),
#   then (2) an ENSEMBLE pass (averages polyllm:reasoning + polyllm:fast + ollama:qwen3:8b →
#   forecast_source="ensemble"). brier_loop.py `score` (11:00 cron) grades each source vs the crowd
#   independently with the deflated gate. Pure data-generation — NO Discord post, NO alert, NO trades.
# @jarvis-warning: PAPER. No trades. PolyLLM is fast (~seconds), but still launched nohup-DETACHED so the
#   agent exec tool (~30s cut — see smart_money_sim.sh) can never truncate it. Needs the PolyLLM shim up
#   (it's a persistent service shared with supoclip); if down, the run logs 0 forecasts (no crash).
# @jarvis-verify: bash ~/code/polymarket-bot/forecaster.sh && tail ~/code/polymarket-bot/forecaster.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
STAMP=$(date '+%Y-%m-%d %H:%M:%S')
cd "$BOT_DIR"
{
  echo "=== forecaster run: $STAMP ==="
  # ONE selection, forecasted by BOTH the single-model baseline and the ensemble (same market set →
  # clean head-to-head: baseline-vs-crowd and ensemble-vs-crowd are measured on identical markets).
  "$PYTHON" "$BOT_DIR/forecaster.py" forecast --sources "polyllm:reasoning,ensemble" --limit 12 \
    || echo "forecaster failed (non-fatal)"
  echo "=== done: $(date '+%H:%M:%S') ==="
} >> "$BOT_DIR/forecaster.runlog" 2>&1
