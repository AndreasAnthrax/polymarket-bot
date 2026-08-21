#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: First-pass screen of Polymarket liquidity-reward markets — rank by ESTIMATED yield (daily reward pool ÷ competing qualifying depth), not just pool size. A different lane than the arb optimizer: you get PAID to quote, no directional thesis required (but you carry inventory/adverse-selection risk).
# @jarvis-why: optimizer.py proved mutex arb has no edge (best −4%/$1, zero positive clusters). Liquidity rewards are a separate, capturable yield Polymarket pays market makers. This screens where that yield is highest.
# @jarvis-warning: PROTOTYPE / SCREEN ONLY. The yield estimate ignores inventory & adverse-selection risk — the reward compensates for the risk of being filled and holding a position that can move against you. High-churn markets (5-min crypto, daily Up/Down) carry heavy inventory risk; slow binary news markets carry jump risk. Never treat the estimated yield as guaranteed.
# @jarvis-verify: python3 ~/code/polymarket-bot/reward_scan.py --top 10
"""
Polymarket liquidity-reward screener.

Data sources (public, read-only):
  - CLOB  GET /sampling-markets        → reward-eligible markets + rewards{rates[daily_rate], min_size, max_spread}
  - CLOB  GET /book?token_id=<id>      → order book depth (to estimate competing qualifying liquidity)

How rewards work (Polymarket LP program), simplified:
  Each eligible market has a daily USDC pool (`rewards_daily_rate`). You earn a
  share of it proportional to your two-sided quoting size posted within
  `max_spread` cents of the midpoint, size >= `min_size`. So your daily reward
  ≈ pool * yourSize / (existingQualifyingSize + yourSize). For a position of C
  dollars (split both sides), daily yield ≈ pool / (qualifyingDepth + C).

What this prints:
  Top markets by estimated daily/annual yield for a standard LP position,
  with the competing depth, max_spread, min_size, and a risk flag.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request

CLOB = "https://clob.polymarket.com"
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def _get(url: str, params: dict | None = None, timeout: float = 25):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def daily_rate(m: dict) -> float:
    return sum(float(x.get("rewards_daily_rate") or 0)
               for x in (m.get("rewards") or {}).get("rates") or [])


def fetch_sampling_markets(max_pages: int = 7) -> list:
    out, cur = [], ""
    for _ in range(max_pages):
        d = _get(f"{CLOB}/sampling-markets", {"next_cursor": cur} if cur else None)
        out += d.get("data", [])
        cur = d.get("next_cursor")
        if not cur or cur in ("LTE=",):
            break
    return out


def qualifying_depth(token_id: str, max_spread_cents: float) -> float | None:
    """Sum order size within max_spread of the midpoint, both sides. Proxy for
    the liquidity you'd be splitting the reward pool with. Returns USDC-ish
    notional (price*size summed), or None if the book can't be read."""
    try:
        b = _get(f"{CLOB}/book", {"token_id": token_id})
    except Exception:
        return None
    bids = [(float(o["price"]), float(o["size"])) for o in b.get("bids", []) if o.get("price")]
    asks = [(float(o["price"]), float(o["size"])) for o in b.get("asks", []) if o.get("price")]
    if not bids or not asks:
        return None
    best_bid = max(p for p, _ in bids)
    best_ask = min(p for p, _ in asks)
    mid = (best_bid + best_ask) / 2
    band = max_spread_cents / 100.0
    depth = 0.0
    for p, s in bids:
        if mid - p <= band:
            depth += p * s
    for p, s in asks:
        if p - mid <= band:
            depth += p * s
    return depth


def is_churny(q: str) -> bool:
    q = (q or "").lower()
    return any(t in q for t in ("up or down", "up/down", "on may", "on jun", "closes above",
                                "closes below", "o/u", "spread:"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Polymarket liquidity-reward yield screener")
    ap.add_argument("--position", type=float, default=500.0, help="LP capital to model, USDC (default 500)")
    ap.add_argument("--min-rate", type=float, default=50.0, help="ignore pools below this USDC/day (default 50)")
    ap.add_argument("--probe", type=int, default=30, help="how many top-pool markets to fetch books for (default 30)")
    ap.add_argument("--top", type=int, default=12, help="rows to print (default 12)")
    args = ap.parse_args()

    print("Fetching reward-eligible markets (CLOB /sampling-markets)…", file=sys.stderr)
    elig = [m for m in fetch_sampling_markets()
            if m.get("active") and not m.get("closed") and m.get("accepting_orders")
            and daily_rate(m) >= args.min_rate]
    elig.sort(key=daily_rate, reverse=True)
    print(f"  {len(elig)} markets with pool >= ${args.min_rate:.0f}/day; probing top {args.probe} order books…",
          file=sys.stderr)

    rows = []
    for m in elig[:args.probe]:
        rw = m.get("rewards") or {}
        maxsp = float(rw.get("max_spread") or 3.0)
        toks = m.get("tokens") or []
        tok = next((t.get("token_id") for t in toks if t.get("token_id")), None)
        depth = qualifying_depth(tok, maxsp) if tok else None
        rate = daily_rate(m)
        C = args.position
        if depth is None:
            est_daily = None
        else:
            est_daily = rate * C / (depth + C)   # your share of the pool, in USDC/day
        rows.append({
            "q": str(m.get("question", ""))[:44],
            "rate": rate, "max_spread": maxsp, "min_size": rw.get("min_size"),
            "depth": depth, "est_daily": est_daily,
            "yield_d": (est_daily / C) if est_daily else None,
            "churn": is_churny(m.get("question")),
            "neg": m.get("neg_risk"),
        })

    # rank by estimated daily yield (markets we couldn't price the book for go last)
    rows.sort(key=lambda r: (r["yield_d"] is not None, r["yield_d"] or 0), reverse=True)

    print(f"\nLiquidity-reward screen — modeling a ${args.position:.0f} two-sided LP position")
    print(f"(est. yield = your share of the daily pool ÷ capital; IGNORES inventory/adverse-selection risk)\n")
    hdr = f"{'pool/day':>9}  {'depth$':>9}  {'est$/day':>8}  {'~daily':>7}  {'~APR':>7}  {'spr':>4} {'min':>4}  market"
    print(hdr); print("-" * len(hdr))
    for r in rows[:args.top]:
        if r["yield_d"] is None:
            print(f"{r['rate']:>9.0f}  {'(no book)':>9}  {'—':>8}  {'—':>7}  {'—':>7}  {r['max_spread']:>3.1f}c {str(r['min_size']):>4}  {r['q']!r}")
            continue
        flag = " ⚠churn" if r["churn"] else (" [negRisk]" if r["neg"] else "")
        print(f"{r['rate']:>9.0f}  {r['depth']:>9,.0f}  {r['est_daily']:>8.2f}  "
              f"{r['yield_d']*100:>6.2f}%  {r['yield_d']*365*100:>6.0f}%  {r['max_spread']:>3.1f}c {str(r['min_size']):>4}  {r['q']!r}{flag}")
    print("\nNote: APR is naive (daily×365, no compounding, no risk haircut). Treat as a RANKING, not a promise.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
