# Polymarket Scheduled Scan Report — 2026-05-28

## Status: OK (no opportunities)

## Opportunities
- **Found: 0** above the 3% net-profit threshold (after 2% fees).
- `trades.json` is empty (`[]`).
- No 🚨 flags this run.

## Optimizer / Cluster Summary
- 100 live markets priced; optimizer scanned across **32 mutex clusters**.
- Biggest clusters by leg count:
  - Cluster 4 — 48 markets (2026 FIFA World Cup winners)
  - Cluster 2 — 16 markets (id 553837…)
  - Cluster 3 — 16 markets (id 553857…)
  - Cluster 1 — 6 markets (Harvey Weinstein sentencing brackets)
  - Cluster 30 — 5 markets (id 561978…)
- Highest individual-market YES+NO sums observed in the live feed (none cluster-wide above threshold):
  - Weinstein "less than 5 years" — 1.071
  - Weinstein "no prison time" — 1.062
  - Weinstein "more than 30 years" — 1.030
  - MegaETH airdrop by June 30 — 1.024
  - Weinstein "between 5 and 10 years" — 1.028
- Optimizer message: "No opportunities above threshold right now. Threshold: net profit > 3% after 2% fees."

## Paper-Sim Status
- **Window closed.** `frozen: true`, reason `window ended 2026-05-21`.
- Window: 2026-05-07 → 2026-05-21.
- Starting bankroll: $100.00
- Final bankroll: $100.00
- Cumulative P&L: **$+0.00 (+0.00%)**
- Trades booked: 0 (wins 0, losses 0)
- Today: opps_taken=0, deployed=$0.00, P&L=$+0.00
- Most recent history entry: 2026-05-21 — opps_seen 0, opps_taken 0, bankroll_after $100.00.
- The sim never took a trade across the entire 15-day window — every daily entry shows opps_seen=0.

## Anomalies / Observations
1. **File-path drift vs task spec.** The task instructs reading from `/Users/andydominguez/Documents/polymarket-bot/`, but that directory does not exist. The active cron outputs live at `/Users/andydominguez/code/polymarket-bot/` (where `scheduled_run_2026-05-25.md` also resides). Report written to `code/polymarket-bot/` to stay consistent with prior runs. Recommend updating the task spec to point at the real path, or symlinking `~/Documents/polymarket-bot → ~/code/polymarket-bot`.
2. **Collector ran ~85 min instead of the labeled 300 s.** `[timing] collector: 5087s` — scan started 08:01:46 and finished 09:26:35. Likely caused by the WebSocket reconnect loop (≥5 disconnects logged, including a 1011 keepalive ping timeout). The summary header now reads 09:26 instead of the ~08:05 finish referenced in the task description. Worth investigating the WS keepalive / reconnect behavior in `collector_ws.py` — this is wall-clock waste even though the data still landed.
3. **Paper sim never fired a single trade across its full 2-week window.** Every history entry has opps_seen=0. Threshold may be too tight, or the constraint clusters / live feed during the window simply never coughed up an arb above 3% net. Worth a retrospective before re-arming with a new window.
4. **No data-loss / parse errors.** Optimizer reported "Saved 0 opportunities" cleanly; summary and paper sim wrote successfully.

## Recommendations
- Investigate the WS reconnect loop in `collector_ws.py` (keepalive ping timeout). 5,087 s is ~17× the intended budget.
- Decide whether to open a new paper-sim window or loosen the threshold before re-arming, given the sim recorded zero trades across the 2026-05-07 → 2026-05-21 window.
- Align `/Users/andydominguez/Documents/polymarket-bot/` ↔ `/Users/andydominguez/code/polymarket-bot/` (symlink or task-spec update).
- No manual `scan.sh` re-run needed — pipeline completed successfully.
