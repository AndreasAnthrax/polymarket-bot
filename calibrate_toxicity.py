#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Calibrate ADVERSE SELECTION (toxicity) from real public Polymarket trades via markout analysis — the data-grounded input crypto_mm_sim/lp_sim previously ASSUMED. Measures how often, and how far, the price moves in the taker's direction AFTER a trade. High post-trade markout = informed flow = toxic for the maker on the other side. Replaces our guessed toxicity with a measured number.
# @jarvis-why: polybot's calibrate_maker_fill_model.py calibrates FILL probability (from their own order history we don't have) but NOT adverse selection — the exact gap that makes their "maker 8x" counterfactual optimistic. Markout from public trades closes it with no private data.
# @jarvis-warning: PAPER / MEASUREMENT. Markout uses trade-print prices (not full book mid) as the level proxy; toxicity = fraction of trades with adverse post-trade markout. It's a lower-bound-ish estimate (real adverse selection includes quote fades we can't see). Public data only.
# @jarvis-verify: python3 ~/code/polymarket-bot/calibrate_toxicity.py
"""
Markout-based toxicity calibration for Polymarket markets.

For a market's recent trades (data-api /trades), normalize every print to an
implied YES/Up price + a direction (bought-Up = +1, bought-Down = -1), then for
each trade measure markout = direction * (level_later - level_now) at several
horizons. Outputs: % of trades with adverse markout (= toxicity) and the average
adverse move — feed the toxicity into crypto_mm_sim / lp_sim.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
GAMMA = "https://gamma-api.polymarket.com/markets"
DATA = "https://data-api.polymarket.com/trades"


def get(url, params=None, t=20):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def pick_market(prefer_substr):
    # 2026-08-21: was limit=150 in one call, silently truncated to 100 by gamma. This only
    # needs to FIND one matching market, so the impact is a narrower candidate pool rather than
    # lost data — but the bug is identical, so it uses the same pager.
    import brier_loop as _B
    ms = _B.get_paged(GAMMA, {"active": "true", "closed": "false", "order": "volume24hr",
                              "ascending": "false"}, want=150)
    cands = []
    for m in ms:
        q = (m.get("question") or "").lower()
        if prefer_substr and not all(s in q for s in prefer_substr):
            continue
        cands.append(m)
    pool = cands or ms
    # pick the one with most trades in a quick probe
    best, bestn = None, -1
    for m in pool[:12]:
        cid = m.get("conditionId")
        try:
            n = len(get(DATA, {"market": cid, "limit": "100"}))
        except Exception:
            n = 0
        if n > bestn:
            best, bestn = m, n
    return best


def fetch_trades(cid, want=600):
    out, off = [], 0
    while len(out) < want:
        try:
            b = get(DATA, {"market": cid, "limit": "500", "offset": str(off)})
        except Exception:
            break
        if not b:
            break
        out += b
        off += len(b)
        if len(b) < 500:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Markout-based toxicity calibration")
    ap.add_argument("--condition-id", default=None, help="market conditionId (default: auto-pick busiest crypto up/down)")
    ap.add_argument("--prefer", default="up or down", help="substring(s) to prefer when auto-picking (space-sep)")
    ap.add_argument("--adverse-c", type=float, default=0.5, help="markout (cents) beyond which a fill counts as toxic")
    args = ap.parse_args()

    if args.condition_id:
        cid = args.condition_id; q = "(given market)"
    else:
        m = pick_market(args.prefer.split())
        if not m:
            print("no market found", file=sys.stderr); return 1
        cid = m.get("conditionId"); q = m.get("question")
    trades = fetch_trades(cid)
    if len(trades) < 30:
        print(f"too few trades ({len(trades)}) on {q!r}", file=sys.stderr); return 1

    # normalize to (timestamp, up_level, direction)
    pts = []
    for t in trades:
        try:
            ts = int(t["timestamp"]); pr = float(t["price"]); oi = int(t.get("outcomeIndex", 0))
            side = (t.get("side") or "BUY").upper()
        except Exception:
            continue
        up = pr if oi == 0 else (1 - pr)          # implied Up/Yes level of this print
        # direction of pressure on Up: BUY Yes = +1, BUY No = -1 (SELL flips)
        d = (1 if oi == 0 else -1) * (1 if side == "BUY" else -1)
        pts.append((ts, up, d))
    pts.sort(key=lambda x: x[0])
    n = len(pts)

    # markout at horizons (in TRADES ahead and in SECONDS)
    horizons_trades = [1, 3, 10]
    res = {h: {"adv": 0, "moves": []} for h in horizons_trades}
    for i in range(n):
        ts, up, d = pts[i]
        for h in horizons_trades:
            j = i + h
            if j < n:
                mk = d * (pts[j][1] - up)         # +ve = price moved in taker's direction = adverse for maker
                res[h]["moves"].append(mk)
                if mk * 100 > args.adverse_c:
                    res[h]["adv"] += 1

    print(f"\nToxicity calibration (markout) — {q[:55]!r}")
    print(f"  trades analyzed: {n}  |  adverse threshold: {args.adverse_c}c\n")
    tox_est = None
    for h in horizons_trades:
        mv = res[h]["moves"]
        if not mv:
            continue
        m = len(mv)
        adv_frac = res[h]["adv"] / m
        mean_mk = statistics.mean(mv) * 100          # cents, signed (taker direction)
        mean_adv = statistics.mean([x*100 for x in mv if x*100 > args.adverse_c]) if any(x*100>args.adverse_c for x in mv) else 0
        print(f"  +{h:>2} trades: adverse(>{args.adverse_c}c) {adv_frac*100:5.1f}%   "
              f"mean markout {mean_mk:+.2f}c   mean adverse move {mean_adv:+.2f}c")
        if h == 3:
            tox_est = adv_frac
    print("\n  ──> data-grounded TOXICITY (adverse-fill fraction @ +3 trades): "
          f"{tox_est*100:.0f}%" if tox_est is not None else "  (insufficient)")
    print(f"  Plug into:  crypto_mm_sim.py --toxicity {tox_est:.2f}   /   lp_sim.py --toxicity {tox_est:.2f}"
          if tox_est is not None else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
