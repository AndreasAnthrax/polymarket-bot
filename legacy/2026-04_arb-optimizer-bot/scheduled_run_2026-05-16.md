# Polymarket Arbitrage — Scheduled Run Report

**Date:** 2026-05-16 (Saturday)
**Run type:** Automated scheduled task (morning scan summary)
**Status:** ⚠️ STALE CRON OUTPUT — pipeline did not run today

---

## Anomaly: cron output is stale

The 8:00 AM cron (`scan.sh`) does not appear to have executed today. All four
cron artifacts are dated **2026-05-14**, two days behind today's date
(2026-05-16). Reporting and stopping per skill instructions.

| Artifact | Latest timestamp seen | Expected | Gap |
|---|---|---|---|
| `scan_summary.txt` | header line `2026-05-14 21:35` | today | ~2 days |
| `scan_last_run.txt` | `Polymarket scan start: 2026-05-14 21:29:08` / `Scan finished at 2026-05-14 21:29:14` | today | ~2 days |
| `paper_state.json` → `last_run_date` | `2026-05-14` | today | 2 days |
| `paper_state.json` → `last_run_at` | `2026-05-15T01:27:47Z` | today | ~1.3 days |
| `trades.json` | (content `[]`, mtime not checked — bash sandbox unavailable) | today | — |

No entry exists in `paper_state.json.history[]` for either **2026-05-15** or
**2026-05-16**, confirming the paper-sim leg has not booked a day for two
consecutive runs.

> Note: the bash sandbox was unavailable this run, so I could not `stat` the
> files for exact mtimes. The stale dates above come from the file contents
> themselves, which agree with each other.

## Opportunities found

**0.** `trades.json` is `[]` and `scan_summary.txt` reports
`Opportunities found: 0`. However, these are stale figures from
**2026-05-14**, not from today's market state. No 🚨 flag — and no current
read on whether any >3% opportunity exists right now.

## Cluster summary (from the 2026-05-14 run)

- **Markets scanned (live):** 100 via WebSocket; optimizer used 210 priced markets total.
- **Constraint clusters:** 32 mutex clusters.
- **Biggest clusters by leg count:**
  - Cluster 4 — 48 legs (2026 FIFA World Cup winner)
  - Cluster 2 — 16 legs
  - Cluster 3 — 16 legs (2026 NBA Finals winner)
  - Cluster 1 — 6 legs (Harvey Weinstein sentence length)
  - Cluster 30 — 5 legs (2028 GOP nomination)
- **Highest YES-side sums observed (closest to a YES arb, all still below threshold):**
  - 1.034 — Weinstein "no prison time" cluster
  - 1.030 — Weinstein "10–20 years" cluster
  - 1.026 — Weinstein "5–10 years" cluster
  - 1.020 — Carolina Hurricanes Stanley Cup / "Trump out before GTA VI" / "Rihanna album before GTA VI"
  - 1.015 — Montreal Canadiens Stanley Cup
- Threshold is net profit >3% after 2% fees; none of the above clear it.

## Paper-sim status (stale)

| Field | Value |
|---|---|
| Window | 2026-05-07 → 2026-05-21 |
| Starting bankroll | $100.00 |
| Current bankroll | $100.00 |
| Cumulative P&L | $+0.00 (+0.00%) |
| Trades booked | 0 (wins 0 / losses 0) |
| Frozen | false |
| Last run date | 2026-05-14 |
| Last history entry | 2026-05-14 — opps_seen=0, opps_taken=0, deployed=$0, pnl=$0, bankroll_after=$100.00 |

Sim window is still open (today 2026-05-16 is before end_date 2026-05-21), but
no day was booked for 2026-05-15 or 2026-05-16 because the cron didn't run.
Five sim days remain in the window if the cron is brought back today.

## Today's P&L

**Not available.** No run executed today; nothing booked.

## Recommendation

The cron has missed at least two consecutive scheduled runs. Per the skill,
I'm not attempting any repairs from this scheduled-task context. Recommend a
manual run from Terminal:

```
~/Documents/polymarket-bot/scan.sh
```

After that, verify:
- `scan_summary.txt` mtime is fresh
- `paper_state.json.history[]` gains an entry for today
- `crontab -l` still lists the 8:00 AM job (and check `launchd`/system sleep
  schedule — the host may have been asleep at 8:00 AM on both 05-15 and
  05-16, which would explain a two-day gap if `scan.sh` isn't wrapped in a
  catch-up trigger)
