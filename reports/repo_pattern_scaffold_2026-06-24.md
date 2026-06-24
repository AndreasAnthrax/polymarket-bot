# Repo-Pattern Scaffold — 2026-06-24

Research + architecture planning only. Design references for improving our **paper-only win-quality
science**. Nothing here is implemented; nothing here adds live trading.

## 1. Scope guard

**Hard constraints (all repo-derived ideas inherit these):**
- ❌ No live trading changes
- ❌ No private-key workflows
- ❌ No execution-adapter changes
- ❌ No automatic order placement
- ❌ No real-money sizing
- ❌ No dependency installs without review
- ❌ No copy-paste code without license review
- ✅ All repo-derived ideas stay **paper-only / read-only** unless explicitly approved later

**License posture (gates "no copy-paste without review"):** treat ALL seven as **design-only / ideas-only**.
- MIT (permissive, still design-only here): CloddsBot, MrFadiAi/Polymarket-bot, Prediction-Markets-Trading-Bot-Toolkits.
- **AGPL-3.0 (strong copyleft — do NOT copy code):** PolyWeather.
- **No license / unknown (= all rights reserved — do NOT copy code):** Kalshi-Weather-Model, polymarket_lp_tool, Awesome-Prediction-Market-Tools.

**Current system priorities remain unchanged:** win-quality gate · smart_money sweep · forecast selective
analysis · arb safety · daily digest honesty check · harvested-data lessons report.

## 2. Repo inspection table

### CloddsBot — alsk1992/CloddsBot
| field | finding |
|---|---|
| license / lang | MIT · TypeScript · ~411★, last push 2026-06-19 (active) |
| install/runtime | Node ≥22; **no private key required** (trading creds optional); Express :18789 + WS + optional TUI |
| core modules | `gateway/` (HTTP+WS), `agents/`, `channels/` (21 messaging adapters), `tools/` (19+), `skills/` (119+, markdown+TS), `feeds/` (20+ market sources), `db/` (SQLite+LanceDB), `memory/` |
| strategy types | AI conversational operator (Claude as engine), market scan/research, arb detection, alerting; manual exec only |
| data sources | Polymarket (Gamma/CTF/subgraph), Kalshi, Betfair, Manifold, Binance klines, news feeds, WS |
| metadata usage | category/tags from slug, liquidity+spread from orderbook, end-date, vol24h |
| forecasting/calib | none (AI reasoning over feeds) |
| liquidity/spread | real-time orderbook WS, slippage/depth check before action |
| risk controls | per-channel token-bucket rate limit + circuit breaker, health checks, metrics |
| backtest/replay | none |
| paper/live sep | **excellent** — dry-run default, creds must be explicitly configured |
| UI/UX | WebChat, 21 channels (Telegram/Discord/…), admin panel, Ratatui TUI, portfolio/arb/P&L views |
| borrow (design) | tool/skill **registry** w/ introspection; **feed-manager** abstraction; semantic-memory+context compaction; per-adapter rate-limit+circuit-breaker; **decision audit ledger** (hash-chained) |
| reject/defer | live exec, Solana/Jupiter swaps, 21-channel sprawl (Discord is enough) |

### MrFadiAi/Polymarket-bot
| field | finding |
|---|---|
| license / lang | MIT · TypeScript · ~298★, last push 2026-06-22 (active, "v3.1") |
| install/runtime | Node ≥18; **REQUIRES funded wallet + private key**; `DRY_RUN=true` toggle; React dashboard :3001 |
| core modules | `services/` (smart-money, arbitrage, dip-arb, market, trading, onchain, swap, wallet, binance, realtime), `clients/` (data-api, gamma, ctf, subgraph), `core/` (risk, positions), `dashboard/` |
| strategy types | smart-money copy, arb (YES+NO<$1), DipArb (BTC/ETH/SOL 15m), direct trading w/ SL/TP/trailing |
| data sources | Gamma, Data-API, CLOB, **Activity WebSocket** (copy triggers), Binance klines, Polygon CTF |
| metadata usage | category (keyword), liquidity (depth+vol), spread, end-date, vol24h |
| forecasting/calib | none |
| liquidity/spread | arb profit threshold 1%, min/max trade size, gas accounting |
| risk controls | **4-layer**: daily 5% / monthly 15% / drawdown 25% / total-loss 40% halt; dynamic sizing; per-category max-open + TP/SL |
| backtest/replay | dry-run only, no historical replay |
| paper/live sep | good (`DRY_RUN`), but private key file still required |
| UI/UX | React dashboard: mode indicator, balances, P&L, risk panel, strategy toggles, emergency-stop |
| borrow (design) | **centralized config schema** (capital/risk/per-strategy); **service-per-lane** layout; **wallet quality-filter** (already mined into our smart_money); **per-category risk limits**; risk-panel→Discord-embed pattern |
| reject/defer | live CTF exec, private keys, on-chain split/merge/redeem, DEX swaps. **Confirmed:** its Goldsky subgraph is the frozen one we already killed; it now relies on Activity WS. |

### Prediction-Markets-Trading-Bot-Toolkits — HarrierOnChain
| field | finding |
|---|---|
| license / lang | MIT · Rust · ~309★, last push 2026-06-23 (active; 3 live venues, 27 roadmapped) |
| install/runtime | Rust 1.70+; private key **optional** (only if `enable_trading:true`); `mock_trading:true`; Tokio TUI/headless |
| core modules | `bot/` (10 strategies share one engine), `service/` (clob, order_executor, **risk_guard**, market_cache, strategy registry, parse=venue adapter, midprice, eligibility), `ui/` (tui+dashboard), `models.rs` |
| strategy types | copy, BTC arb, cross-market arb, directional arb, spread farming, sports exec, resolution sniper, OBI, market making, whale signal |
| data sources | Polymarket+Kalshi+Limitless (CLOB/WS/RPC), Binance ref prices, Polygon block sub (whale ABI decode) |
| metadata usage | slug→category, orderbook depth, category/tag allow/blocklist, **per-category max-open** (Pol $500/Sports $300/Crypto $400), end-date |
| forecasting/calib | none (orderbook/whale/arb signals; resolution sniper = naïve 95¢ heuristic) |
| liquidity/spread | **risk_guard depth guard** (min_depth_usd $200), min/max order size, adaptive copy-size threshold, weighted midprice |
| risk controls | **two-layer circuit breaker** (fast in-memory consecutive-large-trade count → slow orderbook-depth fetch → cooldown), semaphore rate-limit, per-category exposure |
| backtest/replay | `mock_trading` + `enable_trading:false`; no historical replay |
| paper/live sep | **excellent** — two independent toggles; no key loaded when trading off |
| UI/UX | Ratatui TUI (scanner/positions/breaker status), web landing+signal panel, CLI strategy selector |
| borrow (design) | **venue-agnostic engine + adapter (`parse.rs`) separation**; **strategy trait + registry**; **circuit-breaker fast/slow pattern**; **market_cache w/ category filters**; split config (public JSON + creds YAML); depth_usd(side,n) |
| reject/defer | FAK/FOK/GTD exec, signer/keypair, whale on-chain decode, market-making/inventory skew |

### Automated-Trading-System-Kalshi-Weather-Model — AruneshDev
| field | finding |
|---|---|
| license / lang | **NONE (all-rights-reserved → design-only)** · Jupyter/Python · ~75★, last push 2025-04 (stale) |
| install/runtime | xgboost/pandas/sklearn; Kalshi demo API; CSV weather (Visual Crossing); **hardcoded Windows paths** (fragile) |
| core modules | `Final_Prediction_Model.ipynb`, per-city `XGBoost_*` notebooks/scripts, `KalshiClientsBaseV2.py` (rate-limited client), settled-trade CSV/Excel |
| strategy types | next-day Tmax per city (Austin/Chicago/Miami/NYC), independent per-city models |
| data sources | Visual Crossing (primary); NCEI/ECMWF/NWS/Open-Meteo documented; Kalshi demo |
| metadata usage | manual event-ticker map (HIGHNY/HIGHAUS/…), 1°F buckets; no liquidity/spread |
| forecasting/calib | **XGBoost point estimate only → NO probability mapping, NO calibration** (trader eyeballs nearest bucket); 11 features, train/val/test 60/20/20, MSE+early-stop; per-city MSE 3.4–31.6 |
| liquidity/spread | none |
| risk controls | API rate-limit, human-in-loop; no sizing/stops |
| backtest/replay | fixed split (no walk-forward), seed=42, Excel result export |
| paper/live sep | demo API only (clean) |
| UI/UX | Jupyter cells + Excel logs; screenshots; no dashboard/bot |
| borrow (design) | **XGBoost tabular baseline** as a control forecaster; **per-city model isolation**; rate-limited API-client pattern; point→bucket proximity is the *naïve* baseline to beat |
| reject/defer | no-calibration point estimate (can't Brier it), hardcoded paths, MSE-only eval, **no license (don't copy code)** |

### PolyWeather — yangyuan-zhen/PolyWeather
| field | finding |
|---|---|
| license / lang | **AGPL-3.0 (copyleft → design-only)** · Python(FastAPI)+Next.js · ~154★, active (created 2026-02, push 2026-06-24) |
| install/runtime | Py3.9+, FastAPI/Pydantic; Next.js frontend; SQLite default (Postgres opt); Open-Meteo/METAR/TAF/JMA/HKO/etc.; optional Telegram, Redis, USDC payments |
| core modules | `analysis/` (**deb_algorithm**, deb_hourly_consensus, deb_evaluation, trend_engine, settlement_rounding), `data_collection/` (city_registry, **city_risk_profiles**, forecast_source_bundle, 26+ obs collectors), `web/` (city_api, **canonical_temperature**, analysis_signals, **scan_terminal**), realtime SSE store, `training_settlement_service` |
| strategy types | DEB multi-model blend, hourly consensus (peak window), Gaussian P(YES) dist, market-scan edge ranking, airport/runway short-horizon, intraday meteorology |
| data sources | Open-Meteo (11 NWP models: ECMWF IFS/AIFS, GFS, ICON family, GEM/GDPS/RDPS/HRDPS, JMA), METAR/TAF, regional (HKO/CWA/JMA/KNMI/IMS/MGM…), Wunderground hist; Polymarket scan |
| metadata usage | **settlement-source mapping per city** (ICAO/station, runway-separation risk), bucket rounding rules, scan volume, time-to-settlement, per-city risk level |
| forecasting/calib | **the reference:** multi-model→family-collapse→**MAE-weighted DEB blend**→**recent signed-bias correction (shrinkage)**→**Gaussian fit P(YES)=CDF(hi)−CDF(lo) per bucket**; version-tracked (raw vs corrected); backtest 1272 samples MAE 1.63→1.50, hit 25.8%→31.4% |
| liquidity/spread | scan aggregates market volume; mid-price implied prob; no explicit liquidity cutoff |
| risk controls | city risk profiles (distance/elevation/coast), **observation freshness states** (fresh→expired), confidence penalty |
| backtest/replay | **walk-forward** via training_settlement_service; SQLite truth history; `backtest_deb_versions.py` A/B; SSE replay from Redis/SQLite |
| paper/live sep | paper-only dashboard (no order exec); payment layer decoupled from forecast |
| UI/UX | realtime terminal (obs + DEB curve + TAF markers + bucket ranges + prob tooltip), **edge-ranked scan terminal**, intraday modal (evidence chain/failure modes), Telegram runway alerts, ops dashboard |
| borrow (design) | **DEB multi-model blend**, **Gaussian calibration→P(YES) per bucket + reliability diagram**, **per-city risk/settlement-source profiles**, **observation-freshness confidence**, **segmented Brier by source-reliability/freshness/peak-hour/model-spread**, **version-tracked backtest**, edge-ranked scan output |
| reject/defer | SaaS/payments, Telegram social/leaderboard, Redis (SQLite is enough), full Next.js dashboard as MVP, **AGPL code copy** |

### polymarket_lp_tool — lihanyu81
| field | finding |
|---|---|
| license / lang | **unknown (→ design-only)** · Python(+Rust rewrite) · ~252★, active (push 2026-05-06) |
| install/runtime | Py3.12; **PRIVATE_KEY + FUNDER for repricing** (but **does NOT create orders** — you place manually, it monitors/reprices); CLOB keys; WS; Flask UI; JSON rule store |
| core modules | `main_loop`, **`simple_price_policy`** (coarse/fine tick regimes), `orderbook_fetcher`, **`reward_monitor`** (δ from CLOB rewards API), `order_manager`, `fill_detection`, custom-rules store, Flask web panel, Telegram handlers, `rust_mm_bot/` |
| strategy types | passive LP repricing within reward band (coarse tick book-leveling; fine tick distance-ratio); per-token custom rules |
| data sources | **CLOB Rewards API** (`rewards_max_spread` δ), L2 orderbook, market+user WS, REST reconcile |
| metadata usage | tick size (inferred), mid, **reward δ**, **book depth (distinct levels in band)**, token/condition id, inventory |
| forecasting/calib | none (orderbook-reactive) |
| liquidity/spread | **the reference:** reward-band algebra `band=floor(δ/tick)×tick`; count distinct priced levels in band; **spread≥2δ caution**; **depth_ratio = band_liq/total_liq**; `/are_orders_scoring` ("earning rewards?"); fill-rate/adverse-move risk score |
| risk controls | inventory lock (skip if holding), depth ≤2 candidates → alert, fill-risk alerts, cooldown, min-tick NOOP |
| backtest/replay | limited; coarse-logic test fixtures only |
| paper/live sep | monitors existing orders; no dry-run mode (single mode) |
| UI/UX | Telegram (/status /orders /pnl /set_rule), Flask panel, console reason-codes |
| borrow (design) | **reward-band δ math + depth-in-band snapshot** (directly feeds our liquidity/spread gate), tick inference, spread-to-δ ratio, scoring-status check, fill inference via state diff |
| reject/defer | repricing/cancel-replace execution, private-key calls, inventory-driven actions |

### Awesome-Prediction-Market-Tools — aarora4 (curated LIST)
| field | finding |
|---|---|
| license / lang | unknown · markdown list · push 2026-06-18; ~150 links |
| use | a **candidate source**, not for implementation. Shortlist below. |

Promising candidates (paper-safe = read-only/analytics; live = executes):
| tool | what | safety |
|---|---|---|
| **TREMOR** (sculptdotfun/tremor, OSS) | SQL analytics terminal, 140k+ markets, sub-second | paper-safe |
| **Probalytics** | REST+ClickHouse orderbook @1ms, 200–500M upd/day | paper-safe (premium) |
| Dune dashboards | Gamma-API community queries | paper-safe |
| Polysights | 30+ custom metrics + news alerts | paper-safe |
| Synthesis | institutional orderbook + cross-market compare | paper-safe |
| PredictFolio / EventWaves | trader performance/skill leaderboards | paper-safe |
| Polyburg / Prediedge / MobyScreener | whale/insider tracking + alerts | paper-safe |
| Polytrage / PolyScalping / Eventarb | arbitrage alerts/calculators | paper-safe |
| PolyVision | copy-scores, Sharpe/drawdown, **MCP server** | paper-safe |
| Kuest / Baozi.bet / OrderbookTrade | OSS market infra / MCP / CLOB reference designs | paper-safe (arch ref) |
| Polycule / PolyBot / Converge / Rainmaker / Ostium | Telegram/terminal **execution** bots | live (skip) |

## 3. Pattern extraction

**A. Architecture**
- Strategy **registry + trait** (Toolkits `service/strategy.rs`); service-per-lane (MrFadiAi).
- **Shared core + venue adapter** separation (Toolkits `order_executor` + `parse.rs`) — for us: shared analysis core + per-*source* adapter.
- **Centralized config schema**, public-JSON + creds-YAML split (Toolkits; MrFadiAi `bot-config.ts`).
- **Plugin/skill layout** (CloddsBot markdown SKILL.md + TS handlers; mirrors our Skill system).
- **Terminal command surface** + edge-ranked **scan terminal** (PolyWeather, Toolkits TUI).
- **Report/decision audit ledger**, hash-chained (CloddsBot) — we already have `trials.py` chain.
- **Operator dashboard** = risk/edge panel → Discord embed (MrFadiAi panel pattern).

**B. Data & forecast pipelines**
- **Weather ingestion**: multi-model Open-Meteo + METAR/TAF + regional, family-collapse (PolyWeather `forecast_source_bundle`).
- **Market metadata enrichment** + **cache w/ category filters** (Toolkits `market_cache`).
- **Category mapping / odds buckets / liquidity-spread snapshots** (lp_tool reward-band δ + depth; PolyWeather settlement-source).
- **Probability distributions**: Gaussian P(YES)=CDF(hi)−CDF(lo) per bucket (PolyWeather); XGBoost tabular baseline (Kalshi).
- **Forecast-vs-market divergence** edge_percent ranking (PolyWeather scan) — we have the analog in `forecast_selective`.
- **Source calibration**: MAE-weighted blend + recent signed-bias shrinkage + reliability diagram (PolyWeather DEB).
- **Replayable ledgers** + walk-forward settlement ingestion (PolyWeather `training_settlement_service`).

**C. Risk & win-quality gates**
- **Liquidity filters** (depth_usd, min_depth) + **depth-in-band** count (Toolkits + lp_tool).
- **Spread/slippage filters**: spread≥2δ caution, weighted midprice (lp_tool, Toolkits).
- **Source reliability scores** (PolyWeather settlement-source confidence; PolyVision Sharpe/drawdown).
- **Market blacklists / category gates** (Toolkits allow/blocklist; our `arb_blacklist.json`).
- **Drawdown warnings / kill-switch — PAPER-ONLY framing** (MrFadiAi 4-layer; Toolkits breaker) → as *advisory tripwires*, never order halts.
- **Low-sample warnings + one-source/one-wallet detection** — our `harvest_quality` effective-N (already built; Toolkits adaptive-threshold echoes it).

**D. Backtesting & replay**
- **Deterministic replay** + saved snapshots (PolyWeather SQLite truth history; our `gamma_meta_cache.json`).
- **Walk-forward validation** (PolyWeather) vs our as-of sweep (`smart_money_sweep`).
- **Paper/live isolation** via dual toggles `enable_trading`+`mock_trading` (Toolkits) — we are paper-by-construction.
- **Test fixtures** (lp_tool coarse-logic tests; Kalshi seed=42).
- **Postmortem reports** (our `arb_postmortem`) + **version-tracked A/B backtest** (PolyWeather `backtest_deb_versions`).
- **Reproducible scorecards** (our `scoreboard.py` + `trials.py`).

**E. UX / operator surface**
- **Daily digest layout** (our `poly_digest.py`) + edge-ranked scan summary (PolyWeather).
- **Telegram/Discord summaries** (CloddsBot multi-channel; MrFadiAi panel).
- **Terminal/web dashboards** (Toolkits TUI; PolyWeather terminal).
- **Audit trails / incident visibility** (CloddsBot ledger; PolyWeather ops dashboard).
- **"why this signal passed/failed" explanations** (PolyWeather evidence-chain modal) — we already emit gate `reasons[]`; enhance.

## 4. Fit-to-our-system matrix

| Pattern | Source | Class | Notes |
|---|---|---|---|
| Liquidity/spread snapshot at forecast/fill time (reward-band δ + depth-in-band) | lp_tool, PolyWeather | **ADOPT_NOW** | fixes our gamma-nulls-liquidity gap |
| Gaussian calibration → P(YES) per bucket + reliability diagram | PolyWeather | **ADOPT_NOW** | weather lane loses to crowd; calibration is the likely fix |
| Segmented Brier by source-reliability / freshness / model-spread | PolyWeather | **ADOPT_NOW** | extends `forecast_selective.py` |
| Per-city weather risk + settlement-source profiles | PolyWeather | **ADOPT_NOW** | better weather segmentation; config file |
| "Why passed/failed" explanations in digest | PolyWeather, ours | **ADOPT_NOW** | enrich `poly_digest` 🛡️ line + gate reasons |
| Stronger blacklist categories (allow/blocklist + tags) | Toolkits | **ADOPT_NOW** | extend `arb_blacklist.json` |
| Source reliability scores (per forecast_source / per settlement-source) | PolyWeather, PolyVision | **ADOPT_NOW** | feeds the win-quality gate's "source has edge in category" check |
| Deterministic replay report format / version-tracked A/B | PolyWeather | **ADOPT_NOW** | formalize `arb_postmortem` + `smart_money_sweep` output |
| Strategy registry for paper lanes | Toolkits, MrFadiAi | ADOPT_LATER | refactor lanes behind one registry |
| Market metadata cache w/ TTL + category filters | Toolkits | ADOPT_LATER | centralize gamma meta beyond current cache |
| DEB multi-model blend (MAE-weighted + bias shrinkage) | PolyWeather | ADOPT_LATER | bigger weather build; after calibration proven |
| XGBoost tabular baseline forecaster (control) | Kalshi | ADOPT_LATER | as a control source in brier ledger |
| Centralized config schema (public JSON + creds YAML) | Toolkits, MrFadiAi | ADOPT_LATER | only if lane count grows |
| Edge-ranked scan terminal (TUI/web) | PolyWeather, Toolkits | RESEARCH_ONLY | nice UX, not win-quality-critical |
| Hash-chained decision audit ledger | CloddsBot | RESEARCH_ONLY | we already have trials.py chain |
| Semantic memory + LanceDB | CloddsBot | RESEARCH_ONLY | overkill now |
| External analytics feeds (TREMOR/Probalytics/Polysights) | Awesome list | RESEARCH_ONLY | evaluate as data sources, not deps yet |
| Whale on-chain ABI-decode signal | Toolkits | RESEARCH_ONLY | interesting, Polygon-specific |
| 4-layer drawdown/kill-switch as ORDER halts | MrFadiAi | REJECT | live-exec concept; only keep as paper advisory |
| Circuit-breaker that blocks live orders | Toolkits | REJECT | no live orders to block |
| Order creation / repricing / cancel-replace | lp_tool | REJECT | execution mechanics |
| Private-key / funded-wallet workflows | MrFadiAi, lp_tool | REJECT | scope guard |
| DEX swaps, CTF split/merge/redeem | MrFadiAi | REJECT | execution |
| Copying AGPL / unlicensed code | PolyWeather, Kalshi, lp_tool | REJECT | license review fails → ideas only |
| SaaS/payments/leaderboard social | PolyWeather | REJECT | irrelevant |

### ADOPT_NOW detail (target file · benefit · risk · test · rollback · why-win-quality)
1. **Liquidity/spread snapshot at forecast/fill time**
   - target: `forecaster.py` + `smart_money_sweep.py` capture; consume in `harvest_quality.win_quality_gate`
   - benefit: real liquidity/spread filter (currently blind — gamma nulls it post-resolution)
   - risk: LOW (additive read-only fields)
   - test: `python3 forecaster.py --dry-run` then confirm `liquidity_at_forecast` in `brier_ledger.jsonl`
   - rollback: stop writing the field; gate already treats `None` as skip
   - why: turns the gate's liquidity/spread checks from no-ops into real filters
2. **Gaussian calibration → P(YES) per bucket + reliability diagram**
   - target: `weather_edge.py` (emit calibrated P(YES)); `brier_loop.py calib` (reliability table)
   - benefit: weather Brier 0.112 vs crowd 0.074 → close the gap via calibration
   - risk: MEDIUM (changes a forecast source's numbers; keep old as a labeled source for A/B)
   - test: `python3 weather_edge.py && python3 brier_loop.py calib`
   - rollback: revert to raw point→bucket; both labeled distinctly in ledger
   - why: better-calibrated probabilities = higher selective win-quality
3. **Segmented Brier by source-reliability / freshness / model-spread**
   - target: `forecast_selective.py`
   - benefit: find exactly where each source is trustworthy (extends category/odds/horizon)
   - risk: LOW (read-only analysis)
   - test: `python3 forecast_selective.py`
   - rollback: remove the new segment dims
   - why: sharper selective-betting thresholds → fewer, higher-confidence picks
4. **"Why passed/failed" explanations + stronger blacklist + source-reliability scores**
   - target: `poly_digest.py` (🛡️ reasons), `arb_blacklist.json` (allow/blocklist+tags), `harvest_quality.py` (source-cat reliability)
   - benefit: daily honesty + fewer mislabeled arbs + the gate's "source-has-edge-in-category" check becomes data-driven
   - risk: LOW (advisory/config)
   - test: `python3 win_quality_brief.py && python3 poly_digest.py`; `python3 arb_postmortem.py --replay`
   - rollback: revert config / digest line (checkpoint pattern as before)
   - why: every signal gets a defensible accept/reject reason

## 5. Immediate safe upgrades only (analysis/reporting — no live trading)
- Better **weather-market segmentation** (per-city risk/settlement-source; freshness tier).
- Better **forecast calibration tables** (Gaussian P(YES) + reliability diagram in `brier_loop calib`).
- **Liquidity/spread persistence at forecast time** (close the gamma-null gap).
- **Strategy registry for paper lanes** (organize lanes; no behavior change).
- **Clearer daily digest** (edge-ranked + why-passed/failed).
- **Stronger market blacklist categories** (allow/blocklist + tags in `arb_blacklist.json`).
- **Source-specific reliability scores** (per forecast_source + per settlement-source).
- **Deterministic replay report format** (standardize postmortem/sweep output).
- **"Why rejected" explanations** for each candidate (gate `reasons[]` → digest + report).
- (Excluded by scope: live trading, private keys, auto-order placement, real-money sizing.)

## 6. Final section

**Top 5 patterns to borrow NOW**
1. Liquidity/spread snapshot at forecast/fill time (lp_tool δ-band + depth; PolyWeather).
2. Gaussian calibration → P(YES) per bucket + reliability diagram (PolyWeather).
3. Segmented Brier by source-reliability / freshness / model-spread (PolyWeather).
4. "Why passed/failed" explanations + source-reliability scores in the gate/digest.
5. Stronger blacklist categories (allow/blocklist + tags) — Toolkits.

**Top 5 to reject or defer**
1. REJECT: private-key / funded-wallet workflows (MrFadiAi, lp_tool).
2. REJECT: order creation / repricing / cancel-replace execution (lp_tool).
3. REJECT: copying AGPL/unlicensed code — ideas only (PolyWeather, Kalshi, lp_tool).
4. DEFER: DEB multi-model blend + XGBoost control (PolyWeather, Kalshi) — after calibration proven.
5. DEFER/RESEARCH: edge-ranked TUI/web dashboard + external feeds (Toolkits, TREMOR/Probalytics).

**Recommended next mini-build:** *Liquidity-at-forecast-time capture + a calibration table.* Add `liquidity`/`spread`
fields when `forecaster.py`/weather log to `brier_ledger.jsonl`, and add a `brier_loop.py calib` reliability
diagram. Small, additive, read-only — and it unblocks BOTH the win-quality gate's liquidity/spread checks and
the weather lane's calibration gap.

**Recommended later architecture build:** *A paper-lane strategy registry + shared analysis core with per-source
adapters* (Toolkits trait/registry + MrFadiAi service-per-lane), so every lane (arb, copy, forecast, weather,
LP) declares the same interface: `generate → enrich → gate → report`, all flowing through `harvest_quality` and
`trials.py`. No execution layer — adapters are read-only data sources.

**How these repos raise win-rate without making the bot reckless:** every borrowed idea targets *measurement and
selection*, not *action*. Calibration (PolyWeather) makes our probabilities honest; liquidity/δ-band snapshots
(lp_tool) ensure an "edge" is actually fillable; segmented Brier + source-reliability tell us *where* a source is
trustworthy so we bet *fewer, higher-confidence* picks; the blacklist + "why-rejected" explanations stop
structurally-unsafe signals (the French-Open arb class) from ever being labeled tradeable. We deliberately take
the risk repos' *risk-layer shapes* (circuit-breaker, per-category limits, drawdown tiers) only as **paper
advisories**, and reject their execution/private-key/order-placement mechanics entirely. Net effect: the system
gets better at saying "this signal is real and fillable" or "this is a false positive — here's why," which raises
realized win-quality precisely because it makes the bot *more selective and more honest*, not more aggressive.
