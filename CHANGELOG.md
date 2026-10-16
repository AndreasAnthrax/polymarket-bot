# Changelog

Desk releases are date-versioned (`vYYYY.MM.DD`) and named. Component versions are listed per release.
Everything here is PAPER ONLY. No release adds a wallet, order, or promotion path.

---

## v2026.10.16.2 "Goldmine" (2026-10-16)

| Component | Version | Change |
|---|---|---|
| `genome_history.py` | 1.0 (new) | One training set merged from `no_carry_ledger` + `calibration_ledger` + `pmxt_readonly_ledger`: 1,812 markets in the NO 0.80–0.99 band (2026-05-31 →), 395 resolved (was 344). Ended pmxt markets are resolved read-only via Gamma and cached in `genome/pmxt_outcomes.json`. Every row is tagged with its entry-day market-observer regime. `brier_ledger` is excluded (no liquidity). |
| `genome_replay.py` | 1.1 | Trains on the merged history. Selection = 4-fold consistency (mean − 1·stdev of fold scores). New `burnin` command. Replay state reset, with the old one archived. |
| `genome.py` | 2.1 | New locus `skip_risk_off` (bool). `normalize()` defaults missing loci on copies, so existing gene ids and paper books are untouched. |
| `genome_config.json` | 2.1 | Adds the `skip_risk_off` locus, `cv_folds` 4, `cv_lambda` 1.0. |
| `paper_lab.py` | 1.1 | Genes with `skip_risk_off` open nothing new on market-observer risk-off days. A stale or missing regime means no skip. |
| `scan.sh` | 1.1 | Runs `observer_intake.py` + `genome_history.py` before `genome.py`. |

**Why the fitness changed:** in a 21-generation sandbox on the merged data, single-score selection overfit: train ret/leg went −0.8% → +3.2% while holdout fell −0.7% → −1.7%. The 4-fold consistency score generalized: holdout −0.7% → +1.5% in sandbox.

**Burn-in result (21 generations, live state):** champion `3aa6abbc` (NO 0.84–0.99, liq ≥ $11.1k, 0–120d, cluster ≤ 2). Holdout ret/leg went −0.69% → −0.08%, train −0.79% → +0.09%. That is not positive on held-out events, so no spawn. Honest read: the best filters bring NO-carry to about breakeven versus the crowd, not to an edge.

---

## v2026.10.16.1 "Observer Intake" (2026-10-16)

| Component | Version | Change |
|---|---|---|
| `observer_intake.py` | 1.0 (new) | Ingests the MARKET OBSERVER agent's yfinance snapshots (86 since 2026-05-31) into `market_observer_ledger.jsonl`. Labels each day risk_off / neutral / risk_on and grades NO-carry outcomes by regime. |
| `poly_digest.py` | 1.1 | New 🛰️ market-observer line. Climate line fixed: it read `BOT/wiki/` (never existed) and its `mu_adj` regex didn't match the file format. |
| `poly_digest.sh` | 1.1 | Runs `observer_intake.py` daily before the decision layer. |
| `decision_layer.py` | 1.1 | Market-observer regime in signals. RISK-OFF days add a veto theme for new tail/carry entries. |

**First read (descriptive, not a verdict):** NO-carry legs logged on risk-off days won 77.8% vs 92.2% paid (n=27, −16.4%/leg). Neutral days: 92.4% vs 94.0% (n=317, −1.7%/leg). The risk-off sample is just 3 logging dates and is crypto-heavy. Daily NO-carry snapshots (v2026.10.16) will grow it.

**Flagged, not changed:** the climate baseline (`CLAUDE_TO_JARVIS/work/ops/market_climate_baseline.py`) still targets the 2026-04 GISTEMP bucket and never finds a live market. Market observer's own `predict-market` forecasts stalled at 3 (2026-05-31).

---

## v2026.10.16 "Daily Evolution" (2026-10-16)

| Component | Version | Change |
|---|---|---|
| `genome.py` | 2.0 | Replay prior wired in. Selection at 8 settled events (verdict still 15). Generation clock 14d → 7d. |
| `genome_replay.py` | 1.0 (new) | One replay generation per day on resolved `no_carry_ledger` history. |
| `genome_config.json` | 2.0 | Adds the `replay` block. `min_days` floor 0, `max_days` floor 7 (short-horizon genes). |
| `no_carry_logger.sh` | 1.1 | Snapshots daily (was Mondays only): ~7× more resolved rows to learn from. |
| `lp_forward.py` | 1.1 | 25% loss stop (`stopped_loss`) holds inventory to resolution, no invented exit. |
| `homeostasis.py` | 1.1 | Restart sensor is schedule-aware; StartInterval timers are no longer "restart loops". |

**Genome replay (1.0) details**
- 24-gene population, 6 elites, tournament + uniform crossover + seeded mutation (date-seeded, reproducible).
- Holdout = 30% of events by hash. Selection sees train only.
- Minimum 80 train events. A sandbox run at 20 overfit: train rose while holdout fell. At 80, both improved over 14 days (holdout ret/leg −2.49% → +1.43%).
- A champion with positive holdout return on ≥30 events spawns as an ordinary forward gene, capped at 12 alive.
- Replay never writes to `trials.py` and never promotes.

**Also on 2026-10-16**
- Seeded forward genes `dcd8d952` (0–7d) and `a1c42f41` (0–14d) for fast forward evidence.
- Lula LP forward book hit the new stop at −41% and is now holding to resolution.
- Scheduled scan task repointed from `~/Documents/polymarket-bot` (empty stub) to `~/code/polymarket-bot`.

**Outside this repo, same day (not committed here)**
- OpenClaw: fleet default model changed from `openai/gpt-5.5` (rejected for ChatGPT accounts since ~10-14) to `openai/gpt-5.6-sol`. Fallbacks set to `polyllm/large_ctx → reasoning → fast`. `polyllm/*` allowed. REFLECT cron moved to the `caretaker` agent (no `reflect` agent was registered).
- PolyLLM: retired models replaced from live catalogs (NVIDIA, Groq, Cerebras, OpenRouter free). The router now fails over on capability limits (more than 128 tools, 410 retired model) instead of 500-ing. httpx URL logging is off: Gemini's `?key=` had leaked into 1,265 log lines, now redacted.
