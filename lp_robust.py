#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Robustness test for the LP lane — replay the real-path paper-LP across MANY rolling historical windows of a market (not one lucky week) and report the DISTRIBUTION: what fraction of windows are net-positive. A single +window means nothing; net-positive across most windows is a real signal. Also the engine behind the LP recommendation cron (lp_brief.py).
# @jarvis-why: lp_paper.py on one 7-day window gave +$78 in one market and -$28 in another — coin-flip. This asks: across e.g. 25 rolling windows, does a market reliably pay, or is it noise?
# @jarvis-warning: PAPER. No orders. Price path 100% real; fill timing Monte-Carlo; toxicity not modeled here (the real path IS the adverse move). Enforces reward min_size. Magnitudes lean optimistic on the win side (generous spread capture); the %-of-windows-positive and the LOSS tails are the trustworthy signals.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_robust.py --slug will-spencer-pratt-win-the-2026-los-angeles-mayoral-election-983 --capital 400
"""
Rolling-window robustness for real-path paper liquidity provision.

Pulls a long price history, slices it into overlapping windows, runs the
paper-LP fill sim on each, and reports the distribution of per-window net P&L.
Verdict keys off the FRACTION OF WINDOWS net-positive.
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


def get(url, params=None, t=30):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def drate(m):
    return sum(float(x.get("rewards_daily_rate") or 0) for x in (m.get("rewards") or {}).get("rates") or [])


def find_reward_market(slug):
    cur = ""
    for _ in range(8):
        r = get(f"{CLOB}/sampling-markets", {"next_cursor": cur} if cur else None)
        for m in r.get("data", []):
            if m.get("market_slug") == slug:
                return m
        cur = r.get("next_cursor")
        if not cur or cur == "LTE=":
            break
    return None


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


def run_window(prices, days, pool, share, capital, quote_half, flow_per_day, fill_size, rng):
    n = len(prices) - 1
    if n < 2:
        return None
    dt_days = days / n
    fill_prob = min(1.0, flow_per_day * dt_days)
    cash = 0.0; inv = 0.0
    for i in range(1, len(prices)):
        pp, p = prices[i - 1], prices[i]
        move = p - pp
        if rng.random() < fill_prob:
            q = fill_size / max(pp, 0.01)
            if move >= 0 and inv * pp > -capital:
                cash += q * (pp + quote_half); inv -= q
            elif move < 0 and inv * pp < capital:
                cash -= q * (pp - quote_half); inv += q
        cash += pool * dt_days * share
    return cash + inv * prices[-1]


def compute_robustness(m, capital, window_days=7.0, step_days=2.0, lookback_days=45.0,
                       fill_size=20.0, paths_per_window=60):
    """Reusable engine: returns a stats dict for one reward-market dict `m`, or None."""
    rw = m.get("rewards") or {}
    pool = drate(m); min_size = float(rw.get("min_size") or 0); max_spread = float(rw.get("max_spread") or 3)
    toks = m.get("tokens", [])
    tok = next((t["token_id"] for t in toks if t.get("outcome") == "Yes"), None) or (toks[0]["token_id"] if toks else None)
    if not tok:
        return None
    bs = book_stats(tok, max_spread)
    if not bs:
        return None
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    ph = get(f"{CLOB}/prices-history", {"market": tok, "interval": "max", "fidelity": 60})
    pts = ph.get("history", []) if isinstance(ph, dict) else ph
    cutoff = now - int(lookback_days * 86400)
    pts = [x for x in pts if x.get("t", 0) >= cutoff]
    if len(pts) < 30:
        return None

    per_side = capital / 2
    qualifies = per_side >= min_size
    share = (per_side / (bs["depth"] + per_side)) if qualifies else 0.0
    quote_half = max(0.001, (bs["spread_c"] / 2) / 100)
    slug = m.get("market_slug", "")
    try:
        g = get(GAMMA, {"slug": slug}); v24 = float(g[0].get("volume24hr") or 0) if g else 0.0
    except Exception:
        v24 = 0.0
    flow_you = max(1.0, (v24 / fill_size if v24 else 50) * (per_side / (bs["depth"] + per_side)))

    pts_sorted = sorted(pts, key=lambda x: x["t"])
    win_s = int(window_days * 86400); step_s = int(step_days * 86400)
    t0, tN = pts_sorted[0]["t"], pts_sorted[-1]["t"]
    rng = random.Random(7)
    win_meds, start = [], t0
    while start + win_s <= tN:
        seg = [x["p"] for x in pts_sorted if start <= x["t"] <= start + win_s]
        if len(seg) >= 5:
            nets = [run_window(seg, window_days, pool, share, capital, quote_half, flow_you, fill_size, rng)
                    for _ in range(paths_per_window)]
            nets = [x for x in nets if x is not None]
            if nets:
                win_meds.append(statistics.median(nets))
        start += step_s
    if not win_meds:
        return None
    pos = sum(1 for x in win_meds if x > 0) / len(win_meds)
    return {"question": m.get("question", ""), "slug": slug, "pool": pool, "qualifies": qualifies,
            "min_size": min_size, "depth": bs["depth"], "share": share, "windows": len(win_meds),
            "pos_frac": pos, "median": statistics.median(win_meds),
            "best": max(win_meds), "worst": min(win_meds)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Rolling-window robustness for paper LP")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--capital", type=float, default=400.0)
    ap.add_argument("--window-days", type=float, default=7.0)
    ap.add_argument("--step-days", type=float, default=2.0)
    ap.add_argument("--lookback-days", type=float, default=45.0)
    ap.add_argument("--fill-size", type=float, default=20.0)
    ap.add_argument("--paths-per-window", type=int, default=60)
    args = ap.parse_args()

    m = find_reward_market(args.slug)
    if not m:
        print(f"reward market not found: {args.slug}", file=sys.stderr); return 1
    r = compute_robustness(m, args.capital, args.window_days, args.step_days,
                           args.lookback_days, args.fill_size, args.paths_per_window)
    if not r:
        print("could not compute (no book / insufficient history)", file=sys.stderr); return 1
    per_side = args.capital / 2
    print(f"\nLP robustness — {r['question'][:55]!r}")
    print(f"  ${args.capital:.0f} (${per_side:.0f}/side, min ${r['min_size']:.0f} → {'QUALIFIES' if r['qualifies'] else 'NO REWARD'}), "
          f"pool=${r['pool']:.0f}/d, depth=${r['depth']:,.0f}, share={r['share']*100:.2f}%")
    print(f"  windows tested: {r['windows']} (each {args.window_days:.0f}d) over {args.lookback_days:.0f}d history\n")
    print(f"  windows NET-POSITIVE:   {r['pos_frac']*100:5.1f}%   <- the signal")
    print(f"  median window net:      ${r['median']:+8.2f}")
    print(f"  best / worst window:    ${r['best']:+8.2f} / ${r['worst']:+8.2f}")
    verdict = ("ROBUST" if r['pos_frac'] >= 0.75 else "MARGINAL (~coin-flip)" if r['pos_frac'] >= 0.45 else "NOT ROBUST")
    print(f"\n  → {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
