#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: PnL decomposition (polybot's method, stolen) — split a wallet's realized PnL into DIRECTIONAL ALPHA (settle - mid_at_trade) vs EXECUTION EDGE (mid_at_trade - price). Independently tests the central claim about the "$1M coinman2" wallet: is the edge being RIGHT, or executing WELL? Public data only, read-only.
# @jarvis-why: polybot claims "PnL comes from execution, not direction." This reproduces that lens on the actual wallet so we can confirm or challenge it ourselves rather than trust their writeup.
# @jarvis-warning: PAPER / ANALYSIS. mid_at_trade is approximated from CLOB prices-history (nearest point to the trade timestamp) — not the true book mid at the millisecond of the fill, so execution-edge is approximate. Only RESOLVED markets are decomposed (open positions have no settle). Coverage (resolved+priced trades / total) is reported — read the split, weighted by coverage.
# @jarvis-verify: python3 ~/code/polymarket-bot/pnl_decompose.py
"""
Decompose a Polymarket wallet's realized PnL into directional vs execution edge.

PnL(trade)        = sign * (settle - price) * size          (sign: +1 BUY, -1 SELL)
directional_alpha = sign * (settle - mid_at_trade) * size   (edge vs the market's view)
execution_edge    = sign * (mid_at_trade - price) * size    (edge from the fill itself)
(alpha + execution == PnL by construction)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from collections import defaultdict

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
DATA = "https://data-api.polymarket.com/trades"
GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB = "https://clob.polymarket.com"
COINMAN2 = "0x55be7aa03ecfbe37aa5460db791205f7ac9ddca3"


def get(url, params=None, t=20):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def fetch_trades(wallet, want):
    out, off = [], 0
    while len(out) < want:
        try:
            b = get(DATA, {"user": wallet, "limit": "500", "offset": str(off)})
        except Exception:
            break
        if not b:
            break
        out += b; off += len(b)
        if len(b) < 500:
            break
    return out[:want]


def resolve_market(slug):
    """Return winner_index (0/1) for a resolved market, else None."""
    for params in ({"slug": slug, "closed": "true"}, {"slug": slug, "closed": "true", "archived": "true"}):
        try:
            r = get(GAMMA, params)
        except Exception:
            r = []
        if r:
            op = r[0].get("outcomePrices")
            if isinstance(op, str):
                op = json.loads(op)
            if op and r[0].get("closed"):
                vals = [float(x) for x in op]
                if max(vals) > 0.99:        # resolved to a winner
                    return vals.index(max(vals))
    return None


def price_series(token):
    try:
        ph = get(f"{CLOB}/prices-history", {"market": token, "interval": "max", "fidelity": 60})
        pts = ph.get("history", []) if isinstance(ph, dict) else ph
        return sorted([(int(x["t"]), float(x["p"])) for x in pts], key=lambda z: z[0])
    except Exception:
        return []


def nearest_price(series, ts):
    if not series:
        return None
    best, bd = None, 1e18
    for t, p in series:
        d = abs(t - ts)
        if d < bd:
            best, bd = p, d
    return best if bd < 6 * 3600 else None    # within 6h or skip


def main() -> int:
    ap = argparse.ArgumentParser(description="Decompose a wallet's PnL: directional alpha vs execution edge")
    ap.add_argument("--wallet", default=COINMAN2)
    ap.add_argument("--limit", type=int, default=1500, help="trades to pull")
    ap.add_argument("--max-markets", type=int, default=50, help="cap unique markets to resolve")
    args = ap.parse_args()

    print(f"Fetching trades for {args.wallet[:10]}…", file=sys.stderr)
    trades = fetch_trades(args.wallet, args.limit)
    if not trades:
        print("no trades", file=sys.stderr); return 1

    by_market = defaultdict(list)
    for t in trades:
        by_market[(t.get("slug"), t.get("asset"))].append(t)
    markets = sorted(by_market.items(), key=lambda kv: -len(kv[1]))[:args.max_markets]
    print(f"  {len(trades)} trades, {len(by_market)} unique markets; resolving top {len(markets)}…", file=sys.stderr)

    total_pnl = total_alpha = total_exec = 0.0
    used = skipped_open = skipped_nomid = 0
    # cache market resolution + a representative token series per slug
    for (slug, asset), tlist in markets:
        winner = resolve_market(slug)
        if winner is None:
            skipped_open += len(tlist); continue
        series = price_series(asset)            # series for THIS outcome's token
        for tr in tlist:
            try:
                price = float(tr["price"]); size = float(tr["size"]); ts = int(tr["timestamp"])
                oi = int(tr.get("outcomeIndex", 0)); side = (tr.get("side") or "BUY").upper()
            except Exception:
                continue
            mid = nearest_price(series, ts)
            if mid is None:
                skipped_nomid += 1; continue
            settle = 1.0 if oi == winner else 0.0
            sign = 1.0 if side == "BUY" else -1.0
            pnl = sign * (settle - price) * size
            alpha = sign * (settle - mid) * size
            execu = sign * (mid - price) * size
            total_pnl += pnl; total_alpha += alpha; total_exec += execu
            used += 1

    print(f"\nPnL decomposition — wallet {args.wallet[:12]}…  (coinman2)" if args.wallet == COINMAN2
          else f"\nPnL decomposition — wallet {args.wallet[:12]}…")
    cov = used / max(1, len(trades))
    print(f"  trades decomposed: {used} of {len(trades)} pulled  (coverage {cov*100:.0f}%; "
          f"skipped {skipped_open} open, {skipped_nomid} no-mid)")
    if used == 0:
        print("  no resolved+priced trades to decompose."); return 0
    print(f"\n  Realized PnL (this sample):  ${total_pnl:+,.2f}")
    if abs(total_pnl) > 1e-6:
        print(f"  ├─ Directional alpha:        ${total_alpha:+,.2f}  ({total_alpha/total_pnl*100:+.0f}% of PnL)")
        print(f"  └─ Execution edge:           ${total_exec:+,.2f}  ({total_exec/total_pnl*100:+.0f}% of PnL)")
    dom = "EXECUTION" if abs(total_exec) > abs(total_alpha) else "DIRECTION"
    print(f"\n  → Edge is dominated by {dom}." +
          ("  (matches polybot's 'execution not direction' claim)" if dom == "EXECUTION"
           else "  (CONTRADICTS polybot's 'execution not direction' claim)"))
    print("\n  NB: mid_at_trade ~ nearest prices-history point (not true ms book mid); execution-edge approximate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
