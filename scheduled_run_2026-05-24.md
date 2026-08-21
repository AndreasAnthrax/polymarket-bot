# Polymarket scheduled-task report — 2026-05-24

## TL;DR

- **Cron fired** at 08:07:50 (slightly late vs. 08:00 nominal) and the collector
  ran, but **optimizer.py timed out at the 60 s budget**. As a result, today's
  downstream files (`scan_summary.txt`, `trades.json`, `paper_state.json`,
  `paper_sim_summary.txt`) were **NOT refreshed** today — what we're reading
  here is yesterday's optimizer output plus today's collector log.
- **Opportunities found this run: 0** (optimizer never completed; previous
  successful run on 2026-05-23 also returned `[]`).
- **Paper sim: FROZEN.** Window 2026-05-07 → 2026-05-21 ended 3 days ago.
  Final bankroll $100.00 / $100.00 starting, cumulative P&L **$+0.00 (+0.00%)**,
  0 trades booked. No new history entries today (expected — sim is closed).
- **Anomaly: path mismatch.** The scheduled-task file points at
  `/Users/andydominguez/Documents/polymarket-bot/…`, but the live pipeline
  writes to `/Users/andydominguez/code/polymarket-bot/…`. The launchd cron
  itself also has stale `Documents/` paths in `launchd.stderr.log` (see below)
  but appears to have been updated/relinked at some point — today's run
  finished its collector phase, so something is pointing at `code/` now.
  Reading from `code/polymarket-bot/` to compile this report.

No 🚨 net-profit > 3% opportunities to flag this run.

## 1. scan_summary.txt — STALE

Header still reads `Polymarket morning scan — 2026-05-23 10:05`. Today's
optimizer never wrote a new summary because step 2 timed out.
Yesterday's payload (carried over):

```
Status: OK
Markets scanned: 210
Constraint clusters: 32
Opportunities found: 0
No arb opportunities above threshold right now.

──────── paper sim ────────
Status: FROZEN
Window: 2026-05-07 → 2026-05-21
Starting bankroll: $100.00
Current bankroll:  $100.00
Cumulative P&L:    $+0.00 (+0.00%)
Trades booked:     0 (wins 0, losses 0)
Today: opps_taken=0, deployed=$0.00, P&L=$+0.00
FROZEN: window ended 2026-05-21
```

## 2. trades.json — empty

```
[]
```

Whether this `[]` was rewritten today is moot — the optimizer never reached
its save step, so the file is at minimum stale (last meaningful write was
yesterday's "Saved 0 opportunities" line). Either way, **zero opportunities
to act on.**

## 3. paper_state.json — frozen, final

| Field | Value |
|---|---|
| start_date | 2026-05-07 |
| end_date | 2026-05-21 |
| starting_bankroll | $100.00 |
| **bankroll** | **$100.00** |
| **cumulative_pnl** | **$+0.00** (+0.00%) |
| trade_count | 0 |
| wins / losses | 0 / 0 |
| skipped_below_floor | 0 |
| last_run_date | 2026-05-21 |
| last_run_at | 2026-05-21T12:05:07Z |
| **frozen** | **true** — "window ended 2026-05-21" |

Most recent `history[]` entry:

```json
{ "date": "2026-05-21", "opps_seen": 0, "opps_taken": 0,
  "deployed_$": 0, "pnl_$": 0, "bankroll_after_$": 100.0 }
```

No new entry today (expected — sim is dormant beyond `end_date`). The
two-week paper window ran to completion with **zero opportunities, zero
trades, zero P&L** — exactly as the optimizer's > 3 % threshold has produced
for every day in the sim window.

## 4. scan_last_run.txt — cluster summary

Today's collector ran (300 s, 5 WS reconnects — see anomalies). The
optimizer phase never completed today, so the cluster output below is from
**yesterday's (2026-05-23) successful invocation** preserved in
`scan.log` — using it because the task asks for a cluster summary and
today's run has none.

- **Clusters:** 32 mutex clusters across 210 priced markets
- **Biggest clusters by leg count:**

  | # | Legs | Topic |
  |---|---|---|
  | 4 | 48 | FIFA World Cup 2026 winner |
  | 2 | 16 | NHL Stanley Cup 2026 winner |
  | 3 | 16 | NBA Finals 2026 winner |
  | 1 | 6 | Harvey Weinstein sentence bracket |
  | 30 | 5 | 2028 Republican presidential nominee |

- **YES-side sums** (the optimizer's per-cluster YES sums for today are
  unavailable because the optimizer didn't run). For reference, the highest
  **per-market** SUM (YES + NO) seen in today's live-feed snapshot
  (08:24 UTC) — these are individual market quoting inefficiencies, not
  cluster YES sums, but they're the closest signal available:

  | SUM | YES | NO | Market |
  |---|---|---|---|
  | 1.076 | 0.090 | 0.986 | Weinstein sentenced 5–10 yrs |
  | 1.053 | 0.081 | 0.972 | Weinstein sentenced < 5 yrs |
  | 1.045 | 0.077 | 0.968 | Weinstein sentenced 10–20 yrs |
  | 1.039 | 0.160 | 0.879 | MegaETH airdrop by Jun 30 |
  | 1.036 | 0.132 | 0.904 | Weinstein sentenced 20–30 yrs |
  | 1.034 | — | — | Weinstein no prison time (yesterday's snapshot) |

  None of these are arb-tradeable on their own (the spread is the
  YES + NO overround paid to the AMM, not free money) — they're just the
  noisiest quotes today.

## 5. Anomalies & recommendations

1. **Optimizer timeout** (today, 08:24 UTC). `scan_last_run.txt` ends with
   `optimizer.py timed out or failed (60s budget).` The downstream files
   (`scan_summary.txt`, `trades.json`, `paper_state.json`) therefore did not
   get refreshed. → **Recommend a manual `~/Documents/polymarket-bot/scan.sh`
   run** (or whichever path is currently live) so today's outputs land before
   the next cron tick.
2. **Path mismatch in launchd / task spec.** `launchd.stderr.log` shows
   historical failures of the form
   `/bin/bash: /Users/andydominguez/Documents/polymarket-bot/scan.sh:
   Operation not permitted` and Python errors against
   `/Users/andydominguez/Documents/polymarket-bot/{collector_ws,optimizer}.py`.
   The actual live tree is at `/Users/andydominguez/code/polymarket-bot/`.
   The scheduled-task spec also still points at `Documents/polymarket-bot`.
   → **Recommend reconciling the path** (either move the project back into
   `Documents/polymarket-bot/`, or update `install_cron.sh` and the
   scheduled-task spec to use `code/polymarket-bot/`). Not attempting any
   repair from this scheduled-task context per the task instructions.
3. **WebSocket churn.** Today's collector logged 5 disconnect/reconnect
   cycles in a 300 s window (`WS disconnected (no close frame received or
   sent), reconnecting in 3s…`). Per-snapshot data still landed (100
   markets), but the churn likely ate enough wall-clock budget to be a
   contributing factor in the optimizer's 60 s timeout downstream.
4. **Paper sim closed.** Window ended 2026-05-21. If the intent is to
   continue paper-trading, the sim window needs to be extended (edit
   `paper_sim_config.json`) or the sim graduates to executor mode (Month 5
   per optimizer's "Next step" line). Out of scope for this scheduled run.

## Files touched

- Read: `scan_summary.txt`, `trades.json`, `paper_state.json`,
  `scan_last_run.txt`, `scan.log`, `launchd.stderr.log` — all under
  `/Users/andydominguez/code/polymarket-bot/`.
- Wrote: this report only.
- Did NOT modify: `scan_results.json`, cron, or any Python source.
