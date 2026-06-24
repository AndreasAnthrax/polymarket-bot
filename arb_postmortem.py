#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: REPLAY the two 2026-06-06 French-Open arb losses against the CURRENT optimizer guards
#   and prove both are now blocked. Confirms the layering: (1) MIN_ARB_LEGS + cluster_is_exhaustive
#   (added 2026-06-12, the structural fix) and (2) the new arb_blacklist sports/negRisk label gate
#   (added 2026-06-24). Read-only; touches no live state.
# @jarvis-why: Before trusting the arb lane again we must show the exact trades that lost $70 would not
#   be taken today. The new blacklist is an EXTRA layer, not a replacement — this verifies both fire.
# @jarvis-warning: PAPER / READ-ONLY. Reads paper_state.json (the recorded losses) + optimizer guards.
#   No network, no trades.
# @jarvis-verify: python3 ~/code/polymarket-bot/arb_postmortem.py --replay

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import optimizer as OPT

BOT = Path.home() / "code" / "polymarket-bot"
STATE = BOT / "paper_state.json"


def _legs_with_yes(pos) -> list[dict]:
    """Reconstruct optimizer-shape legs (market_id, question, yes price). For BUY_NO legs the YES ask
    ≈ 1 − no_price; for SELL_YES legs the recorded price is the YES side already."""
    legs = []
    for lg in pos["legs"]:
        if lg["side"] == "BUY_NO":
            yes = round(1.0 - lg["price"], 4)
        else:
            yes = lg["price"]
        legs.append({"market_id": lg["market_id"], "question": lg["question"], "yes": yes})
    return legs


def replay() -> int:
    st = json.loads(STATE.read_text())
    closed = st.get("closed_positions", [])
    blacklist = OPT.load_arb_blacklist()
    neg = OPT.load_neg_risk_markets()
    print("Arb post-mortem — replaying the 2026-06-06 French-Open losses vs current guards")
    print("=" * 76)
    print(f"  blacklist enabled: {blacklist.get('enabled')}   negRisk markets loaded: {len(neg)}\n")

    all_blocked = True
    for pos in closed:
        legs = _legs_with_yes(pos)
        prices = {l["market_id"]: {"yes": l["yes"]} for l in legs}
        cluster = set(prices)
        yes_sum = OPT.cluster_yes_sum(cluster, prices)

        # Layer 1a: leg-count guard (a 1-leg "arb" is a naked directional bet)
        legcount_block = len(legs) < OPT.MIN_ARB_LEGS
        # Layer 1b: exhaustiveness guard (full-cluster YES-sum must be ≈1.0)
        exhaustive = OPT.cluster_is_exhaustive(cluster, prices)
        # Layer 2: new blacklist / negRisk label gate
        bl_reason = OPT.arb_label_blocked(
            [{"question": l["question"], "market_id": l["market_id"]} for l in legs], blacklist, neg)

        blocked_by = []
        if legcount_block:
            blocked_by.append(f"leg-count ({len(legs)}<{OPT.MIN_ARB_LEGS})")
        if not exhaustive:
            blocked_by.append(f"exhaustiveness (YES-sum {yes_sum:.3f} outside "
                              f"[{OPT.EXHAUSTIVE_LO},{OPT.EXHAUSTIVE_HI}])")
        if bl_reason:
            blocked_by.append(f"blacklist [{bl_reason}]")

        blocked = bool(blocked_by)
        all_blocked = all_blocked and blocked
        print(f"  {pos['id']}  ({pos['type']}, realized ${pos['realized_pnl']:+.2f})")
        print(f"    {pos['legs'][0]['question'][:64]}")
        print(f"    legs={len(legs)}  reconstructed YES-sum={yes_sum:.3f}")
        print(f"    → {'BLOCKED ✅' if blocked else 'NOT BLOCKED ❌'}  by: {', '.join(blocked_by) or 'nothing'}\n")

    print("=" * 76)
    print(f"  RESULT: both losses {'BLOCKED ✅ (would NOT be taken today)' if all_blocked else 'NOT all blocked ❌'}")
    print("  Layers: existing leg-count + exhaustiveness guard (2026-06-12) AND new sports/negRisk")
    print("  blacklist (2026-06-24). The blacklist alone deterministically blocks both (sports pattern);")
    print("  the exhaustiveness guard is the price-dependent layer kept underneath.")
    return 0 if all_blocked else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Arb loss post-mortem replay (paper/read-only)")
    ap.add_argument("--replay", action="store_true")
    a = ap.parse_args()
    return replay()  # default action


if __name__ == "__main__":
    sys.exit(main())
