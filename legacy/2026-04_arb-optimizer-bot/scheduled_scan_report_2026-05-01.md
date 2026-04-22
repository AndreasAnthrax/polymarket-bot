# Polymarket Arbitrage Scan — Scheduled Run Report

**Run time:** 2026-05-01 ~12:10 UTC (scheduled task fired at 08:00 local)
**Status:** ⚠️ Partial — neither stage finished cleanly. No new opportunities produced.

## Step 1 — Collector (`collector_ws.py`)

Launched and ran for the full 300 s, then killed.

- WebSocket connected ("Loaded 200 markets / WebSocket connected" in log).
- **0 snapshots written** to the DB used by the optimizer.
- Cause: `Path.home()` resolves to the sandbox HOME (`/sessions/.../`), not your macOS HOME. The collector wrote `ws_snapshots.db` and `ws_raw.log` into a fresh sandbox directory instead of `~/Documents/polymarket-bot/`. The fresh DB has 0 rows. (`ws_raw.log` did receive ~1 MB of raw frames in the same place, but they were never parsed into snapshot rows.)
- I created a symlink (`/sessions/.../Documents/polymarket-bot → mnt/polymarket-bot`) so subsequent reads go to your real folder, but that didn't recover the missed writes.

## Step 2 — Optimizer (`optimizer.py`)

Could not run.

```
Loading prices from DB...
sqlite3.OperationalError: disk I/O error
```

Every read against `~/Documents/polymarket-bot/ws_snapshots.db` (108 MB, mtime Apr 28 12:07) returns `Errno 35 — Resource deadlock avoided`, even via raw `open()`, `cat`, `dd`, `rsync`, and SQLite immutable-mode. `constraints.json` and other non-SQLite files in the same folder read fine, so the issue is file-level, not mount-wide.

Likely culprit: your host-side `scan.sh` cron job started at **2026-05-01 08:00:19** (visible in `scan_last_run.txt`) and is wedged on the same "Loading prices from DB..." step — it appears to be holding an exclusive lock on `ws_snapshots.db`. Nothing in the sandbox can clear that.

**Suggested manual fix on the Mac:**

```
ps aux | grep -E 'collector_ws|optimizer|scan\.sh|paper_trade' | grep -v grep
# kill any stuck PIDs, then
rm -f ~/Documents/polymarket-bot/ws_snapshots.db-journal
```

After that, `python3 ~/Documents/polymarket-bot/optimizer.py` should open the DB normally.

## Step 3 — Results

- **Opportunities found this run:** N/A (optimizer could not load the DB).
- **No alerts** — nothing crossed the 3% net-profit threshold because nothing was scanned. 🟢 (not 🚨)

### Last successful scan — for reference

`scan_results.json` from **2026-04-28 12:08:34 UTC** (3 days old):
- 21 opportunities reported, "best" net = 486.8% / $.
- All top results are obvious **stale-quote artifacts** — 5–6 leg combinations from illiquid championship markets (NHL Stanley Cup, NBA Finals, FIFA World Cup, 2028 Trump-family POTUS markets) where every leg is quoted at 0.998. These are not real arb — the optimizer is summing book-listed prices that no counterparty is actually offering. Worth tightening the optimizer's liquidity / spread filter before paper-trading any of them.

`scan_summary.txt` from **2026-04-30 07:43**:
- "Opportunities found: 0 — No arb opportunities above threshold right now."

### Cluster summary (from `scan.log`)

The most recent fully-run scan in `scan.log` showed clusters from the 2028 US politics markets — Talarico, Vance, Rubio, Youngkin, Gabbard, Eric Trump (5-market cluster), Haley, DeSantis, etc. Cluster file (`constraints.json`) currently holds **1,418 mutex pairs**, which is unchanged from Apr 23.

## What I changed on disk

- Symlinked `/sessions/.../Documents/polymarket-bot → /sessions/.../mnt/polymarket-bot/` inside the sandbox only. No changes to your real `~/Documents/polymarket-bot/`.
- Wrote this report to `~/Documents/polymarket-bot/scheduled_scan_report_2026-05-01.md`.

## Recommended next actions

1. Kill the wedged 08:00 host-side scan and clean stale journal files (commands above).
2. Re-run `scan.sh` manually once the lock clears.
3. Consider adding a watchdog/timeout to `paper_trade.sh` so a hung optimizer doesn't poison subsequent scheduled runs.
4. Tighten the optimizer's liquidity gate — the top "5 legs at 0.998" opportunities in the last successful scan are noise, not edge.
