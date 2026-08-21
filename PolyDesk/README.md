# PolyDesk

Native macOS dashboard for the polymarket-bot desk. **Strictly read-only** — it renders the files
the launchd lanes already produce (briefs, jsonl ledgers, trials.db) and can never interfere with
them. Structure inspired by Dimillian's PokeSwift (modular targets, `@Observable` coordinator/store,
environment design system) on plain SPM.

## The one command you need

```bash
~/code/polymarket-bot/PolyDesk/scripts/build_app.sh --install
open ~/Applications/PolyDesk.app
```

Rebuild any time with the same command — installing to the stable `~/Applications` path keeps the
notification permission grant across rebuilds.

## What it shows

- **Dashboard** — the daily digest rendered natively (every lane as a mood-colored card + bottom line).
- **Decision Layer** — `daily_decision_layer.json` as triage cards: each candidate's read
  (watch/veto/stale), score, reasons, evidence, vetoes, next action, and the freshness of every
  source file behind it, plus the run timeline. Paper-only; it records what the scans support, so
  later resolutions can grade the decision *reasons*.
- **Market Surface** — the read-only public-market scan (`pmxt_readonly_snapshot.json`) by theme:
  liquidity/24h volume per theme, the tail-risk band (YES 5–25%), a depth proxy and a pressure proxy
  built from 1d move + volume/liquidity, alongside macro quotes and risk tags from
  `world_intel_snapshot.json`. Context, not signals — both proxies are labelled as such in-app.
- **Edge Watch (the hero)** — distance from the NO-carry book's Wilson bound to the implied price,
  projection ticks per future win, the win/loss streak, upcoming-resolution calendar, earliest
  possible flip date, and the pre-agreed pilot plan.
- **Paper Lab** — the isolated market-type books (`paper_lab_summary.json`): capital plan, per-period
  roll-ups, lane-group split, factor forces, whale watch profiles, per-book verdict/drawdown and open
  positions, plus the REFLEX trend-pulse feed (`~/.openclaw/radar/state/trend_pulse/latest.json`) as
  observe-only evidence — no broker, no orders, no promotion to live signals.
- **Paper books** — Strategy v2 decisions (reason-coded, shadow-graded), NO-carry positions +
  cumulative curve + $10k liquidity split, Explore ledger, the frozen Arb memorial.
- **Instruments** — Calibration scatter (mechanical sample vs agent-picked, Wilson error bars),
  per-source Brier bars + bankroll history, the trials.db verdict table with hash-chain check.
- **Intel** — PolyLLM analyst note, **Central Banks** (Fed-decision market guardians + Fed/BoE/
  BoJ/ECB latest releases + the macro reflex's review-artifact feed, read from
  `~/.openclaw/reflexes/macro/pilot`, override with `POLYDESK_REFLEX_ROOT`), tripwire status,
  movers/divergence briefs, lessons (tuition), and Ops Health (did every launchd lane run today?).
- **Menu bar** — `🎯N` = consecutive wins until the edge flips; `🚨` when any tripwire is in ALERT;
  a trailing `⚠️` when any lane failed to produce today (appended, never substituted — the
  countdown is why the item exists).
  Notifications fire on edge-read transitions, the Wilson crossing, tripwire ALERTs, and 🚨 digest
  bottom lines (bundled app only; grant permission on first prompt).

## Auto-refresh

A directory watcher + 60s timer re-reads everything when the launchd jobs write (08:00 scan,
11:45 strategy v2, 12:45 CB intel, 13:05 taker, 13:20 digest, 14:00 NO-carry, 14:30 backfill).
The REFLEX trend pulse is written by RADAR on its own cadence. ⌘R refreshes manually. Torn
mid-rewrite files never blank the UI — the last good value is kept and a "parse issue" badge shows.

## Dev

- Open `Package.swift` in Xcode 26 and run the PolyDesk scheme (everything works except
  notifications, which need the bundled app).
- `swift test` — 44 tests in 14 suites: every parser against byte-exact fixture copies of the real
  files (including `daily_decision_layer.json`, `pmxt_readonly_snapshot.json`,
  `world_intel_snapshot.json`, `paper_lab_summary.json`, `reflex_trend_pulse.json`), Wilson math
  pinned as a regression anchor to the bot's 2026-07-16 numbers (`lowerBound(32,32)==0.9220`,
  `winsToCross(32, 32, implied: 0.9329)==6`), torn-file tolerance, trials hash-chain, notifier
  transition logic.
- `POLYDESK_DATA_ROOT=/some/dir` points the app at a different data directory (used by the tests
  and the flip simulation).

## Layout

```
Sources/DeskModel   value types + Wilson/Derived math (no dependencies)
Sources/DeskData    parsers, JSONL, read-only SQLite, file watcher, DeskStore, notifier
Sources/DeskUI      theme, components, Swift Charts, screens, menu bar
Sources/PolyDesk    app entry (WindowGroup + MenuBarExtra + Settings)
Tests/DeskDataTests fixtures + suite
scripts/build_app.sh  release build → .app bundle (+ --install)
```

## Evidence (added 2026-08-17)

`Instruments → Evidence` answers the question the per-lane briefs cannot: **what is actually close
to real?**

It reads `trials.db` as one desk rather than lane-by-lane, and splits every (lane, test_id)
hypothesis family into **Accruing** (sample still growing, with observations/day and a projected
ETA to n=100), **Parked** (re-tested on schedule against a sample that has not moved — burning a
multiplicity slot and returning nothing), and **Tested once**.

It also prices the **multiplicity budget**. `trials.py` deflates every verdict by N = the count of
DISTINCT (lane, test_id) families, so each new paper book raises the Bonferroni bar for *every
other lane*. The header card shows current N, the deflated z, and what +1/+10/+30/+118 families
would cost the live NO-carry book's Wilson bound. Check it before importing a pile of strategies.

`Wilson.deflatedZ` / `Wilson.lowerBoundDeflated` are a **port of `trials.py`, not a
reimplementation** — the bot computes verdicts, PolyDesk only displays them. `EvidenceTests` pins
them to trials.py's own docstring anchors (N=1→1.645, 10→2.576, 40→3.023, 200→3.481) plus the live
desk state (N=12→2.638). If those anchors drift, the app is showing a different bar than the desk
gates on.


## Two schedulers (added 2026-08-17)

The desk runs on **two** schedulers and the app used to see only one.

`launchd` owns scan / strategy-v2 / cb-intel / crypto-taker / no-carry / digest — tracked via
runlogs, as before. The **OpenClaw gateway** owns a second fleet (LP-reward, crypto-toxicity,
climate-baseline, arb-monitor, directional-news, morning brief). When that fleet broke in August —
one dead model fallback chain took out every job inheriting the default — nothing in PolyDesk
noticed. The digest simply printed `⏳ stale` for the affected lanes, and **a lane that never ran
looks exactly like a lane that ran and found nothing.**

`Intel → Ops Health` now shows both fleets side by side, reading the gateway's own run log from
`~/.openclaw/state/openclaw.sqlite` (read-only, `mode=ro`, busy-timeout, degrades to "no cron data"
— it belongs to another app). Override with `POLYDESK_OPENCLAW_STATE`.

Disabled jobs keep their last status forever, so `isLiveFailure` requires `enabled && error`;
a never-run job is not a failure either. Down lanes are summed across both schedulers into
`DeskSnapshot.lanesDown`, surfaced as a dashboard banner (naming each lane and its scheduler, since
triage differs: `launchctl list` vs `openclaw cron show <id>`) and as the menu-bar `⚠️`.

`JobSpec.daily` was also re-verified against `~/Library/LaunchAgents` — the digest moved 13:20 →
14:15 on 2026-08-14 so it runs *after* the 14:00 NO-carry job. At 13:20 it read yesterday's file and
reported NO-carry stale every single day. `OpsScheduleDriftTests` pins that ordering.

## Decision-layer accrual + forward supply (added 2026-08-17)

**Decision Layer → Track record.** `daily_decision_layer.json` used to be overwritten every run, so
every read the layer ever made was discarded — which made its own stated purpose ("later
post-resolution grading") impossible. `decision_layer.py` now appends to `decision_ledger.jsonl`
and reports persistence, read flips, and withdrawals. A candidate whose read oscillates is flagged
as unstable; a candidate that was "paper-test" yesterday and is simply absent today is listed as
withdrawn. Candidate ids are now derived from the title, not the position — `lp_reward_1` used to
mean a different market each day, so nothing could be tracked across runs.

**Evidence → Forward supply.** `resolution_calendar.py` (read-only gamma metadata) answers the
question the Evidence sections could not: not "how fast is this accruing?" but "is anything
coming?". It reports resolutions in the next 0-7 / 8-14 / 15-30 days, split by sports vs usable and
by whether the market lived ≥21 days (NO-carry's regime), and prices the live 82-event NO-carry gap
against the observed supply rate.

Windows are fetched separately via gamma's `end_date_min`/`end_date_max`. A first pass paged one
endDate-ascending list and returned 751 rows that were *all* inside 7 days — same-day sports
micro-markets outnumber everything else roughly 6:1 — so days 8-30 never got sampled and read as
"nothing resolving".

## Cron ↔ artifact correlation (added 2026-08-21)

A gateway cron's `status` reports whether the **agent replied**, not whether the work landed.
Three lanes have now lied this way: JARVIS returned empty text, smart_money detached with
`nohup … & disown`, and on 2026-08-21 both LP-reward and crypto-toxicity reported `ok` while their
briefs sat 32h and 29h stale — running either script by hand exited 0 in seconds.

So `ok` is not evidence. `CronArtifact` cross-checks each cron against the file it is supposed to
refresh and asks the only question that catches this class: **did the artifact change after the run
that claimed success?** A cron whose artifact predates its own last `ok` run is
`.producedNothing`, shown at the TOP of Intel → Ops Health — a green cron with a dead lane is worse
than a red one, because nothing else on the board will ever mention it. These also count toward
`DeskSnapshot.lanesDown`, so they reach the dashboard banner and the menu-bar `⚠️`.

The mapping (cron name fragment → artifact) is derived from the crons' own payloads and is
deliberately **partial**: an unmapped cron reports `.unverifiable`, never "healthy". Inventing a
mapping would manufacture false alarms, which is how a health board loses its credibility.
Disabled and never-run crons are likewise `.unverifiable`, and an already-erroring cron stays
`.failing` rather than being double-counted here.

Grace is 1h: `cron_run_logs.ts` is the run END while the artifact is written partway through, so
the artifact is legitimately a little older. The failure being hunted shows up as a 24h+ gap, so a
wide grace costs nothing in detection and buys immunity from false alarms on slow scripts.
