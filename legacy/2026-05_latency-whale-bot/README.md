# polymarket-latency-bot

Signal-only MVP. Watches Polymarket 5m/15m/1h BTC & ETH up-or-down markets, compares implied probability against live Binance spot, prints a signal when the two diverge in the final seconds of a candle.

**Read-only.** No wallet, no trading. See `HANDOFF.md` for full context.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python latency_signal.py
```
