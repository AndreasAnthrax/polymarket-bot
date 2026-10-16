#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Polymarket daily Frank-Wolfe scan — collect 5min of WS prices, run optimizer, emit deterministic summary for OpenClaw cron → Discord delivery.
# @jarvis-warning: Do NOT embed an openclaw CLI send in this script. Delivery is owned by the OpenClaw cron job that wraps this script (it reads scan_summary.txt and announces to Discord). Keeping send logic out of bash is what makes the morning brief deterministic.
# @jarvis-why: Prior scan.sh routed to the wrong channel (1475170408750649386) and asked Jarvis to "interpret and maybe post" via a freeform prompt. Replaced with fixed channel 1475170467475230883 in the cron layer and a deterministic summary file produced here.
# @jarvis-changelog: 2026-05-24 (Claude) — added prune_db step, bumped optimizer budget 60s→180s, added per-step [timing] lines. Backup of pre-fix scan.sh at .bak/2026-05-24/scan.sh.
# @jarvis-changelog: 2026-07-04 (Claude) — added [5/6] paper_strategy_v2 daily step (resolve→decide→report, non-fatal). Backup at .bak/scan.sh.pre-v2-2026-07-04.
# @jarvis-changelog: 2026-07-15 (Claude) — added [6/7] calibration_logger snapshot+resolve (unbiased band×category calibration accrual) + pattern_report (cross-ledger miner → patterns_brief.txt), both non-fatal. Backup at .bak/scan.sh.pre-calib-2026-07-15.
# @jarvis-changelog: 2026-08-16 (Claude) — added single-flight freshness guard. TWO schedulers
#   invoke this script at 08:00 daily: launchd com.andy.polymarket-scan (08:00:05) AND the
#   OpenClaw "Polymarket morning brief" cron 40d0a917 via the MARKET skill (08:00:16). Both ran
#   the full ~6min pipeline; the second VACUUMed the price DB while the first collector was still
#   writing. The guard makes the second caller WAIT for the first, then exit 0 once a fresh
#   summary exists. It must NOT skip-immediately: the cron prompt reads scan_summary.txt right
#   after this script returns, so an early exit would post YESTERDAY's summary to Discord and
#   report success. Backup at .bak/2026-08-16/scan.sh.pre-freshness-guard.
# @jarvis-verify: bash ~/code/polymarket-bot/scan.sh && test -s ~/code/polymarket-bot/scan_summary.txt && head -20 ~/code/polymarket-bot/scan_summary.txt

set -euo pipefail

PYTHON="/opt/homebrew/bin/python3.11"
BOT_DIR="$HOME/code/polymarket-bot"
LOG_FILE="$BOT_DIR/scan.log"
RUN_OUT="$BOT_DIR/scan_last_run.txt"
SUMMARY_FILE="$BOT_DIR/scan_summary.txt"
DATA_DIR="${POLYMARKET_DATA_DIR:-$HOME/Library/Application Support/polymarket-bot}"
COLLECT_SECONDS="${POLYMARKET_COLLECT_SECONDS:-300}"
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

# ── single-flight guard ────────────────────────────────────────────────────────
# Two schedulers fire this script at 08:00 (see @jarvis-changelog 2026-08-16).
# Whoever gets here second waits for the first to finish, then returns success so
# its caller reads a summary written TODAY. flock is not used: the only flock on
# this box is /opt/devkitpro/tools/bin/flock, which is not on the launchd PATH.
# mkdir is atomic on POSIX, so it is the portable lock primitive here.
LOCK_DIR="$BOT_DIR/.scan.lock"
LOCK_WAIT="${POLYMARKET_SCAN_LOCK_WAIT:-900}"   # 15 min ceiling; a scan takes ~6

summary_is_fresh() {
  [ -s "$SUMMARY_FILE" ] || return 1
  [ "$(date -r "$SUMMARY_FILE" '+%Y-%m-%d')" = "$(date '+%Y-%m-%d')" ] || return 1
  grep -q '^Status: OK' "$SUMMARY_FILE"
}

waited=0
while : ; do
  # Checked before every lock attempt so we notice the moment the holder finishes.
  # A summary with Status: ERROR is deliberately NOT fresh — we retry it.
  if summary_is_fresh; then
    echo "[$STAMP] scan skipped — summary_is_fresh (written $(date -r "$SUMMARY_FILE" '+%H:%M:%S') today)" >> "$LOG_FILE"
    exit 0
  fi
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    break
  fi
  # Lock held. If the holder died without cleaning up, reclaim it.
  if [ -f "$LOCK_DIR/pid" ] && ! kill -0 "$(cat "$LOCK_DIR/pid" 2>/dev/null)" 2>/dev/null; then
    echo "[$STAMP] scan: reclaiming stale lock (holder pid $(cat "$LOCK_DIR/pid" 2>/dev/null) is gone)" >> "$LOG_FILE"
    rm -rf "$LOCK_DIR"
    continue
  fi
  if [ "$waited" -ge "$LOCK_WAIT" ]; then
    echo "[$STAMP] scan ABORTED — waited ${waited}s for in-flight scan, no fresh summary" >> "$LOG_FILE"
    exit 1   # genuine failure; the cron prompt reports it rather than posting stale
  fi
  sleep 5
  waited=$((waited + 5))
done
echo $$ > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT
# ───────────────────────────────────────────────────────────────────────────────

{
  echo "======================================"
  echo "Polymarket scan start: $STAMP"
  echo "======================================"
  cd "$BOT_DIR"

  mkdir -p "$DATA_DIR"

  echo "[0/6] Pruning DB (keep last 24h)..."
  T0=$(date +%s)
  # 2026-08-14: budget 30s→120s. Every observed "failed" run died exactly at the
  # 30s wall (timings logged 30s/31s/32s), i.e. the delete of ~115k rows just
  # outran the budget — not a real error. Sunday adds a VACUUM on top.
  POLYMARKET_DATA_DIR="$DATA_DIR" timeout 120s "$PYTHON" "$BOT_DIR/prune_db.py" \
    || echo "prune_db.py failed (non-fatal)"
  echo "[timing] prune: $(($(date +%s) - T0))s"

  echo "[1/6] Collecting live prices for ${COLLECT_SECONDS} seconds..."
  T0=$(date +%s)
  POLYMARKET_DATA_DIR="$DATA_DIR" timeout 360s "$PYTHON" "$BOT_DIR/collector_ws.py" &
  COLLECTOR_PID=$!
  sleep "$COLLECT_SECONDS"
  kill "$COLLECTOR_PID" 2>/dev/null || true
  wait "$COLLECTOR_PID" 2>/dev/null || true
  echo "Collector stopped."
  echo "[timing] collector: $(($(date +%s) - T0))s"

  echo "[2/6] Running optimizer (180s budget)..."
  T0=$(date +%s)
  POLYMARKET_DATA_DIR="$DATA_DIR" timeout 180s "$PYTHON" "$BOT_DIR/optimizer.py" || {
    echo "optimizer.py timed out or failed (180s budget) after $(($(date +%s) - T0))s."
    exit 1
  }
  echo "[timing] optimizer: $(($(date +%s) - T0))s"

  echo "[3/6] Building summary..."
  T0=$(date +%s)
  "$PYTHON" "$BOT_DIR/scan_summary.py" || {
    echo "scan_summary.py failed — writing fallback summary."
    {
      echo "Polymarket morning scan — $STAMP"
      echo ""
      echo "Status: ERROR"
      echo "scan_summary.py failed. See scan.log for the optimizer output."
    } > "$SUMMARY_FILE"
  }
  echo "[timing] summary: $(($(date +%s) - T0))s"

  echo "[4/6] Running paper-trade sim (bankroll-tracking; appends to scan_summary.txt)..."
  T0=$(date +%s)
  timeout 30s "$PYTHON" "$BOT_DIR/paper_sim.py" \
    || echo "paper_sim.py failed or timed out (non-fatal)"
  echo "[timing] paper_sim: $(($(date +%s) - T0))s"

  echo "[5/6] Strategy v2 (resolve pending → decide fresh → report)..."
  T0=$(date +%s)
  timeout 120s "$PYTHON" "$BOT_DIR/paper_strategy_v2.py" daily \
    || echo "paper_strategy_v2.py failed or timed out (non-fatal)"
  echo "[timing] strategy_v2: $(($(date +%s) - T0))s"

  echo "[6/8] Genome (evaluate genes → generation if due → gene books) + paper lab multi-book runner..."
  T0=$(date +%s)
  # 2026-10-16: refresh merged history inputs before the genome runs — market-observer regime
  # (skip_risk_off locus + paper_lab) and Gamma outcomes for ended pmxt markets (genome_history.py).
  timeout 60s "$PYTHON" "$BOT_DIR/observer_intake.py" >/dev/null 2>&1 \
    || echo "observer_intake.py failed (non-fatal)"
  timeout 300s "$PYTHON" "$BOT_DIR/genome_history.py" >/dev/null 2>&1 \
    || echo "genome_history.py failed (non-fatal)"
  timeout 120s "$PYTHON" "$BOT_DIR/genome.py" daily >/dev/null \
    || echo "genome.py failed or timed out (non-fatal)"
  bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/genome_brief.txt" 1510838213621715015 >/dev/null 2>&1 \
    || echo "genome alert post failed (non-fatal)"   # #poly-tripwires, promotion candidates only
  timeout 60s "$PYTHON" "$BOT_DIR/genome_observer.py" harvest >/dev/null \
    || echo "genome_observer.py failed or timed out (non-fatal)"
  timeout 180s "$PYTHON" "$BOT_DIR/drill.py" grade >/dev/null \
    || echo "drill.py grade failed or timed out (non-fatal)"   # settles pre-registered drill legs
  if [ -s "$BOT_DIR/genome_observer_alert.txt" ]; then   # written only when the uncovered-failure set changes
    bash "$BOT_DIR/poly_alert_post.sh" "$BOT_DIR/genome_observer_alert.txt" 1510838213621715015 >/dev/null 2>&1 \
      || echo "genome_observer alert post failed (non-fatal)"
  fi
  timeout 300s "$PYTHON" "$BOT_DIR/paper_lab.py" run \
    || echo "paper_lab.py failed or timed out (non-fatal)"
  echo "[timing] paper_lab: $(($(date +%s) - T0))s"

  echo "[7/8] Calibration logger (mechanical band sample) + pattern report..."
  T0=$(date +%s)
  timeout 120s "$PYTHON" "$BOT_DIR/calibration_logger.py" snapshot \
    || echo "calibration_logger.py snapshot failed or timed out (non-fatal)"
  timeout 180s "$PYTHON" "$BOT_DIR/calibration_logger.py" resolve \
    || echo "calibration_logger.py resolve failed or timed out (non-fatal)"
  timeout 60s "$PYTHON" "$BOT_DIR/pattern_report.py" >/dev/null \
    || echo "pattern_report.py failed or timed out (non-fatal)"
  echo "[timing] calibration+patterns: $(($(date +%s) - T0))s"

  # 2026-08-17: forward sample supply. Every lane here is n-starved, and nothing could say where
  # the next resolved observations come from. Read-only gamma metadata; non-fatal like its peers.
  echo "[8/8] Resolution calendar (forward n supply)..."
  T0=$(date +%s)
  timeout 240s "$PYTHON" "$BOT_DIR/resolution_calendar.py" --days 30 --min-liquidity 20000 \
      --max-pages 6 >/dev/null \
    || echo "resolution_calendar.py failed or timed out (non-fatal)"
  # Re-point the `resolution` REFLEX variant at what is actually coming next. Without this the
  # watchlist decays: watched markets settle, pin at 0.00/1.00, and the lane quietly watches
  # nothing. Writes only the variant's watchlist.json — never touches primary REFLEX state.
  timeout 60s "$PYTHON" "$BOT_DIR/reflex_variant_sync.py" >/dev/null \
    || echo "reflex_variant_sync.py failed or timed out (non-fatal)"
  echo "[timing] resolution_calendar: $(($(date +%s) - T0))s"

  echo "Scan finished at $(date '+%Y-%m-%d %H:%M:%S')"
  echo ""
} | tee -a "$LOG_FILE" | tee "$RUN_OUT"

# Deterministic: no openclaw send here. Cron wrapper reads $SUMMARY_FILE.
exit 0
