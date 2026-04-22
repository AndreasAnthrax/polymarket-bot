# Polymarket Scheduled Run Report — 2026-05-13

## ⚠️ Anomaly: Cron output is stale (2 days behind)

**Today is 2026-05-13, but the latest cron outputs are dated 2026-05-11.** The 8:00 AM `scan.sh` job has not produced fresh artifacts in the last 48 hours.

Stale-file evidence:

- `scan_summary.txt` header line: `Polymarket morning scan — 2026-05-11 08:05`
- `scan_last_run.txt` start line: `Polymarket scan start: 2026-05-11 08:00:18`; finish line: `Scan finished at 2026-05-11 08:05:19`
- `paper_state.json` `last_run_date: "2026-05-11"`, `last_run_at: "2026-05-11T12:05:19.060758+00:00"`
- `paper_state.json` `history[]` last entry is `2026-05-11` (also missing 2026-05-09 and 2026-05-10 — see note below)

**Recommendation:** run `~/Documents/polymarket-bot/scan.sh` manually from a Terminal to refresh outputs. Per the skill, this scheduled-task context cannot execute `/opt/homebrew/bin/python3.11` nor type into a tier-restricted terminal, so I am not attempting repairs here. Worth also checking `crontab -l` and the Mac's sleep/power schedule to see why the 8 AM job did not fire on 2026-05-12 or 2026-05-13.

## Opportunities found (from 2026-05-11 stale snapshot)

- `trades.json` = `[]` → **0 opportunities** above the >3% net-profit threshold.
- No 🚨 flags. Nothing to flag at all this morning, but the data is two days old.

## Cluster summary (from 2026-05-11 stale snapshot)

- **Markets priced:** 210
- **Constraint clusters:** 32 mutex clusters
- **Biggest clusters by leg count:**
  - Cluster 4 — 48 markets (FIFA 2026 World Cup winners)
  - Cluster 2 — 16 markets (2026 NHL Stanley Cup winner)
  - Cluster 3 — 16 markets (2026 NBA Finals winner)
  - Cluster 1 — 6 markets (Harvey Weinstein sentencing brackets)
  - Cluster 30 — 5 markets (2028 US Presidential election — Trump-family slate)
  - Remaining clusters (5–32) are 2–3 markets each, mostly 2028 nominee head-to-heads.

**Highest YES-side SUMs observed in the live feed table** (closest things to arb signals, all still below the 3% post-fee threshold so none triggered):

- `Will MegaETH perform an airdrop by June 30?` — SUM 1.033
- `Will Harvey Weinstein be sentenced to no prison time…` — SUM 1.030
- `Will Harvey Weinstein be sentenced to more than 30 y…` — SUM 1.025
- `Will Harvey Weinstein be sentenced to between 10 and…` — SUM 1.020
- `New Playboi Carti Album before GTA VI?` — SUM 1.020
- `Will John Cornyn win the 2026 Texas Republican Prima…` — SUM 1.020
- `Will Harvey Weinstein be sentenced to between 5 and…` — SUM 1.019

None of these crossed the optimizer's net-profit > 3% threshold after the 2% fee assumption. The optimizer printed `No opportunities above threshold right now.` for both YES-side and NO-side scans.

## Paper-sim status (stale — last update 2026-05-11)

| Field | Value |
| --- | --- |
| Window | 2026-05-07 → 2026-05-21 |
| Starting bankroll | $100.00 |
| Current bankroll | $100.00 |
| Cumulative P&L | $+0.00 (+0.00%) |
| Trade count | 0 (wins 0, losses 0) |
| Frozen | false |
| Last run | 2026-05-11 |
| Today's P&L | n/a — sim did not run today |

Sim window is still open (today 2026-05-13 ≤ end 2026-05-21), but it has not advanced since 2026-05-11. Bankroll is therefore unchanged at $100.00.

### Additional anomaly in paper_state history

`history[]` only contains entries for `2026-05-07`, `2026-05-08`, and `2026-05-11`. There are **no entries for 2026-05-09 or 2026-05-10**. Possible causes:

- Cron missed those days too (weekend? sleep? laptop closed?).
- Or `paper_sim.py` only appends to history on days something happened, but the existing $0/$0 entries on 05-07/05-08 argue against that.

Either way the gap reinforces the recommendation to inspect the cron / power schedule.

## Bottom line

- **No arb opportunities to act on** — but the data is from 2026-05-11, not today.
- **Cron has not run on 2026-05-12 or 2026-05-13.** Manual `~/Documents/polymarket-bot/scan.sh` run recommended before relying on these numbers.
- Paper-sim bankroll remains at the starting $100.00; window closes 2026-05-21.
