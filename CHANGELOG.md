# Changelog

Desk releases are date-versioned (`vYYYY.MM.DD`) and named. Component versions are listed per release.
Everything here is PAPER ONLY. No release adds a wallet, order, or promotion path.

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
