#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Calibrate lp_sim.py with REAL per-market data and rank reward markets by risk-adjusted LP net. Pulls live reward pool, book depth, actual top-of-book spread, realized volatility, and trade flow for each candidate, then Monte-Carlos the LP P&L. Answers: is there a slow, deep-book reward market that actually nets positive after adverse selection?
# @jarvis-why: lp_sim.py with hand-picked params shows the tension; this grounds it in live data so the verdict is real, not illustrative.
# @jarvis-warning: toxicity (informed-flow fraction) cannot be measured from public data — it's assumed (default 0.35) and is the biggest uncertainty. Volatility & flow are estimated from recent history/volume and are noisy. Treat the RANKING as the signal, not the absolute APR.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_calibrate.py --top 6
"""
Calibrated liquidity-provision screener.

Per candidate reward market it fetches:
  - reward pool ($/day), max_spread, min_size   (CLOB /sampling-markets)
  - book depth within max_spread + real spread   (CLOB /book)
  - realized daily volatility                     (CLOB /prices-history, 7d)
  - 24h volume -> trade flow estimate             (Gamma /markets by slug)
then runs lp_sim.simulate_path with those real inputs and reports the
risk-adjusted net (median, % profitable) for a given LP position.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import statistics
import sys
import urllib.parse
import urllib.request

import lp_sim  # reuse the Monte-Carlo engine

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
CLOB = "https://clob.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com/markets"


def get(url, params=None, t=25):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def drate(m):
    return sum(float(x.get("rewards_daily_rate") or 0) for x in (m.get("rewards") or {}).get("rates") or [])


def churny(q):
    q = (q or "").lower()
    return any(t in q for t in ("up or down", "up/down", "on may", "on jun", "closes above",
                                "closes below", "o/u", "spread:", "opens up"))


def book_stats(token, max_spread_c):
    b = get(f"{CLOB}/book", {"token_id": token})
    bids = [(float(o["price"]), float(o["size"])) for o in b.get("bids", []) if o.get("price")]
    asks = [(float(o["price"]), float(o["size"])) for o in b.get("asks", []) if o.get("price")]
    if not bids or not asks:
        return None
    bb = max(p for p, _ in bids); ba = min(p for p, _ in asks); mid = (bb + ba) / 2
    band = max_spread_c / 100
    depth = sum(p * s for p, s in bids if mid - p <= band) + sum(p * s for p, s in asks if p - mid <= band)
    return {"mid": mid, "spread_c": (ba - bb) * 100, "depth": depth}


def realized_vol(token, now):
    ph = get(f"{CLOB}/prices-history", {"market": token, "startTs": now - 7 * 86400, "endTs": now, "fidelity": 60})
    pts = [x["p"] for x in (ph.get("history", []) if isinstance(ph, dict) else ph)]
    if len(pts) < 3:
        return None
    rets = [pts[i + 1] - pts[i] for i in range(len(pts) - 1)]
    return statistics.pstdev(rets) * math.sqrt(24)   # hourly -> daily


def vol24(slug):
    try:
        g = get(GAMMA, {"slug": slug})
        if g:
            return float(g[0].get("volume24hr") or 0)
    except Exception:
        pass
    return 0.0


def main() -> int:
    ap = argparse.ArgumentParser(description="Calibrate LP sim on real reward-market data")
    ap.add_argument("--capital", type=float, default=500.0)
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--toxicity", type=float, default=0.35, help="ASSUMED informed-flow fraction (biggest unknown)")
    ap.add_argument("--fill-size", type=float, default=50.0)
    ap.add_argument("--min-rate", type=float, default=100.0, help="min pool $/day to consider")
    ap.add_argument("--top", type=int, default=6, help="markets to calibrate")
    ap.add_argument("--paths", type=int, default=2000)
    args = ap.parse_args()

    print("Pulling reward-eligible markets…", file=sys.stderr)
    allm, cur = [], ""
    for _ in range(5):
        r = get(f"{CLOB}/sampling-markets", {"next_cursor": cur} if cur else None)
        allm += r.get("data", []); cur = r.get("next_cursor")
        if not cur or cur == "LTE=":
            break
    elig = [m for m in allm if m.get("active") and not m.get("closed") and m.get("accepting_orders")
            and drate(m) >= args.min_rate and not churny(m.get("question"))]
    elig.sort(key=drate, reverse=True)
    print(f"  {len(elig)} non-churny markets >= ${args.min_rate:.0f}/day; calibrating top {args.top}…\n", file=sys.stderr)

    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    rng_seed = 7
    rows = []
    for m in elig[:args.top]:
        rw = m.get("rewards") or {}
        tok = next((t["token_id"] for t in (m.get("tokens") or []) if t.get("token_id")), None)
        if not tok:
            continue
        try:
            bs = book_stats(tok, float(rw.get("max_spread", 3)))
            vol = realized_vol(tok, now)
        except Exception as e:
            print(f"  skip {m.get('question')[:40]!r}: {e}", file=sys.stderr); continue
        if not bs or vol is None:
            continue
        v24 = vol24(m.get("market_slug", ""))
        pool = drate(m)
        depth = max(bs["depth"], 1.0)
        my_size = args.capital / 2
        share = my_size / (depth + my_size)
        # flow against YOU ≈ daily trades × your share of book. quote at half the real spread (min 0.1c).
        daily_trades = (v24 / args.fill_size) if v24 > 0 else 50
        flow_you = max(1.0, daily_trades * share)
        quote_half = max(0.1, bs["spread_c"] / 2)

        import random
        rng = random.Random(rng_seed)
        nets, rwds, tps = [], [], []
        for _ in range(args.paths):
            net, rw_inc, tp = lp_sim.simulate_path(
                pool, quote_half, depth, args.capital, vol, args.days,
                288, args.toxicity, bs["mid"], flow_you, args.fill_size, rng)
            nets.append(net); rwds.append(rw_inc); tps.append(tp)
        med = statistics.median(nets); pos = sum(1 for x in nets if x > 0) / len(nets)
        rows.append({"q": str(m.get("question"))[:42], "pool": pool, "vol": vol, "depth": depth,
                     "share": share, "flow": flow_you, "rwd": statistics.mean(rwds),
                     "med_net": med, "pos": pos, "p5": sorted(nets)[int(0.05*len(nets))]})

    rows.sort(key=lambda r: r["med_net"], reverse=True)
    print(f"Calibrated LP screen — ${args.capital:.0f} for {args.days:.0f}d, toxicity={args.toxicity:.0%} (assumed)\n")
    hdr = f"{'med net':>8} {'%win':>5} {'5pct':>8} | {'pool/d':>7} {'vol/d':>6} {'depth$':>9} {'share':>6} {'rwd$':>7}  market"
    print(hdr); print("-"*len(hdr))
    for r in rows:
        print(f"{r['med_net']:>+8.0f} {r['pos']*100:>4.0f}% {r['p5']:>+8.0f} | "
              f"{r['pool']:>7.0f} {r['vol']*100:>5.1f}c {r['depth']:>9,.0f} {r['share']*100:>5.2f}% {r['rwd']:>7.1f}  {r['q']!r}")
    print("\nmed net = median $ P&L over the window (the typical outcome). %win = paths profitable.")
    print("Read the MEDIAN + %win, not means — LP payoffs are skewed. toxicity is assumed; treat as ranking.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
