# Polymarket Frank-Wolfe Arbitrage Bot — Handoff Document
**Owner:** Andy Dominguez
**Last updated by:** Claude (Anthropic Cowork) — April 27 2026 (session 3)
**For:** Jarvis, future Claude sessions, or Andy himself

---

## What This Is

A from-scratch arbitrage bot for Polymarket based on the research paper:
arXiv:2508.03474 — *Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets*

The core idea: prediction markets sometimes misprice outcomes, especially when
logical dependencies between markets create exploitable inconsistencies.
The Frank-Wolfe algorithm finds the optimal trade given those constraints.

---

## Current Build Status

| Month | Component | File | Status | % Done |
|-------|-----------|------|--------|--------|
| 2 | REST collector | `collector.py` | ✅ Working | 100% |
| 2 | WebSocket collector | `collector_ws.py` | ✅ Working (8 bugs fixed) | 100% |
| 2 | Analyzer / CSV export | `analyze.py` | ✅ Working | 100% |
| 2 | Easy launcher | `run.sh` | ✅ Working | 100% |
| 3 | Dependency detector | `build_constraints.py` | ✅ Done — 1,418 constraints | 100% |
| 4 | Frank-Wolfe optimizer | `optimizer.py` | ✅ Built, scanning daily | 100% |
| 5 | Execution layer | `executor.py` | ✅ Built — paper mode ready | 100% |
| 6 | Position sizing | `risk.py` | ✅ Built — Kelly criterion | 100% |

**Overall: ~90% complete**

### What's left before live trading:
1. Paper trade for 2 weeks: `python3 ~/Documents/polymarket-bot/executor.py --paper`
2. Set up Polymarket account + MetaMask with USDC on Polygon
3. Install py-clob-client: `pip3 install py-clob-client`
4. Set POLYMARKET_PRIVATE_KEY env var
5. Update STARTING_BANKROLL in risk.py to your actual USDC balance
6. Run `risk.py --size-only` to verify position sizes look reasonable
7. Go live: `python3 ~/Documents/polymarket-bot/risk.py --live`

---

## What To Do Next (in order)

---

## What To Do Right Now (April 2026)

All 6 months of code are built. The bot is in paper trading phase.

**Daily operations (Cowork scheduler handles automatically at 8am):**
```bash
python3 ~/Documents/polymarket-bot/optimizer.py   # scan for arb
python3 ~/Documents/polymarket-bot/executor.py --paper  # log what we'd trade
```

**When you have a real Polymarket account + USDC:**
```bash
export POLYMARKET_PRIVATE_KEY=0x_your_key_here
python3 ~/Documents/polymarket-bot/risk.py --live
```

---

## Historical Notes (context for debugging)

### WebSocket collector bugs (fixed April 21 2026)

### Step 1 — Retest the WebSocket collector (3rd round of fixes — April 21 2026)

**Root cause found:** ws_snapshots.db had 10,710 rows all with NULL prices.
ws_raw.log was never created → WS was connecting but receiving 0 messages.

**7 bugs fixed so far in collector_ws.py:**
1. ~~Subscription field was `market_ids` → fixed to `assets_ids`~~ (prior session)
2. ~~Prices cast from dict incorrectly → fixed multi-field fallback parsing~~ (prior session)
3. ~~Questions pulling from empty price_cache on startup → fixed to use `token_question` directly~~ (prior session)
4. ~~Missing `"id"` field in subscription — Polymarket silently ignores subs without it~~ (session 2)
5. ~~Wrong event type names — `"price_changed"` → `"price_change"` (no trailing d)~~ (session 2)
6. ~~`except Exception: pass` swallowing parse errors silently~~ (session 2)
7. **NEW (session 2, round 2):** `price_change` events carry prices in a NESTED `price_changes[]` list,
   not at top level. Old code read top-level `asset_id` (missing on these messages) and dropped every one.
   Fixed: iterate `msg["price_changes"]` and handle each entry.
8. **NEW (session 2, round 2):** `book` events: `asks[]` is sorted DESCENDING — `asks[0]` ≈ 0.999 (worst).
   Best ask = `asks[-1]`. Old code always stored ~0.99 for every token → every row was 0.99/0.99/1.98.
   Fixed: use `asks[-1]`.

**Also added:** `ws_diagnose.py` — a standalone tool that connects, dumps raw messages,
and prints every event_type seen. Run this first to confirm messages are flowing.

### Step 1 — Run the diagnostic first
```bash
python3 ~/Documents/polymarket-bot/ws_diagnose.py
```
Expected: 20 messages logged, summary shows event types like `"price_change"`, `"book"`.
Check `ws_diagnose.log` for full output. If 0 messages arrive → WS URL may have changed.

### Step 1b — Then run the main collector
```bash
pip3 install websockets requests rich
python3 ~/Documents/polymarket-bot/collector_ws.py
```
Expected: live table updating in real time with prices. ws_raw.log should appear with first 20 raw messages.

### Step 2 — Install dependency detector deps (10 min)
```bash
pip3 install sentence-transformers scikit-learn anthropic
```
Then set your Anthropic API key:
```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

### Step 3 — Run dependency detector (let it run overnight)
```bash
python3 ~/Documents/polymarket-bot/dependency_detector.py
```
This embeds all market questions collected so far and sends candidate pairs
to Claude Haiku for logical classification. Costs ~$0.001/pair.
Output: `~/Documents/polymarket-bot/constraints.json`

### Step 4 — Build optimizer.py (Month 4 — biggest coding task)
See spec below. This is the Frank-Wolfe implementation.

### Step 5 — Build executor.py (Month 5)
See spec below. Requires a Polymarket account and USDC on Polygon.

---

## File Map

```
~/Documents/polymarket-bot/
├── collector.py          REST polling collector (v1, working)
├── collector_ws.py       WebSocket real-time collector (v2, working)
├── analyze.py            SQLite analyzer + CSV exporter
├── db_utils.py           Safe SQLite connect (FUSE/journal fix — used everywhere)
├── dependency_detector.py Month 3 — find correlated markets via Gemini
├── build_constraints.py  Month 3 alt — no-API auto constraint builder
├── expand_constraints.py Month 3 alt — expand mutex clusters for sports
├── find_pairs.py         Month 3 alt — manual pair review mode
├── optimizer.py          Month 4 — Frank-Wolfe optimizer (WORKING)
├── executor.py           Month 5 — paper/live trade executor (WORKING)
├── risk.py               Month 6 — Kelly criterion position sizing (WORKING)
├── run.sh                Easy launcher for collector
├── scan.sh               Daily scan pipeline (collector → optimizer → log)
├── snapshots.db          SQLite DB from REST collector
├── ws_snapshots.db       SQLite DB from WebSocket collector
├── constraints.json      1,418 market dependency constraints
├── trades.json           Optimizer output (arb opportunities)
├── sized_trades.json     risk.py output (Kelly-sized trades)
├── paper_trades.json     Paper trade log
├── live_trades.json      Live trade log (after you go live)
├── opportunities.csv     analyze.py output
└── HANDOFF.md            This file
```

---

## Spec: optimizer.py (Month 4)

Build this AFTER constraints.json exists.

```python
"""
Frank-Wolfe optimizer for Polymarket arbitrage.

INPUTS:
  - current_prices: dict of {token_id: price} from ws_snapshots.db
  - constraints: loaded from constraints.json
    (list of impossible outcome combinations between market pairs)

ALGORITHM:
  1. Build the marginal polytope M(G):
     - Variables: joint probability over all outcome combinations
     - Constraints: probabilities sum to 1, impossible combos = 0
  2. Run Frank-Wolfe:
     - Compute gradient of KL divergence at current iterate x
     - LP oracle: find vertex s = argmin <grad, s> over M(G)
     - Update: x = x + (2/(t+2)) * (s - x)
     - Stop when convergence gap < 1e-5
  3. Profit = Bregman divergence (KL) between current prices and projection
  4. If profit > 0.03 (covers 2% fees): output trade recommendation

KEY LIBRARIES:
  - scipy.optimize.linprog (LP oracle, free)
  - OR-Tools (better LP solver, free): pip install ortools
  - numpy for matrix ops
  - cvxpy for cleaner constraint specification (optional)

OUTPUT:
  trades.json — list of {market_id, side, size, expected_profit}
"""
```

---

## Spec: executor.py (Month 5)

Build this AFTER paper trading with optimizer.py for at least 2 weeks.

```python
"""
Polymarket CLOB order executor.

SETUP NEEDED BEFORE THIS:
  1. Create Polymarket account at polymarket.com
  2. Fund with USDC on Polygon network
  3. Export private key from MetaMask
  4. pip3 install py-clob-client

KEY RULES:
  - NEVER hold an unhedged position
  - Leg cancellation timeout: 10 seconds
    (if leg 1 fills but leg 2 doesn't → cancel leg 1 immediately)
  - Max position: 50% of available order book depth at target price
  - Paper trade for 2 weeks before real capital

CLOB API:
  from py_clob_client.client import ClobClient
  client = ClobClient(host="https://clob.polymarket.com",
                      key=PRIVATE_KEY, chain_id=137)
"""
```

---

## Key Constants / Numbers to Know

- Polymarket fee: 2% maker/taker
- Minimum profitable edge after fees: ~0.03 (3 cents per dollar)
- ARB_THRESHOLD in code: 0.97 (YES + NO sum below this = signal)
- Polygon block time: 2 seconds (hard floor for execution)
- Frank-Wolfe typically converges in 50–150 iterations
- Paper found 41% of markets showed arb at some point, median mispricing $0.60

---

## Research References

- Primary paper: https://arxiv.org/abs/2508.03474
- Frank-Wolfe for marginal polytope: https://arxiv.org/pdf/1511.02124
- Polymarket CLOB API: https://docs.polymarket.com/developers/CLOB/websocket/wss-overview
- py-clob-client: https://github.com/Polymarket/py-clob-client

---

## Notes for Next Claude Session

1. Always read this file FIRST before touching any code
2. Don't modify collector.py or collector_ws.py while they're running
3. The WebSocket collector (collector_ws.py) needs testing — that's the first task
4. All major decisions are documented in the file docstrings
5. Andy uses Jarvis (Claude Code) for execution and Cowork Claude for planning
6. Andy's Anthropic API key needs to be set for dependency_detector.py
7. Don't start Month 4 until constraints.json has at least 50 entries
