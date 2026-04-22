# Polymarket arbitrage paper-trading scan — scheduled run

Run timestamp: 2026-05-05 (Cowork scheduled task)

## Status: SKIPPED — sandbox unavailable

The Linux sandbox that this scheduled run executes inside refused to start
this session. Every `mcp__workspace__bash` call returned:

> Workspace unavailable. The isolated Linux environment failed to start.
> You can still use file tools directly.

That makes it impossible to invoke `/opt/homebrew/bin/python3.11
/Users/andydominguez/Documents/polymarket-bot/collector_ws.py` or
`optimizer.py` from this run. No fresh prices were collected and no fresh
optimizer pass was performed.

Nothing was written to `trades.json`, `scan_results.json`, `scan.log`, or
the database during this run.

## Most recent prior scan (for context)

The morning scheduled run already completed earlier today and is captured
in `scan_summary.txt`:

- Started: 2026-05-05 08:00:16
- Finished: 2026-05-05 08:05:17
- Markets scanned: 207
- Constraint clusters: 32 (largest: 48-market World Cup cluster, 16-market
  NBA Finals cluster, 16-market NHL Stanley Cup cluster, 6-market Weinstein
  sentencing cluster)
- Opportunities found: 0 (above 3% net-profit threshold after 2% fees)
- `trades.json`: empty array — nothing to paper trade
- No 🚨 net-profit-over-3% opportunity in either run today

`scan_results.json` still carries the 2026-05-04 stub note explaining the
optimizer doesn't overwrite that file on zero-opportunity runs.

## Recommended follow-up

Re-run the scheduled task once the sandbox is back, or run manually from a
terminal:

```
/opt/homebrew/bin/python3.11 /Users/andydominguez/Documents/polymarket-bot/collector_ws.py
# kill after ~5 minutes
/opt/homebrew/bin/python3.11 /Users/andydominguez/Documents/polymarket-bot/optimizer.py
```

This file was written by the Cowork scheduled run so the failure is
visible alongside the bot's other artifacts.
