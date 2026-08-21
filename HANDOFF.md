# HANDOFF — Polymarket bot (as of 2026-05-29)

Single source of truth to continue in a new session. Also see memory at
`~/.claude/projects/-Users-andydominguez-code-polymarket-bot/memory/` (start with `MEMORY.md`).

---

## TL;DR — what this is now
A **two-agent Polymarket research desk**, fully automated, **PAPER only — no wallet, no orders, zero money at risk.**
It rigorously tested every hyped Polymarket strategy, ruled most out with evidence, and is now
live-testing the one lane retail can plausibly win (directional forecasting).

Bot code: `~/code/polymarket-bot/`  ·  DB: `~/Library/Application Support/polymarket-bot/ws_snapshots.db` (NOT in bot dir).

---

## THE VERDICT MAP (the core result)
| Lane | Verdict | Evidence |
|---|---|---|
| Mutex / complete-set arb | ☠️ **DEAD** | best edge −4¢/$1, 0 of 1,134 clusters positive after fees |
| News-latency (Polymarket breaking feed) | ☠️ **DEAD** | feed lags the market; 0/2 capturable at headline |
| Crypto latency-arb (taker) | ☠️ **Speed-gated** | 2.7s window, needs sub-second HFT infra |
| Crypto maker-MM (15-min BTC up/down) | ☠️ **Toxicity-gated (now quantified)** | **EV linear in toxicity: −$0.34/window per pct-pt, drift-independent.** Balanced breakeven ≈tox 0.05; up-markets negative ≈0.20; no profitable regime above ≈0.23. Real crypto tox 0.15–0.25+ → dead. (2026-06-05, poly-maker model in crypto_mm_sim.py) |
| LP rewards (slow markets) | ⚠️ **Marginal** | only low-vol works; best candidate Ivan Cepeda (Colombia): 83% windows +, worst −$4 |
| **Directional forecasting (OBSERVER)** | 🔬 **UNDER TEST** | crowd Brier 0.13 overall but **0.22 on uncertain 20-80% markets** = the room |

**Through-line:** the edge that exists = directional conviction + HFT-speed execution, neither retail-accessible.
We decomposed the famous "$1M coinman2" wallet ourselves: **+109% directional, −9% execution → multi-strategy, not a copyable algo.**
The only lane with a *plausible* retail edge is **directional forecasting** (knowledge race, not speed race) — now under live test.

---

## WHAT'S RUNNING (OpenClaw crons — all auto, post to Discord)
MARKET agent (model `openai-codex/gpt-5.4`, posts `#market-wall` = `1498050381559758899`):
```
 8:00 ET  Polymarket morning brief        scan.sh (collect→optimizer→summary→paper_sim)
 8:30 ET  MARKET arb-monitor daily        within-market arb
 9:00 ET  MARKET climate-baseline daily
 9:30 ET  MARKET LP-reward scan daily      lp_brief.py  → lp_brief.txt
 9:35 ET  MARKET latency-arb measure       latency_logger.py
10:00 ET  MARKET directional-news scan     news_brief.py → news_brief.txt
12:30 ET  MARKET crypto-toxicity measure   calibrate_toxicity.py → toxicity_brief.txt
```
OBSERVER agent (model `openai-codex/gpt-5.5`, posts its wall `1509778108822065213`):
```
11:00 ET  OBSERVER Polymarket forecast loop   brier_loop.py (cron id 35a8666d-6647-4f6b-a674-97fb53e7b1ce)
          snapshot → pending → predict up to 6 uncertain mkts → forecast → score
```
Cron mgmt: `openclaw cron list` / `cron runs --id <id>` / `cron run <id>` (test-fire). Store: `~/.openclaw/cron/jobs.json` (gateway-owned — edit via CLI, not by hand). Backups in `.bak/cron-jobs-*.json`.

### Paper state (live, accumulating)
- **$600 arb paper sim** — `paper_sim.py` + `paper_state.json`, window 2026-05-28→2026-06-12. Flat $600/0 trades (correct — no arb). PnL log: `paper_pnl.csv`.
  - **(2026-06-05) Now books at RESOLUTION, not instantly.** Qualifying opps open as `pending_positions[]`; `settle_pending()` books realized P&L from gamma outcomes once all legs resolve. Two guards reject fake arbs: `max_plausible_net_pct` (aggregate) + `dead_leg` (per-leg $1/$0 filler). bankroll/cumulative_pnl = **realized only**; summary shows pending/unrealized separately. paper_sim now makes gamma network calls during settlement (defensive; `settle_via_api` toggles). This killed the 2026-06-04 +$12.73 phantom; book reset to $600. See `paper-sim-phantom-profit.md`.
- **6 OBSERVER forecasts** in `brier_ledger.jsonl` awaiting resolution. Standout: "Trump announces US blockade" OBSERVER 0.62 vs market 0.18 (+43pts). First to score: French Open ~Jun 7.

---

## THE TOOLKIT (all in `~/code/polymarket-bot/`, stdlib-only except arb stack, all read-only/paper)
**Arb stack:** `dependency_detector.py` (regen constraints.json from Polymarket negRisk groups — RE-RUN MONTHLY), `collector_ws.py` (sharded WS collector, watches top 1000 liquid constraint markets via `collector_watchlist.json`), `optimizer.py` (Frank-Wolfe mutex arb → trades.json), `paper_sim.py` ($600 bankroll sim), `scan_summary.py`, `scan.sh` (daily orchestrator), `prune_db.py`.
**LP lane:** `reward_scan.py` (rank reward pools), `lp_sim.py` (MC maker sim w/ adverse selection), `lp_calibrate.py` (real per-market params), `lp_paper.py` (real-path paper LP), `lp_robust.py` (rolling-window robustness + `compute_robustness()`), `lp_brief.py` (daily recommend → lp_brief.txt).
**News/directional:** `news_logger.py` (backtest news-reaction), `news_brief.py` (live-mover watchlist).
**Latency:** `latency_logger.py` (Binance vs PM lag), `crypto_mm_sim.py` (maker MM on 15-min BTC, real klines — `--maker-model {symmetric,polymaker}`; polymaker ports warproxxx/poly-maker's real logic and yields the linear-toxicity law above).
**Calibration/analysis:** `calibrate_toxicity.py` (markout toxicity from real trades), `pnl_decompose.py` (wallet PnL → directional vs execution edge).
**Forecasting (directional lane):** `brier_loop.py` — `baseline` (crowd Brier), `snapshot` (log open mkts), `pending` (list to forecast), `forecast --slug --prob` (fill), `score` (Brier vs market). Ledger: `brier_ledger.jsonl`.
**Utility:** `scans/shot.py` (clean PNG screenshots via camofox REST, bypasses MCP).

---

## KEY API / DATA GOTCHAS (learned the hard way)
- **Binance** `api.binance.com` → HTTP 451 (US geo-block). Use **`data-api.binance.vision`** (market-data mirror, US-OK).
- **Gamma prices-history**: `startTs/endTs+fidelity` 400s for ranges >7d → use `interval=max`; BUT for CLOSED markets use a tight `startTs/endTs` window (interval=max often empty).
- **Gamma recently-RESOLVED markets**: filter `end_date_min`/`end_date_max` (NOT `order=endDate` — surfaces far-future placeholder end-dates).
- **Gamma by-id** (`?id=`): pass explicit `limit` >= chunk or it truncates (~half).
- **CLOB `/sampling-markets`**: reward-eligible markets w/ `rewards.rates[].rewards_daily_rate` ($/day), `min_size`, `max_spread`.
- **CLOB `/book?token_id=`**, **`/prices-history?market=<token>`**, **`/midpoint`**.
- **`data-api.polymarket.com/trades?market=<condId>` or `?user=<wallet>`**: per-trade side/price/size/ts/outcomeIndex (for markout + PnL decomp).
- **negRisk groups** (`negRisk`+`negRiskMarketID`) = Polymarket's own mutex designation; basis of dependency_detector.
- **Cron model**: `openai-codex/gpt-4.1` was RETIRED (the bug that killed MARKET crons for days). Use `gpt-5.4`/`gpt-5.5`.

---

## AGENTS (OpenClaw)
- **MARKET** (`~/.openclaw/workspace/market/`) — Polymarket OPERATOR. Runs the scans, posts briefs, diagnose/propose-fix. Reads bot, never writes code. Persona paths FIXED this session (was pointing at nonexistent `~/Documents/polymarket-bot/` + `polymarket.db`; now `~/code/polymarket-bot/` + `ws_snapshots.db`).
- **OBSERVER** (`~/.openclaw/workspace/observer/`) — OSINT/forecast agent (SIGNAL, not trading). `markets()` connector (osint_sources.py via shadowbroker :8077) + `forecast.py` Brier ledger. Now wired to the directional lane via the brier_loop cron.
- camofox MCP shim patched (`~/.openclaw/mcp/camofox_shim/server.py`) to return clean base64 screenshots — needs MCP reconnect to take live effect (shot.py bypasses it anyway).

---

## OPEN QUESTIONS — what to check NEXT SESSION (the verdicts that resolve over time)
1. **OBSERVER Brier scorecard** (THE big one): `python3 brier_loop.py score`. Does OBSERVER beat the crowd, esp. on uncertain markets (bar ~0.22)? Watch the Trump/blockade 0.62-vs-0.18 call. French Open ~Jun 7 scores first. → directional alpha = the only plausible retail edge.
2. **Crypto toxicity** readings from the 12:30 cron (`#market-wall` / `toxicity_brief.txt`): is crypto up/down in the losing (>15%) regime? Settles the maker-MM verdict.
3. **$600 arb paper sim**: `cat paper_pnl.csv` (expect flat $600 — confirms no arb).
4. **LP candidate persistence**: does `lp_brief.py` keep surfacing robust candidates (Ivan Cepeda et al.) over days?
5. **Latency lag**: `latency_logger.py` during a VOLATILE US session (overnight is dead) — does PM visibly trail Binance?

---

## HOW TO RESUME
1. Read this file + `MEMORY.md` (memory dir above). The detailed findings are in `strategy-findings-arb-dead-rewards-lane.md`.
2. Check Discord `#market-wall` (MARKET) + OBSERVER's wall for accumulated cron posts.
3. Pull current state:
   ```
   cd ~/code/polymarket-bot
   python3 brier_loop.py score          # OBSERVER forecast scorecard
   cat paper_pnl.csv                    # arb paper sim
   cat lp_brief.txt news_brief.txt toxicity_brief.txt scan_summary.txt 2>/dev/null
   openclaw cron list                   # confirm 8 crons healthy
   ```
4. Monthly maintenance: `python3 dependency_detector.py` (refresh constraints.json — it decays as markets resolve).

## HONEST BOTTOM LINE
No easy retail edge found on Polymarket. 4 hyped lanes ruled out, 1 marginal (slow-market LP), 1 under live test
(directional forecasting via OBSERVER) — that's the only one that could flip to "yes" without HFT infra. The desk
now answers the open questions automatically over the coming weeks; the OBSERVER Brier scorecard is the verdict that
decides whether any lane is worth a real wallet. Until then: keep it paper.
