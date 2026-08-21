#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper liquidity-provision simulator. Answers the one question reward_scan.py CAN'T: does the reward income beat the adverse-selection / inventory cost of actually market-making a Polymarket reward market? Monte-Carlo over price paths, modeling two-sided quoting, fills (incl. getting picked off by informed flow), inventory mark-to-market, and reward accrual.
# @jarvis-why: reward_scan.py shows WHERE the reward pools are, but its yield ignores risk. LP rewards are market-making, not free money — the pool compensates you for holding inventory that moves against you. This sim quantifies the net.
# @jarvis-warning: MODEL, not truth. Adverse selection is approximated (random walk + a toxicity param for informed fills); real order flow is worse and lumpier (jumps on news). Calibrate `--vol` and `--toxicity` from a market's real history before trusting any single number. Use it to COMPARE markets (low-vol news vs churny 5-min), not to promise a return.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_sim.py --rate 1000 --vol 0.03 --depth 12000 && python3 ~/code/polymarket-bot/lp_sim.py --rate 1000 --vol 0.12 --depth 12000
"""
Paper liquidity-provision (market-making) simulator for Polymarket reward markets.

Model (per path):
  - Price p in (0,1) does an arithmetic random walk: each step p += N(0, sigma_step),
    reflected into (eps, 1-eps). sigma_step = daily_vol / sqrt(steps_per_day).
  - Each step you post a two-sided quote around the current mid: bid = mid - h,
    ask = mid + h, where h = quote_half_spread (must be <= max_spread to qualify
    for rewards). Quote notional per side is capped so total exposure ~ capital.
  - Fills: if the step's price move crosses your quote, that side fills. A fraction
    `toxicity` of fills are INFORMED — the price then continues adversely by an
    extra kick (this is adverse selection; it's what eats LP returns).
  - Inventory is marked to the new mid each step.
  - Rewards accrue each step = daily_rate * (dt in days) * your_share, where
    your_share = your_qualifying_size / (competing_depth + your_qualifying_size).

Output: distribution of net P&L over the horizon, decomposed into reward income
vs inventory P&L, plus % of paths profitable. Compare markets by running it twice.
"""

from __future__ import annotations

import argparse
import math
import random
import statistics
import sys

EPS = 0.005  # keep price off the 0/1 rails


def simulate_path(rate, quote_spread_c, depth, capital, daily_vol, days,
                  steps_per_day, toxicity, p0, flow_per_day,
                  fill_notional, rng):
    """Return (net, reward_income, trading_pnl) for one path.

    Maker model: each step the mid random-walks by `shock`. With per-step
    probability flow/steps_per_day a taker trades against us, ON THE SIDE THE
    MOVE FAVOURS THE TAKER (buyers lift our ask as price rises; sellers hit our
    bid as it falls). We capture the half-spread h but eat the move: e.g. selling
    at mid+h into an up-move of `shock` nets h-shock per share — negative when the
    move exceeds the spread. `toxicity` adds an informed continuation that makes
    the adverse move worse. Inventory is capped at +-capital and marked to the
    final mid. This is where adverse selection actually shows up.
    """
    h = quote_spread_c / 100.0   # ACTUAL half-spread you post (near top-of-book), NOT the reward band
    steps = int(days * steps_per_day)
    dt_days = 1.0 / steps_per_day
    sigma_step = daily_vol / math.sqrt(steps_per_day)
    my_size = capital / 2.0
    share = my_size / (depth + my_size)
    fill_prob = min(1.0, flow_per_day * dt_days)

    p = p0
    cash = 0.0
    inv = 0.0
    reward_income = 0.0

    for _ in range(steps):
        shock = rng.gauss(0.0, sigma_step)
        if rng.random() < fill_prob:
            q = fill_notional / max(p, EPS)
            if shock >= 0 and inv * p > -capital:
                # up-move: taker lifts our ask -> we SELL q at p+h, then mid rises
                cash += q * (p + h)
                inv -= q
                extra = abs(shock) if rng.random() < toxicity else 0.0
                p = min(1 - EPS, max(EPS, p + shock + extra))
            elif shock < 0 and inv * p < capital:
                # down-move: taker hits our bid -> we BUY q at p-h, then mid falls
                cash -= q * (p - h)
                inv += q
                extra = abs(shock) if rng.random() < toxicity else 0.0
                p = min(1 - EPS, max(EPS, p + shock - extra))
            else:
                p = min(1 - EPS, max(EPS, p + shock))
        else:
            p = min(1 - EPS, max(EPS, p + shock))
        reward_income += rate * dt_days * share
        cash += rate * dt_days * share

    trading_pnl = cash - reward_income + inv * p   # spread captured - adverse selection + inventory mark
    net = cash + inv * p
    return net, reward_income, trading_pnl


def main() -> int:
    ap = argparse.ArgumentParser(description="Paper LP / market-making simulator for Polymarket reward markets")
    ap.add_argument("--rate", type=float, default=1000.0, help="reward pool, USDC/day (from reward_scan.py)")
    ap.add_argument("--quote-spread", type=float, default=0.4, help="ACTUAL half-spread you post in cents (near top-of-book to get filled; ~0.2-0.6c liquid). NOT the reward band.")
    ap.add_argument("--depth", type=float, default=12000.0, help="competing qualifying depth, USDC (from reward_scan.py)")
    ap.add_argument("--capital", type=float, default=500.0, help="your LP capital, USDC")
    ap.add_argument("--vol", type=float, default=0.03, help="daily price volatility in PROBABILITY units (e.g. 0.03 = 3c/day; churny markets 0.10-0.20)")
    ap.add_argument("--days", type=float, default=7.0, help="horizon in days")
    ap.add_argument("--steps-per-day", type=int, default=288, help="ticks/day (288 = every 5 min)")
    ap.add_argument("--toxicity", type=float, default=0.05, help="fraction of fills that are informed (adverse). 0=benign, 0.5=hostile. Default 0.05 = data-grounded value from the 2026-05-29 markout calibration (calibrate_toxicity.py) on a slow binary news market; raise it for churnier markets")
    ap.add_argument("--flow", type=float, default=40.0, help="expected taker fills/day against your quotes")
    ap.add_argument("--fill-size", type=float, default=50.0, help="notional USDC filled per trade")
    ap.add_argument("--p0", type=float, default=0.5, help="starting price")
    ap.add_argument("--paths", type=int, default=3000, help="Monte-Carlo paths")
    ap.add_argument("--seed", type=int, default=7, help="RNG seed (reproducible)")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    nets, rewards, invs = [], [], []
    for _ in range(args.paths):
        net, rwd, tpnl = simulate_path(
            args.rate, args.quote_spread, args.depth, args.capital, args.vol,
            args.days, args.steps_per_day, args.toxicity, args.p0,
            args.flow, args.fill_size, rng)
        nets.append(net); rewards.append(rwd); invs.append(tpnl)

    mean_net = statistics.mean(nets)
    med_net = statistics.median(nets)
    pos = sum(1 for x in nets if x > 0) / len(nets)
    mean_rwd = statistics.mean(rewards)
    mean_inv = statistics.mean(invs)
    p5 = sorted(nets)[int(0.05 * len(nets))]
    daily_yield = (mean_net / args.capital) / args.days

    print(f"\nPaper-LP sim — ${args.capital:.0f} over {args.days:.0f}d  |  pool=${args.rate:.0f}/day, "
          f"depth=${args.depth:,.0f}, quote_spread={args.quote_spread}c, vol={args.vol:.0%}/day, "
          f"toxicity={args.toxicity:.0%}, flow={args.flow:.0f}/d")
    print(f"  paths={args.paths}  your pool share≈{(args.capital/2)/(args.depth+args.capital/2)*100:.2f}%\n")
    print(f"  reward income (mean):     ${mean_rwd:+8.2f}")
    print(f"  trading P&L (mean):       ${mean_inv:+8.2f}   <- spread captured minus adverse selection/inventory")
    print(f"  ─────────────────────────────────────")
    print(f"  NET P&L (mean):           ${mean_net:+8.2f}")
    print(f"  NET P&L (median):         ${med_net:+8.2f}")
    print(f"  5th-percentile (bad day): ${p5:+8.2f}")
    print(f"  paths profitable:         {pos*100:5.1f}%")
    print(f"  ≈ net daily yield:        {daily_yield*100:+.3f}% / day  ({daily_yield*365*100:+.0f}% APR, naive)\n")
    verdict = "EDGE: rewards beat adverse selection" if mean_net > 0 and pos > 0.5 else \
              "MARGINAL" if mean_net > 0 else "NEGATIVE: adverse selection eats the reward"
    print(f"  Verdict: {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
