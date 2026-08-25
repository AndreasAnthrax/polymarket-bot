# Data — sources, config, storage

## External sources

All keyless and public. No credentials are required to run this repo.

| Source | Endpoint | Used by | Notes |
|---|---|---|---|
| **Polymarket Gamma** | `gamma-api.polymarket.com/markets` | 23 call sites — the dominant source | Market metadata, `outcomePrices`, `clobTokenIds`, liquidity, volume, `endDate` |
| **Polymarket CLOB** | `clob.polymarket.com` | order books, history | `/book`, `/prices-history`, `/sampling-markets`, `/midpoint`, `/price` |
| **Polymarket Data** | `data-api.polymarket.com` | toxicity, PnL, smart money | `/trades`, `/v1/leaderboard` |
| **Polymarket WS** | `ws-subscriptions-clob.polymarket.com` | `collector_ws.py` | Sharded 500 tokens/conn, 1000 market cap |
| **Kalshi** | `api.elections.kalshi.com/trade-api/v2` | `kalshi_feed.py` | **Prices in cents** — normalized to 0–1. No free-text market search, so discovery goes via event titles |
| **Binance** | `data-api.binance.vision/api/v3` | crypto sims, latency | US-accessible keyless mirror |
| **Yahoo Finance v8** | `query1.finance.yahoo.com/v8/finance/chart` | `market_data.py`, `world_intel_scan.py` | The actual equity/macro feed — note it is *not* listed in `sources.yaml` |
| **Open-Meteo** | geocoding + forecast | `weather_edge.py` | Temperature markets |
| **PolyLLM** | `127.0.0.1:8765/chat` | forecaster, analyst, CB docs | Pools free cloud tiers; returns `model_used`, recorded as `polyllm:<model>` so grading is per-model. Ollama `qwen3:8b` is the fallback |

### Two quirks worth knowing

**Gamma's undocumented 100-row page cap.** `limit=150/200/400/500` all return
exactly 100 rows. `brier_loop.get_paged()` is the shared fix: advance the offset
by rows *actually returned*, de-duplicate on `id`/`conditionId`/`slug` (volume-
ordered walks repeat rows), and stop on a short page or the ~offset-2100 ceiling.
Used by `weather_edge`, `forecaster`, `calibrate_toxicity`, `brier_loop`.

**IPv4 pinning.** `market_data.ipv4_only()` is a shared context manager that
forces IPv4 resolution. The host's IPv6 route blackholes and `urllib` has no
happy-eyeballs fallback, producing ~60s stalls that once hung the 14:15 digest.

High-volume markets that cannot be paged back far enough on `/trades` are
**skipped, not estimated**.

## Collection layer

- **`collector_ws.py`** — Gamma bootstrap → WebSocket subscribe → in-memory
  price cache → SQLite snapshot every 5s. Flags any market where YES+NO < 0.97.
- **`market_data.py`** — Yahoo bars → session-aware OHLCV plus ATR, VWAP,
  z-score and opening range. Atomic tmp+rename into `market_cache/`, TTL by
  interval (1m 300s → 1d 3600s).
- **`pmxt_readonly_scan.py`** — Gamma rows bucketed into 8 themes (trump politics,
  Iran, Russia/Ukraine, China/Taiwan, oil, central banks, world economies,
  metals) → brief + snapshot + the largest ledger.
- **`xvenue_scan.py`** — Polymarket vs Kalshi on mapped pairs. Currently silent:
  **zero pairs enabled**.

## News and intel

- `news_brief.py` — live Gamma movers, ranked.
- `news_logger.py` — *not* a live feed. A backtester over hardcoded seed events;
  its finding was that the @Polymarket breaking ticker **lags** the market.
- `world_intel_scan.py` — 10 Yahoo macro symbols (S&P, Nasdaq, VIX, DXY, 10Y,
  gold, silver, WTI, natgas, BTC).
- `cb_doc_analyst.py` — harvests central-bank PDF URLs from reflex artifacts,
  extracts text, summarizes via PolyLLM into numbered cards.
- `cb_patterns.py` — banks daily rollups, because reflex artifacts prune at 14
  days. **Long-horizon central-bank patterns exist only because of this bank.**
- `weather_edge.py` — regex-parses temperature questions, geocodes the city,
  applies a Gaussian around the Open-Meteo forecast with a lead-time sigma.

## Configuration model

`pmconfig.py` is a thin PyYAML loader over `config/` (root overridable via
`POLYMARKET_BOT_DIR`).

| File | Holds |
|---|---|
| `watchlist.yaml` | Hand-curated `{market_id, slug, name}` by category |
| `sources.yaml` | Endpoint registry, so providers can be swapped without code edits |
| `xvenue_map.yaml` | Cross-venue pairs + fee defaults (pm 2%, kalshi 1%, min net spread 4%) |
| `discord_routes.yaml` | Route kind → channel, **`dry_run: true` by default** |

Two honest caveats: `sources.yaml` is **partly aspirational** — several scripts
hardcode their URLs, and Yahoo isn't listed at all. And `discord_routes.yaml`
defaulting to `dry_run` is an approval gate, not an oversight.

## Storage

**SQLite.** `ws_snapshots.db` (order-book snapshots) and `trials.db` (the
hash-chained trial log). `db_utils.safe_connect()` sets WAL, `synchronous=NORMAL`
and a 5s busy timeout — switched from `MEMORY`/`OFF` after **four corruptions**
in April–June. `prune_db.py` enforces retention (`POLYMARKET_KEEP_HOURS`,
default 24), maintains the `(market_id, captured_at)` index, and VACUUMs on
Sundays only. It runs as step 0 of `scan.sh`.

**Append-only JSONL ledgers.** One JSON object per line, never rewritten:

| Ledger | Records |
|---|---|
| `brier_ledger.jsonl` | Forecast rows: slug, market prob, forecast prob, source, end date, outcome |
| `calibration_ledger.jsonl` | Price-band snapshots, outcome filled in later |
| `decision_ledger.jsonl` | Per-lane daily read, score, vetoes, churn |
| `paper_lab_ledger.jsonl` | Per-book bankroll, open positions, PnL |
| `strategy_v2_explore.jsonl` | ACCEPT/REJECT with reason code and risk note |
| `observer_refusals.jsonl` | Refusal codes, e.g. `O_CLOSED`, `O_DECISIVE_INFO_PUBLIC` |
| `world_intel_ledger.jsonl` | Daily macro quotes |

The only idempotent-by-day exception is `cb_events_daily.jsonl`, which rewrites
on a date match. Readers must tolerate a **torn trailing line** — a writer can be
interrupted mid-append — so both the Python and Swift decoders skip and *count*
malformed lines rather than failing.

## Caches and state

| Path | Contents |
|---|---|
| `market_cache/` | Yahoo bars, TTL'd |
| `gamma_meta_cache.json` | Closed-market metadata — immutable, so no TTL |
| `tmp_docs/` | Central-bank PDF scratch, sha1-named, pruned after 7 days |
| `day_books/` | 4 intraday strategy states |
| `paper_books/` | 8 Polymarket paper-strategy states |

All of the above, plus every ledger and brief, is **gitignored by design**.
Configuration is source; results are not.
