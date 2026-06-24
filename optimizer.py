#!/usr/bin/env python3
"""
Polymarket Frank-Wolfe Arbitrage Optimizer — Month 4
=====================================================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez
STATUS: Month 4 of 6

WHAT THIS DOES:
  1. Loads constraints.json (mutually exclusive market pairs from Month 3)
  2. Loads the latest prices from ws_snapshots.db (Month 2)
  3. Groups mutually exclusive markets into clusters (e.g. all Weinstein buckets)
  4. For each cluster: checks if YES prices sum > 1.0 + fees → arb exists
  5. Computes optimal trade size using Frank-Wolfe projection
  6. Outputs trades.json — the list of trades to execute in Month 5

MATH (simple version for mutex clusters):
  If markets A, B, C are mutually exclusive (at most one YES):
    - "Fair" constraint: P(A) + P(B) + P(C) ≤ 1.0
    - If market prices sum to 1.15:
        Sell YES on each proportionally → collect $1.15, pay out ≤ $1.00
        Gross profit: $0.15
        After 2% fees each leg: net profit ≈ $0.15 - (3 × 0.02) = $0.09
    - Frank-Wolfe finds the optimal weights across legs

HOW TO RUN:
  python3.11 ~/code/polymarket-bot/optimizer.py

  Add --live to also restart the WebSocket collector so prices are fresh:
  python3.11 ~/code/polymarket-bot/optimizer.py --live

OUTPUT:
  trades.json — list of {market_id, question, side, size, expected_profit}
  Run this repeatedly — opportunities open and close in seconds.

NEXT STEP (Month 5):
  executor.py reads trades.json and places orders via py-clob-client.
  DO NOT build executor.py until you've paper-traded optimizer.py for 2 weeks.
"""

import json
import os
import re
import sqlite3
from db_utils import safe_connect
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

BOT_DIR          = Path.home() / "code" / "polymarket-bot"
DATA_DIR         = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser()
DB_PATH          = DATA_DIR / "ws_snapshots.db"
CONSTRAINTS_PATH = BOT_DIR / "constraints.json"
TRADES_PATH      = BOT_DIR / "trades.json"
BLACKLIST_PATH   = BOT_DIR / "arb_blacklist.json"

FEE_RATE         = 0.02    # 2% per leg (Polymarket maker/taker)
MIN_PROFIT       = 0.03    # minimum net profit to flag (3 cents per dollar)
MAX_POSITION     = 100.0   # max dollars per leg
MIN_VOLUME_24H   = 1000.0  # USD; legs below this are excluded
MAX_SPREAD       = 0.05    # ask-bid spread; tighter = more liquid

# ── Exhaustiveness guard (added 2026-06-12 after the $70 French-Open loss) ─────
# A mutex cluster only guarantees "AT MOST one YES". Both arb scanners below
# assume "EXACTLY one YES" — an *exhaustive* partition. For a complete partition,
# buying YES on every outcome costs ≈$1 and pays exactly $1, so the YES-ask prices
# sum to ≈1.0 (plus a small bookmaker overround). A partial cluster — e.g. 3
# players pulled from a 128-player tournament draw — sums far below 1.0 and is NOT
# arbitrageable: trading it is a naked directional bet. Require the full-cluster
# YES-ask sum to land near 1.0 before treating the cluster as a real arb.
EXHAUSTIVE_LO    = 0.95    # full-cluster YES-ask sum floor (below ⇒ outcomes missing)
EXHAUSTIVE_HI    = 1.15    # ceiling (≈1.0 + typical overround); above ⇒ not a clean partition
MIN_ARB_LEGS     = 2       # a 1-leg "arb" is a directional bet, never an arbitrage


def cluster_yes_sum(cluster: set, prices: dict) -> float:
    """Sum of YES-ask prices over EVERY priced market in the cluster. ≈1.0 ⇒ the
    cluster is a complete (exhaustive) partition; well below 1.0 ⇒ outcomes are
    missing and the arb assumptions do not hold."""
    return sum(prices[mid]["yes"] for mid in cluster if mid in prices)


def cluster_is_exhaustive(cluster: set, prices: dict) -> bool:
    """True only when the cluster looks like a complete outcome partition."""
    return EXHAUSTIVE_LO <= cluster_yes_sum(cluster, prices) <= EXHAUSTIVE_HI


# ── ARB-label safety layer (added 2026-06-24) — EXTRA layer ON TOP of the ───────
# exhaustiveness guard above (which STAYS). Two checks, both config-driven via
# arb_blacklist.json:
#   1. Multi-candidate SPORTS tournament markets ("Will <player> win the <Open>?")
#      are never labelled ARB — even a complete-looking draw is unsafe (a favorite
#      can withdraw/retire, making the partition non-exhaustive at resolution).
#      This is the 2026-06-06 French-Open class that lost $70.
#   2. A cluster must be backed by a Polymarket negRisk group (on-chain-proven
#      mutex), not merely text-similarity, before it can be an ARB.
# A blocked cluster is dropped from trades.json (conceptually CANDIDATE_CLUSTER,
# never tradeable). REVERSE: set "enabled": false in arb_blacklist.json (or delete
# the file) → optimizer falls back to existing-guard-only behavior.
_BLACKLIST_CACHE = None


def load_arb_blacklist(path: Path = BLACKLIST_PATH) -> dict:
    global _BLACKLIST_CACHE
    if _BLACKLIST_CACHE is None:
        try:
            bl = json.loads(path.read_text())
        except Exception:
            bl = {"enabled": False}
        bl["_patterns"] = [re.compile(p, re.I) for p in bl.get("sports_tournament_patterns", [])]
        _BLACKLIST_CACHE = bl
    return _BLACKLIST_CACHE


def load_neg_risk_markets(constraints_path: Path = CONSTRAINTS_PATH) -> set:
    """Set of market_ids that belong to a Polymarket negRisk mutex group (on-chain-proven mutex)."""
    out = set()
    try:
        with open(constraints_path) as f:
            for c in json.load(f):
                if c.get("neg_risk_group"):
                    out.add(c["market_id_a"]); out.add(c["market_id_b"])
    except Exception:
        pass
    return out


def arb_label_blocked(legs: list, blacklist: dict, neg_risk_markets: set) -> str | None:
    """Return a reason string if this cluster must NOT be labelled an arb, else None."""
    if not blacklist or not blacklist.get("enabled"):
        return None
    questions = [(l.get("question") or "") for l in legs]
    for q in questions:
        for pat in blacklist.get("_patterns", []):
            if pat.search(q):
                return f"multi-candidate-sports ('{q[:50]}')"
    if blacklist.get("require_neg_risk_group") and neg_risk_markets is not None:
        if any(l.get("market_id") not in neg_risk_markets for l in legs):
            return "no-negRisk-group (mutex not on-chain-proven)"
    return None


def passes_liquidity(price_row) -> bool:
    """Reject legs that would not actually be fillable at the optimizer's
    assumed price. Pre-live safety net."""
    yes_ask  = price_row["yes"]
    sell_yes = price_row["sell_yes"]
    spread   = abs(yes_ask - sell_yes)
    if spread > MAX_SPREAD:
        return False
    vol = price_row.get("volume_24h", None)
    if vol is not None and vol < MIN_VOLUME_24H:
        return False
    return True


# ── Step 1: Load latest prices ────────────────────────────────────────────────
def load_prices(db_path: Path) -> dict:
    """
    Returns {market_id: {"yes": float, "no": float, "sell_yes": float, "question": str}}
    Uses the most recent snapshot for each market.

    PRICE SIDE NOTE (Claude, April 2026):
    ──────────────────────────────────────────────────────────────────────────
    The collector (collector_ws.py) captures `best_ask` from the WS order book
    and stores it as `yes_price`.  best_ask = the LOWEST price someone is
    offering to SELL YES for (i.e., what you'd pay to BUY YES).

    But the optimizer SELLS YES.  A seller receives the best_BID — the highest
    price any buyer is willing to pay.  On illiquid markets, best_ask can be
    0.998 while best_bid is 0.01 or lower.  Using best_ask as a sell price
    produces wildly fake arb signals (e.g., +486% on NBA Finals).

    Fix: approximate best_bid_yes ≈ 1 - best_ask_no = 1 - no_price.
    Intuition: YES and NO are complements.  If someone is asking 0.90 for NO,
    a YES buyer can only be paying ≈ 0.10 (otherwise they'd just buy NO).
    This isn't exact (spread exists) but is far more conservative and realistic
    than treating the ask as the sell price.

    The `sell_yes` field below is what the optimizer uses for SELL YES legs.
    `yes` (the ask) is kept for reference but NOT used in profit calculations.
    ──────────────────────────────────────────────────────────────────────────
    """
    conn = safe_connect(db_path)
    conn.execute("PRAGMA busy_timeout = 5000;")

    # PERF FIX (Claude, May 2026):
    # ──────────────────────────────────────────────────────────────────────
    # Previous version did `SELECT ... ORDER BY captured_at DESC` with no
    # LIMIT and then deduped in Python by "first market_id seen wins". On a
    # DB with weeks of 5-second snapshots × ~100 markets that materialized
    # 200k+ rows per run and blew the 60s optimizer budget in scan.sh.
    #
    # New approach: SQL picks the latest captured_at per market_id via a
    # GROUP-BY subquery joined back to the row, served by a composite index
    # on (market_id, captured_at). The pruner (prune_db.py) also keeps the
    # table to last 24h, so this query is fast even without the index.
    # ──────────────────────────────────────────────────────────────────────
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ws_market_time "
        "ON ws_snapshots(market_id, captured_at);"
    )

    rows = conn.execute("""
        SELECT s.market_id, s.question, s.yes_price, s.no_price
        FROM ws_snapshots s
        INNER JOIN (
            SELECT market_id, MAX(captured_at) AS max_t
            FROM ws_snapshots
            WHERE yes_price IS NOT NULL AND no_price IS NOT NULL
            GROUP BY market_id
        ) latest
          ON s.market_id   = latest.market_id
         AND s.captured_at = latest.max_t
        WHERE s.yes_price IS NOT NULL AND s.no_price IS NOT NULL
    """).fetchall()
    conn.close()

    prices = {}
    for market_id, question, yes_price, no_price in rows:
        # Edge case: if two rows share MAX(captured_at) for one market_id, the
        # last one wins. Practically negligible because the collector batches
        # writes at 5-second granularity per market.
        sell_yes = round(1.0 - no_price, 6)
        prices[market_id] = {
            "yes":      yes_price,   # best_ask — do NOT use for SELL calculations
            "sell_yes": sell_yes,    # ≈ best_bid — use this when selling YES
            "no":       no_price,
            "question": question,
        }
    return prices


# ── Step 2: Load constraints + build market clusters ──────────────────────────
def load_clusters(constraints_path: Path) -> list[set]:
    """
    Reads constraints.json, unions overlapping mutex pairs into clusters.
    e.g. (A,B) + (B,C) + (A,C) → {A, B, C}

    Returns list of sets of market_ids.
    """
    with open(constraints_path) as f:
        constraints = json.load(f)

    # Build adjacency: union-find style
    parent = {}

    def find(x):
        if x not in parent:
            parent[x] = x
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        px, py = find(x), find(y)
        if px != py:
            parent[px] = py

    for c in constraints:
        # Only process YES/YES impossible pairs (mutual exclusion)
        if ["YES", "YES"] in c.get("impossible", []):
            union(c["market_id_a"], c["market_id_b"])

    # Group by root
    clusters_map = defaultdict(set)
    for mid in parent:
        clusters_map[find(mid)].add(mid)

    return [s for s in clusters_map.values() if len(s) >= 2]


# ── Step 3: Frank-Wolfe optimizer for a mutex cluster ─────────────────────────
def frank_wolfe_mutex(yes_prices: np.ndarray, max_iter: int = 200) -> np.ndarray:
    """
    Find optimal portfolio weights w for selling YES on a mutex cluster.

    Problem: maximize  sum(w_i * yes_i) - sum(w_i * max_payout_i)
             subject to  w_i >= 0,  sum(w_i) = 1
             where max_payout_i = 1.0 (binary market, worst case)

    For mutex clusters this simplifies to: put all weight on the highest-priced leg.
    Frank-Wolfe confirms this and handles edge cases (near-uniform prices).

    Returns: weight vector (sums to 1.0)
    """
    n = len(yes_prices)
    w = np.ones(n) / n  # start uniform

    for t in range(max_iter):
        # Gradient of objective w.r.t. w = yes_prices (we maximize revenue)
        grad = -yes_prices  # negative because FW minimizes

        # LP oracle: argmin <grad, s> over simplex = put all weight on best leg
        s = np.zeros(n)
        s[np.argmin(grad)] = 1.0  # = argmax yes_prices

        # Frank-Wolfe step
        step = 2.0 / (t + 2)
        w_new = w + step * (s - w)

        # Convergence check
        if np.linalg.norm(w_new - w) < 1e-7:
            w = w_new
            break
        w = w_new

    return w


# ── Step 4: Scan clusters for opportunities ───────────────────────────────────
def best_subset(legs: list, min_legs: int = 2, max_legs: int = 6) -> tuple:
    """
    Find the subset of legs that maximizes net profit.
    Key insight: more legs = more fees. Trading only the top 2-3 overpriced
    legs often beats trading all legs in a large cluster.

    Returns (best_legs, best_net_profit_per_dollar).
    """
    best_net  = -999.0
    best_legs = []

    # Sort legs by YES price descending — highest prices first
    sorted_legs = sorted(legs, key=lambda l: l["yes_price"], reverse=True)

    # Try subsets of size 2 up to min(max_legs, total legs)
    for n in range(min_legs, min(max_legs, len(sorted_legs)) + 1):
        subset    = sorted_legs[:n]
        yes_sum   = sum(l["yes_price"] for l in subset)
        fees      = n * FEE_RATE
        net       = yes_sum - 1.0 - fees
        if net > best_net:
            best_net  = net
            best_legs = subset

    return best_legs, best_net


def find_opportunities(clusters: list[set], prices: dict,
                       blacklist: dict = None, neg_risk_markets: set = None) -> list[dict]:
    opportunities = []
    skipped_incomplete = 0
    skipped_blacklist = 0
    if blacklist is None:
        blacklist = load_arb_blacklist()
    if neg_risk_markets is None:
        neg_risk_markets = load_neg_risk_markets()

    for cluster in clusters:
        # GUARD (2026-06-12): only trade exhaustive partitions. A mutex cluster
        # missing outcomes (YES-sum far from 1.0) is not arbitrageable — selling
        # YES on it is a naked directional short. This is what lost $46 on the
        # single-leg Zverev "arb" on 2026-06-06.
        if not cluster_is_exhaustive(cluster, prices):
            skipped_incomplete += 1
            continue

        # Get prices for markets in this cluster that we have data for
        legs = []
        for mid in cluster:
            if mid in prices and passes_liquidity(prices[mid]):
                legs.append({
                    "market_id": mid,
                    "question":  prices[mid]["question"],
                    "yes_price": prices[mid]["sell_yes"],  # BID price — what we receive when selling YES
                    "yes_ask":   prices[mid]["yes"],       # ASK price — kept for reference only
                    "no_price":  prices[mid]["no"],
                })

        if len(legs) < 2:
            continue

        # SAFETY LAYER (2026-06-24): never label multi-candidate sports / non-negRisk
        # clusters as arb (extra layer on top of the exhaustiveness guard above).
        blocked = arb_label_blocked(legs, blacklist, neg_risk_markets)
        if blocked:
            skipped_blacklist += 1
            continue

        # Find optimal subset (avoids fee blowout on large clusters)
        best_legs, net_profit_per_dollar = best_subset(legs)

        if net_profit_per_dollar <= MIN_PROFIT:
            continue

        yes_arr   = np.array([l["yes_price"] for l in best_legs])
        total_yes = float(yes_arr.sum())
        n_legs    = len(best_legs)

        # Frank-Wolfe: find optimal weight per leg
        weights = frank_wolfe_mutex(yes_arr)

        # Scale to MAX_POSITION dollars total
        # BUG FIX (Claude, April 2026): was enumerate(legs) — WRONG.
        # weights is sized for best_legs (the subset), not legs (full cluster).
        # Using legs caused IndexError when cluster size > best_subset size.
        # Fix: iterate best_legs so weights[i] always has a valid index.
        trades = []
        for i, leg in enumerate(best_legs):  # ← must be best_legs, not legs
            size = round(float(weights[i]) * MAX_POSITION, 2)
            if size < 0.01:
                continue
            trades.append({
                "market_id":       leg["market_id"],
                "question":        leg["question"],
                "side":            "SELL_YES",
                "price":           round(leg["yes_price"], 4),  # bid price (see load_prices note)
                "yes_ask":         round(leg.get("yes_ask", leg["yes_price"]), 4),  # ask, for reference
                "size_dollars":    size,
                "fee":             round(size * FEE_RATE, 4),
            })

        # GUARD (2026-06-12): Frank-Wolfe puts ~all weight on the single highest
        # leg, so a "YES arb" can collapse to one funded leg — a naked directional
        # short, not an arbitrage. Require at least MIN_ARB_LEGS funded legs.
        if len(trades) < MIN_ARB_LEGS:
            skipped_incomplete += 1
            continue

        gross_profit = round((total_yes - 1.0) * MAX_POSITION, 2)
        net_profit   = round(net_profit_per_dollar * MAX_POSITION, 2)

        opportunities.append({
            "type":                   "YES_ARB",
            "cluster_size":           len(legs),   # total cluster size
            "legs_traded":            n_legs,       # subset actually traded
            "yes_price_sum":          round(total_yes, 4),
            "gross_profit_per_$100":  gross_profit,
            "net_profit_per_$100":    net_profit,
            "net_profit_pct":         round(net_profit_per_dollar * 100, 2),
            "trades":                 trades,
            "questions":              [l["question"] for l in best_legs],
        })

    if skipped_incomplete:
        print(f"  [guard] skipped {skipped_incomplete} non-exhaustive/single-leg cluster(s) (YES scan)")
    if skipped_blacklist:
        print(f"  [guard] skipped {skipped_blacklist} blacklisted (sports/non-negRisk) cluster(s) (YES scan)")
    opportunities.sort(key=lambda x: x["net_profit_per_$100"], reverse=True)
    return opportunities


# ── Step 5: NO-side arb scan ──────────────────────────────────────────────────
def find_no_opportunities(clusters: list[set], prices: dict,
                          blacklist: dict = None, neg_risk_markets: set = None) -> list[dict]:
    """
    NO-side arbitrage: buy NO on every leg of a mutex cluster.

    If the cluster is exhaustive (exactly one outcome resolves YES), then
    (N - 1) out of N NO tokens will each pay out $1.

    Profit condition (buying 1 NO token on each of N legs):
      gross = (N - 1) - sum(no_ask_prices)
      net   = gross - N * FEE_RATE  >  MIN_PROFIT

    For N=2 this reduces to: sum_no_asks < 1.0 - 2*FEE_RATE  (user spec).
    For N>2 the general form applies.

    This is the mirror of the YES arb scan (find_opportunities above).

    NOTE: Assumes clusters are exhaustive (exactly one YES will resolve).
    In pure-mutex clusters that could all resolve NO, the payout is $0.
    Watch out for speculative clusters where no winner is guaranteed.

    no_price in the DB is stored as best_ask for the NO token — i.e. the
    lowest price anyone is offering to SELL NO, which is what you pay to BUY NO.
    """
    opportunities = []
    skipped_incomplete = 0
    skipped_blacklist = 0
    if blacklist is None:
        blacklist = load_arb_blacklist()
    if neg_risk_markets is None:
        neg_risk_markets = load_neg_risk_markets()

    for cluster in clusters:
        # GUARD (2026-06-12): the "(N-1) of N NO legs pay $1" math is only valid
        # if the cluster is the COMPLETE outcome set (exactly one winner, and it
        # is inside the cluster). A partial cluster pulled from a large field
        # fails this — buying NO on a few favorites is a directional bet, not an
        # arb. This is what lost $24 on the 3-leg French-Open NO basket.
        if not cluster_is_exhaustive(cluster, prices):
            skipped_incomplete += 1
            continue

        legs = []
        for mid in cluster:
            if mid in prices:
                legs.append({
                    "market_id": mid,
                    "question":  prices[mid]["question"],
                    "no_price":  prices[mid]["no"],    # ASK price for NO = cost to BUY NO
                    "yes_price": prices[mid]["yes"],   # reference only
                })

        if len(legs) < 2:
            continue

        # SAFETY LAYER (2026-06-24): block sports / non-negRisk clusters from the NO arb label too.
        blocked = arb_label_blocked(legs, blacklist, neg_risk_markets)
        if blocked:
            skipped_blacklist += 1
            continue

        n            = len(legs)
        sum_no_asks  = sum(l["no_price"] for l in legs)
        fees         = n * FEE_RATE

        # (N-1) out of N NOs pay $1 in an exhaustive mutex cluster
        gross = (n - 1) - sum_no_asks
        net   = gross - fees

        if net <= MIN_PROFIT:
            continue

        # Size each leg equally: MAX_POSITION total / n legs
        size_per_leg = round(MAX_POSITION / n, 2)
        trades = []
        for leg in legs:
            trades.append({
                "market_id":    leg["market_id"],
                "question":     leg["question"],
                "side":         "BUY_NO",
                "price":        round(leg["no_price"], 4),
                "size_dollars": size_per_leg,
                "fee":          round(size_per_leg * FEE_RATE, 4),
            })

        # Normalize profits to per-$100-deployed (same display unit as YES arb)
        # Deploy = sum_no_asks per unit; scale to MAX_POSITION equivalent
        scale               = MAX_POSITION / sum_no_asks
        gross_profit_scaled = round(gross * scale, 2)
        net_profit_scaled   = round(net   * scale, 2)
        net_profit_pct      = round(net / sum_no_asks * 100, 2)

        opportunities.append({
            "type":                  "NO_ARB",
            "cluster_size":          n,
            "legs_traded":           n,
            "no_price_sum":          round(sum_no_asks, 4),
            "gross_profit_per_$100": gross_profit_scaled,
            "net_profit_per_$100":   net_profit_scaled,
            "net_profit_pct":        net_profit_pct,
            "trades":                trades,
            "questions":             [l["question"] for l in legs],
        })

    if skipped_incomplete:
        print(f"  [guard] skipped {skipped_incomplete} non-exhaustive cluster(s) (NO scan)")
    if skipped_blacklist:
        print(f"  [guard] skipped {skipped_blacklist} blacklisted (sports/non-negRisk) cluster(s) (NO scan)")
    opportunities.sort(key=lambda x: x["net_profit_per_$100"], reverse=True)
    return opportunities


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("Polymarket Arbitrage Optimizer — Month 4")
    print("=" * 50)

    if not DB_PATH.exists():
        print(f"No DB at {DB_PATH}. Run collector_ws.py first.")
        sys.exit(1)
    if not CONSTRAINTS_PATH.exists():
        print(f"No constraints at {CONSTRAINTS_PATH}. Run build_constraints.py first.")
        sys.exit(1)

    print("Loading prices from DB...")
    prices = load_prices(DB_PATH)
    print(f"  {len(prices)} markets with live prices")

    print("Loading constraint clusters...")
    clusters = load_clusters(CONSTRAINTS_PATH)
    print(f"  {len(clusters)} mutex clusters")
    for i, cl in enumerate(clusters):
        sample = list(cl)[:2]
        print(f"  Cluster {i+1} ({len(cl)} markets): "
              f"{prices.get(sample[0], {}).get('question', sample[0])[:40]}...")

    print("\nScanning for YES-side arbitrage...")
    yes_opps = find_opportunities(clusters, prices)

    print("Scanning for NO-side arbitrage...")
    no_opps  = find_no_opportunities(clusters, prices)

    # Combine and re-sort by net profit descending
    all_opps = sorted(
        yes_opps + no_opps,
        key=lambda x: x["net_profit_per_$100"],
        reverse=True,
    )

    if not all_opps:
        print("\nNo opportunities above threshold right now.")
        print(f"  Threshold: net profit > {MIN_PROFIT*100:.0f}% after {FEE_RATE*100:.0f}% fees")
        print("  Try running collector_ws.py to refresh prices, then re-run.")
    else:
        print(f"\n🚨 {len(all_opps)} ARBITRAGE OPPORTUNITIES FOUND "
              f"({len(yes_opps)} YES-arb, {len(no_opps)} NO-arb):\n")
        for i, opp in enumerate(all_opps):
            arb_type = opp.get("type", "YES_ARB")
            if arb_type == "NO_ARB":
                price_key  = "no_price_sum"
                price_label = "NO sum"
                price_note  = "(should be ≥ 1.00 for N legs — lower = cheaper to buy all NOs)"
            else:
                price_key  = "yes_price_sum"
                price_label = "YES sum"
                price_note  = "(should be ≤ 1.00)"

            print(f"  #{i+1} [{arb_type}] — {opp['cluster_size']}-leg cluster")
            print(f"    {price_label}:    {opp.get(price_key, 'n/a'):.4f}  {price_note}")
            print(f"    Net profit:  ${opp['net_profit_per_$100']:.2f} per $100 deployed ({opp['net_profit_pct']:.1f}%)")
            for q in opp["questions"]:
                print(f"    → {q[:70]}")
            print()

    # Save trades.json regardless (empty list = no opps right now)
    with open(TRADES_PATH, "w") as f:
        json.dump(all_opps, f, indent=2)
    print(f"Saved {len(all_opps)} opportunities ({len(yes_opps)} YES, {len(no_opps)} NO) → {TRADES_PATH}")
    print("\nNext step: paper trade for 2 weeks, then build executor.py (Month 5)")


if __name__ == "__main__":
    main()
