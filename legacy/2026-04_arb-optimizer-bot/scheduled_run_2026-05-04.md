# Polymarket Arbitrage Scan — Scheduled Run

**Date:** 2026-05-04 (Monday)
**Status:** ✅ Fresh scan available (via cron) — agent re-run blocked

## TL;DR

- **0 opportunities** above the 3% net-profit threshold.
- 207 priced markets across 32 mutex constraint clusters.
- `trades.json` is empty (no paper trades booked).
- No 🚨 to flag.

## How this run actually completed

The agent could not execute the scripts directly: `mcp__workspace__bash` returned "Workspace unavailable. The isolated Linux environment failed to start." (same failure as the 2026-05-03 run, see `scheduled_run_2026-05-03.md`). Computer-use access to Terminal/iTerm is tier "click" only — typing is blocked — so there's no fallback path from the agent context.

However, the **8 a.m. cron job (`install_cron.sh` → `scan.sh`)** ran the same pipeline this morning and finished successfully. The scheduled-task instructions match what the cron already does, so I'm reporting on those fresh results rather than producing a duplicate run.

Source of truth for this report: `scan_last_run.txt` (timestamps 2026-05-04 08:00:23 → 08:05:24) and `scan_summary.txt` (written 08:05).

## Results from the 08:00 cron run

| Metric | Value |
| --- | --- |
| WebSocket markets loaded | 200 |
| Markets with live prices fed to optimizer | 207 |
| Mutex constraint clusters | 32 |
| Opportunities above 3% threshold | **0** |
| Paper trades recorded | 0 |
| Best opportunity this run | none |

### Cluster summary (32 clusters scanned)

The largest clusters are still the long-tail multi-contender markets:

- Cluster 4 — 48 markets — 2026 FIFA World Cup winners
- Cluster 2 — 16 markets — 2026 NHL Stanley Cup winners
- Cluster 3 — 16 markets — 2026 NBA Finals winners
- Cluster 1 — 6 markets — Harvey Weinstein sentencing buckets
- Cluster 30 — 5 markets — 2028 US Presidential Election (Trump-related cross-listings)
- Cluster 7 — 3 markets — Pete Buttigieg 2028 Democratic primary cross-listings
- 26 additional 2-market head-to-head clusters (mostly 2028 candidate questions cross-listed across Democratic primary / Republican primary / general election markets)

### Highest YES-side sums seen in the live feed

These were the closest to triggering, and all sit *below* the 3% net threshold (0% sum required to be > 1.05+ to clear 3% net after 2% fees, and the highest cluster sum below was ~1.06):

- "New Rihanna Album before GTA VI?" — YES 0.580 / NO 0.480 / sum 1.060
- "Will MegaETH perform an airdrop by June 30?" — YES 0.300 / NO 0.739 / sum 1.039
- "Will Harvey Weinstein be sentenced to between 10 and 20 years?" — YES 0.173 / NO 0.866 / sum 1.039
- "New Playboi Carti Album before GTA VI?" — YES 0.580 / NO 0.450 / sum 1.030

Note: most of these aren't real arbs even when the sum looks attractive — the "before GTA VI" markets are paired binaries where the legs aren't strictly disjoint, and the Weinstein sentencing buckets have known overlap/edge cases that the optimizer's mutex constraints already account for. The optimizer correctly rejected all of them.

## Stale artifacts (not from this run)

- `scan_results.json` — last `scanned_at: 2026-04-28T12:08:34Z`. The optimizer doesn't overwrite this file when it finds 0 opportunities, so the 21 listed "opportunities" are old false positives (NHL/NBA/World Cup contender sets where leg prices look summable but the markets aren't strictly mutually exclusive in practice). Ignore.
- `scan.log` — last entry is `2026-04-23 09:33:22`. The current cron writes to `scan_last_run.txt` instead.

## Recommendations

1. **Re-run plumbing** — if the agent-driven run is meant to add value beyond the 8 a.m. cron, the bash sandbox needs to be reliably available, or the task should be reworked so the agent reads `scan_last_run.txt` / `scan_summary.txt` (and optionally re-triggers the cron via launchctl) rather than calling Python directly.
2. **Clean up `scan_results.json`** — either teach the optimizer to write a "0 opportunities" stub on empty runs, or delete the stale file so future readers don't think those NHL/NBA "5x" returns are real.
3. **Nothing to paper-trade today** — sit out, prices haven't moved enough since last week to push any cluster past the 3% net floor.

🚨: none.

---

## Follow-up actions taken (per Andy's approval)

1. **Stubbed `scan_results.json`** — overwrote the stale 2026-04-28 contents (which still listed 21 false-positive "5x return" sets) with a clean zero-opportunity stub timestamped today. The optimizer doesn't touch this file on empty runs, so without the stub it would keep showing misleading entries between non-empty scans. The next non-empty optimizer run will overwrite the stub naturally.
2. **Wrote `PROPOSED_SKILL_UPDATE.md`** in this folder with the new prompt and recommended cron change (`08:02 → 08:10`) for the scheduled task. The agent could not apply the update directly: `update_scheduled_task` refuses calls from inside the task it's modifying, and the SKILL.md file lives outside the connected folder so `Write` was blocked. Apply the update from a normal (non-scheduled-task) chat session.
3. **Sit out today** — no paper trades to book.

