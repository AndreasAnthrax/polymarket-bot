#!/usr/bin/env python3
"""
Polymarket Risk Manager — Month 6
====================================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez
STATUS: Month 6 of 6 — FINAL COMPONENT

WHAT THIS DOES:
  Wraps executor.py with Kelly criterion position sizing.
  Instead of a flat $10/leg, it sizes each trade based on:
    - Your current bankroll (USDC balance)
    - The estimated edge (net profit %)
    - Your configured max risk fraction

  Kelly formula (fractional Kelly at 25%):
    kelly_f = (win_prob * net_edge - loss_prob) / net_edge
    position = bankroll * kelly_f * KELLY_FRACTION

  This replaces the flat MAX_POSITION in executor.py.

HOW THIS FITS INTO THE PIPELINE:
  collector_ws.py   → ws_snapshots.db
  optimizer.py      → trades.json         (finds arb clusters)
  risk.py           → sized_trades.json   (adds position sizes)
  executor.py       → paper_trades.json   (paper) or real orders (live)

  Or: use risk.py standalone — it reads trades.json, sizes positions,
  then calls executor.py's run_paper() / run_live() directly.

HOW TO RUN:
  # Paper trade with Kelly sizing:
  python3 ~/Documents/polymarket-bot/risk.py --paper

  # Live trade with Kelly sizing:
  export POLYMARKET_PRIVATE_KEY=0x_your_key_here
  python3 ~/Documents/polymarket-bot/risk.py --live

  # Just size the trades and write sized_trades.json (no execution):
  python3 ~/Documents/polymarket-bot/risk.py --size-only

  # Show risk summary + paper trade P&L:
  python3 ~/Documents/polymarket-bot/risk.py --summary

KELLY SIZING NOTES:
  - Half-Kelly (KELLY_FRACTION = 0.5) is standard for real trading.
    Full Kelly is theoretically optimal but practically too aggressive.
  - MAX_RISK_PER_TRADE caps any single trade at 2% of bankroll.
    This prevents Kelly from going all-in on a single opportunity.
  - win_prob is estimated from net_profit_pct — the higher the edge,
    the more Kelly bets. This is a simplification; real win_prob
    would come from historical fill rate and market depth data.

BEFORE GOING LIVE:
  [ ] Paper traded for at least 2 weeks using executor.py --paper
  [ ] Paper trade log shows positive expected value
  [ ] You have USDC on Polygon in your MetaMask wallet
  [ ] Private key is in env: export POLYMARKET_PRIVATE_KEY=0x...
  [ ] Set STARTING_BANKROLL below to your actual USDC balance
  [ ] Run --size-only first to verify sized positions look reasonable
  [ ] Start with KELLY_FRACTION = 0.25 (quarter Kelly), not full Kelly

HANDOFF NOTES FOR JARVIS / NEXT CLAUDE SESSION:
  - risk.py depends on trades.json from optimizer.py
  - Install: pip3 install py-clob-client (same as executor.py)
  - sized_trades.json has same schema as trades.json + size_dollars field
  - executor.py reads MAX_POSITION but risk.py overrides it via sized_trades
  - STARTING_BANKROLL defaults to $100 — set this to your real balance
  - See HANDOFF.md for the full build plan
"""

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

# ── Import executor functions directly ──────────────────────────────────────────
sys.path.insert(0, str(Path.home() / "Documents" / "polymarket-bot"))
try:
    from executor import run_paper, run_live, paper_summary, PAPER_LOG_PATH
    EXECUTOR_AVAILABLE = True
except ImportError:
    EXECUTOR_AVAILABLE = False

# ── Paths ───────────────────────────────────────────────────────────────────────
TRADES_PATH       = Path.home() / "Documents" / "polymarket-bot" / "trades.json"
SIZED_TRADES_PATH = Path.home() / "Documents" / "polymarket-bot" / "sized_trades.json"
RISK_LOG_PATH     = Path.home() / "Documents" / "polymarket-bot" / "risk_log.json"

# ── Risk Parameters ─────────────────────────────────────────────────────────────
# Set STARTING_BANKROLL to your actual USDC balance before going live.
# In paper mode this is just used for position sizing math (not real money).
STARTING_BANKROLL   = 100.0     # DOLLARS — your total USDC capital

KELLY_FRACTION      = 0.25      # Quarter-Kelly is safest to start.
                                 # Increase to 0.5 (half-Kelly) after 30+ trades.
                                 # Never exceed 1.0 (full Kelly).

MAX_RISK_PER_TRADE  = 0.02      # Hard cap: never risk more than 2% of bankroll
                                 # on a single trade regardless of Kelly output.

MIN_POSITION        = 1.0       # Minimum position size in dollars.
                                 # Below this, skip the trade (too small to be worth fees).

MAX_POSITION        = 50.0      # Absolute cap per leg in dollars.
                                 # Overrides Kelly if it suggests going bigger.


# ── Kelly Calculator ────────────────────────────────────────────────────────────
def kelly_size(net_profit_pct: float, bankroll: float) -> float:
    """
    Calculate the Kelly-optimal position size for a single arbitrage leg.

    For an arbitrage trade (not a directional bet), we model it as:
      - win_prob ≈ 0.75 (markets fill and we capture the edge 75% of the time)
      - edge = net_profit_pct / 100
      - loss = fees only (about 4% round trip) if the arb disappears before we fill

    The Kelly fraction: f* = (win_prob * edge - loss_prob * fee_cost) / edge
    Then apply KELLY_FRACTION to be conservative.

    Args:
        net_profit_pct: net profit percentage (e.g., 4.5 means 4.5% edge)
        bankroll: total capital in dollars

    Returns:
        position size in dollars (per leg)
    """
    if net_profit_pct <= 0:
        return 0.0

    edge       = net_profit_pct / 100.0   # e.g., 0.045 for 4.5%
    win_prob   = 0.75                      # estimated fill success rate
    loss_prob  = 1.0 - win_prob
    fee_cost   = 0.04                      # ~4% round-trip fee if we exit early

    # Kelly fraction for this opportunity
    # Numerator: expected profit on win minus expected loss on loss
    # Denominator: edge (max possible gain as fraction of bet)
    numerator  = (win_prob * edge) - (loss_prob * fee_cost)
    denominator = edge

    if numerator <= 0 or denominator <= 0:
        return MIN_POSITION  # very thin edge, bet minimum

    kelly_f = numerator / denominator   # full Kelly fraction
    kelly_f = kelly_f * KELLY_FRACTION  # scale down to fractional Kelly

    # Apply bankroll
    position = bankroll * kelly_f

    # Apply hard caps
    max_by_risk = bankroll * MAX_RISK_PER_TRADE
    position    = min(position, max_by_risk, MAX_POSITION)
    position    = max(position, MIN_POSITION)

    return round(position, 2)


# ── Position Sizer ──────────────────────────────────────────────────────────────
def size_opportunities(opportunities: list, bankroll: float) -> list:
    """
    Add Kelly-optimal position sizes to each opportunity.
    Modifies the 'size_dollars' field in each trade leg.

    Returns: list of sized opportunities ready for executor.py
    """
    sized = []
    for opp in opportunities:
        net_pct  = opp.get("net_profit_pct", 0)
        position = kelly_size(net_pct, bankroll)

        if position < MIN_POSITION:
            print(f"  ⏭  Skipping — edge {net_pct:.1f}% → position ${position:.2f} below minimum")
            continue

        # Deep copy and update sizes
        sized_opp = dict(opp)
        sized_trades = []
        for trade in opp.get("trades", []):
            t = dict(trade)
            t["size_dollars"] = position
            sized_trades.append(t)

        sized_opp["trades"]      = sized_trades
        sized_opp["position_$"]  = position
        sized_opp["kelly_f"]     = round(kelly_size(net_pct, bankroll) / bankroll, 4)
        sized_opp["bankroll_$"]  = bankroll

        sized.append(sized_opp)

        print(f"  💰 Kelly size: ${position:.2f}/leg  "
              f"(edge {net_pct:.1f}%, bankroll ${bankroll:.0f}, "
              f"kelly_f={sized_opp['kelly_f']:.3f})")

    return sized


# ── Risk Summary ────────────────────────────────────────────────────────────────
def risk_summary(bankroll: float) -> None:
    """Show risk metrics and paper trade P&L."""
    print(f"\n📊 Risk Manager Summary")
    print(f"   Bankroll:           ${bankroll:.2f}")
    print(f"   Kelly fraction:     {KELLY_FRACTION:.0%} (quarter-Kelly)")
    print(f"   Max risk/trade:     {MAX_RISK_PER_TRADE:.0%} of bankroll = ${bankroll * MAX_RISK_PER_TRADE:.2f}")
    print(f"   Max position/leg:   ${MAX_POSITION:.0f}")
    print(f"   Min position/leg:   ${MIN_POSITION:.0f}")

    # Show what Kelly would size for various edge levels
    print(f"\n   Kelly sizing table (bankroll = ${bankroll:.0f}):")
    print(f"   {'Edge':>8}  {'Kelly f':>8}  {'Position':>10}")
    for pct in [3, 4, 5, 6, 8, 10, 15, 20]:
        pos     = kelly_size(pct, bankroll)
        kf      = pos / bankroll
        print(f"   {pct:>7.0f}%  {kf:>8.3f}  ${pos:>9.2f}")

    # Paper trade history
    if PAPER_LOG_PATH.exists():
        print(f"\n   Paper trade history:")
        paper_summary()
    else:
        print(f"\n   No paper trades yet. Run --paper first.")


# ── Main ────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Polymarket Risk Manager — Month 6")
    parser.add_argument("--paper",     action="store_true", help="Paper trade with Kelly sizing (safe)")
    parser.add_argument("--live",      action="store_true", help="Live trade with Kelly sizing (real money)")
    parser.add_argument("--size-only", action="store_true", help="Size positions, write sized_trades.json, no execution")
    parser.add_argument("--summary",   action="store_true", help="Show risk metrics and paper trade summary")
    parser.add_argument("--bankroll",  type=float, default=STARTING_BANKROLL,
                        help=f"Total USDC capital (default: ${STARTING_BANKROLL:.0f})")
    args = parser.parse_args()

    bankroll = args.bankroll

    if args.summary:
        risk_summary(bankroll)
        return

    if not TRADES_PATH.exists():
        print(f"No trades.json found at {TRADES_PATH}")
        print("Run optimizer.py first.")
        sys.exit(1)

    opportunities = json.loads(TRADES_PATH.read_text())

    if not opportunities:
        print("No opportunities in trades.json — nothing to trade.")
        return

    print(f"\n📐 Sizing {len(opportunities)} opportunities with Kelly criterion")
    print(f"   Bankroll: ${bankroll:.2f}, Kelly fraction: {KELLY_FRACTION:.0%}")
    sized = size_opportunities(opportunities, bankroll)

    if not sized:
        print("No trades passed minimum size filter.")
        return

    # Always write sized_trades.json
    SIZED_TRADES_PATH.write_text(json.dumps(sized, indent=2))
    print(f"\nWrote {len(sized)} sized trades → {SIZED_TRADES_PATH}")

    if args.size_only:
        print("Size-only mode — no execution. Review sized_trades.json then run --paper or --live.")
        return

    if not EXECUTOR_AVAILABLE:
        print("executor.py not found — can't execute. Run executor.py directly with sized_trades.json.")
        return

    if args.live and not args.paper:
        print("\n⚠️  LIVE MODE — real money will be used")
        print(f"   Bankroll: ${bankroll:.2f}")
        print(f"   Max single trade: ${min(bankroll * MAX_RISK_PER_TRADE, MAX_POSITION):.2f}")
        confirm = input("   Type YES to confirm: ").strip()
        if confirm != "YES":
            print("Aborted.")
            sys.exit(0)
        run_live(sized)
    else:
        print("\n📋 PAPER MODE — Kelly-sized trades, no real orders placed")
        run_paper(sized)


if __name__ == "__main__":
    main()
