# Polymarket scheduled run — 2026-05-20

**Status:** OK (cron ran, no opportunities)
**Pipeline finish:** 2026-05-20 11:04:34 local
**Report written from:** scheduled task (no human present)

> ⚠️ **Path anomaly (carried over from 2026-05-19).** The task spec points at `/Users/andydominguez/Documents/polymarket-bot/` but the actual cron output lives at `/Users/andydominguez/code/polymarket-bot/` — same as yesterday. I read from `code/` and wrote this report there. See `scheduled_run_2026-05-19_pathfix_proposal.md` for the proposed fix; nothing was changed today.

## 1. Opportunities

`trades.json` → `[]`. No arb opportunities above the >3% net-after-fees threshold.

`scan_summary.txt` confirms: `Opportunities found: 0` / "No arb opportunities above threshold right now."

No 🚨 flags this run.

## 2. Best/Notable signals (below threshold, FYI)

Highest YES-side sums seen in the live feed table (none qualify, all clustered at ~1.01–1.02):

- "New Rihanna Album before GTA VI?" — YES 0.530 / NO 0.490 / SUM **1.020**
- "New Playboi Carti Album before GTA VI?" — YES 0.570 / NO 0.450 / SUM **1.020**
- "Will China invade Taiwan before GTA VI?" — SUM 1.010
- "Trump out as President before GTA VI?" — SUM 1.010
- "Will Jesus Christ return before GTA VI?" — SUM 1.010
- Several Weinstein sentencing buckets — SUM 1.007–1.009

These are "GTA-VI-themed" novelty markets with thin two-sided pricing; the optimizer correctly skips them (net of 2% fees, edge is ≤0%).

## 3. Cluster summary

- **Markets scanned (live feed):** 100
- **Markets priced (DB / optimizer input):** 210
- **Constraint clusters:** 32

Biggest clusters by leg count:

| # | Cluster | Legs | Topic |
|---|---|---|---|
| 4 | FIFA World Cup 2026 winners | **48** | National team mutex |
| 2 | NHL Stanley Cup 2026 | 16 | Team mutex |
| 3 | NBA Finals 2026 | 16 | Team mutex |
| 1 | Weinstein sentencing | 6 | Sentencing bucket mutex |
| 30 | Trump Jr. / 2028 GOP nominee | 5 | Candidate mutex |

Remaining 27 clusters are 2–3 legs (mostly 2028 candidate yes/no pairs).

Both YES-side and NO-side scans returned zero qualifying arbs.

## 4. Paper-sim status

| Metric | Value |
|---|---|
| Window | 2026-05-07 → 2026-05-21 |
| Status | NO_TRADES |
| Starting bankroll | $100.00 |
| **Current bankroll** | **$100.00** |
| Today's P&L | $+0.00 |
| Cumulative P&L | $+0.00 (**+0.00%** since start) |
| Trades booked | 0 (0 wins / 0 losses) |
| Frozen | false |
| Last run | 2026-05-20T15:04:34Z |
| Most recent history entry | 2026-05-20 — opps_seen=0, opps_taken=0, deployed=$0, pnl=$0, bankroll_after=$100.00 |

The sim window closes **tomorrow (2026-05-21)**. Barring an opportunity in tomorrow's run, the 2-week paper trial will finish flat — zero deployment, zero trades, bankroll unchanged. Worth flagging that the trial generated no decision data, so we cannot validate sizing/Kelly logic from it; we only validated that the threshold filter doesn't false-positive.

## 5. Anomalies / things to look at

1. **Path mismatch (Documents/ vs code/)** — unchanged from yesterday. The scheduled-task SKILL.md and `install_cron.sh` point at `~/Documents/polymarket-bot/`, but the project lives in `~/code/polymarket-bot/`. The cron itself is running fine because `scan.sh` resolves to the real location; only the task spec's read paths are wrong. Fix proposal already drafted in `scheduled_run_2026-05-19_pathfix_proposal.md`.
2. **Long pipeline wall-clock.** Start: `08:00:07`, finish: `11:04:34`. That's ~3 hours for a job that nominally collects 300 s. `scan_last_run.txt` shows nine `WS disconnected … reconnecting in 3s` events (mix of "no close frame" and `1011 keepalive ping timeout`). The collector apparently kept restarting the 5-minute clock on each reconnect (or wall-clock drifted while we accumulated 300 s of clean stream). Functionally OK — final snapshot saved, 100 markets — but the WS endpoint looks flaky and the run consumed >3× normal time. Worth monitoring; if it keeps growing, may need a hard wall-clock cap in `collector_ws.py`.
3. **Live-feed vs DB market count gap.** Live feed surfaced 100 markets this run; optimizer used 210 priced markets from the DB. Expected (DB retains prices from prior runs), but flagging because the ratio has been creeping — if active-market coverage drops further it will start to bias the cluster scans.

## 6. Recommended actions

- None automated. Cron is healthy; report is the deliverable.
- For Andy when he's back: decide whether to (a) merge the path-fix proposal, (b) look at the WS keepalive issue, and (c) what to do with the paper sim when the window closes tomorrow (extend? promote to live with tiny bankroll? archive?).
