#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Daily wrapper — build the Polymarket digest (poly_digest.py → poly_digest.txt) and post it
#   to #poly-summary via the discord_shim. Runs after all the morning scans + the crypto-taker tripwire.
# @jarvis-warning: Posts a READ-ONLY summary of paper scans, unconditionally (it's a digest, not an alert).
#   Direct shim send (deterministic), not an agent relay. No trades.
# @jarvis-verify: bash ~/code/polymarket-bot/poly_digest.sh && tail ~/code/polymarket-bot/poly_digest.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
SUMMARY_CH=1511572804787769435   # #poly-summary
DECISION_CH=1535712876843765820  # #poly-decisions
cd "$BOT_DIR"
{
  echo "=== poly digest: $(date '+%F %T') ==="
  # observe-only experiment refreshes (each is QUIET-unless-edge; the heavy ensemble forecaster
  # runs in the OBSERVER cron, not here). All write briefs/ledger; none trade.
  "$PYTHON" "$BOT_DIR/weather_edge.py"        >/dev/null 2>&1 || echo "weather_edge.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/forecast_divergence.py" >/dev/null 2>&1 || echo "forecast_divergence.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/xvenue_scan.py"         >/dev/null 2>&1 || echo "xvenue_scan.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/world_intel_scan.py"    >/dev/null 2>&1 || echo "world_intel_scan.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/pmxt_readonly_scan.py"  >/dev/null 2>&1 || echo "pmxt_readonly_scan.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/observer_intake.py"     >/dev/null 2>&1 || echo "observer_intake.py failed (non-fatal)"
  # refresh the scorecard + lessons ledger so the digest reads today's numbers (observe-only)
  "$PYTHON" "$BOT_DIR/scoreboard.py" >/dev/null || echo "scoreboard.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/lessons.py"    >/dev/null || echo "lessons.py failed (non-fatal)"
  # PolyLLM advisory note (2026-07-16) — commentary layer only; digest renders fine if this fails
  timeout 150s "$PYTHON" "$BOT_DIR/analyst_note.py" >/dev/null 2>&1 || echo "analyst_note.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/decision_layer.py" >/dev/null 2>&1 || echo "decision_layer.py failed (non-fatal)"
  "$PYTHON" "$BOT_DIR/poly_digest.py" >/dev/null
  SHIM="$HOME/.openclaw/mcp/discord_shim"; PY="$SHIM/.venv/bin/python"; [ -x "$PY" ] || PY=python3
  "$PY" -c "import sys; sys.path.insert(0,'$SHIM'); import server as S; print(S._req('POST','/channels/$SUMMARY_CH/messages',{'content': open('$BOT_DIR/poly_digest.txt').read()[:1990]}))"
  if [ -s "$BOT_DIR/daily_decision_layer_discord.txt" ]; then
    "$PY" -c "import sys; sys.path.insert(0,'$SHIM'); import server as S; print(S._req('POST','/channels/$DECISION_CH/messages',{'content': open('$BOT_DIR/daily_decision_layer_discord.txt').read()[:1990]}))"
  fi
  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/poly_digest.runlog" 2>&1
