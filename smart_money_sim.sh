#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Cron wrapper for the smart-money copy-trade edge test. Runs smart_money_sim.py
#   (--write --brief), then derives a one-line QUIET/ALERT tripwire from its [RESULT] marker and
#   posts to Discord ONLY when a real edge appears. Copy-trading top leaderboard traders is the
#   expected-null lane; we stay silent unless it flips to EDGE.
# @jarvis-warning: PAPER / backtest. No orders. ALERT-only Discord delivery is DIRECT via
#   poly_alert_post.sh (silent when the tripwire file starts with "QUIET") — never an agent relay
#   (an empty agent response spams a "couldn't generate a response" failure; see crypto_taker_tripwire.sh).
# @jarvis-verify: bash ~/code/polymarket-bot/smart_money_sim.sh && cat ~/code/polymarket-bot/smart_money_tripwire.txt
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
SIGNALS_CHANNEL=1510838212862673069   # #poly-signals (copy-trade is a signals-lane finding, not a tripwire alarm)
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

# Direct shim post to a channel (args: content). Used by the error trap. Never fails the script.
post_signal() {
  local SHIM="$HOME/.openclaw/mcp/discord_shim"
  local PY="$SHIM/.venv/bin/python"
  [ -x "$PY" ] || PY=python3
  "$PY" - "$SHIM" "$SIGNALS_CHANNEL" "$1" >> "$BOT_DIR/smart_money_sim.runlog" 2>&1 <<'PYEOF' || true
import sys
sys.path.insert(0, sys.argv[1])
import server as S
S._req('POST', '/channels/%s/messages' % sys.argv[2], {'content': sys.argv[3][:1950]})
PYEOF
}

# Ping #poly-signals if the wrapper exits non-zero (python crash, etc.). Requested by Andy 2026-06-05.
trap 'rc=$?; if [ "$rc" -ne 0 ]; then post_signal "🔴 **smart-money cron ERRORED** (exit $rc) — $(date "+%F %T %Z"). Wrapper did not complete; check smart_money_sim.runlog on the host."; fi' EXIT

cd "$BOT_DIR"
{
  echo "=== smart-money copy-trade run: $STAMP ==="
  "$PYTHON" "$BOT_DIR/smart_money_sim.py" --write --brief --no-split
  # ADVISORY (2026-06-24): grade the lane through the win-quality gate (local, fast) so poly_digest's
  # 🛡️ line is fresh. Never fails the wrapper (|| true).
  "$PYTHON" "$BOT_DIR/win_quality_brief.py" || true
  echo "=== done: $(date '+%H:%M:%S') ==="
} >> "$BOT_DIR/smart_money_sim.runlog" 2>&1

# Derive QUIET/ALERT one-liner from the brief's machine-readable [RESULT] marker.
RESULT_LINE=$(grep -m1 '\[RESULT\]' "$BOT_DIR/smart_money_brief.txt" 2>/dev/null || echo "")
if echo "$RESULT_LINE" | grep -q '\[RESULT\] EDGE'; then
  echo "ALERT 🟢 smart-money copy-trade shows EDGE — ${RESULT_LINE#*\[RESULT\] }" > "$BOT_DIR/smart_money_tripwire.txt"
else
  echo "QUIET smart-money copy-trade: no edge (${RESULT_LINE#*\[RESULT\] })" > "$BOT_DIR/smart_money_tripwire.txt"
fi

# ALERT-only Discord delivery (silent on QUIET)
bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/smart_money_tripwire.txt" "$SIGNALS_CHANNEL" \
    >> "$BOT_DIR/smart_money_sim.runlog" 2>&1 || true
