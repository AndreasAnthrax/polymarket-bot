# Polymarket Scheduled Scan — 2026-05-09

## Status: ⚠️ STALE — 8 AM cron did not run today

The scheduled-task agent ran on 2026-05-09 but found **no fresh output from this
morning's 8:00 AM cron job**. All four output files reflect yesterday evening's
scan, not today's.

### Evidence of staleness

| File | Timestamp found inside | Expected |
| --- | --- | --- |
| `scan_summary.txt` (header) | `Polymarket morning scan — 2026-05-08 22:48` | `2026-05-09 08:0X` |
| `scan_last_run.txt` (start line) | `Polymarket scan start: 2026-05-08 22:48:42` | `2026-05-09 08:00:0X` |
| `scan_last_run.txt` (live feed table) | `Polymarket Live Feed — 02:48:42 UTC` | `~12:00 UTC 2026-05-09` |
| `paper_state.json` `last_run_date` | `2026-05-08` | `2026-05-09` |
| `paper_state.json` `last_run_at` | `2026-05-09T02:48:43+00:00` | mid-day UTC 2026-05-09 |
| `paper_state.json` `history[]` | last entry dated `2026-05-08` | a `2026-05-09` row should exist |

The host appears to be on EDT (UTC-4): local `22:48` on May 8 maps to `02:48 UTC`
on May 9. So the most recent pipeline finish was roughly 10:48 PM Thu evening,
not 8 AM Fri morning. Today's morning run is missing.

> Note: I could not `stat` the files for an authoritative mtime — the agent's
> bash sandbox failed to start this run (`Workspace unavailable`). The
> staleness conclusion is based purely on timestamps embedded in the file
> contents, which are unambiguous.

## Last-known-good snapshot (yesterday evening's run)

For reference, here is what the prior run produced. **Do not** treat any of the
following as today's market state.

### Opportunities — `trades.json`
- `[]` — zero arbs above the optimizer's >3% net threshold.

### Optimizer summary — `scan_summary.txt`
- Markets scanned: **208**
- Constraint clusters: **32**
- Opportunities found: **0**
- Status: `OK` (the run itself completed cleanly)

### Cluster summary (from `scan_last_run.txt`)
- 32 mutex clusters total.
- Largest by leg count:
  1. **Cluster 4** — 48 markets (2026 FIFA World Cup winner field)
  2. **Cluster 2** — 16 markets (2026 NHL Stanley Cup winner field)
  3. **Cluster 3** — 16 markets (2026 NBA Finals winner field)
  4. **Cluster 1** — 6 markets (Harvey Weinstein sentence range)
  5. **Cluster 30** — 5 markets (2028 Republican primary subset)
- Remaining 27 clusters are 2–3 leg head-to-heads (mostly 2028 candidate
  duplicates across Dem/Rep/General markets).

### Highest YES-side sums seen in the live feed
None of these crossed the >3% net-profit threshold (and per-leg implied
probabilities are below 1.0 on YES alone, so these are NO-side near-arb candles
showing nominal book overround, not actionable):

| Sum | Market |
| ---: | --- |
| 1.033 | Will MegaETH perform an airdrop by June 30? |
| 1.026 | Will Harvey Weinstein be sentenced to between 10 and 20 years? |
| 1.025 | Will Harvey Weinstein be sentenced to between 5 and 10 years? |
| 1.024 | Will Harvey Weinstein be sentenced to more than 30 years? |
| 1.020 | New Playboi Carti Album before GTA VI? |
| 1.020 | Will Ken Paxton win the 2026 Texas Republican Primary? |
| 1.019 | Will Harvey Weinstein be sentenced to no prison time? |
| 1.017 | Will the Montreal Canadiens win the 2026 NHL Stanley Cup? |
| 1.014 | Will the Vegas Golden Knights win the 2026 NHL Stanley Cup? |

The optimizer correctly found no executable arb — the largest overround was
3.3% gross on a single market (MegaETH airdrop), well under the >3% **net**
(after 2% fees) threshold.

### Paper sim — `paper_state.json` (as of yesterday's run)
- Window: **2026-05-07 → 2026-05-21** (active; today is day 3 of 15)
- Starting bankroll: **$100.00**
- Current bankroll: **$100.00**
- Cumulative P&L: **$0.00 (+0.00%)**
- Trade count: **0** (wins 0, losses 0)
- Frozen: `false`
- Most recent history entry: `2026-05-08 — opps_seen=0, taken=0, deployed=$0, pnl=$0, bankroll_after=$100.00`
- **No entry yet for 2026-05-09** (consistent with the cron not having run today).

### Today's P&L
- Cannot be reported — sim has not booked a 2026-05-09 row.

## 🚨 Flags
- **None for arbs.** No opportunity in `trades.json` (it's empty) and the
  largest sum in the live feed (1.033 gross) is below the >3% net threshold.
- ⚠️ **Pipeline freshness flag:** the morning cron output is missing. This is
  the operational anomaly to address.

## Anomalies and recommendations

1. **The 8 AM cron did not produce fresh output for 2026-05-09.** All four
   output files still reflect the 2026-05-08 22:48 EDT run. This is the second
   anomaly, not just a no-arb morning.
2. **Bash sandbox unavailable.** The agent could not run `stat` to confirm
   mtimes; the staleness call is based on in-file timestamps. If those
   timestamps are somehow misleading (e.g., the cron wrote new data without
   updating its own header), a manual `ls -la ~/Documents/polymarket-bot/scan_*`
   would resolve it in one command.
3. **Recommendation:** per the task's own guardrail, do not attempt repairs
   from this scheduled-task context. Run manually:
   ```
   ~/Documents/polymarket-bot/scan.sh
   ```
   and check `crontab -l` to verify the 8 AM entry is still installed and
   pointing at the right script. Likely culprits: machine asleep at 8 AM,
   `launchd`/`cron` not woken, or a transient failure in `collector_ws.py`
   (the prior run loaded 200 markets cleanly, so the script itself was healthy
   ~10 hours ago).

## Sources
- [scan_summary.txt](computer:///Users/andydominguez/Documents/polymarket-bot/scan_summary.txt)
- [trades.json](computer:///Users/andydominguez/Documents/polymarket-bot/trades.json)
- [paper_state.json](computer:///Users/andydominguez/Documents/polymarket-bot/paper_state.json)
- [scan_last_run.txt](computer:///Users/andydominguez/Documents/polymarket-bot/scan_last_run.txt)
