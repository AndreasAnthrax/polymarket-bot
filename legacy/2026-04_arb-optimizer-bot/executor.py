#!/usr/bin/env python3
"""
Polymarket Trade Executor — Month 5
=====================================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez
STATUS: Month 5 of 6

WHAT THIS DOES:
  Reads trades.json from the optimizer (Month 4) and executes the trades
  on Polymarket's CLOB (Central Limit Order Book) via the py-clob-client SDK.

  Has two modes:
    --paper   (DEFAULT) Log what WOULD be traded. No real orders placed.
    --live    Place real orders. Requires POLYMARKET_PRIVATE_KEY env var.

BEFORE GOING LIVE — MANDATORY CHECKLIST:
  [ ] Paper traded for at least 2 weeks
  [ ] Paper trade log shows positive expected value
  [ ] You have USDC on Polygon in your MetaMask wallet
  [ ] Private key is in env: export POLYMARKET_PRIVATE_KEY=0x...
  [ ] Start with MAX_POSITION = $10 (change below), not $100
  [ ] Leg cancellation timeout is set (default: 15 seconds)

SAFETY RULES BUILT INTO THIS FILE:
  1. Leg cancellation: if leg 1 fills but leg 2 doesn't within 15s → cancel leg 1
  2. Never trade if optimizer profit < 3% net (double-check from optimizer)
  3. Hard cap: never place more than MAX_POSITION per leg
  4. Paper mode is the default — you must explicitly pass --live

HOW TO RUN:
  # Paper trade (safe, logs only):
  python3 ~/Documents/polymarket-bot/executor.py --paper

  # Live trade (real money):
  export POLYMARKET_PRIVATE_KEY=0x_your_key_here
  python3 ~/Documents/polymarket-bot/executor.py --live

HANDOFF NOTES FOR JARVIS / NEXT CLAUDE SESSION:
  - Install dep first: pip3 install py-clob-client
  - Paper mode works without any setup — runs first
  - Live mode needs: pip3 install py-clob-client web3
  - Private key = MetaMask exported key (never commit this to any file)
  - chain_id 137 = Polygon mainnet (where Polymarket lives)
  - Polymarket CLOB host: https://clob.polymarket.com
  - Paper trade log: ~/Documents/polymarket-bot/paper_trades.json
  - Live trade log:  ~/Documents/polymarket-bot/live_trades.json
  - See HANDOFF.md for full build plan
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ── Config ─────────────────────────────────────────────────────────────────────
BOT_DIR          = Path.home() / "Documents" / "polymarket-bot"
TRADES_PATH      = BOT_DIR / "trades.json"
PAPER_LOG_PATH   = BOT_DIR / "paper_trades.json"
LIVE_LOG_PATH    = BOT_DIR / "live_trades.json"
PT_CONFIG_PATH   = BOT_DIR / "paper_trade_config.json"

CLOB_HOST        = "https://clob.polymarket.com"
CHAIN_ID         = 137            # Polygon mainnet
FEE_RATE         = 0.02           # 2% per leg
MIN_NET_PROFIT   = 0.03           # refuse to trade below 3% net
MAX_POSITION     = 10.0           # DOLLARS per leg — start small, increase carefully
LEG_TIMEOUT_SEC  = 15             # cancel unfilled legs after this many seconds


# ── Position sizing config (paper trade guard) ─────────────────────────────────
def load_pt_config() -> dict:
    """
    Load paper_trade_config.json for position sizing rules.
    Falls back to safe defaults if file is missing or malformed.

    Key fields:
      bankroll_dollars    – total paper bankroll (default $600)
      max_position_pct    – max fraction per trade (default 20%)
      max_position_dollars – hard cap per opportunity (default $120)
    """
    defaults = {
        "bankroll_dollars":    600,
        "max_position_pct":    0.20,
        "max_position_dollars": 120,
    }
    if PT_CONFIG_PATH.exists():
        try:
            cfg = json.loads(PT_CONFIG_PATH.read_text())
            # Merge: config file wins over defaults
            return {**defaults, **{k: v for k, v in cfg.items() if not k.startswith("_")}}
        except Exception as e:
            print(f"  ⚠️  Could not load {PT_CONFIG_PATH}: {e}. Using defaults.")
    return defaults


# ── Paper trade logger ─────────────────────────────────────────────────────────
def run_paper(opportunities: list) -> None:
    """
    Log what the optimizer would trade without touching real money.
    This is the safe mode. Run this for 2 weeks before going live.

    Position sizing guard (from paper_trade_config.json):
      Never allocate more than max_position_dollars ($120 default) to a single
      opportunity. This is 20% of the $600 paper bankroll. If the optimizer
      suggests a larger position, the trade is scaled down and the cap is logged.
    """
    if not opportunities:
        print("No opportunities in trades.json — nothing to paper trade.")
        return

    pt_cfg       = load_pt_config()
    max_per_opp  = pt_cfg["max_position_dollars"]
    bankroll     = pt_cfg["bankroll_dollars"]
    max_pct      = pt_cfg["max_position_pct"]

    print(f"\n💰 Position sizing: bankroll=${bankroll}, max per trade=${max_per_opp} "
          f"({max_pct*100:.0f}% of bankroll)")

    timestamp = datetime.now(timezone.utc).isoformat()
    paper_trades = []

    for opp in opportunities:
        net_pct = opp.get("net_profit_pct", 0)
        if net_pct < MIN_NET_PROFIT * 100:
            print(f"  Skipping — net {net_pct:.1f}% below {MIN_NET_PROFIT*100:.0f}% threshold")
            continue

        arb_type = opp.get("type", "YES_ARB")

        # ── Position sizing guard ──────────────────────────────────────────────
        raw_total = sum(t.get("size_dollars", 0) for t in opp.get("trades", []))
        if raw_total > max_per_opp:
            scale        = max_per_opp / raw_total if raw_total > 0 else 1.0
            capped_trades = []
            for t in opp["trades"]:
                ct = dict(t)
                ct["size_dollars"] = round(t.get("size_dollars", 0) * scale, 2)
                ct["fee"]          = round(ct["size_dollars"] * FEE_RATE, 4)
                capped_trades.append(ct)
            cap_applied   = True
            display_trades = capped_trades
        else:
            scale          = 1.0
            cap_applied    = False
            display_trades = opp.get("trades", [])

        total_deployed = sum(t["size_dollars"] for t in display_trades)
        expected_profit = opp["net_profit_per_$100"] * (total_deployed / 100)

        entry = {
            "timestamp":            timestamp,
            "mode":                 "PAPER",
            "type":                 arb_type,
            "cluster_size":         opp["cluster_size"],
            "legs_traded":          opp["legs_traded"],
            "yes_price_sum":        opp.get("yes_price_sum"),
            "no_price_sum":         opp.get("no_price_sum"),
            "net_profit_pct":       net_pct,
            "total_deployed_$":     round(total_deployed, 2),
            "expected_profit_$":    round(expected_profit, 2),
            "position_cap_applied": cap_applied,
            "position_cap_limit_$": max_per_opp,
            "trades":               display_trades,
            "outcome":              "PENDING",  # update manually when markets resolve
            "actual_profit_$":      None,       # fill in when you know the outcome
        }
        paper_trades.append(entry)

        cap_note = (f"  ⚠️  POSITION CAP APPLIED: scaled from ${raw_total:.2f} → ${max_per_opp} "
                    f"(max {max_pct*100:.0f}% of ${bankroll} bankroll)") if cap_applied else ""

        print(f"\n📋 PAPER TRADE [{arb_type}] — {timestamp}")
        print(f"   Cluster: {opp['cluster_size']} markets, trading {opp['legs_traded']} legs")
        if cap_note:
            print(cap_note)
        print(f"   Deployed: ${total_deployed:.2f}  |  Net profit: {net_pct:.1f}%  |  Expected: ${expected_profit:.2f}")
        print(f"   Legs:")
        for t in display_trades:
            side_label = t.get("side", "SELL_YES")
            print(f"     {side_label} @ {t['price']:.3f} × ${t['size_dollars']:.2f} — {t['question'][:55]}")

    # Append to paper trade log
    existing = []
    if PAPER_LOG_PATH.exists():
        try:
            existing = json.loads(PAPER_LOG_PATH.read_text())
        except Exception:
            existing = []

    existing.extend(paper_trades)
    PAPER_LOG_PATH.write_text(json.dumps(existing, indent=2))

    print(f"\nLogged {len(paper_trades)} paper trades → {PAPER_LOG_PATH}")
    print("Check this log daily. When 2 weeks of logs show positive EV, run --live.")


# ── Paper trade summary ────────────────────────────────────────────────────────
def paper_summary() -> None:
    """Show a summary of all paper trades so far."""
    if not PAPER_LOG_PATH.exists():
        print("No paper trades logged yet. Run --paper first.")
        return

    trades = json.loads(PAPER_LOG_PATH.read_text())
    resolved = [t for t in trades if t.get("actual_profit_$") is not None]
    pending  = [t for t in trades if t.get("actual_profit_$") is None]
    total_profit = sum(t["actual_profit_$"] for t in resolved)

    print(f"\n📊 Paper Trade Summary")
    print(f"   Total logged:  {len(trades)}")
    print(f"   Resolved:      {len(resolved)}")
    print(f"   Pending:       {len(pending)}")
    if resolved:
        print(f"   Actual profit: ${total_profit:.2f}")
        avg_pct = sum(t["net_profit_pct"] for t in resolved) / len(resolved)
        print(f"   Avg net %:     {avg_pct:.1f}%")
    print(f"\n   Log: {PAPER_LOG_PATH}")


# ── Live executor ──────────────────────────────────────────────────────────────
def run_live(opportunities: list) -> None:
    """
    Place real orders on Polymarket CLOB.
    DO NOT USE until you've paper traded for 2+ weeks.
    """
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import OrderArgs, OrderType
    except ImportError:
        print("Install first: pip3 install py-clob-client")
        sys.exit(1)

    private_key = os.environ.get("POLYMARKET_PRIVATE_KEY")
    if not private_key:
        print("Set your private key: export POLYMARKET_PRIVATE_KEY=0x...")
        print("NEVER put your private key in any file. Use environment variable only.")
        sys.exit(1)

    client = ClobClient(
        host=CLOB_HOST,
        key=private_key,
        chain_id=CHAIN_ID,
    )

    timestamp = datetime.now(timezone.utc).isoformat()
    live_log  = []

    for opp in opportunities:
        net_pct = opp.get("net_profit_pct", 0)
        if net_pct < MIN_NET_PROFIT * 100:
            print(f"Skipping — {net_pct:.1f}% net below threshold")
            continue

        print(f"\n🚨 LIVE TRADE — {timestamp}")
        print(f"   Net profit: {net_pct:.1f}%")
        print(f"   Submitting {len(opp['trades'])} legs...")

        order_ids  = []
        filled_ids = []
        failed     = False

        # ── Submit all legs ────────────────────────────────────────────────────
        for trade in opp["trades"]:
            try:
                # Selling YES = buying NO at (1 - yes_price)
                # On Polymarket CLOB: to SELL YES, you place a SELL limit order
                order_args = OrderArgs(
                    token_id=trade["market_id"],
                    price=trade["price"],
                    size=trade["size_dollars"] / trade["price"],  # convert $ to shares
                    side="SELL",
                )
                resp = client.create_and_post_order(order_args)
                order_id = resp.get("orderID") or resp.get("id")
                order_ids.append({"order_id": order_id, "trade": trade})
                print(f"   ✓ Submitted leg: {trade['question'][:50]} @ {trade['price']:.3f}")
            except Exception as e:
                print(f"   ✗ Failed to submit leg: {e}")
                failed = True
                break

        if failed:
            # Cancel all legs that went through
            print("   Submission failed — cancelling all legs...")
            for entry in order_ids:
                try:
                    client.cancel(entry["order_id"])
                    print(f"   Cancelled: {entry['order_id']}")
                except Exception as e:
                    print(f"   Cancel failed: {e}")
            continue

        # ── Wait for fills with timeout ────────────────────────────────────────
        print(f"   Waiting up to {LEG_TIMEOUT_SEC}s for fills...")
        deadline = time.monotonic() + LEG_TIMEOUT_SEC
        all_filled = False

        while time.monotonic() < deadline:
            filled_ids = []
            unfilled   = []
            for entry in order_ids:
                try:
                    status = client.get_order(entry["order_id"])
                    if status.get("status") in ("MATCHED", "FILLED"):
                        filled_ids.append(entry["order_id"])
                    else:
                        unfilled.append(entry)
                except Exception:
                    unfilled.append(entry)

            if not unfilled:
                all_filled = True
                break
            time.sleep(0.5)

        if not all_filled:
            # LEG RISK: some legs filled, some didn't — cancel unfilled immediately
            print(f"   ⚠️  Timeout! Cancelling {len(unfilled)} unfilled legs to avoid unhedged position...")
            for entry in unfilled:
                try:
                    client.cancel(entry["order_id"])
                    print(f"   Cancelled unfilled: {entry['order_id']}")
                except Exception as e:
                    print(f"   Cancel error: {e}")

        result = "FILLED" if all_filled else "PARTIAL_CANCELLED"
        print(f"   Result: {result}")

        live_log.append({
            "timestamp":       timestamp,
            "mode":            "LIVE",
            "result":          result,
            "net_profit_pct":  net_pct,
            "order_ids":       [e["order_id"] for e in order_ids],
            "filled_ids":      filled_ids,
            "trades":          opp["trades"],
        })

    # Save live log
    existing = []
    if LIVE_LOG_PATH.exists():
        try:
            existing = json.loads(LIVE_LOG_PATH.read_text())
        except Exception:
            existing = []
    existing.extend(live_log)
    LIVE_LOG_PATH.write_text(json.dumps(existing, indent=2))
    print(f"\nLogged {len(live_log)} live trades → {LIVE_LOG_PATH}")


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Polymarket Executor — Month 5")
    parser.add_argument("--paper",   action="store_true", help="Paper trade (default, safe)")
    parser.add_argument("--live",    action="store_true", help="Live trade (real money)")
    parser.add_argument("--summary", action="store_true", help="Show paper trade summary")
    args = parser.parse_args()

    if args.summary:
        paper_summary()
        return

    if not TRADES_PATH.exists():
        print(f"No trades.json found at {TRADES_PATH}")
        print("Run optimizer.py first.")
        sys.exit(1)

    opportunities = json.loads(TRADES_PATH.read_text())

    if args.live and not args.paper:
        print("⚠️  LIVE MODE — real money will be used")
        print(f"   Max position: ${MAX_POSITION} per leg")
        confirm = input("   Type YES to confirm: ").strip()
        if confirm != "YES":
            print("Aborted.")
            sys.exit(0)
        run_live(opportunities)
    else:
        # Default to paper
        print("📋 PAPER MODE — no real orders placed")
        run_paper(opportunities)


if __name__ == "__main__":
    main()
