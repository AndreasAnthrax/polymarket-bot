# Mathematics

Every model here is documented with the reason it was chosen, because in most
cases the reason was a loss.

## Frank-Wolfe arbitrage (the origin, now frozen)

From arXiv:2508.03474, *Unravelling the Probabilistic Forest*. Over the unit simplex:

```
max_w  Σ wᵢ·yesᵢ − Σ wᵢ·payoutᵢ      s.t.  w ≥ 0,  Σwᵢ = 1
grad = −yes ;  LP oracle s = e_argmax(yes) ;  γₜ = 2/(t+2) ;  w ← w + γₜ(s − w)
```

**Be honest about this:** payout is fixed at 1.0 per leg, so the objective is
linear and Frank-Wolfe degenerates to "put all weight on the highest-priced leg."
The code's own docstring says so. FW is decorative here, not load-bearing. The
paper's general multi-constraint polytope was never implemented — only the mutex
case.

The real profit conditions are subset searches:

```
YES arb:  net = Σ_{i∈S} bidᵢ − 1 − n·FEE      over prefix subsets, n ∈ [2,6]
NO  arb:  net = (N−1) − Σ no_askᵢ − N·FEE     → at N=2, Σno < 1 − 2·FEE
```

Each extra leg costs another 2% fee, which bounds subset size.

**Constraints → clusters.** Pairwise `impossible: [["YES","YES"]]` records go
through **union-find with path compression** to recover maximal mutex clusters.
The constraint *source* is the biggest evolution in the project:

- **Legacy (April):** sentence-transformer embeddings (`all-MiniLM-L6-v2`),
  cosine ≥ 0.70, then an LLM asked which outcome combinations are impossible.
- **Now:** Polymarket **negRisk groups** — on-chain-proven mutual exclusivity,
  stored as a star topology since union-find rebuilds the clique. ~8× smaller.
  The embeddings-plus-LLM approach was *guessing* at exclusivity and going stale
  (86 of 146 markets had resolved).

**Guards, each bought with a loss:**

- **Exhaustiveness** — trade only if the full-cluster YES-ask sum ∈ [0.95, 1.15].
  Mutex gives "at most one YES"; the arb needs "exactly one." A 3-of-128 tennis
  draw sums far below 1 and the position is a naked short. Cost: $46 + $24.
- **`MIN_ARB_LEGS = 2`** — since FW collapses onto one leg, a "YES arb" could
  quietly fund a single directional bet.
- **Blacklist** — multi-candidate sports tournaments, where a favorite
  withdrawing breaks exhaustiveness at resolution.
- **Sell-side proxy** — the collector stores only `best_ask`, so
  `sell_yes ≈ 1 − no_ask` as a conservative bid. Using the ask directly once
  produced a fake +486% signal.

## What the paper describes that this does not implement

arXiv:2508.03474 frames arbitrage over a **general constraint polytope**: any
logical relation between markets becomes a linear constraint, and you optimize
over the resulting feasible region. That region can be genuinely complex, which
is the situation Frank-Wolfe is designed for — it handles an awkward feasible
set by repeatedly solving a cheap linear subproblem instead of projecting onto it.

This repo implements exactly one relation: **mutual exclusion**. `load_clusters()`
filters for it explicitly:

```python
for c in constraints:
    # Only process YES/YES impossible pairs (mutual exclusion)
    if ["YES", "YES"] in c.get("impossible", []):
        union(c["market_id_a"], c["market_id_b"])
```

Every cluster is therefore a **unit simplex** — the simplest polytope there is —
and on a simplex with a linear objective the LP oracle returns `e_argmax` and FW
converges in a single step.

**The missing relation is implication.** In this encoding, "`A=YES, B=NO` is
impossible" *is* "A implies B" — a nested market. *"Fed cuts in March"* implies
*"Fed cuts in 2026."* Nested markets are common on Polymarket, and the
mispricing between a specific event and its superset is a substantial part of
what the paper targets.

Worth knowing: **that data was collected and discarded.** The legacy detector's
LLM prompt asked for *all* logically impossible combinations, and its docstring
example shows `"impossible": [["YES","NO"], ["NO","YES"]]` — so implication pairs
were detected and written to `constraints.json`, then silently dropped by the
YES/YES filter.

The migration to negRisk groups narrowed this further: negRisk groups are mutex
by construction, so the current constraint source **cannot express implication at
all**. That was a sound trade — LLM-inferred constraints were guessing and going
stale (86 of 146 markets had resolved) — but it was a trade, not a pure upgrade.
Reviving the implication case would mean reintroducing a second, non-negRisk
constraint source and giving the optimizer a real polytope to work on. At that
point Frank-Wolfe would stop being decorative.

There is no partial implementation to build on: `"impossible"` appears 14 times
across both trees, and `implies` / `requires` / `conditional` appear zero times.

## Wilson intervals, and why not Wald

```
center = (p̂ + z²/2n) / (1 + z²/n)
margin = z·√( p̂(1−p̂)/n + z²/4n² ) / (1 + z²/n)
```

The normal (Wald) approximation collapses to a **zero-width interval at p̂ = 1** —
and a pure win streak is exactly the regime these small ledgers live in. Wald
also under-covers at small n. The streak closed form `n/(n + z²)` powers the
"wins until this crosses the implied price" countdown in the app.

**Multiplicity deflation.** `z = Φ⁻¹(1 − α/N)`, α = 0.05, where N counts distinct
**(lane, test_id)** families — deliberately *not* the run count, because
re-running daily is repeated measurement of one hypothesis, not a new one.

| N | z |
|---|---|
| 1 | 1.645 |
| 10 | 2.576 |
| 200 | 3.481 |

Verdicts land in a **SHA-256 hash-chained, append-only** SQLite trial log with a
`verify_chain()` check — a p-hacking guard. `Wilson.swift` re-implements all of
this with Acklam's inverse-normal CDF (|err| < 1.15e-9) so the app stays
dependency-free and numerically identical to Python.

## Brier scoring

`Brier = mean (p − outcome)²`. The baseline is **the crowd's** Brier on resolved
binaries priced 48h before resolution — that is the bar. Sources are scored
against it per-source, with decile calibration buckets.

## Toxicity = markout-based adverse selection

For each public trade print: implied level `up = p if outcomeIndex==0 else 1−p`,
direction `d = ±1` for BUY/SELL, then

```
markout(h) = d · (level_{i+h} − level_i)     h ∈ {1, 3, 10} trades ahead
toxicity   = fraction of fills with markout > 0.5¢      (headline: h = 3)
```

Positive markout means the price kept moving the taker's way — the maker got
picked off. Public data only, so this is a **lower bound**: quote fades are
invisible. Feeds the LP simulator.

## Kelly sizing — note there are two formulas

| Where | Formula | Fraction | Caps |
|---|---|---|---|
| `risk.py` | `f* = (p·edge − q·fee_cost)/edge`, p=0.75, fee=0.04 | quarter (0.25) | min(2% bankroll, $50), floor $1 |
| `paper_sim.py`, `risk_sims.py` | `f* = (b·p − a·q)/(a·b)` | half (0.5) | 25% of *free* bankroll, floor $1 |

Pure arb has no downside, so naive Kelly says bet 100% — fill risk is injected
purely to make sizing meaningful, and the docstring admits **the cap almost
always binds**. The fill probabilities (0.75 / 0.90) are hand-set placeholders,
never calibrated against the measured toxicity numbers. Tail risk is treated
qualitatively; there is no VaR/CVaR machinery in the arb lane.

## Forecasting

**Fair probability** (crypto, short horizon) — driftless GBM:

```
P(YES) = Φ( ln(S/K) / (σ√τ) )
```

Drift and carry are omitted as negligible over seconds-to-an-hour. σ defaults
are deliberately **high** (BTC 0.70, ETH 0.80) because under-pricing volatility
manufactures phantom edge near expiry.

**Price-blind LLM forecasts** — restricted to the crowd's weak 20–80% band, and
the model never sees the market price, so a win cannot be anchoring. The
"ensemble" source is the mean of N model forecasts (error diversification).

**Selective betting** — `forecast_selective.py` slices by category × odds bucket
× horizon × liquidity (min 8 per slice) and solves for the per-source divergence
threshold that maximizes edge on a *smaller* pick set. It optimizes selectivity,
not accuracy. Live divergence fires at |forecast − market| ≥ 0.12, with sources
suppressed once their resolved Brier is proven worse than the crowd's.

## No-carry edge

Buying expensive NO on long-tail markets and holding to resolution:

```
carry = (1 − entry)/entry        ann = (1 + carry)^(365/days) − 1
```

The annualized figure is an explicit **best-case (always-win) bound**. Breakeven
NO-rate ≈ the entry price, so the lane only pays if favorite-longshot bias
exceeds fees. At median carry, **one −100% loss erases roughly 1/carry wins** —
that is the whole tail risk statement. Documented blocker: Polymarket purges
price history for resolved tokens, so (entry, outcome) pairs cannot be recovered
from the public API. The alert fires only on Wilson-lower-bound-vs-implied
*state transitions*.

## Liquidity provision

Monte-Carlo arithmetic random walk, reflected off (ε, 1−ε):

```
p += N(0, σ_daily/√steps_per_day)
quote two-sided at mid ± h
taker fills the side the move favors     → you net (h − shock)
with prob = toxicity, informed continuation adds +|shock| against you
rewards  = rate · dt · share,   share = my_size/(depth + my_size)
trading_pnl = cash − rewards + inv·p
```

`lp_calibrate.py` replaces guessed parameters with measured pool depth, spread,
realized vol and flow — the **ranking** is the signal, not the absolute APR.
`lp_robust.py` replays real price paths over rolling windows and keys the verdict
on the *fraction of windows net-positive*, not one lucky week.

## Lookahead guards

A row is tainted if:

- `forecasted_at > end_date` → **post-resolution**
- `forecasted_at − captured_at > 2h` → **stale crowd gap**

Origin: on 2026-07-04 a "Morocco 99%" forecast was logged 4 hours after the match
finished, against a 29-hour-old crowd price. 12 and 81 tainted rows were
inflating the verdict; removing them **flipped the result to the crowd winning**.
Excluded rows are always counted, never silently dropped.

Related integrity rules: `paper_sim.py` opens positions *pending* and books
nothing until real resolution ("the fix for instant-fill phantom P&L");
`day_trade_lab.py` fills at the *next* bar's open and checks stop before target
on the same bar; `day_trade_backtest.py` is firewalled from the trial log
entirely; `smart_money_sim.py` qualifies traders only on pre-as-of resolutions
and discloses leaderboard survivorship rather than hiding it.

## PnL attribution

```
PnL       = sign · (settle − price)     · size
alpha     = sign · (settle − mid_at_trade) · size    # being right
execution = sign · (mid_at_trade − price)  · size    # fill quality
```

`alpha + execution = PnL` by construction. `mid_at_trade` is the nearest
prices-history point rather than a true book mid, so the split is approximate and
coverage is always reported. **This decomposition is what redirected the project
from arbitrage toward the directional lane.**

## Day-trade verdicts

A book earns `EDGE` only if expectancy is positive **and** the
multiplicity-deflated Wilson lower bound clears that book's own
`breakeven_win_rate` (not 0.5) **and** cost drag ≤ 0.20, where
`cost_drag = 2·bps / stop_width_pct` — which is size-independent, hence the
0.4% minimum stop.
