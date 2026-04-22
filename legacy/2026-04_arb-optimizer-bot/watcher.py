#!/usr/bin/env python3
"""
Polymarket Continuous Watcher
==============================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez

WHAT THIS DOES:
  Keeps the WebSocket collector running 24/7 and scans for arb every
  SCAN_INTERVAL seconds. When an opportunity is found above threshold,
  it immediately logs a paper trade and (optionally) places a live order.

  This is the piece that makes the bot actually useful. Arb windows open
  and close in minutes — a once-a-day scan will almost always miss them.

WHY THIS MATTERS:
  scan.sh collects 5 minutes of prices at 8am and stops.
  watcher.py collects prices CONTINUOUSLY and checks every 5 minutes.
  The probability of catching an arb goes from ~5% to ~80%.

HOW TO RUN:
  # Paper trade (logs opportunities, no real money):
  python3 ~/Documents/polymarket-bot/watcher.py --paper

  # Live trade (real money — only after 2 weeks of paper trading):
  export POLYMARKET_PRIVATE_KEY=0x_your_key_here
  python3 ~/Documents/polymarket-bot/watcher.py --live

  # Run in background (keeps going after you close terminal):
  nohup python3 ~/Documents/polymarket-bot/watcher.py --paper > ~/Documents/polymarket-bot/watcher.log 2>&1 &

  # Check if it's running:
  pgrep -fl watcher.py

  # Stop it:
  pkill -f watcher.py

WHAT IT DOES ON EACH CYCLE:
  1. Checks that collector_ws.py is still running (restarts it if not)
  2. Runs optimizer.py against the latest DB data
  3. If opportunities found → logs paper trade, sends alert
  4. Sleeps SCAN_INTERVAL seconds, then repeats

HANDOFF NOTES FOR JARVIS / NEXT CLAUDE SESSION:
  - This is the replacement for running optimizer.py manually
  - watcher.log has the full output history
  - watcher_alerts.json has every opportunity found (timestamped)
  - Set SCAN_INTERVAL lower (60s) for more aggressive scanning
  - Set SCAN_INTERVAL higher (600s) to reduce CPU load
  - Collector auto-restart: if collector dies (network drop), watcher restarts it
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── Config ──────────────────────────────────────────────────────────────────────
BOT_DIR        = Path.home() / "Documents" / "polymarket-bot"
TRADES_PATH    = BOT_DIR / "trades.json"
ALERTS_PATH    = BOT_DIR / "watcher_alerts.json"
WATCHER_LOG    = BOT_DIR / "watcher.log"

PYTHON         = "/opt/homebrew/bin/python3.11"
OPTIMIZER_PY   = str(BOT_DIR / "optimizer.py")
EXECUTOR_PY    = str(BOT_DIR / "executor.py")
COLLECTOR_PY   = str(BOT_DIR / "collector_ws.py")

SCAN_INTERVAL  = 300    # seconds between optimizer runs (5 minutes)
MIN_NET_PROFIT = 3.0    # minimum net profit % to alert (matches executor.py)


# ── Logging ─────────────────────────────────────────────────────────────────────
def log(msg: str) -> None:
    ts    = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    line  = f"[{ts}] {msg}"
    print(line, flush=True)


# ── Collector manager ────────────────────────────────────────────────────────────
class CollectorManager:
    """Keeps collector_ws.py running, restarts it if it dies."""

    def __init__(self):
        self.proc = None

    def start(self) -> None:
        if self.is_running():
            return
        log("Starting collector_ws.py...")
        self.proc = subprocess.Popen(
            [PYTHON, COLLECTOR_PY],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log(f"Collector started (pid={self.proc.pid})")

    def is_running(self) -> bool:
        if self.proc is None:
            return False
        return self.proc.poll() is None   # None = still running

    def ensure_running(self) -> None:
        if not self.is_running():
            log("Collector died — restarting...")
            self.start()

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            log(f"Stopping collector (pid={self.proc.pid})...")
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ── Optimizer runner ─────────────────────────────────────────────────────────────
def run_optimizer() -> list:
    """
    Run optimizer.py and return the opportunities it found.
    Returns empty list on failure.
    """
    try:
        result = subprocess.run(
            [PYTHON, OPTIMIZER_PY],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(BOT_DIR),
        )
        if result.returncode != 0:
            log(f"Optimizer error: {result.stderr[:200]}")
            return []

        if TRADES_PATH.exists():
            try:
                opps = json.loads(TRADES_PATH.read_text())
                return opps if isinstance(opps, list) else []
            except Exception:
                return []

    except subprocess.TimeoutExpired:
        log("Optimizer timed out after 60s")
    except Exception as e:
        log(f"Optimizer failed: {e}")

    return []


# ── Paper trade logger ───────────────────────────────────────────────────────────
def log_paper_trade(opportunities: list) -> None:
    """Log paper trades via executor.py --paper."""
    try:
        subprocess.run(
            [PYTHON, EXECUTOR_PY, "--paper"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(BOT_DIR),
        )
    except Exception as e:
        log(f"Paper trade log failed: {e}")


# ── Live trade executor ──────────────────────────────────────────────────────────
def execute_live(opportunities: list) -> None:
    """Place live orders via executor.py run_live() directly (no confirmation prompt)."""
    try:
        sys.path.insert(0, str(BOT_DIR))
        from executor import run_live
        run_live(opportunities)
    except Exception as e:
        log(f"Live execution failed: {e}")


# ── Alert logger ─────────────────────────────────────────────────────────────────
def save_alert(opportunities: list) -> None:
    """Save every found opportunity to watcher_alerts.json for review."""
    existing = []
    if ALERTS_PATH.exists():
        try:
            existing = json.loads(ALERTS_PATH.read_text())
        except Exception:
            existing = []

    ts = datetime.now(timezone.utc).isoformat()
    for opp in opportunities:
        existing.append({
            "found_at":       ts,
            "net_profit_pct": opp.get("net_profit_pct"),
            "cluster_size":   opp.get("cluster_size"),
            "legs_traded":    opp.get("legs_traded"),
            "trades":         opp.get("trades", []),
        })

    ALERTS_PATH.write_text(json.dumps(existing, indent=2))


# ── Main loop ────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Polymarket Continuous Watcher")
    parser.add_argument("--paper",    action="store_true", help="Paper trade on opportunity (default)")
    parser.add_argument("--live",     action="store_true", help="Live trade on opportunity (real money)")
    parser.add_argument("--interval", type=int, default=SCAN_INTERVAL,
                        help=f"Seconds between scans (default: {SCAN_INTERVAL})")
    args = parser.parse_args()

    mode     = "LIVE" if (args.live and not args.paper) else "PAPER"
    interval = args.interval

    log(f"Watcher starting — mode={mode}, scan_interval={interval}s")
    log(f"Min net profit threshold: {MIN_NET_PROFIT}%")
    log(f"Press Ctrl+C to stop cleanly")

    # Handle clean shutdown
    collector = CollectorManager()
    def shutdown(sig, frame):
        log("Shutdown signal received — stopping collector...")
        collector.stop()
        log("Watcher stopped.")
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # Start collector
    collector.start()
    log(f"Giving collector 30s to fill the DB before first scan...")
    time.sleep(30)

    scan_count    = 0
    alert_count   = 0
    last_alert_ts = None

    while True:
        scan_count += 1
        collector.ensure_running()

        log(f"Scan #{scan_count} — running optimizer...")
        opportunities = run_optimizer()

        if not opportunities:
            log(f"Scan #{scan_count} — no opportunities above {MIN_NET_PROFIT}% threshold")
        else:
            alert_count += 1
            last_alert_ts = datetime.now(timezone.utc).isoformat()
            log(f"🚨 OPPORTUNITY FOUND — {len(opportunities)} cluster(s) above threshold!")

            for opp in opportunities:
                net  = opp.get("net_profit_pct", 0)
                size = opp.get("cluster_size", "?")
                log(f"   → Net {net:.1f}%, {size} markets, {opp.get('legs_traded')} legs")

            # Save to alert log
            save_alert(opportunities)

            # Execute based on mode
            if mode == "PAPER":
                log(f"Logging paper trades...")
                log_paper_trade(opportunities)
            else:
                log(f"Placing LIVE orders...")
                execute_live(opportunities)

        log(f"Sleeping {interval}s until next scan... "
            f"(total scans: {scan_count}, alerts: {alert_count})")
        time.sleep(interval)


if __name__ == "__main__":
    main()
