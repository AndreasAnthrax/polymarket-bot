#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper latency-arb logger — tests the ONE Polymarket lane we hadn't: Binance→Polymarket lag on short-duration crypto up/down contracts (the strategy the "$1M coinman2" article describes). Samples Binance spot (the fast truth) and the live Polymarket 5/15-min BTC/ETH up/down contracts side-by-side, then measures: does Polymarket follow Binance, how big is the move, and HOW FAST (the lag) — i.e. is there time for US to act. NO orders, NO wallet.
# @jarvis-why: We dismissed the churny 5-min crypto markets as LP traps; for latency arb they're the prize. This is the honest paper test of whether the lag-edge is real AND capturable at our (retail, polling) latency before risking anything.
# @jarvis-warning: PAPER / MEASUREMENT. Binance.com is geo-blocked in the US (HTTP 451) so we use data-api.binance.vision (Binance's own market-data mirror). Sampling is ~1s (REST) — fine to MEASURE a ~2.7s lag, but our real reaction latency (poll + execute) is itself ~1-3s, which is exactly the question. Edge measured here ignores the bid-ask you'd pay to take; it flags whether the move EXISTS and whether it's faster than us.
# @jarvis-verify: python3 ~/code/polymarket-bot/latency_logger.py --seconds 120
"""
Binance vs Polymarket latency-arb paper logger.

Loop (~1s): record Binance spot (BTC/ETH) + the live PM up/down contract's "Up"
midprice. After the run, analyze: when Binance moves > threshold over a lookback,
does the PM Up-price move the same way in the next few seconds, by how much, and
after what delay? Outputs whether the lag-edge exists and whether it is capturable
at our sampling/reaction latency.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
BINANCE = "https://data-api.binance.vision/api/v3/ticker/price"   # US-accessible Binance market data
GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB = "https://clob.polymarket.com"


def get(url, params=None, t=5):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def binance_px(symbol):
    try:
        return float(get(BINANCE, {"symbol": symbol})["price"])
    except Exception:
        return None


def pm_up_mid(token):
    """Midprice of the 'Up' token from the CLOB book; also return spread."""
    try:
        b = get(f"{CLOB}/book", {"token_id": token})
    except Exception:
        return None, None
    bids = [float(o["price"]) for o in b.get("bids", []) if o.get("price")]
    asks = [float(o["price"]) for o in b.get("asks", []) if o.get("price")]
    if not bids or not asks:
        return None, None
    bb, ba = max(bids), min(asks)
    return (bb + ba) / 2, (ba - bb)


def find_live_contracts():
    """Per asset, the accepting-orders up/down contract with a real book, nearest end."""
    ms = get(GAMMA, {"active": "true", "closed": "false", "order": "startDate",
                     "ascending": "false", "limit": "150"})
    out = {}
    for m in ms:
        q = (m.get("question") or "").lower()
        if "up or down" not in q:
            continue
        asset = "BTC" if ("bitcoin" in q or "btc" in q) else "ETH" if ("ethereum" in q or "eth" in q) else None
        if not asset or not m.get("acceptingOrders"):
            continue
        try:
            bb = float(m.get("bestBid") or 0); ba = float(m.get("bestAsk") or 1)
        except Exception:
            continue
        if not (0 < bb and ba < 1):       # needs a real two-sided book
            continue
        toks = m.get("clobTokenIds"); outs = m.get("outcomes")
        if isinstance(toks, str): toks = json.loads(toks)
        if isinstance(outs, str): outs = json.loads(outs)
        up_i = next((i for i, o in enumerate(outs) if str(o).lower() in ("up", "yes")), 0)
        end = m.get("endDate", "")
        if asset not in out or end < out[asset]["end"]:
            out[asset] = {"asset": asset, "question": m.get("question"), "up_token": toks[up_i], "end": end}
    return list(out.values())


def main() -> int:
    ap = argparse.ArgumentParser(description="Binance vs Polymarket latency-arb paper logger")
    ap.add_argument("--seconds", type=int, default=180, help="run duration")
    ap.add_argument("--interval", type=float, default=1.0, help="sample interval (s)")
    ap.add_argument("--lookback", type=int, default=8, help="samples to compute Binance move over")
    ap.add_argument("--move-bps", type=float, default=6.0, help="Binance move (bps) over lookback to count as a signal")
    args = ap.parse_args()

    sym = {"BTC": "BTCUSDT", "ETH": "ETHUSDT"}
    contracts = find_live_contracts()
    if not contracts:
        print("no live up/down crypto contracts with a book right now", file=sys.stderr); return 1
    print(f"Tracking {len(contracts)} live contract(s):", file=sys.stderr)
    for c in contracts:
        print(f"  {c['asset']}: {c['question'][:50]!r} (ends {c['end']})", file=sys.stderr)
    print(f"Sampling every {args.interval}s for {args.seconds}s…\n", file=sys.stderr)

    series = {c["asset"]: [] for c in contracts}   # list of (t, binance_px, pm_up_mid, spread)
    # Wall-clock bounded: stop at start+seconds regardless of per-call latency
    # (HTTP time adds to each tick, so a fixed tick-count would overrun).
    end_at = time.time() + args.seconds
    while time.time() < end_at:
        loop_start = time.time()
        for c in contracts:
            bpx = binance_px(sym[c["asset"]])
            mid, spr = pm_up_mid(c["up_token"])
            if bpx is not None and mid is not None:
                series[c["asset"]].append((loop_start, bpx, mid, spr))
        time.sleep(max(0.0, args.interval - (time.time() - loop_start)))

    # ── analysis ──────────────────────────────────────────────────────────────
    print(f"\n=== latency-arb measurement ({datetime.now(timezone.utc).strftime('%H:%M UTC')}) ===")
    HORIZONS = [2, 4, 8]   # seconds ahead to check PM response
    any_edge = False
    for asset, s in series.items():
        if len(s) < args.lookback + max(HORIZONS) + 2:
            print(f"\n{asset}: too few samples ({len(s)})"); continue
        L = args.lookback
        signals = 0; aligned = {h: 0 for h in HORIZONS}; resp = {h: [] for h in HORIZONS}
        avg_spread = sum(x[3] for x in s if x[3] is not None) / max(1, sum(1 for x in s if x[3] is not None))
        for i in range(L, len(s)):
            t0, b0, pm0, _ = s[i]
            bprev = s[i - L][1]
            r = (b0 - bprev) / bprev * 1e4   # bps over lookback
            if abs(r) < args.move_bps:
                continue
            signals += 1
            for h in HORIZONS:
                j = i + int(h / args.interval)
                if j < len(s):
                    dpm = s[j][2] - pm0          # PM Up move over next h sec
                    resp[h].append(dpm if r > 0 else -dpm)   # align to Binance direction
                    if (dpm > 0) == (r > 0) and abs(dpm) > 1e-9:
                        aligned[h] += 1
        print(f"\n{asset}: {len(s)} samples, {signals} Binance moves >= {args.move_bps:.0f}bps/{L*args.interval:.0f}s"
              f"   (PM spread avg {avg_spread*100:.2f}c)")
        if signals:
            for h in HORIZONS:
                n = len(resp[h])
                if n:
                    mean_move = sum(resp[h]) / n * 100   # cents, aligned to Binance dir
                    pct = aligned[h] / n * 100
                    edge = mean_move - avg_spread * 100   # net of paying the spread to take
                    print(f"   +{h}s after a move: PM followed {pct:4.0f}% of the time, "
                          f"avg aligned move {mean_move:+.2f}c, net-of-spread {edge:+.2f}c")
                    if pct >= 60 and edge > 0:
                        any_edge = True
    print("\n" + "-"*64)
    if any_edge:
        print("SIGNAL: Polymarket measurably follows Binance with a capturable gap at this resolution.")
        print("BUT remember: our sample+execute latency is ~1-3s. If the lag is <our reaction time,")
        print("the fast bots eat it first. Next: tighten sampling and measure OUR true reaction latency.")
    else:
        print("NO capturable edge detected this run: PM didn't reliably follow Binance beyond the spread,")
        print("OR the window was quiet. Re-run during a volatile window; one short run is not conclusive.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
