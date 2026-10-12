#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Intraday refresh for the lanes where "live" actually means something —
#   market surface, movers, world-intel/macro gate, open-position marks, and the RADAR scan
#   bridge. Everything else on the desk (calibration, Brier, trials, evidence, lessons) is an
#   ACCRUAL instrument that moves when markets resolve, not minute to minute; polling those
#   faster would just burn API calls for identical numbers.
# @jarvis-warning: READ-ONLY REFRESH. Never trades, never settles, never records a trials
#   verdict, never posts to Discord. The day-trade books still act only at the 16:10 close —
#   `--mark` re-reads the gate and marks open positions, nothing more.
# @jarvis-verify: bash ~/code/polymarket-bot/live_pulse.sh && tail -12 ~/code/polymarket-bot/live_pulse.runlog
set -euo pipefail
PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
cd "$BOT_DIR"

# launchd fires this every 15 min around the clock; the window guard keeps it to the hours
# when prices actually move. Polymarket never closes, so the window runs past the equity
# bell rather than stopping at 16:00.
HOUR=$(TZ=America/New_York date +%-H)
START_HOUR=${LIVE_PULSE_START:-8}
END_HOUR=${LIVE_PULSE_END:-20}
if [ "$HOUR" -lt "$START_HOUR" ] || [ "$HOUR" -gt "$END_HOUR" ]; then
  # Log the skip rather than exiting silently: a runlog with no entries is indistinguishable
  # from a job that never fired, which is exactly how the smart-money lane hid for 36 days.
  echo "=== live pulse: $(date '+%F %T') === skipped (ET hour $HOUR outside ${START_HOUR}-${END_HOUR})" \
    >> "$BOT_DIR/live_pulse.runlog"
  exit 0
fi

{
  echo "=== live pulse: $(date '+%F %T') ==="

  # Market Surface — live Polymarket prices.
  timeout 90s "$PYTHON" "$BOT_DIR/pmxt_readonly_scan.py" >/dev/null 2>&1 \
    || echo "pmxt_readonly_scan.py failed (non-fatal)"

  # Movers — price movement + the news brief the Movers tab renders.
  timeout 90s "$PYTHON" "$BOT_DIR/news_logger.py" >/dev/null 2>&1 \
    || echo "news_logger.py failed (non-fatal)"
  timeout 90s "$PYTHON" "$BOT_DIR/news_brief.py" >/dev/null 2>&1 \
    || echo "news_brief.py failed (non-fatal)"

  # Macro gate inputs — VIX / DXY / risk tags.
  timeout 90s "$PYTHON" "$BOT_DIR/world_intel_scan.py" >/dev/null 2>&1 \
    || echo "world_intel_scan.py failed (non-fatal)"

  # Day-trade lab RETIRED 2026-10-12: 850 trades over 37 sessions lost $46 GROSS (before costs),
  # $103 net, 2/37 green sessions. launchd job → com.andy.polymarket-daytrade.plist.disabled-2026-10-12.
  # Code and ledgers kept for reference; re-enable both together if a new hypothesis is pre-registered.

  # Forward paper LP: settle fills from the real path, accrue rewards, re-quote. No orders.
  timeout 90s "$PYTHON" "$BOT_DIR/lp_forward.py" run >/dev/null 2>&1 \
    || echo "lp_forward.py failed (non-fatal)"

  # Homeostasis: sense every pipeline, run whitelisted reflexes, verify by re-sensing.
  # Posts to #poly-tripwires only when a sensor newly fails or a reflex fails verification.
  timeout 360s "$PYTHON" "$BOT_DIR/homeostasis.py" >/dev/null 2>&1 \
    || echo "homeostasis.py failed (non-fatal)"
  bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/homeostasis_brief.txt" 1510838213621715015 >/dev/null 2>&1 \
    || echo "homeostasis alert post failed (non-fatal)"

  # RADAR scan context (SEC filings, sector trend pulse).
  timeout 90s "$PYTHON" "$BOT_DIR/radar_bridge.py" >/dev/null 2>&1 \
    || echo "radar_bridge.py failed (non-fatal)"

  echo "=== done: $(date '+%T') ==="
} >> "$BOT_DIR/live_pulse.runlog" 2>&1
