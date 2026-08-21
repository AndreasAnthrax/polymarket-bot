#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: WEEKLY cron wrapper for the historical NO-carry backtest. Re-runs no_carry_backfill.py
#   as more markets resolve (n grows over time), classifies the result QUIET/ALERT from the [RESULT] marker,
#   writes a one-line summary + appends history. Quiet by design — only ALERT if a measurable edge appears.
# @jarvis-warning: PAPER / historical simulation. No orders. Daily would add API load for ~0 new data
#   (long-lived long-tail markets resolve slowly) — hence WEEKLY. Posts to Discord ONLY on ALERT via
#   poly_alert_post.sh (silent on QUIET). Direct shim post, not an agent relay (empty agent response spams
#   the channel — verified 2026-05-31).
# @jarvis-verify: bash ~/code/polymarket-bot/no_carry_backfill.sh && cat ~/code/polymarket-bot/no_carry_backfill_summary.txt
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
TRIP_CHANNEL=1510838213621715015   # #poly-tripwires
STAMP=$(date '+%Y-%m-%d %H:%M')
OUT="$BOT_DIR/no_carry_backfill_last.txt"
cd "$BOT_DIR"

"$PYTHON" "$BOT_DIR/no_carry_backfill.py" --max-markets 5000 --max-pages 5 --write \
    > "$OUT" 2>> "$BOT_DIR/no_carry_backfill.runlog"

# NOTE (2026-08-14): these greps run under `set -euo pipefail`. A backtest that
# legitimately reconstructs 0 long-tail positions emits no [RESULT]/verdict line,
# so grep exits 1 and killed the whole script before it wrote the summary or the
# history line — silently, since the wrapper never got far enough to log anything.
# That is data ("sample was empty this week"), not a failure. Tolerate it.
result=$(grep -E "\[RESULT\]" "$OUT" | tail -1 | sed 's/^[[:space:]]*//' || true)
verdict=$(grep -E "→ (EDGE:|NO MEASURABLE)" "$OUT" | tail -1 | sed 's/^[[:space:]]*→[[:space:]]*//' || true)
[ -n "$result" ]  || result="[RESULT] NO_DATA n=0 (no long-tail positions reconstructed)"
[ -n "$verdict" ] || verdict="no measurable result — empty sample"
if echo "$result" | grep -q "\[RESULT\] EDGE"; then prefix="ALERT"; else prefix="QUIET"; fi

echo "${prefix} — NO-carry backfill — ${STAMP}: ${verdict} (${result})" > "$BOT_DIR/no_carry_backfill_summary.txt"
echo -e "${STAMP}\t${prefix}\t${result}" >> "$BOT_DIR/no_carry_backfill.log"

# ALERT-only Discord delivery (silent on QUIET)
bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/no_carry_backfill_summary.txt" "$TRIP_CHANNEL" \
    >> "$BOT_DIR/no_carry_backfill.runlog" 2>&1 || true
