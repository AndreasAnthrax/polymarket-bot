# Polymarket Scheduled Run — 2026-05-11

**Cron timestamp:** 2026-05-11 08:05 (status: OK, fresh)
**Window day:** 5 of 15 (sim runs 2026-05-07 → 2026-05-21)

## Opportunities

- **Count above threshold (>3% net after 2% fees): 0**
- `trades.json`: `[]`
- Best price-sum seen in live feed: **1.033** on the MegaETH airdrop market (YES 0.354 / NO 0.679) — still under the 3% net threshold once 2% fees are netted out. Other near-misses: Weinstein "no prison time" sum 1.030, Weinstein ">30 yrs" sum 1.025, John Cornyn TX-R primary sum 1.020.
- Nothing to flag with 🚨 this run.

## Cluster summary

- **Markets scanned:** 210
- **Constraint clusters:** 32
- **Biggest clusters by leg count:**
  - Cluster 4 — **48 legs** — 2026 FIFA World Cup winner
  - Cluster 2 — **16 legs** — 2026 NHL Stanley Cup winner
  - Cluster 3 — **16 legs** — 2026 NBA Finals winner
  - Cluster 1 — **6 legs** — Harvey Weinstein sentencing buckets
  - Cluster 30 — **5 legs** — 2028 Trump Jr. cross-market group
- Remaining 27 clusters are 2-leg or 3-leg head-to-head pairs (mostly 2028 candidate YES/NO mirrors).

## Paper sim status

| Metric | Value |
|---|---|
| Status | NO_TRADES |
| Starting bankroll | $100.00 |
| Current bankroll | $100.00 |
| Cumulative P&L | $+0.00 (+0.00%) |
| Trades booked | 0 (wins 0 / losses 0) |
| Frozen | false |
| Today: opps_seen / taken / deployed / P&L | 0 / 0 / $0.00 / $+0.00 |
| Last run | 2026-05-11T12:05:19Z |

Bankroll unchanged since sim opened. Five trading days in, zero opportunities have crossed the floor — the optimizer is fundamentally healthy (210 markets priced, 32 clusters built), markets just aren't mispriced enough this morning.

## Anomalies

- Minor cosmetic oddity in `scan_last_run.txt`: line 7 reads `optimizer.py timed o` followed by `Saved final snapshot. Goodbye.` That looks like a stray fragment from the previous collector teardown bleeding into the log. The actual optimizer run later in the same file completed normally (`Saved 0 opportunities ... → trades.json`) and step [4/4] paper sim ran clean. Not blocking — flagging it only so it doesn't surprise you if it keeps showing up.
- No missing files, no parse errors, no zero-market load. No manual `scan.sh` re-run needed.
