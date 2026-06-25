#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Test the aulekator/Polymarket-BTC-15-Minute bot's actual profile — a TAKER on 15-min BTC up/down that enters on a momentum/spike signal — against the only thing that decides a taker's fate: does the signal's edge beat the spread it crosses + fees? Drives fair value from REAL Binance BTC klines (same engine as crypto_mm_sim) and asks the honest question: when BTC has moved X bps from the window open, does the window resolve in that direction MORE often than the market price already implies? If not, momentum-continuation is already priced and the taker just pays the spread.
# @jarvis-why: The bot claims "~75% win rate in early sim" with NO fee/spread/adverse-selection modeling. Win rate is meaningless on binaries — betting the favorite/momentum the market already priced gives a high win rate and NEGATIVE EV (you pay >50c to win <50c, plus the spread). This measures the realized edge of the bot's momentum signal vs the market's own fair value, net of the cross.
# @jarvis-warning: PAPER / MODEL. Market fair value = Phi(ln(p/open)/sigma_remaining) (a normal approx; real PM prices deviate). Taker crosses a fixed half-spread (--cross-c) + optional fee; real spreads vary and widen near expiry. Momentum signal = |move-from-open| >= --spike-bps, bet continuation. No early stop/TP (those only ADD round-trip cost). NO orders. The verdict is about THIS signal on THIS path window; not a claim about all 15-min strategies.
# @jarvis-verify: python3 ~/code/polymarket-bot/crypto_taker_sim.py --spike-bps 20 --cross-c 1.0
# @jarvis-changelog: 2026-05-29 (Claude) — extracted run() so crypto_taker_tripwire.py can reuse the engine; CLI output unchanged.

from __future__ import annotations

import argparse
import math
import statistics
import sys

import crypto_mm_sim as C   # reuse get(), fair_up(), KLINES, norm_cdf — same real-BTC engine


def wilson_lower(phat, n, z=1.645):
    """One-sided lower bound of the Wilson score interval for a binomial proportion.
    Well-behaved at small n and near 0/1, where the old 1/sqrt(n) band breaks down.
    z=1.645 ≈ one-sided 95%. Returns 0.0 for n==0."""
    if n <= 0:
        return 0.0
    denom = 1.0 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = (z / denom) * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))
    return max(0.0, center - margin)


def fetch_closes(hours):
    """Fetch `hours` of real 1m BTC closes, PAGINATED. Binance caps klines at 1000/call
    (~16.6h), so a single call silently truncates long windows — we page backward with
    endTime so HOURS actually means HOURS (otherwise n can never reach the n>=30 floor)."""
    want = int(hours * 60)
    rows = []
    end_time = None
    while len(rows) < want:
        params = {"symbol": "BTCUSDT", "interval": "1m", "limit": str(min(1000, want - len(rows)))}
        if end_time is not None:
            params["endTime"] = str(end_time)
        k = C.get(C.KLINES, params)
        if not k:
            break
        rows = k + rows                       # prepend older batch
        end_time = int(k[0][0]) - 1           # step before this batch's earliest openTime
        if len(k) < 1000:                     # reached the start of available history
            break
    return [float(x[4]) for x in rows]


def run(hours=16.0, spike_bps=20.0, cross_c=1.0, fee_c=0.0, size=1.0,
        min_entry_min=1, max_entry_min=13):
    """Replay a real BTC path, fire a momentum-continuation taker, return a stats dict
    (or {'n': 0, ...}). No printing except the stderr fetch note. Reused by the tripwire."""
    print(f"Fetching {hours:.0f}h real BTC 1m klines (paginated)…", file=sys.stderr)
    closes = fetch_closes(hours)
    rets = [math.log(closes[i + 1] / closes[i]) for i in range(len(closes) - 1)]
    sig_1m = statistics.pstdev(rets)
    cross = cross_c / 100.0
    fee = fee_c / 100.0

    W = 16  # 15 one-min steps + the open
    windows = [closes[i:i + W] for i in range(0, len(closes) - W, W)]

    trades = []
    windows_with_signal = 0
    for w in windows:
        if len(w) < W:
            continue
        open_px = w[0]
        outcome_up = 1 if w[-1] > open_px else 0
        for i in range(min_entry_min, min(max_entry_min, W - 1) + 1):
            move_bps = (w[i] / open_px - 1.0) * 1e4
            if abs(move_bps) >= spike_bps:
                side_up = move_bps > 0                       # momentum continuation
                minutes_left = (W - 1 - i)
                fair = C.fair_up(w[i], open_px, sig_1m, minutes_left + 0.5)
                mkt_prob = fair if side_up else (1.0 - fair)  # market price for the side we buy
                entry_cost = min(mkt_prob + cross + fee, 0.999)
                win = (outcome_up == 1) if side_up else (outcome_up == 0)
                shares = size / entry_cost
                pnl = shares * (1.0 if win else 0.0) - size
                trades.append({"win": win, "mkt_prob": mkt_prob, "entry_cost": entry_cost, "pnl": pnl})
                windows_with_signal += 1
                break

    sig15 = sig_1m * math.sqrt(15)
    n = len(trades)
    if n == 0:
        return {"n": 0, "windows": len(windows), "hours": hours, "sig_1m": sig_1m, "sig15": sig15,
                "spike_bps": spike_bps, "cross_c": cross_c, "fee_c": fee_c, "size": size,
                "windows_with_signal": 0}

    win_rate = sum(1 for t in trades if t["win"]) / n
    mkt_prob_mean = statistics.mean(t["mkt_prob"] for t in trades)
    entry_cost_mean = statistics.mean(t["entry_cost"] for t in trades)
    total_pnl = sum(t["pnl"] for t in trades)
    ev_per_trade = total_pnl / n
    realized_edge = win_rate - mkt_prob_mean          # >0 = momentum beat the market's own prob (context only)
    cross_f = cross + fee

    # Profitability test (Wilson lower bound). You pay entry_cost per share to win $1, so EV>0 iff
    # the TRUE win rate exceeds the entry cost. Take the one-sided 95% Wilson lower bound on the
    # observed win rate (well-behaved near 0/1 and at small n) and require it to still clear the
    # price+spread paid. This folds "beat the market" AND "cover the spread" into one pessimistic test.
    z = 1.645                                          # one-sided 95%
    wl = wilson_lower(win_rate, n, z)
    breakeven = entry_cost_mean                        # avg price + cross + fee per share

    if n < 30:
        verdict = f"INCONCLUSIVE: only {n} trades — run more --hours; a single config's EV is noise"
        edge_real = False
    elif wl <= breakeven:
        verdict = (f"NO EDGE: win-rate Wilson-95 lower bound {wl*100:.1f}% <= entry cost {breakeven*100:.1f}% — "
                   f"even pessimistically the cross isn't covered (favorite-betting)")
        edge_real = False
    else:
        verdict = (f"EDGE SURVIVES: win-rate Wilson-95 lower bound {wl*100:.1f}% > entry cost {breakeven*100:.1f}% — "
                   f"re-test on more data before believing it")
        edge_real = True

    return {"n": n, "windows": len(windows), "windows_with_signal": windows_with_signal,
            "hours": hours, "sig_1m": sig_1m, "sig15": sig15, "spike_bps": spike_bps,
            "cross_c": cross_c, "fee_c": fee_c, "size": size, "win_rate": win_rate,
            "mkt_prob_mean": mkt_prob_mean, "entry_cost_mean": entry_cost_mean,
            "realized_edge": realized_edge, "wilson_lower": wl, "z": z, "breakeven": breakeven,
            "ev_per_trade": ev_per_trade, "total_pnl": total_pnl, "daily": ev_per_trade * 96,
            "edge_real": edge_real, "verdict": verdict}


def main() -> int:
    ap = argparse.ArgumentParser(description="Taker sim for 15-min BTC up/down (real BTC path) — does the momentum signal beat the spread?")
    ap.add_argument("--hours", type=float, default=16.0, help="hours of real BTC history to chop into windows")
    ap.add_argument("--spike-bps", type=float, default=20.0, help="enter when |move from window open| >= this many bps (momentum continuation). The bot's README says 15%% — absurd for 15min; realistic BTC 15m sigma ~20-40bps")
    ap.add_argument("--cross-c", type=float, default=1.0, help="cents the taker pays above mid to cross the spread (half-spread). PM 15-min BTC books are ~1-2c wide")
    ap.add_argument("--fee-c", type=float, default=0.0, help="per-trade fee in cents (PM CLOB taker fee ~0; set >0 to stress)")
    ap.add_argument("--size", type=float, default=1.0, help="$ per trade (the bot caps at $1)")
    ap.add_argument("--min-entry-min", type=int, default=1, help="earliest minute in the 15-min window the signal may fire")
    ap.add_argument("--max-entry-min", type=int, default=13, help="latest minute it may fire (need room before expiry)")
    args = ap.parse_args()

    r = run(hours=args.hours, spike_bps=args.spike_bps, cross_c=args.cross_c, fee_c=args.fee_c,
            size=args.size, min_entry_min=args.min_entry_min, max_entry_min=args.max_entry_min)

    print(f"\nTaker sim — 15-min BTC up/down, momentum-continuation entry — REAL BTC path")
    print(f"  {r['windows']} windows over {r['hours']:.0f}h  |  BTC 1m vol={r['sig_1m']*100:.4f}%/min "
          f"(15m sigma {r['sig15']*100:.2f}% ≈ {r['sig15']*1e4:.0f} bps)")
    print(f"  signal: |move from open| >= {r['spike_bps']:.0f} bps  |  cross={r['cross_c']}c  fee={r['fee_c']}c  size=${r['size']:.0f}/trade\n")

    if r["n"] == 0:
        print(f"  0 signals fired ({r['spike_bps']:.0f} bps threshold never hit in this window). "
              f"Lower --spike-bps (the 15m sigma is ~{r['sig15']*1e4:.0f} bps).")
        return 0

    print(f"  trades taken:                {r['n']}  (in {r['windows_with_signal']}/{r['windows']} windows)")
    print(f"  WIN RATE:                    {r['win_rate']*100:5.1f}%   ← the headline number, on its own MEANINGLESS")
    print(f"  market prob of chosen side:  {r['mkt_prob_mean']*100:5.1f}%   ← what the market ALREADY priced (avg)")
    print(f"  signal edge vs market:       {r['realized_edge']*100:+5.1f} pts  ← win_rate − market_prob (context)")
    print(f"  win-rate Wilson-95 lower:    {r['wilson_lower']*100:5.1f}%   ← pessimistic floor on the win rate")
    print(f"  avg entry cost (breakeven):  {r['entry_cost_mean']*100:5.1f}%   ← edge is real ONLY if Wilson-lower > this")
    print(f"  ─────────────────────────────")
    print(f"  net EV / trade:              ${r['ev_per_trade']:+.4f}   ({r['ev_per_trade']/r['size']*100:+.2f}% of ${r['size']:.0f} stake)")
    print(f"  total P&L over {r['n']} trades:    ${r['total_pnl']:+.2f}")
    print(f"  extrapolated / day (~96 win):${r['daily']:+.2f}  (if a signal fired every window)")
    print(f"\n  → {r['verdict']}")
    print(f"\n  Note: a {r['win_rate']*100:.0f}% win rate with a {r['mkt_prob_mean']*100:.0f}% market price is the textbook trap —")
    print(f"        high hit-rate, negative EV. The bot's 'placeholder' learning + no fee/spread model means")
    print(f"        its '~75% win rate' almost certainly hides exactly this.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
