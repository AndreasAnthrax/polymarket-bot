# Architecture — engines, lanes, scheduling

## "Lane" means three different things

A recurring source of confusion, so it is worth stating plainly:

1. **UI lanes** — 23 navigable sections in PolyDesk (`DeskModel/LaneID.swift`),
   grouped into overview / paper books / day trading / instruments / intel. Each
   carries a `cadence` string and an `isAccrual` flag, so an old timestamp on an
   accrual lane reads as *on schedule* rather than *stale*.
2. **Runner lanes** — jobs executed through `poly_lane_run.sh`. Only two today:
   `lp` and `toxicity`.
3. **"5 lanes"** in commit history — not a runtime concept. It refers to the five
   scripts that hit Gamma's page cap and now share one pagination helper.

## The runner and why it exists

```bash
poly_lane_run.sh <lane> <channel> <artifact> <timeout> [--dry-run] -- cmd...
```

It stats `<artifact>` before and after running `cmd`. If the mtime did **not**
advance, it posts an explicit ⚠️ failure line instead of the brief. This exists
because on 2026-08-21 the LP-reward and toxicity crons reported `status=ok` for a
full day while publishing 24-hour-old briefs — the agent had replied, so the
gateway called it a success. Both jobs were moved off agent-relay crons to
launchd behind this runner the same day.

## Three schedulers

| Scheduler | Owns | Notable |
|---|---|---|
| **launchd** (`com.andy.polymarket-*`) | the deterministic pipeline | scan 08:00 · lp 09:30 · strategy_v2 11:45 · toxicity 12:30 · cb-intel 12:45 · smart-money Mon 12:50 · crypto-taker 13:05 · no-carry 14:00 · digest 14:15 · day-trade Mon–Fri 16:10 · backfill Sun 14:30 · live-pulse every 900s |
| **launchd reflex fleet** (`com.andy.reflex-*`) | watcher variants | macro, newsflow, evidence, whale, resolution, lpband, poly-desk — staggered, mostly 30 min |
| **OpenClaw gateway crons** (sqlite) | agent-narrated jobs | morning brief, directional forecaster, OBSERVER loop, arb monitor |

`crontab` is effectively empty; `install_cron.sh` is vestigial. `repair.sh` and
`recover_today.sh` are one-shot ops tools for quarantining stale plists and
kickstarting jobs after a path move.

**Cron-health loop.** `OpenClawCronDB.swift` opens the gateway's SQLite
read-only and joins each job to its latest run log. `CronArtifact.swift` then
cross-checks that self-report against the file the job claims to produce, via a
deliberately *partial* name→artifact map, yielding:

`.healthy` · `.producedNothing(staleBy:)` · `.failing` · `.artifactMissing` · `.unverifiable`

`.producedNothing` is the case that matters — the job says ok, the artifact
disagrees. Unmapped jobs return `.unverifiable` and are never accused.

## Pipelines

**`scan.sh`** — the 08:00 morning pipeline, 9 steps behind an atomic `mkdir`
single-flight lock (two schedulers historically fired it at once) plus a
freshness guard: prune DB → collect order books (300s) → optimizer (180s) →
scan summary → paper_sim → strategy_v2 daily → paper_lab → calibration snapshot
and resolve → pattern report → resolution calendar → reflex watchlist sync.
It **posts nothing**; publishing is a separate concern.

**`live_pulse.sh`** — every 15 min inside an 08:00–20:00 ET window, refreshing
the market surface, news, macro and intraday marks. Skips are logged explicitly.

**`day_trade.sh`** — 16:10 weekdays, post-close: day-trade lab → Sunday-only
backtest → learn rollup → radar bridge → reflex health.

**`poly_digest.sh`** — 14:15, refreshes ~9 briefs, renders the digest, posts to
`#poly-summary` and `#poly-decisions`.

## The decision layer

`decision_layer.py` is a **read-only aggregator** — it fetches nothing and places
nothing. It reads ~15 brief files, wraps each in a `SourceDetail`
(`exists / fresh / age_hours / note`), and scores candidates:

| Score | Read |
|---|---|
| any veto | `veto` |
| ≥ 75 | `paper-test` |
| ≥ 55 | `watch` |
| ≥ 35 | `stale` |
| else | `blocked` |

Candidates carry a lane (`ops`, `smart_money`, `no_carry`, `lp_rewards`,
`strategy_v2`, `reflex_macro`), plus reasons, vetoes, evidence and a next action.

**Accrual** was added after the LP lane silently flipped two `paper-test`
candidates to zero overnight with no record. Each candidate now gets a stable
`sha1`-suffixed id and one append-only row per `(date, id)` in
`decision_ledger.jsonl`, which yields `first_seen`, `days_seen`, `read_flips`
and a churn class of `new` / `stable` / `flipped` / `returned`, plus an explicit
`dropped_since_yesterday` diff. Emits `.json`, `.txt` and a Discord variant.

## Publishing

Three delivery modes, all posting through the OpenClaw Discord shim directly —
never through an agent turn:

1. **Unconditional** — `poly_digest.sh` → `#poly-summary`, `#poly-decisions`
2. **QUIET-gated** — `poly_alert_post.sh` exits silently if line 1 starts with
   `QUIET` → `#poly-tripwires`, `#central-banks`
3. **Lane briefs** — `poly_lane_run.sh` → `#poly-rewards`, `#poly-signals`,
   reporting failure rather than staleness

`poly_digest.py` is ~20 defensive `line_*()` parsers. A missing or stale input
renders as a `⏳ stale` line; the digest never crashes on a broken upstream.

`EdgeNotifier.swift` fires macOS notifications on **transitions only**, recording
the first observation silently so installing the app doesn't alert you about
history.

## Reflexes

- `reflex_health.py` — read-only aggregate over the watcher fleet's logs and
  snapshots, with per-watch error attribution. A watch quiet for 7 days is
  reported as *"quiet — verify source"*, never as broken.
- `reflex_variant_sync.py` — regenerates the `resolution` and `lpband` watchlists
  from the resolution calendar and LP brief at the end of `scan.sh`, so the
  watchlist doesn't decay as markets settle.
- `sync_reflex_watchlist.py` — pushes `config/watchlist.yaml` into the reflex
  workspace, touching only `polymarket_*` entries.
