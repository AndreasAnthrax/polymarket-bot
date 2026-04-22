# Polymarket arbitrage scheduled run — 2026-05-10

**Status: ⚠️ STALE OUTPUT — cron did not run today (or yesterday)**

## Freshness check

| File | Most recent timestamp inside file | Expected |
|---|---|---|
| `scan_summary.txt` | 2026-05-08 22:48 | 2026-05-10 (today) |
| `scan_last_run.txt` | scan finished 2026-05-08 22:48:43 | 2026-05-10 (today) |
| `paper_state.json` | `last_run_date`: 2026-05-08, `last_run_at`: 2026-05-09T02:48:43Z | 2026-05-10 (today) |
| `trades.json` | `[]` (last write per associated cron) | n/a |

The 8:00 AM host cron (`scan.sh`) has produced no new output since 2026-05-08 22:48 local. Two scheduled runs appear to have been missed (2026-05-09 and 2026-05-10). I did not attempt to re-run the pipeline — the task spec explicitly forbids that from this scheduled-task context, and the agent's bash sandbox cannot reach `/opt/homebrew/bin/python3.11` anyway.

## What the most recent (stale) data showed (for context only — NOT today's scan)

From the 2026-05-08 22:48 run:

- Markets scanned: 208 (200 from collector + 8 already-priced)
- Constraint clusters: 32 (largest: cluster 4 = 48 markets [FIFA WC], cluster 2 = 16 [NHL], cluster 3 = 16 [NBA], cluster 1 = 6 [Weinstein sentencing])
- Opportunities found: **0** (`trades.json` = `[]`)
- Highest YES-side sums in feed table: 1.033 (MegaETH airdrop), 1.026 (Weinstein 10–?yr), 1.025 (Weinstein 5–10yr), 1.024 (Weinstein >30yr) — all below the 3% net-profit threshold after 2% fees.
- Paper sim (window 2026-05-07 → 2026-05-21): bankroll **$100.00**, cumulative P&L **$+0.00 (+0.00%)**, trades booked 0, frozen=false. Last entry in `history[]`: 2026-05-08 (opps_seen=0, opps_taken=0, deployed=$0, pnl=$0, bankroll_after=$100.00). No entry yet for 2026-05-09 or 2026-05-10.

## Anomalies / things to check

- **Cron is not firing on schedule.** Two consecutive 8:00 AM runs missing. Possible causes worth a manual check:
  - Mac was asleep / powered off at 08:00 on 2026-05-09 and 2026-05-10 (cron does not catch up missed runs unless launchd/anacron-style scheduling is used).
  - `scan.sh` is failing silently; check `~/Documents/polymarket-bot/cron.log` (or wherever `install_cron.sh` redirects stderr) for errors.
  - Permissions or path issue on the host's `/opt/homebrew/bin/python3.11` after a system update.
- **Paper-sim window is still open** (ends 2026-05-21). Two missed days mean two missed `history[]` entries — not catastrophic since `opps_taken=0` on every prior day, but the sim needs to start running again to produce a meaningful 2-week dataset.

## Root cause (identified after initial report)

**macOS TCC is blocking the launchd-spawned `/bin/bash` from reading `scan.sh` (and everything else inside `~/Documents/polymarket-bot/`).**

Evidence — `launchd.stderr.log` contains the exact failure, repeated across the missed days:

```
shell-init: error retrieving current directory: getcwd: cannot access parent directories: Operation not permitted
/bin/bash: /Users/andydominguez/Documents/polymarket-bot/scan.sh: Operation not permitted
```

The phrase "Operation not permitted" (POSIX `EPERM`, distinct from `EACCES` "Permission denied") is the macOS TCC fingerprint. Since macOS Catalina, `~/Documents`, `~/Desktop`, and `~/Downloads` require the calling process to have **Full Disk Access** (or the equivalent per-folder TCC grant). Interactive shells inherit the user-session TCC entitlements, which is why `bash ~/Documents/polymarket-bot/scan.sh` works fine when run from Terminal — but `launchd`-spawned bash does not, so the 8 AM cron has been silently kicked back at the kernel level every morning.

The launchd schedule itself is healthy: the agent IS firing on time, the plist has absolute paths, the script is +x. None of `recover_today.sh`'s usual fixes apply here.

## Fix

Grant Full Disk Access to `/bin/bash` — one-time, reversible, no file moves required.

Helper script written to handle the reload + kickstart automatically once FDA is granted:

```
bash ~/Documents/polymarket-bot/fix_tcc_and_kickstart.command
```

The script:

1. Opens System Settings → Privacy & Security → Full Disk Access via the deep-link URL.
2. Walks you through adding `/bin/bash` (Cmd+Shift+G in the picker → type `/bin/bash`).
3. After you confirm the toggle is ON, reloads the launchd agent (`bootout` + `bootstrap` + `enable`) and kickstarts a real test run.
4. Tails the logs so you can verify scan.sh is actually running.

## Recommended next action

Run the helper script above. Tomorrow's 8 AM cron will then fire cleanly. If `launchd.stderr.log` still gets "Operation not permitted" after the FDA toggle is on, log out + log in (some macOS releases require a session restart for TCC changes to apply to launchd children).

## Opportunities

None — and I cannot vouch that "none" is current. The most recent scan (2 days old) found 0; today's actual market state is unknown until the cron is re-run.

🚨-flag: not applicable (no opportunities, stale data).
