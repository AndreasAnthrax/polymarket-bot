# CLI — every entry point

No API keys needed; all market endpoints are public. Python 3.11+, PyYAML.

## Pipelines (normally launchd-driven, safe to run by hand)

| Command | When | Does |
|---|---|---|
| `./scan.sh` | 08:00 | Full morning pipeline, 9 steps, single-flight locked |
| `./live_pulse.sh` | every 15 min | Market surface, news, macro, intraday marks (08–20 ET) |
| `./day_trade.sh` | 16:10 Mon–Fri | Day-trade lab, learn rollup, radar, reflex health |
| `./poly_digest.sh` | 14:15 | Refresh briefs, render digest, post to Discord |
| `./strategy_v2.sh` | 11:45 | OBSERVER-divergence paper bets (quiet) |
| `./forecaster.sh` | — | Price-blind LLM forecasts, 12 markets |
| `./cb_intel.sh` | 12:45 | Central-bank doc cards → post → pattern bank |
| `./crypto_taker_tripwire.sh` · `./no_carry_logger.sh` · `./no_carry_backfill.sh` | various | Tripwires, QUIET-gated |

## The lane runner

```bash
./poly_lane_run.sh lp <channel> lp_brief.txt 120 -- python3 lp_brief.py
./poly_lane_run.sh <lane> <channel> <artifact> <timeout> --dry-run -- cmd...
```
Fails loudly if `<artifact>` mtime does not advance. `--dry-run` skips posting.

## Publishing

```bash
./poly_alert_post.sh <file> <channel-id>   # silent if line 1 starts with QUIET
```

## Engines

```bash
python3 decision_layer.py            # aggregate → daily_decision_layer.{json,txt}
python3 paper_lab.py                 # run the 8 Polymarket paper books
python3 paper_lab.py --daily-budget 500
python3 day_trade_lab.py run         # intraday + swing books
python3 day_trade_lab.py --backtest  # Sundays; firewalled from trials.db
python3 day_trade_learn.py           # descriptive slices, never ranked
python3 paper_strategy_v2.py daily
python3 optimizer.py                 # arb clusters (frozen lane)
python3 paper_sim.py                 # arb bankroll sim, settles at resolution
python3 permissive_sim.py            # deliberately optimistic variant
```

## Calibration and grading

```bash
python3 brier_loop.py baseline       # the crowd's Brier — the bar to beat
python3 brier_loop.py score          # per-source vs market
python3 calibration_logger.py snapshot
python3 calibration_logger.py resolve
python3 calibrate_toxicity.py        # markout-based adverse selection
python3 observer_scribe.py           # the ONLY sanctioned brier-ledger writer
python3 scoreboard.py                # every lane's verdict
python3 pattern_report.py            # cross-ledger miner → [RESULT] line
python3 lessons.py                   # root-cause every realized loss
```

## Liquidity provision

```bash
python3 lp_sim.py --toxicity 0.35    # Monte-Carlo LP economics
python3 lp_calibrate.py              # replace guesses with measured params
python3 lp_robust.py                 # replay real paths; % of windows positive
python3 lp_brief.py                  # → lp_brief.txt
```

## Collection

```bash
python3 collector_ws.py              # WS order books → ws_snapshots.db
python3 pmxt_readonly_scan.py        # themed market surface
python3 world_intel_scan.py          # 10 Yahoo macro symbols
python3 news_brief.py                # live movers
python3 weather_edge.py              # temperature markets vs Open-Meteo
python3 xvenue_scan.py               # Polymarket vs Kalshi (no pairs enabled)
python3 prune_db.py                  # retention + index + Sunday VACUUM
```

## PolyDesk

```bash
cd PolyDesk
swift build -c release
swift test
./scripts/build_app.sh --install     # → ~/Applications/PolyDesk.app
POLYDESK_DATA_ROOT=/path/to/repo open ~/Applications/PolyDesk.app
```

## Ops

```bash
./repair.sh          # quarantine stale plists, reinstall schedule, smoke test
./recover_today.sh   # patch plist paths and kickstart the scan job
python3 reflex_health.py
```

## Environment

| Variable | Meaning |
|---|---|
| `POLYMARKET_BOT_DIR` | Override config root |
| `POLYMARKET_KEEP_HOURS` | Snapshot retention (default 24) |
| `POLYDESK_DATA_ROOT` | Where PolyDesk reads artifacts |
