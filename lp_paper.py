#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper-LP a SPECIFIC Polymarket reward market against its REAL recent price path (not a random walk). Establishes a tiny paper market-making position, simulates two-sided quoting + fills along the actual historical price series, accrues the real reward-pool share, and reports net P&L. The "exercise before real money" step for the LP lane.
# @jarvis-why: lp_calibrate ranks markets with Monte-Carlo vol; this replays the market's ACTUAL path so the adverse selection is real, and enforces the min_size gate (a tiny position may not even qualify for rewards).
# @jarvis-warning: PAPER. Does NOT place orders. Fill TIMING is still stochastic (Monte-Carlo over the real price path) since we lack trade-level data; the PRICE PATH is 100% real. Enforces reward min_size: if your per-side size < min_size you earn $0 rewards (correctly). No real money moves.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_paper.py --capital 50 && python3 ~/code/polymarket-bot/lp_paper.py --capital 400
"""
Real-path paper liquidity-provision exercise for one market.

Default target: the Spencer Pratt LA-mayoral market (lp_calibrate's top low-vol pick).
Pulls live reward params + book, replays the real N-day price path, and for each
Monte-Carlo run (over fill timing) simulates: posting two-sided quotes near
top-of-book, getting hit by flow on the side the real move favors (so adverse
selection is the REAL move), accruing your share of the daily reward pool only
if you meet min_size. Reports reward income vs trading P&L vs net.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import statistics
import sys
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com/markets"
DEFAULT_SLUG = "will-spencer-pratt-win-the-2026-los-angeles-mayoral-election-983"


def get(url, params=None, t=25):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def find_reward_market(slug):
    """Return the sampling-market (has rewards) matching slug, else None."""
    cur = ""
    for _ in range(7):
        r = get(f"{CLOB}/sampling-markets", {"next_cursor": cur} if cur else None)
        for m in r.get("data", []):
            if m.get("market_slug") == slug:
                return m
        cur = r.get("next_cursor")
        if not cur or cur == "LTE=":
            break
    return None


def drate(m):
    return sum(float(x.get("rewards_daily_rate") or 0) for x in (m.get("rewards") or {}).get("rates") or [])


def book_stats(token, max_spread_c):
    b = get(f"{CLOB}/book", {"token_id": token})
    bids = [(float(o["price"]), float(o["size"])) for o in b.get("bids", []) if o.get("price")]
    asks = [(float(o["price"]), float(o["size"])) for o in b.get("asks", []) if o.get("price")]
    if not bids or not asks:
        return None
    bb = max(p for p, _ in bids); ba = min(p for p, _ in asks); mid = (bb + ba) / 2
    band = max_spread_c / 100
    depth = sum(p * s for p, s in bids if mid - p <= band) + sum(p * s for p, s in asks if p - mid <= band)
    return {"mid": mid, "spread_c": (ba - bb) * 100, "depth": max(depth, 1.0)}


def real_path(token, days, now):
    ph = get(f"{CLOB}/prices-history", {"market": token, "startTs": now - int(days * 86400),
                                         "endTs": now, "fidelity": 10})
    return [x["p"] for x in (ph.get("history", []) if isinstance(ph, dict) else ph)]


def run_path(prices, days, pool, share, capital, quote_half, flow_per_day, fill_size, rng):
    n = len(prices) - 1
    dt_days = days / n
    fill_prob = min(1.0, flow_per_day * dt_days)
    cash = 0.0; inv = 0.0; reward = 0.0
    for i in range(1, len(prices)):
        pp, p = prices[i - 1], prices[i]
        move = p - pp
        if rng.random() < fill_prob:
            q = fill_size / max(pp, 0.01)
            if move >= 0 and inv * pp > -capital:          # up-move: our ask lifted -> SELL
                cash += q * (pp + quote_half); inv -= q
            elif move < 0 and inv * pp < capital:           # down-move: our bid hit -> BUY
                cash -= q * (pp - quote_half); inv += q
        reward += pool * dt_days * share
        cash += pool * dt_days * share
    net = cash + inv * prices[-1]
    return net, reward, (net - reward)


def evaluate(slug=None, m=None, capital=50.0, days=7.0, fill_size=20.0, paths=2000):
    """Real-path paper-LP stats for one reward market. Pass a `slug` OR a pre-fetched
    sampling-market dict `m` (lets callers skip a /sampling-markets round-trip).
    Returns a stats dict, or None if the market/book/price-history is unusable.
    No printing — this is the reusable engine behind both the CLI and lp_brief's gate."""
    if m is None:
        m = find_reward_market(slug) if slug else None
    if not m:
        return None
    slug = slug or m.get("market_slug", "")
    rw = m.get("rewards") or {}
    pool = drate(m); min_size = float(rw.get("min_size") or 0); max_spread = float(rw.get("max_spread") or 3)
    toks = m.get("tokens", [])
    tok = next((t["token_id"] for t in toks if t.get("outcome") == "Yes"), None) \
          or (toks[0]["token_id"] if toks else None)
    if not tok:
        return None
    bs = book_stats(tok, max_spread)
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    prices = real_path(tok, days, now)
    if not bs or len(prices) < 5:
        return None

    per_side = capital / 2
    qualifies = per_side >= min_size
    share = (per_side / (bs["depth"] + per_side)) if qualifies else 0.0
    quote_half = max(0.001, (bs["spread_c"] / 2) / 100)
    v24 = 0.0
    try:
        g = get(GAMMA, {"slug": slug})
        v24 = float(g[0].get("volume24hr") or 0) if g else 0.0
    except Exception:
        pass
    daily_trades = (v24 / fill_size) if v24 > 0 else 50
    flow_you = max(1.0, daily_trades * (per_side / (bs["depth"] + per_side)))

    realized_move = prices[-1] - prices[0]
    rng = random.Random(7)
    nets, rwds, tps = [], [], []
    for _ in range(paths):
        net, r, tp = run_path(prices, days, pool, share, capital, quote_half,
                              flow_you, fill_size, rng)
        nets.append(net); rwds.append(r); tps.append(tp)
    nets_sorted = sorted(nets)
    return {
        "question": m.get("question", ""), "slug": slug, "pool": pool, "min_size": min_size,
        "qualifies": qualifies, "capital": capital, "per_side": per_side, "share": share,
        "mid": bs["mid"], "spread_c": bs["spread_c"], "depth": bs["depth"],
        "realized_move": realized_move, "reward_mean": statistics.mean(rwds),
        "trading_mean": statistics.mean(tps), "net_median": statistics.median(nets),
        "net_mean": statistics.mean(nets), "worst5": nets_sorted[int(0.05 * len(nets))],
        "prof_frac": sum(1 for x in nets if x > 0) / len(nets),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Real-path paper-LP exercise for one Polymarket reward market")
    ap.add_argument("--slug", default=DEFAULT_SLUG)
    ap.add_argument("--capital", type=float, default=50.0, help="total LP capital (split both sides)")
    ap.add_argument("--days", type=float, default=7.0, help="how much real history to replay")
    ap.add_argument("--fill-size", type=float, default=20.0, help="notional per fill")
    ap.add_argument("--paths", type=int, default=2000, help="Monte-Carlo runs over fill timing")
    args = ap.parse_args()

    r = evaluate(slug=args.slug, capital=args.capital, days=args.days,
                 fill_size=args.fill_size, paths=args.paths)
    if r is None:
        print(f"reward market not found / insufficient live data for slug {args.slug!r}", file=sys.stderr)
        return 1

    print(f"\nPaper-LP exercise (REAL {args.days:.0f}-day path) — {r['question'][:55]!r}")
    print(f"  capital=${r['capital']:.0f} (${r['per_side']:.0f}/side)  min_size=${r['min_size']:.0f}  "
          f"→ {'QUALIFIES for rewards' if r['qualifies'] else 'DOES NOT QUALIFY (per-side < min_size) → $0 rewards'}")
    print(f"  pool=${r['pool']:.0f}/day  your pool share={r['share']*100:.2f}%  mid={r['mid']:.3f}  "
          f"real_spread={r['spread_c']:.2f}c  book_depth=${r['depth']:,.0f}")
    print(f"  realized price move over window: {r['realized_move']*100:+.1f}c   (vol drives inventory risk)\n")
    print(f"  reward income (mean):  ${r['reward_mean']:+8.2f}")
    print(f"  trading P&L (mean):    ${r['trading_mean']:+8.2f}   <- spread vs adverse selection on the REAL path")
    print(f"  ───────────────────────────────")
    print(f"  NET (median):          ${r['net_median']:+8.2f}")
    print(f"  NET (mean):            ${r['net_mean']:+8.2f}")
    print(f"  worst case (5th pct):  ${r['worst5']:+8.2f}")
    print(f"  paths profitable:      {r['prof_frac']*100:5.1f}%")
    rk = r['net_median']
    print(f"\n  → {'EARNS (reward beats real-path adverse selection)' if rk>0 and r['qualifies'] else ('NO REWARD — below min_size; only inventory risk' if not r['qualifies'] else 'NET NEGATIVE on the real path')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
