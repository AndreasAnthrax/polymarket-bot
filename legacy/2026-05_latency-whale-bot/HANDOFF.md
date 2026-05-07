# HANDOFF — Polymarket Latency-Arb Bot

**Last updated:** 2026-05-07 — v2.3 (bootstrap + phase-2 scaffold).
**Owner:** Andy
**Status:** v2.2 plumbing all verified. v2.3 adds REST bootstrap (so the strategy can actually be measured) plus phase-2 whale-mirror scaffold (data-collection only, no execution).

## What this is

Two strategies, one folder:

1. **Latency-arb (primary, v2.x):** watch Polymarket short-duration up/down markets across BTC/ETH/SOL/BNB/DOGE/XRP/HYPE; compare implied probability against the live Chainlink price they resolve on; signal when the order book lags the oracle in the final seconds.

2. **Whale-mirror (phase 2, scaffold only):** watch curated wallets (currently coinman2 = `0x55be7aa…ddca3`) on Polymarket's data API and log every trade. Pure data collection right now — no signals, no mirroring. Existing because the latency-arb edge surface is harshly competed for residential operators, and whale-mirror is structurally less latency-bound.

Both share the same RTDS feed, fair-prob model, and infrastructure.

## v2.3 changes

### Latency-arb: REST bootstrap

The bootstrap problem documented in v2.2 (~2 dump-quality refs per 7 minutes after warmup → too slow to measure edge) is now solved end-to-end via `bootstrap.py`:

- On startup, for each tracked market, fetch the Binance kline at exactly `market.open_ts` matching the market's interval (5m/15m/1h).
- Inject the kline's open price into the RTDS history buffer as a `Price(provenance='bootstrap')`.
- `ReferenceCache` reads `provenance` off matched buffer entries and tags the signal with `quality='bootstrap'` instead of `quality='dump'`.
- `_evaluate` accepts both `dump` and `bootstrap` quality refs as real signals; capture-quality is still filtered out.

Why Binance is OK as a Chainlink proxy at the candle boundary: empirically observed Binance→Chainlink lag is ~500ms-1s with ~0.5% drift on short windows. For a price taken at a specific candle boundary, the offset is small relative to typical 5m moves. Tagging as `bootstrap` quality rather than `dump` lets us compare hit rate between the two later — if `bootstrap` signals systematically lose, downgrade or drop.

HYPE markets cannot bootstrap (no Binance pair). They'll wait for the buffer to fill organically over time.

Rediscovery now also bootstraps newly-discovered markets, not just the startup batch — so the bot keeps an immediate reference for everything that opens during a long run.

### Whale-mirror scaffold (3 new files)

| File | Role |
|------|------|
| `whale_wallets.py` | Hand-curated `WHALE_SEED` list. Currently 1 entry: coinman2. Each entry has handle, address, notes, added date. Add wallets sparingly — each one multiplies our self-inflicted slippage if their trades cluster temporally. |
| `whale_watcher.py` | Async poller of `https://data-api.polymarket.com/trades?user={addr}&limit=100`. Defensive field-name handling (Polymarket's data API has shifted shape before; the watcher coerces multiple variants). Dedupes by `tx_hash` via SQLite primary key. Has `--probe` mode to print one raw response per wallet for schema verification. |
| `whale_log.py` | CSV + SQLite append-only log. `whale_trades.csv` for review, `whale_trades.db` (WAL mode) for queries. Schema includes raw JSON blob for any future re-extraction. |

**v0 explicitly does NOT mirror trades.** Run it for a few hours, look at `whale_trades.csv`, see what coinman2 actually does, decide whether mirroring is worth the slippage and capital.

## Files (full inventory)

| File | Role |
|------|------|
| `slug_parser.py` | Parses `{asset}-updown-{5m,15m,1h}-{ts}` for all 7 supported assets and legacy hourly form. |
| `polymarket_rtds.py` | RTDS WS client. No-filter subscribe; `Price.provenance` field; rolling history buffer (1024 entries per (source, asset) ≈ 17min @1Hz); public `inject_price()` method for bootstrap. |
| `binance_feed.py` | Standalone Binance kline client. Not in the v2.3 hot path — kept for diagnostics + future "Binance leads Chainlink" predictive signal. |
| `bootstrap.py` | REST backfill of RTDS history from Binance klines at startup. |
| `discover_markets.py` | Gamma → `TrackedMarket`. Uses `end_date_min`/`end_date_max` window. |
| `fair_prob.py` | Binary-digital `Φ(ln(S/K) / (σ√τ))`. Pure, unit-tested. |
| `signal_log.py` | Latency-arb signals → CSV+SQLite. `reference_quality` ∈ {'dump','bootstrap','capture','fallback'}. |
| `latency_signal.py` | Latency-arb main loop. Calls `bootstrap_history()` before `rtds.start()`; rediscover-loop bootstraps new markets too. |
| `test_fair_prob.py` | Unit tests for fair_prob + slug_parser. 14/14 passing. |
| `whale_wallets.py` | Curated wallet seed list (phase 2). |
| `whale_watcher.py` | Phase-2 data collector. |
| `whale_log.py` | Phase-2 trade persistence. |

## How to run

```bash
cd ~/Documents/polymarket-latency-bot
source .venv/bin/activate

# IMPORTANT: signal_log schema changed at v2.1. Delete old signals.* if you have any.
rm -f signals.db signals.csv

# Sanity passes
python -m unittest test_fair_prob -v          # 14/14 green
python discover_markets.py                    # ~100 markets, all RTDS-trackable
python polymarket_rtds.py                     # all 7 Chainlink + 6 Binance, 30s
python bootstrap.py                           # confirms Binance backfill works for ~85% (skips HYPE)

# Latency-arb signal loop with bootstrap baked in
python latency_signal.py
#   expect: "bootstrap: N/N refs seeded" line at startup, signals start firing
#   within ~30s instead of ~7min

# Phase-2 whale watcher (separate process)
python whale_watcher.py --probe               # print raw API response, verify shape
python whale_watcher.py                       # run continuously
```

## Verification status (v2.3)

| Component | Status |
|-----------|--------|
| `test_fair_prob` unit tests | ✅ 14/14 (v2.1) |
| Discovery via `end_date_min`/`end_date_max` | ✅ (Jarvis verified, v2.1) |
| RTDS no-filter subscribe | ✅ (Jarvis verified, v2.1) |
| CLOB `/midpoint` shape | ✅ (Jarvis verified, v2.2) |
| Capture-quality filter | ✅ (Jarvis added, v2.2) |
| **Bootstrap end-to-end** | ⚠ **untested** — `python bootstrap.py` will exercise it |
| **Whale-mirror end-to-end** | ⚠ **untested** — needs `--probe` to verify data-API shape |

## Next runs (in order)

1. **Bootstrap smoke test:** `python bootstrap.py`. Expect `succeeded: ~85-110, skipped_hype: ~5-15, errors: <5`. If errors >> 5, Binance probably rate-limited or the kline endpoint shape changed; adjust `_fetch_one_open` accordingly.
2. **Whale-watcher probe:** `python whale_watcher.py --probe`. Confirms the `data-api.polymarket.com/trades?user=` endpoint shape matches what `_coerce_trade` expects. If field names are different, add another fallback in `_coerce_trade`.
3. **Latency-arb 30-min run with bootstrap:** `python latency_signal.py` with `THRESHOLD_PCT=3` in `.env`. Expected: signals fire within ~30s of startup (not ~7min), ~50-200 signals over 30 min depending on market volatility. Compare hit rate (resolution outcome) for `bootstrap` vs `dump` quality once both populations exist.
4. **Whale-watcher run (in parallel, separate terminal):** `python whale_watcher.py`. Let it run several hours and inspect `whale_trades.csv`. Look for:
   - What asset(s) coinman2 actually trades in (if it's only 5m crypto markets, that's consistent with the article's claim)
   - Trade sizes (typical clip size determines our scaling)
   - Trade frequency (bursty vs steady)
   - Win rate on visible resolutions

## Tunables (`.env`)

| Var | Default | Notes |
|-----|---------|-------|
| `THRESHOLD_PCT` | 8 | Drop to 3-5 during measurement runs. |
| `MAX_SECONDS_REMAINING` | 30 | Where the edge lives. |
| `MAX_MARKET_MINUTES` | 60 | `end_date_max` Gamma filter. |
| `TICK_S` | 0.5 | Loop pacing. |
| `MIDPOINT_REFRESH_S` | 1.0 | Per-token-id CLOB debounce. |
| `REDISCOVER_S` | 30 | Gamma refresh + bootstrap-of-new cadence. |
| `RTDS_PING_S` | 5 | Don't change without testing. |
| `SIGMA_ANNUAL_*` | per-asset | Eyeball estimates. |
| `BINANCE_REST` | api.binance.com | Bootstrap source. |
| `POLYMARKET_DATA_API` | data-api.polymarket.com | Whale watcher source. |
| `WHALE_POLL_S` | 30 | 30s catches trades within 30s of fill. Tighten to 5s if you want; below that is rate-limit territory. |

## Strategic note (carry-over from v2.2)

Even with bootstrap fixing the measurement bottleneck, the latency-arb edge after Polymarket's Chainlink migration is structurally harder for residential operators than the article implied. Co-located bots subscribed directly to Chainlink Data Streams will eat the obvious edges first.

Whale-mirror is the structurally better expected-value play for our latency profile — same wallet wins regardless of who sees the on-chain trade first. v2.3 scaffolds the data-collection step; the actual mirror logic is deliberately deferred until we've seen what these wallets do.

Phase 3 (after both have data): if latency-arb shows real edge surviving fees, scope a paper executor; otherwise pivot fully to whale-mirror. If whale-mirror shows clear winning patterns, scope mirror execution with size scaling.

## What's deferred

- **Trading execution.** Both strategies need real edge measurements first. Hard rules when we get there: never hold an unhedged position; cancel a leg within 10s if the second leg doesn't fill.
- **Slippage / fee math.** Polymarket charges ~2% maker/taker. Survival of the edge through fees is the real question.
- **Kelly / position sizing.** Inherit from FW bot's `risk.py`.
- **Binance-leads-Chainlink predictive signal.** Phase 3 only if latency-arb measurement shows a real-but-thin edge worth pushing further.
- **Whale wallet expansion.** Add more `WHALE_SEED` entries only after we've validated the watcher works on the first one.

## Don't touch

`~/Documents/polymarket-bot/` — Frank-Wolfe arbitrage bot. Different strategy, in 2-week paper trade.
