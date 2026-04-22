# Polymarket Scheduled Scan Report — 2026-05-07

## Status: ✅ OK (manual run, post-cron-miss)

This report supersedes the earlier draft in this same file. The 8:00 AM cron did **not** fire today (root cause: macOS launchd did not start `cron` on schedule — verified via `launchctl list | grep cron` returning empty, despite `caffeinate` keeping the laptop awake for 45+ hours, ruling out sleep). After detection, `scan.sh` was kicked off manually and completed cleanly at 09:47:39.

A `launchd` plist (`~/Library/LaunchAgents/com.andy.polymarket-scan.plist`, daily 08:00 local) has been written to replace the cron entry going forward. Bootstrap commands left for manual execution.

---

## Scan results — 2026-05-07 09:47

- **Status:** OK
- **Markets scanned:** 200 (live via WebSocket collector); optimizer used 207 priced markets
- **Constraint clusters:** 32
- **Opportunities found:** 0
- **`trades.json`:** `[]`
- **🚨 flag (>3% net profit):** none

### Cluster summary

Largest clusters by leg count (from `scan_last_run.txt`):

1. Cluster 4 — **48 markets** (FIFA World Cup 2026 — country winners)
2. Cluster 2 — **16 markets** (NHL Stanley Cup 2026)
3. Cluster 3 — **16 markets** (NBA Finals 2026)
4. Cluster 1 — **6 markets** (Harvey Weinstein sentencing brackets)
5. Cluster 30 — **5 markets** (2028 GOP nomination subset)
6. Cluster 7 — 3 markets (Pete Buttigieg cross-listings)
7. Plus 26 additional 2-market clusters (mostly 2028 candidate pairs across Democratic-nomination / GOP-nomination / general-election markets)

### Highest YES-side sums seen

The optimizer rejects anything where `YES_sum + fees < threshold`. Today's top YES-sum candidates:

| Cluster / leg | YES | NO | Sum |
|---|---|---|---|
| Will MegaETH perform an airdrop by June 30? | 0.450 | 0.590 | **1.040** |
| Will Harvey Weinstein be sentenced to between 10 and… | 0.171 | 0.860 | **1.031** |
| Will Harvey Weinstein be sentenced to between 5 and… | 0.053 | 0.972 | **1.025** |
| Will Ken Paxton win the 2026 Texas Republican Primary | 0.620 | 0.400 | **1.020** |
| Several "before GTA VI?" / 2026 sports markets | — | — | 1.010 |

All below the >3% net-after-2%-fees threshold (you need ~5%+ raw spread to clear that), so the optimizer's reject decision is correct. The 1.040 MegaETH market would have been the closest to the line if fees were lower — worth keeping an eye on, but not actionable today.

---

## Paper sim — Day 1 of 14 ✅

The bankroll-tracking sim opened today as designed. `paper_state.json` was initialized.

| Field | Value |
|---|---|
| Window | **2026-05-07 → 2026-05-21** (14-day sim) |
| Starting bankroll | $100.00 |
| Current bankroll | $100.00 |
| Cumulative P&L | $0.00 (+0.00%) |
| Trade count | 0 (0 wins / 0 losses) |
| Frozen | false |
| Today (history[0]) | opps_seen=0, opps_taken=0, deployed=$0.00, P&L=$+0.00 |

`scan_summary.txt` correctly contains the appended `──────── paper sim ────────` block. Status `NO_TRADES` is the expected state when `trades.json` is `[]`.

---

## Anomalies / actions

1. **Cron miss at 08:00 today.** Confirmed via empty `launchctl list | grep cron`, no `scan.log` entry for today, all output mtimes prior to manual run were 2026-05-06. Not a sleep issue (caffeinate held the system awake). Standard Sequoia cron-on-launchd flake.
2. **Manual scan.sh completed cleanly at 09:47:39** — all four output files (`scan_summary.txt`, `trades.json`, `scan_last_run.txt`, `paper_state.json`) written this morning.
3. **launchd plist staged but not yet loaded.** `~/Library/LaunchAgents/com.andy.polymarket-scan.plist` is on disk. Andy to run the cron-removal + `launchctl bootstrap` + `launchctl print` triplet manually before tomorrow morning so we don't double-fire (cron + launchd) or miss-fire again.
4. **First-day-of-window catch was a near miss.** If today's miss had gone unnoticed and `paper_sim.py` had run on day 2 instead of day 1, the bankroll window would still mathematically open on the 7th but with one missing day in `history[]`. Confirmed it correctly recorded today as day 1 once scan ran, so the window is intact.

No further repairs needed from this report. Resume normal monitoring tomorrow morning — first launchd-driven fire expected at 2026-05-08 08:00 local once the bootstrap commands are run.
