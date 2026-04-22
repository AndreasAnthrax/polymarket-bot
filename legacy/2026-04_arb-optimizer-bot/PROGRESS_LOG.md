# Polymarket Bot — Progress Log
**Last updated:** April 27, 2026
**Overall completion: ~90%**

---

## The 6-Month Build Map

| Month | What | Status | % |
|-------|------|--------|---|
| 1 | Learn the math (LP, Frank-Wolfe, Bregman) | ⏭ skipped | — |
| 2 | Data layer — live price collection | ✅ DONE | 100% |
| 3 | Dependency detector — find linked markets | ✅ DONE | 100% |
| 4 | Frank-Wolfe optimizer — the math engine | ✅ DONE | 100% |
| 5 | Trade executor — place real orders | ✅ DONE | 100% |
| 6 | Risk system — Kelly sizing, paper trading | ✅ DONE | 100% |

**All 6 months of code are built. Now in paper trading phase.**

---

## What's Built Right Now

✅ `collector.py` — REST price collector
✅ `collector_ws.py` — WebSocket real-time collector
✅ `analyze.py` — finds arb signals in DB
✅ `db_utils.py` — safe SQLite connect (FUSE mount fix)
✅ `dependency_detector.py` — Gemini-powered logical dependency detector
✅ `build_constraints.py` — auto constraint builder (no API key)
✅ `expand_constraints.py` — mutex cluster expander for sports markets
✅ `find_pairs.py` — manual pair review tool
✅ `optimizer.py` — Frank-Wolfe optimizer (Month 4)
✅ `executor.py` — paper/live trade executor (Month 5)
✅ `risk.py` — Kelly criterion position sizer (Month 6)
✅ `scan.sh` — daily scan pipeline (now logs paper trades too)
✅ `watcher.py` — continuous 24/7 scanner, checks every 5 min
✅ Cowork scheduler — runs scan every 8am, sends notifications
✅ `constraints.json` — 1,418 market dependency constraints in DB

---

## What the Cowork Scheduler Does
The Cowork scheduler runs a scan every morning at 8am automatically.
It runs: collector → optimizer → executor (paper mode)
It is NOT trading real money — just logging what it would trade.
Think of it as your daily market report and paper trade log.

---

## What "Done" Looks Like at the End

A bot that:
1. Watches 200+ Polymarket markets in real time ✅
2. Detects when logically linked markets are mispriced ✅
3. Calculates the optimal trade using Frank-Wolfe math ✅
4. Sizes positions using Kelly criterion ✅
5. Places the trade automatically before the window closes ← READY (needs account)
6. Never holds an unhedged leg ✅ (15-second leg timeout built in)

---

## What's Left Before Going Live

- [ ] Paper trade for 2+ weeks — watch paper_trades.json daily
  ```bash
  python3 ~/Documents/polymarket-bot/executor.py --paper
  ```
- [ ] Create a Polymarket account at polymarket.com
- [ ] Fund with USDC on Polygon via MetaMask
- [ ] Install py-clob-client: `pip3 install py-clob-client`
- [ ] Export MetaMask private key: `export POLYMARKET_PRIVATE_KEY=0x...`
- [ ] Set STARTING_BANKROLL in risk.py to your actual USDC balance
- [ ] Run size check: `python3 ~/Documents/polymarket-bot/risk.py --size-only`
- [ ] Go live: `python3 ~/Documents/polymarket-bot/risk.py --live`
- [ ] Optional: install Mac cron for fully automated execution:
  ```bash
  bash ~/Documents/polymarket-bot/install_cron.sh
  ```

---

## Key Numbers

- Constraints in DB: 1,418 market dependency pairs
- Markets tracked: ~200+ (WebSocket, real-time)
- Daily scans: running via Cowork scheduler at 8am
- Arb found so far: no real opportunities yet (all clusters below 3% net after fees)
- Weinstein cluster: closest at -9.3% net (not profitable but closest)
- Fee rate: 2% per leg (4% round-trip)
- Minimum profitable edge: 3% net after fees

---

## Don't Deviate Checklist

- [x] dependency_detector.py completes and saves constraints.json
- [x] Verify constraints.json has 50+ entries (has 1,418)
- [x] Build optimizer.py (Month 4) — reads constraints.json, runs Frank-Wolfe
- [ ] Paper trade for 2 weeks — watch but don't execute real trades ← IN PROGRESS
- [x] Build executor.py (Month 5) — built, paper mode working
- [x] Build risk.py (Month 6) — Kelly sizing built
- [ ] Go live when paper trades show positive EV
- [ ] Install Mac cron when home (run install_cron.sh)
