# Polymarket Arbitrage Scan — Scheduled Run Report

**Date:** 2026-05-08
**Run by:** scheduled task `polymarket-arbitrage-paper-trading-scan`
**Pipeline source:** manual `~/Documents/polymarket-bot/scan.sh` at 22:43:42 local (cron did not fire at 08:00 — see "Anomalies")

---

## TL;DR

- **Status:** OK ✅
- **Opportunities found:** 0
- **🚨 >3% net-profit flags:** none
- **Paper sim:** Day 2 of 14, bankroll **$100.00** (flat), cumulative P&L **+0.00%**
- **Recommended action:** none; investigate why the 8 AM cron didn't fire (see Anomalies)

---

## 1. Opportunities

`trades.json` is `[]` — the optimizer found zero arbitrage opportunities clearing the **>3% net-profit after 2% fees** threshold.

**Best opportunity this run:** none.

The closest the live feed got to actionable was the **MegaETH airdrop by June 30** market with a YES+NO sum of **1.033** — still well below the round-trip fee floor.

---

## 2. Cluster summary

- Markets scanned (collector): **200** live
- Markets priced (optimizer): **208** (one more than yesterday's 207)
- Constraint clusters: **32** (unchanged)

Largest clusters by leg count:

| # | Size | Topic |
|---|---|---|
| Cluster 4 | 48 markets | 2026 FIFA World Cup winners |
| Cluster 2 | 16 markets | 2026 NHL Stanley Cup winners |
| Cluster 3 | 16 markets | 2026 NBA Finals winners |
| Cluster 1 | 6 markets | Harvey Weinstein sentencing buckets |
| Cluster 30 | 5 markets | 2028 Republican presidential nominee (secondary) |

The remaining ~26 clusters are all 2- or 3-market YES/Election pairs that consistently sum to ≈1.001–1.002.

### Highest YES-side sums seen in the live feed

| Market | YES sum |
|---|---|
| Will MegaETH perform an airdrop by June 30? | **1.033** |
| Will Harvey Weinstein be sentenced to between 10 and… | 1.026 |
| Will Harvey Weinstein be sentenced to between 5 and … | 1.025 |
| Will Harvey Weinstein be sentenced to more than 30 y… | 1.024 |
| Will Ken Paxton win the 2026 Texas Republican Primary | 1.020 |
| New Playboi Carti Album before GTA VI? | 1.020 |
| Will Harvey Weinstein be sentenced to no prison time… | 1.019 |
| Will the Montreal Canadiens win the 2026 NHL Stanley Cup? | 1.017 |
| Will the Vegas Golden Knights win the 2026 NHL Stanley Cup? | 1.014 |
| Will Harvey Weinstein be sentenced to between 20 and… | 1.011 |

None of these survive the 2% fee deduction, which is consistent with the optimizer reporting 0 opportunities. The Weinstein sentencing cluster is now sitting at the edge of being interesting (sum ≈1.04 across 6 buckets) — worth watching if it widens further.

---

## 3. Paper-sim status

- **Window:** 2026-05-07 → 2026-05-21 (Day 2 of 14)
- **Starting bankroll:** $100.00
- **Current bankroll:** $100.00
- **Cumulative P&L:** $+0.00 (**+0.00%**)
- **Trades booked:** 0 (wins 0, losses 0)
- **Frozen:** false
- **Last run:** 2026-05-08 (recorded at `2026-05-09T02:48:43Z`, i.e. 22:48 local)
- **Today's history entry:** `{date: 2026-05-08, opps_seen: 0, opps_taken: 0, deployed: $0, pnl: $0, bankroll_after: $100.00}`

The sim is healthy and recording daily entries; it just has nothing to deploy capital on yet.

---

## 4. Anomalies

1. **8:00 AM cron did not fire today.** The pipeline only ran tonight at 22:43, after Andy invoked `scan.sh` manually. Worth checking:
   - `crontab -l | grep scan.sh` — is the entry still installed?
   - Was the Mac asleep / off AC / lid closed at 08:00? `cron` won't wake the system; if you need wake-from-sleep, you'd need `launchd` with `StartCalendarInterval` + `pmset` wake schedule.
   - Look at `~/Library/Logs/polymarket-bot/` (or wherever `scan.sh` redirects stdout/stderr) for any 08:00 entries — if there are none at all, the job didn't fire; if there's a partial log, something failed mid-pipeline.
2. The 2026-05-09 UTC timestamp inside `paper_state.json` (`last_run_at: 2026-05-09T02:48:43+00:00`) is correct — that's 22:48 on 2026-05-08 in your local time. Not an anomaly, just flagging it so it doesn't look like a date-skew bug on next read.

---

## Summary line for chat

✅ Manual scan ran cleanly at 22:48 local. 208 markets / 32 clusters / 0 opps. Paper sim Day 2: $100.00 flat. No 🚨 flags. Cron itself didn't fire at 08:00 — recommend checking crontab + sleep state.
