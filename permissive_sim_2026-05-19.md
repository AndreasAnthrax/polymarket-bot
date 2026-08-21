# Polymarket Bot — Permissive Sim (2026-05-19)

**Status:** exploration only. `paper_sim.py`, `paper_state.json`, `paper_pnl.csv`, `paper_sim_config.json`, `optimizer.py`, `scan.sh`, the LaunchAgent plist, and every `.bak` file untouched. New files written: `permissive_sim.py`, `permissive_state.json`, `permissive_pnl.csv`, this report.

## Headline

**1 trade booked today.** Total deployed: **$20.00**. Expected paper P&L: **+$0.07** (+0.35% on deployed capital). Bankroll: $100.00 → $100.07.

The single trade is a 4-leg YES-side arb across the NHL Stanley Cup cluster (Colorado + Carolina + Vegas + Montreal). It is the *only* cluster that clears `net edge > 0` even under the permissive midpoint-bid + 0% fee + 5-position-cap setup. At a 1%-per-leg fee, that trade nets −0.0365 and the day books zero trades.

This is honest, not impressive. Read the caveats — the model is using **midpoint as a stand-in for real bids** because the collector never persists best_bid, and a 0.35% edge across 4 legs is exactly the size of the slippage you'd expect to lose on real fills.

## Setup

| parameter | value |
|---|---|
| data source | `scan_last_run.txt` (2026-05-19 08:00 cron snapshot — Live Feed table, 100 markets) |
| bid model | **midpoint**: `sell_yes ≈ (yes_ask + (1 − no_ask)) / 2` |
| bid_source flag | `midpoint` on every leg (no real bids preserved — see caveat 1) |
| baseline fee | 0.0% per leg |
| comparison fee | 1.0% per leg |
| threshold | net edge > 0 |
| stake per opp | $20 (flat — not Kelly) |
| max positions/day | 5 (top-5 by edge if more trigger) |
| markets priced today | 100 (4 clusters had ≥2 priced legs) |

## Trades booked

| # | cluster | side | legs | net edge | stake | expected P&L | bid_source |
|---:|---|---|---:|---:|---:|---:|---|
| 1 | NHL Stanley Cup 2026 | YES_ARB | 4 | +0.35% | $20.00 | +$0.0701 | midpoint |

### Trade #1 — NHL Stanley Cup top-4 YES arb

Sell YES on each of the four favorites; if any one wins the Cup, the others all pay nothing and the winner pays $1. Total receipts at quoted bids cover the $1 payout plus a thin margin.

| leg | market_id | market | yes_ask | no_ask | sell_yes (mid) | stake share |
|---|---|---|---:|---:|---:|---:|
| 1 | 553828 | Colorado Avalanche | 0.397 | 0.604 | 0.3965 | $5.00 |
| 2 | 553824 | Carolina Hurricanes | 0.380 | 0.630 | 0.3750 | $5.00 |
| 3 | 553829 | Vegas Golden Knights | 0.128 | 0.873 | 0.1275 | $5.00 |
| 4 | 553849 | Montreal Canadiens | 0.105 | 0.896 | 0.1045 | $5.00 |

- **sell_yes_sum** = 1.0035
- **net edge @ 0% fee** = 1.0035 − 1 = +0.35%
- **expected paper P&L** = $20 × 0.0035 = **+$0.0701**

Stake shares above are equal split for legibility. The real optimizer's Frank-Wolfe solver puts all weight on the highest-edge leg (Colorado, sell_yes 0.3965); both give the same total edge, only the per-leg sizing differs. The booked `permissive_state.json` records sell-yes-mid per leg so either sizing rule can recover the same expected P&L.

## Today's untriggered clusters (under midpoint + 0% fee)

| cluster | priced legs | best subset net | reason |
|---|---:|---:|---|
| Harvey Weinstein sentencing | 6 | −0.0075 | sell_yes_mid_sum = 0.9925, below 1.0 |
| NBA Finals 2026 (visible favorites) | 4 | −0.004 | sell_yes_mid_sum = 0.996, below 1.0 |
| FIFA World Cup 2026 (best top-6) | 6 of 48 | −0.283 | top-6 mids sum to 0.717 (need 1.0+) |
| 2-mkt mutex pairs (Newsom, AOC, Whitmer, ...) | 1 of 2 each | — | only one leg per cluster is in the top-100 Live Feed; can't price the second |

## Fee sensitivity

| fee/leg | clusters clearing threshold | total edge sum |
|---:|---:|---:|
| 0.0% (baseline) | 1 (NHL top-4) | +0.35% |
| 1.0% (comparison) | 0 | 0.00% |

At 1% per leg, the NHL trade nets `1.0035 − 1 − 4·0.01 = −0.0365`, which fails `net > 0`. **Nothing books at 1% fees.** Even a half-percent maker rebate (0.5% effective) leaves the NHL trade at `1.0035 − 1 − 4·0.005 = −0.0165`, also negative. The current real Polymarket fee is materially higher than either scenario.

## Caveats

1. **Real YES bids are not preserved anywhere I can read.** `collector_ws.py:269–335` stores only `best_ask` for both YES and NO tokens — the `best_bid` field arrives in the WS payload (`price_change` events carry it) but is discarded before the DB write. `scan_results.json` does not exist on disk. `ws_raw.log` only captures the first 20 WS messages for parser debugging (`DEBUG_LOG_MSGS = 20` in collector_ws.py). So **every leg in this report is tagged `bid_source = midpoint`, none `real_bid`**. The principled fallback is `(yes_ask + (1 − no_ask)) / 2`, but on illiquid markets the actual best_bid is typically *below* the midpoint. **Real-world fills would receive less than $0.3965 for selling YES on the Avalanche.** The 0.35% edge is well within the range that a single tick of slippage erases.

2. **Instant-fill, leg-race risk ignored.** Expected P&L assumes all 4 legs fill simultaneously at the model's quoted bid. In reality the second/third/fourth legs can move between fills — particularly on the smaller markets (Vegas, Montreal). A 1-tick move on any leg against you would erase the entire $0.07.

3. **Sandbox was offline; trade was hand-computed.** The Linux workspace failed to boot in this session, so `permissive_sim.py` is written but was not executed against the DB. The arithmetic above was done by reading `scan_last_run.txt`, parsing the Live Feed table by hand, and applying `permissive_sim.py`'s formulas mentally. The state file `permissive_state.json` reflects the hand-computed result. Once the sandbox is back, running `python3.11 ~/code/polymarket-bot/permissive_sim.py` will regenerate the state from `ws_snapshots.db` directly (which has more granular intraday data than the 08:00 snapshot) and may produce slightly different numbers.

4. **Top-100 Live Feed misses cluster coverage.** The scan logs preserve the 100 highest-edge markets per scan; the optimizer ran against 210 markets in the DB. About half of the 32 mutex clusters (Newsom Dem-vs-Pres, Whitmer Dem-vs-Pres, etc.) have one leg inside the top 100 and one outside, so my reconstruction cannot price them. If those clusters do have arb edge today, this run will miss it. The DB has it. The DB-backed run (when the sandbox is back) will pick them up.

5. **Outcomes unknown.** All 4 NHL markets are in flight. "Expected P&L" is the model's instant-fill projection on a paper book, **not** realized return. Real settlement happens when the Cup is won (June/early July 2026). Until then, this position carries leg-resolution risk: if all 4 favorites lose in early rounds, sell_yes positions all pay out $1 each ($1.00 per $0.40 stake) — which is actually fine in the arb structure, since the total received was $1.0035 against a total $1.00 outflow if any winner emerges, and *more* if all 4 lose (some other team wins). But a partial-fill scenario where you only get the Colorado leg on but not Carolina's leg leaves you naked short Avalanche.

6. **Live state untouched.** `paper_sim.py`, `paper_state.json`, `paper_pnl.csv`, `paper_sim_config.json`, `optimizer.py`, `scan.sh`, the LaunchAgent plist, and every `.bak` file are read-only in this run. This sim writes only to `permissive_state.json`, `permissive_pnl.csv`, and this report. Andy gets to look at the position and decide whether anything here is worth changing in the live config.

## What this tells us

The retrospective sweep (from `risk_sim_2026-05-19.md`) said the bot's *current* 3% threshold isn't the binding constraint — the bid approximation and the fee load are. This run confirms it from the other side:

- Drop the bid model to midpoint → unlocks **one** marginal trade today (+0.35% edge).
- Drop fees to 0% on top of that → still **one** marginal trade.
- The trade is in a cluster (NHL) that the optimizer never flagged even at threshold=0%, because under the conservative `1 − no_ask` model the cluster sums to 0.998 instead of 1.0035 — a 0.55-point swing entirely attributable to bid model, not threshold.
- Re-introducing fees at the live 2%/leg kills the edge by an order of magnitude (`1.0035 − 1 − 4·0.02 = −0.0765`).

The actual bottleneck remains: **the collector needs to write `best_bid` to the DB before any "permissive but trustworthy" model is possible.** Until then, every permissive number is an upper bound, and live execution would underperform the projection.

---
*Generated 2026-05-19. Inputs: `scan_last_run.txt`, `constraints.json`, `collector_ws.py` (read-only). No live state was modified.*
