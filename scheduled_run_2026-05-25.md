# Polymarket scheduled-task report — 2026-05-25

## TL;DR

- **Cron did NOT run today.** No file under `/Users/andydominguez/code/polymarket-bot/`
  was refreshed on 2026-05-25. `scan_summary.txt` still dates to 2026-05-23,
  `scan_last_run.txt` ends at the 2026-05-24 08:07 run (which itself failed
  with an optimizer timeout), and `paper_state.json` was last touched
  2026-05-21T12:05Z.
- **Opportunities found this run: 0** (no run happened; carry-forward
  `trades.json` is `[]`).
- **Paper sim: FROZEN.** Window 2026-05-07 → 2026-05-21 closed 4 days ago.
  Final bankroll **$100.00 / $100.00** starting, cumulative P&L **$+0.00
  (+0.00%)**, 0 trades booked. No new entry today (expected — sim closed).
- **Anomaly: cron not firing + stale path bug persists.** Same
  `Documents/polymarket-bot` vs `code/polymarket-bot` path mismatch flagged
  in the 2026-05-19 and 2026-05-24 reports. Today's stderr line from launchd
  (still showing operation-not-permitted on the `Documents/` path) is the
  most likely root cause for the cron no-op.
- **Per task instructions:** stale outputs → report and stop. Not attempting
  any repair from this scheduled-task context.

No 🚨 net-profit > 3% opportunities to flag (no fresh data; carry-forward
`trades.json` is empty).

## 1. scan_summary.txt — STALE (2 days old)

Header reads `Polymarket morning scan — 2026-05-23 10:05`. No new write
today. Payload carried over (last known good run, 2026-05-23):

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

## 2. trades.json — empty (and stale)

```
[]
```

File predates today's missing run. Zero opportunities either way — nothing
to act on.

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

Most recent `history[]` entry (also the final entry — no new write today,
as expected when sim is frozen):

```json
{ "date": "2026-05-21", "opps_seen": 0, "opps_taken": 0,
  "deployed_$": 0, "pnl_$": 0, "bankroll_after_$": 100.0 }
```

**Two-week paper window ran to completion with 0 opportunities, 0 trades,
$0 P&L** — i.e., the optimizer's > 3% threshold yielded nothing across the
entire 11 scanned days in the window.

## 4. scan_last_run.txt — cluster summary

Today's run did not execute. The most recent run captured in this file is
yesterday's (2026-05-24 08:07:50), which itself terminated at
`optimizer.py timed out or failed (60s budget)`. Using yesterday's data
for the cluster summary because the task asks for one and there is no
fresher signal available.

- **Collector phase (2026-05-24, 14:24 UTC):** 100 markets, 5 WS
  reconnects in a 300 s window
- **Optimizer phase (2026-05-24):** did not complete (60 s budget exceeded)
- **Last successful optimizer (2026-05-23):** 210 markets, 32 mutex clusters

Biggest clusters by leg count (from 2026-05-23 successful run, carried
through 2026-05-24 report — no new cluster data today):

| # | Legs | Topic |
|---|---|---|
| 4 | 48 | FIFA World Cup 2026 winner |
| 2 | 16 | NHL Stanley Cup 2026 winner |
| 3 | 16 | NBA Finals 2026 winner |
| 1 | 6  | Harvey Weinstein sentence bracket |
| 30 | 5 | 2028 Republican presidential nominee |

Highest per-market SUM (YES + NO) seen in yesterday's collector snapshot
— these are individual-market quoting inefficiencies (AMM overround),
not cluster YES sums, and **not arb-tradeable on their own**:

| SUM | YES | NO | Market |
|---|---|---|---|
| 1.076 | 0.090 | 0.986 | Weinstein sentenced 5–10 yrs |
| 1.053 | 0.081 | 0.972 | Weinstein sentenced < 5 yrs |
| 1.045 | 0.077 | 0.968 | Weinstein sentenced 10–20 yrs |
| 1.039 | 0.160 | 0.879 | MegaETH airdrop by Jun 30 |
| 1.036 | 0.132 | 0.904 | Weinstein sentenced 20–30 yrs |

Cluster YES-sum data for today is unavailable (no run).

## 5. Anomalies & recommendations

1. **Cron did not fire today (or fired into a no-op).** `scan_last_run.txt`
   ends at 2026-05-24 08:07:50 — no 2026-05-25 entry. `scan.log` ends
   well before today. `paper_state.json.last_run_at` is still 2026-05-21Z.
   The 08:00 launchd job appears to have either not triggered or failed
   silently before the `tee` step that writes `scan_last_run.txt`.
   → **Recommend a manual `~/Documents/polymarket-bot/scan.sh` run** (or
   whichever path is currently live) to land today's outputs.
2. **Path mismatch in launchd plist persists** (3rd consecutive report
   flagging this — see 2026-05-19, 2026-05-24). `launchd.stderr.log` still
   shows
   `/bin/bash: /Users/andydominguez/Documents/polymarket-bot/scan.sh: Operation not permitted`
   and python errors against `Documents/polymarket-bot/{collector_ws,optimizer}.py`.
   The actual live tree is at `/Users/andydominguez/code/polymarket-bot/`.
   The scheduled-task spec also still points at `Documents/`. The fact
   that 2026-05-24's run *did* land its collector output in `code/` shows
   something has been partially reconciled, but the launchd plist itself
   is still misconfigured and that's a plausible reason today's job did
   nothing. → **Recommend reconciling once and for all**: either move the
   project back into `Documents/polymarket-bot/`, or update the launchd
   plist + `install_cron.sh` + the scheduled-task spec to point at
   `code/polymarket-bot/`. Not attempting any repair from this context.
3. **Three consecutive degraded mornings.** 2026-05-23 ran clean (0
   opps), 2026-05-24 optimizer timed out, 2026-05-25 produced no
   output. The pipeline is trending toward fully unattended failure.
4. **Paper sim still closed.** Window ended 2026-05-21. If the intent is
   to continue paper-trading, extend the window via `paper_sim_config.json`
   or graduate to executor mode (Month 5 per the optimizer's "Next step"
   line). Out of scope for this scheduled run.

## Files touched

- Read: `scan_summary.txt`, `trades.json`, `paper_state.json`,
  `scan_last_run.txt`, `scan.log`, `launchd.stdout.log`,
  `launchd.stderr.log`, `scheduled_run_2026-05-24.md` — all under
  `/Users/andydominguez/code/polymarket-bot/`.
- Note: task spec pointed at `/Users/andydominguez/Documents/polymarket-bot/`,
  which does not exist on disk; read from `code/polymarket-bot/` instead.
- Wrote: this report only.
- Did NOT modify: `scan_results.json`, cron, launchd plist, or any
  Python source.
