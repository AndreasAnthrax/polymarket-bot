# legacy/ — predecessor projects (April–May 2026)

Frozen archives of the two bots that came *before* the current desk, recovered
from `~/Desktop` on 2026-08-25 and preserved here for lineage. **Neither is run
anymore** — nothing in this folder is on a cron, a launchd job, or a live path.
Read them as history, not as code to execute.

Both predate this repository's git history (which begins 2026-06-24), so their
evolution is not visible in the commit log. That's why they're captured as
directory snapshots rather than as backdated commits.

## `2026-04_arb-optimizer-bot/` — the original

Snapshot spans **2026-04-22 → 2026-05-14**. A from-scratch Polymarket
arbitrage bot built on arXiv:2508.03474, *Unravelling the Probabilistic Forest:
Arbitrage in Prediction Markets*. The thesis: logical dependencies between
related markets create pricing inconsistencies, and Frank-Wolfe finds the
optimal trade subject to those constraints.

Its own `PROGRESS_LOG.md` tracks a 6-month build map — data layer, dependency
detector, Frank-Wolfe optimizer, executor, risk/Kelly sizing — reaching paper
trading by late April. Key modules: `collector_ws.py` (WebSocket price feed),
`dependency_detector.py`, `build_constraints.py`, `optimizer.py`, `executor.py`,
`risk.py`, `paper_sim.py`. `HANDOFF.md` and `PROGRESS_LOG.md` are the best
entry points.

Direct descendants of `collector_ws.py`, `executor.py`, `risk.py`, `watcher.py`,
`paper_sim.py` and `dependency_detector.py` still live at the repo root today,
substantially rewritten.

## `2026-05_latency-whale-bot/` — the detour

Snapshot from **2026-05-07**. A latency/whale-flow experiment on short-dated
crypto markets: read Chainlink + Binance prices from Polymarket's real-time
data socket (Chainlink being the actual resolution oracle), compute a fair
probability, and fire when it diverged from the Polymarket mid by more than a
threshold. See `latency_signal.py`, `fair_prob.py`, `polymarket_rtds.py`, and
the `whale_*` modules.

## What was excluded

Secrets and bulk were stripped before archiving — the live `.env`, all `.db`
files, `.venv/`, `__pycache__/`, `*.log`, `*.csv`, and the generated 536 KB
`constraints.json`. `.env.example` is kept (public endpoints and tuning
parameters only). Verified free of credentials before commit.

## Recovery note

These files sat on an iCloud-synced Desktop as `compressed,dataless`
placeholders with zero bytes local, and every read returned `EDEADLK`
("Resource deadlock avoided") — `cp`, `rsync`, `ditto`, `dd` and `cat` all
failed. Restarting `bird` and `fileproviderd`, then forcing `brctl download`
per file, made them readable. All 90 files recovered without loss.

Same iCloud trap that forced the SupoClip backend out of `~/Desktop`. Worth
keeping active projects off iCloud-synced paths.
