#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Test polybot/ent0n29's actual claim — that MAKER market-making on 15-min BTC up/down contracts is profitable (their "8x better than taker, market-neutral" finding) — but WITH the adverse-selection cost their counterfactual repricing omits. Drives the contract's fair value from REAL Binance BTC klines, chops into 15-min windows, and simulates maker quoting + flow fills (informed vs uninformed) + inventory unwind across many windows. NO orders.
# @jarvis-why: polybot's research reprices a wallet's trades AS IF filled at bid (maker), assuming the fills materialize and ignoring that on a 15-min BTC market you get picked off exactly when BTC moves. This models that. The crux: near expiry a tiny BTC move = a big fair-value swing, so the maker's ~0.5c spread competes against ~10c adverse moves on informed fills.
# @jarvis-warning: PAPER / MODEL. Fair value = Phi(ln(p/open)/sigma_remaining), a normal approx; fills are flow-modeled (toxicity = fraction informed); inventory marked to final fair (assumes you can unwind). The toxicity param is the dominant unknown and is ASSUMED — read the sweep, not one number. Reward pool optional (none live overnight; ~$1000/day when active per reward_scan).
# @jarvis-models: --maker-model symmetric (default, original fair±half two-sided; verified) OR polymaker (ports warproxxx/poly-maker's get_order_prices + get_buy_sell_amount: long-only per token, inventory-skewed size, avgPrice ask-clamp = never sell below cost, NO fast-move quote pull). Finding: poly-maker's controls cut per-fill adverse-selection bleed but convert it into a negative-skew inventory/drift mark (it bag-holds longs into resolution); still net-negative on 15-min BTC — corroborates both the desk's "MM toxicity/competition-gated" verdict and the repo author's own "not profitable" claim, now quantified two ways.
# @jarvis-verify: python3 ~/code/polymarket-bot/crypto_mm_sim.py --toxicity 0.6   # add --maker-model polymaker to compare
"""
Maker market-making sim for 15-min BTC up/down contracts, driven by real BTC klines.

Per 15-min window (from real 1-min Binance closes):
  fair_Up(t) = Phi( ln(price_t / open) / (sigma_1m * sqrt(minutes_left)) )
  maker posts bid/ask at fair ± half_spread; flow fills arrive each minute.
    - informed fill (prob=toxicity): taker hits the side fair just moved toward
      → maker captures half_spread but eats the fair move (adverse selection).
    - uninformed fill (prob=1-toxicity): random side → maker captures half_spread.
  inventory accrues, capped; marked to final-minute fair (unwind). reward pool
  share accrues over the window. Aggregate net across all windows.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
KLINES = "https://data-api.binance.vision/api/v3/klines"


def get(url, params=None, t=15):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def fair_up(price, open_px, sig_1m, minutes_left):
    s = sig_1m * math.sqrt(max(minutes_left, 0.5))
    if s <= 0:
        return 1.0 if price > open_px else 0.0
    return norm_cdf(math.log(price / open_px) / s)


def sim_window(prices, sig_1m, half, pool_day, share, capital, toxicity, flow_per_min, fill_size, rng):
    """One 15-min window. prices = ~16 one-min closes. Returns (net, spread_pnl, adverse_pnl, reward)."""
    n = len(prices)
    open_px = prices[0]
    cash = 0.0; inv = 0.0          # inv in Up shares
    spread_pnl = 0.0; adverse_pnl = 0.0
    fair_prev = fair_up(prices[0], open_px, sig_1m, n - 1)
    for i in range(1, n):
        minutes_left = (n - 1 - i)
        fair = fair_up(prices[i], open_px, sig_1m, minutes_left + 0.5)
        dfair = fair - fair_prev
        # one fill opportunity per minute (flow_per_min ~ expected fills/min)
        if rng.random() < min(1.0, flow_per_min):
            q = fill_size / max(min(fair_prev, 1 - fair_prev), 0.02)
            informed = rng.random() < toxicity
            if informed:
                # taker hits the side fair moved toward; maker takes the other side
                if dfair >= 0 and inv * fair_prev > -capital:   # fair up → taker buys Up → maker SELLS Up at ask
                    cash += q * (fair_prev + half); inv -= q
                    spread_pnl += q * half; adverse_pnl += -q * dfair   # short into a rise
                elif dfair < 0 and inv * fair_prev < capital:    # fair down → taker sells Up → maker BUYS Up at bid
                    cash -= q * (fair_prev - half); inv += q
                    spread_pnl += q * half; adverse_pnl += q * dfair
            else:
                # uninformed: random side, capture spread, fair move is symmetric noise
                if rng.random() < 0.5 and inv * fair_prev < capital:
                    cash -= q * (fair_prev - half); inv += q
                else:
                    if inv * fair_prev > -capital:
                        cash += q * (fair_prev + half); inv -= q
                spread_pnl += q * half
        fair_prev = fair
    # unwind residual inventory at final fair (market-neutral exit)
    net = cash + inv * fair_prev
    reward = pool_day * (n / 1440.0) * share
    return net + reward, spread_pnl, adverse_pnl, reward


def sim_window_polymaker(prices, sig_1m, half, pool_day, share, capital, toxicity, flow_per_min, fill_size, rng):
    """
    One 15-min window under poly-maker's (warproxxx/poly-maker) actual maker logic, ported from
    poly_data/trading_utils.py: get_order_prices + get_buy_sell_amount.

    Faithful properties of that bot reproduced here:
      * LONG-ONLY per token — it only ever sells inventory it bought (sell_amount=min(pos,trade)
        and 0 while pos<trade). No naked shorts; the opposite token handles the other direction.
      * INVENTORY-SKEWED SIZE — buy up to (max-pos) under the cap; at the cap, work the position
        down and only keep buying while total exposure < 2x max (hard backstop).
      * avgPrice ASK CLAMP — never post an ask below average cost (`ask <= avgPrice → ask=avgPrice`).
      * NO fast-move quote pull — quotes track the book, nothing pulls them when fair sprints.

    The clamp is the trap: on toxic/informed flow that pushes fair below your cost, the bot refuses
    to sell at a loss, so it BAG-HOLDS the inventory to terminal mark. This sim keeps the toxicity /
    adverse-selection mechanism (which poly-maker lacks) so the decomposition exposes that cost.

    `half` is treated as the realized post-penny-in edge (we have no live book with sizes here, so
    the join-inside-vs-sit-at-best choice collapses into the effective captured half-spread).
    """
    n = len(prices)
    open_px = prices[0]
    cash = 0.0; inv = 0.0; avg_cost = 0.0     # inv in Up shares (>=0, long-only); avg_cost = VWAP of holdings
    spread_pnl = 0.0; adverse_pnl = 0.0
    trade_shares = fill_size / 0.5            # notional → shares at a ~0.5 reference price
    max_shares   = capital / 0.5              # inventory cap in shares, comparable to the symmetric path
    fair_prev = fair_up(prices[0], open_px, sig_1m, n - 1)
    for i in range(1, n):
        minutes_left = (n - 1 - i)
        fair = fair_up(prices[i], open_px, sig_1m, minutes_left + 0.5)
        dfair = fair - fair_prev
        if rng.random() < min(1.0, flow_per_min):
            # ── poly-maker size skew (get_buy_sell_amount) ──
            if inv < max_shares:
                buy_q  = min(trade_shares, max_shares - inv)
                sell_q = min(inv, trade_shares) if inv >= trade_shares else 0.0
            else:
                sell_q = min(inv, trade_shares)
                buy_q  = trade_shares if inv < max_shares * 2 else 0.0
            # ── poly-maker prices: fair ± half, with the avgPrice clamp on the ask ──
            # A taker who BUYS lifts the maker's ask (maker SELLS at eff_ask); a taker who SELLS
            # hits the maker's bid (maker BUYS at eff_bid). The avgPrice clamp raises the ask to
            # avg_cost when underwater — an uncompetitive ask that simply stops getting hit, so the
            # maker keeps the (now toxic) inventory. clamp_binds captures exactly that condition.
            eff_bid = fair_prev - half
            eff_ask = fair_prev + half
            clamp_binds = inv > 0 and avg_cost > 0 and eff_ask < avg_cost
            if clamp_binds:
                eff_ask = avg_cost            # refuse to sell below cost basis

            def _buy(q):
                nonlocal inv, cash, avg_cost
                new_inv = inv + q
                avg_cost = (avg_cost * inv + eff_bid * q) / new_inv
                inv = new_inv; cash -= q * eff_bid
            def _sell(q):
                nonlocal inv, cash, avg_cost
                cash += q * eff_ask; inv -= q
                if inv <= 1e-9: inv = 0.0; avg_cost = 0.0

            informed = rng.random() < toxicity
            if informed:
                if dfair >= 0:
                    # fair rose → informed taker lifts the ask; maker sells unless clamp made it uncompetitive
                    if sell_q > 0 and not clamp_binds:
                        spread_pnl += sell_q * half; adverse_pnl += -sell_q * dfair
                        _sell(sell_q)
                else:
                    # fair fell → informed taker hits the bid; maker buys into the fall (adverse)
                    if buy_q > 0:
                        spread_pnl += buy_q * half; adverse_pnl += buy_q * dfair
                        _buy(buy_q)
            else:
                # uninformed: taker picks a random side and crosses to the maker's quote
                if rng.random() < 0.5:
                    # taker sells → maker BUYS at bid
                    if buy_q > 0:
                        spread_pnl += buy_q * half; _buy(buy_q)
                else:
                    # taker buys → maker SELLS at ask, unless the clamp pushed the ask out of the market
                    if sell_q > 0 and not clamp_binds:
                        spread_pnl += sell_q * half; _sell(sell_q)
        fair_prev = fair
    # mark residual long inventory to final fair (poly-maker can't unwind below cost — clamp held it)
    net = cash + inv * fair_prev
    reward = pool_day * (n / 1440.0) * share
    return net + reward, spread_pnl, adverse_pnl, reward


def main() -> int:
    ap = argparse.ArgumentParser(description="Maker MM sim for 15-min BTC up/down (real BTC path)")
    ap.add_argument("--hours", type=float, default=16.0, help="hours of real BTC history to chop into windows")
    ap.add_argument("--quote-tick-c", type=float, default=0.5, help="maker half-spread in cents (bid+1 tick ~0.1-0.5c)")
    ap.add_argument("--capital", type=float, default=200.0, help="inventory cap, USDC")
    ap.add_argument("--toxicity", type=float, default=0.6, help="fraction of fills that are informed (crypto up/down is bot-heavy)")
    ap.add_argument("--flow-per-min", type=float, default=2.0, help="expected fills/min against your quotes")
    ap.add_argument("--fill-size", type=float, default=20.0, help="notional per fill")
    ap.add_argument("--pool", type=float, default=1000.0, help="reward pool $/day (0 = none; ~1000 when active)")
    ap.add_argument("--depth", type=float, default=15000.0, help="competing book depth for reward share")
    ap.add_argument("--paths", type=int, default=40, help="MC fill-timing runs per window")
    ap.add_argument("--maker-model", choices=["symmetric", "polymaker"], default="symmetric",
                    help="symmetric = original fair±half two-sided model (verified). "
                         "polymaker = warproxxx/poly-maker's long-only + inventory-skew + avgPrice-clamp logic.")
    args = ap.parse_args()
    sim = sim_window_polymaker if args.maker_model == "polymaker" else sim_window

    print("Fetching real BTC 1m klines…", file=sys.stderr)
    k = get(KLINES, {"symbol": "BTCUSDT", "interval": "1m", "limit": str(int(args.hours * 60))})
    closes = [float(x[4]) for x in k]
    rets = [math.log(closes[i+1]/closes[i]) for i in range(len(closes)-1)]
    sig_1m = statistics.pstdev(rets)
    half = args.quote_tick_c / 100.0
    per_side = args.capital / 2
    share = per_side / (args.depth + per_side)

    # chop into 15-min windows (16 one-min points each)
    W = 16
    windows = [closes[i:i+W] for i in range(0, len(closes)-W, W)]
    rng = random.Random(7)
    win_nets, sp, ad, rw, net_sum = [], 0.0, 0.0, 0.0, 0.0
    for w in windows:
        nets = []
        for _ in range(args.paths):
            net, s, a, r = sim(w, sig_1m, half, args.pool, share, args.capital,
                               args.toxicity, args.flow_per_min, args.fill_size, rng)
            nets.append(net); sp += s; ad += a; rw += r; net_sum += net
        win_nets.append(statistics.median(nets))
    npaths = len(windows) * args.paths
    # residual = the part of net not captured by spread/adverse/reward accumulators — dominated by
    # terminal inventory mark (directional drift on held inventory). For poly-maker this is the
    # main loss term: long-only + avgPrice clamp bag-holds inventory into resolution.
    inv_mark = net_sum / npaths - (sp + ad + rw) / npaths

    pos = sum(1 for x in win_nets if x > 0) / len(win_nets)
    med = statistics.median(win_nets)
    daily = med * 96   # ~96 fifteen-min windows/day
    print(f"\nMaker MM on 15-min BTC up/down — REAL BTC path ({len(windows)} windows over {args.hours:.0f}h)")
    print(f"  model={args.maker_model}" +
          ("  (poly-maker: long-only, inventory-skew, avgPrice ask-clamp, NO fast-move pull)"
           if args.maker_model == "polymaker" else "  (fair±half two-sided)"))
    print(f"  BTC 1m vol={sig_1m*100:.4f}%/min (15m sigma {sig_1m*math.sqrt(15)*100:.2f}%)  |  "
          f"half-spread={args.quote_tick_c}c, capital=${args.capital:.0f}, toxicity={args.toxicity:.0%}, pool=${args.pool:.0f}/d")
    print(f"  per-window  spread captured: ${sp/npaths:+.3f}   adverse selection: ${ad/npaths:+.3f}   "
          f"inventory/drift mark: ${inv_mark:+.3f}   reward: ${rw/npaths:+.3f}")
    print(f"  ─────────────────────────────")
    print(f"  median net / 15-min window:  ${med:+.3f}")
    print(f"  windows profitable:          {pos*100:5.1f}%")
    print(f"  extrapolated / day (~96 win):${daily:+.2f}")
    # For polymaker the dominant loss is the inventory/drift mark (short-vol, long-only bag-holding),
    # not the per-fill adverse selection that sinks the symmetric two-sided maker.
    if args.maker_model == "polymaker":
        driver = "inventory/drift mark" if inv_mark < ad / npaths else "adverse selection"
        verdict = ("POLY-MAKER SURVIVES" if med > 0 and pos > 0.55 else
                   "MARGINAL" if med > 0 else f"POLY-MAKER LOSES (driver: {driver}; long-only clamp = negative skew)")
    else:
        verdict = ("MAKER SURVIVES adverse selection" if med > 0 and pos > 0.55 else
                   "MARGINAL" if med > 0 else "MAKER LOSES to adverse selection")
    print(f"\n  → {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
