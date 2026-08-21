# Polymarket Arbitrage — Scheduled Run Report

**Date:** 2026-05-19
**Scan window:** 08:00:05 → 08:05:07 (5m02s)
**Status:** ✅ OK — pipeline ran clean, no opportunities

> Note: this report's "canonical" target was `~/Documents/polymarket-bot/scheduled_run_2026-05-19.md`, but that path is stale. The live bot now lives at `~/code/polymarket-bot/` and this report has been written there. See the path-fix section below.

---

## Opportunities Found

**0 opportunities above threshold.** `trades.json` is `[]`.

Optimizer threshold: net profit > 3% after 2% fees. Nothing flagged. No 🚨 today.

Highest within-market YES+NO sums observed (these are "negative edge" — buying both sides costs more than $1):

| Market                                          | YES   | NO    | Sum   |
|-------------------------------------------------|-------|-------|-------|
| New Rihanna Album before GTA VI?                | 0.550 | 0.480 | 1.030 |
| Will Harvey Weinstein be sentenced to 20–…      | 0.063 | 0.965 | 1.028 |
| New Playboi Carti Album before GTA VI?          | 0.540 | 0.480 | 1.020 |
| Will Jesus Christ return before GTA VI?         | 0.490 | 0.520 | 1.010 |
| Trump out as President before GTA VI?           | 0.510 | 0.500 | 1.010 |
| Will China invades Taiwan before GTA VI?        | 0.510 | 0.500 | 1.010 |

(For within-market arb we'd need YES+NO < 0.98 after fees; nothing close.)

## Cluster Summary

**32 mutex clusters across 210 priced markets** (100 active via WebSocket, 210 from the DB universe).

Biggest clusters by leg count:

| Cluster | Legs | Topic                                  |
|---------|------|----------------------------------------|
| 4       | 48   | 2026 FIFA World Cup winner field       |
| 2       | 16   | 2026 NHL Stanley Cup winner field      |
| 3       | 16   | 2026 NBA Finals winner field           |
| 1       | 6    | Weinstein sentencing brackets          |
| 30      | 5    | Trump Jr. 2028 cross-listings          |
| 7       | 3    | Buttigieg 2028 D primary cross-listing |

All other 26 clusters are 2-leg pairs (mostly 2028 D/R primary cross-listings).

YES-side arb (sum of YES across a mutex cluster < threshold) found nothing.
NO-side arb found nothing.

## Paper-Sim Status

**Window:** 2026-05-07 → 2026-05-21 (today is day 13 of 15; **2 days remaining**)

| Metric              | Value           |
|---------------------|-----------------|
| Starting bankroll   | $100.00         |
| Current bankroll    | $100.00         |
| Cumulative P&L      | $+0.00 (+0.00%) |
| Trade count         | 0               |
| Wins / Losses       | 0 / 0           |
| Frozen              | false           |
| Today's status      | NO_TRADES       |
| Today's deployed    | $0.00           |
| Today's P&L         | $+0.00          |
| Last run timestamp  | 2026-05-19T12:05:07+00:00 |

History has 9 entries (every scan day since 2026-05-07), all `opps_seen=0, taken=0, pnl=$0, bankroll=$100`. The sim has been running clean — just hasn't seen anything tradable in the window.

**Window closes in 2 days (2026-05-21).** Likely outcome: sim ends flat at $100, 0 trades — which is a real signal that the >3% net threshold may be too tight for current market conditions, not that the pipeline is broken.

## Anomalies / Notes

1. **Bot has moved.** Today's outputs were written into `~/code/polymarket-bot/`, not the historically referenced `~/Documents/polymarket-bot/`. The Documents path no longer exists. There's also a stale duplicate at `~/Desktop/polymarket-bot/` (last refreshed 2026-05-14, full of `.bak.*` files, snapshots DB, and old `scheduled_run_*.md` files through 2026-05-16). The Desktop copy is **not running** but isn't actively harmful — it just bloats Desktop.
2. **Scheduler is launchd, not cron.** Andy's `crontab -l` correctly shows no polymarket-bot entry, but `~/code/polymarket-bot/launchd.stdout.log` and `launchd.stderr.log` indicate this bot is run by a LaunchAgent (`launchctl list | grep -i polymarket` would confirm the label). The scheduled-task SKILL.md still describes it as a cron job; that wording is now wrong.
3. **No structural problems with the data.** 210 markets loaded, 32 clusters formed, optimizer ran to completion in <5 minutes, paper sim ran idempotently. The "0 opportunities" result is a genuine market state, not a pipeline failure.

## Recommended Path Fix (proposal only — not applied)

See `scheduled_run_2026-05-19_pathfix_proposal.md` in this same directory.
