#!/usr/bin/env python3
"""
Polymarket WebSocket Diagnostic
================================
Run this to see raw WS messages and confirm what event_types Polymarket
actually sends. Output goes to terminal AND to ws_diagnose.log.

Usage:
  python3 ~/Documents/polymarket-bot/ws_diagnose.py

Ctrl+C to stop. Check ws_diagnose.log for the full dump.
"""

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import websockets

GAMMA_URL   = "https://gamma-api.polymarket.com/markets"
WS_URL      = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
LOG_PATH    = Path.home() / "Documents" / "polymarket-bot" / "ws_diagnose.log"
MARKET_LIMIT = 5   # small batch for diagnostics
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

def log(msg: str):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S.%f")[:-3]
    line = f"[{ts}] {msg}"
    print(line)
    with open(LOG_PATH, "a") as f:
        f.write(line + "\n")


async def run():
    log("=== Polymarket WS Diagnostic ===")
    log(f"Log file: {LOG_PATH}")

    # ── 1. Fetch markets via REST ──────────────────────────────────────────────
    log("\n--- Step 1: Fetching markets via REST ---")
    try:
        resp = requests.get(
            GAMMA_URL,
            params={"active": "true", "limit": str(MARKET_LIMIT)},
            headers=HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        markets = resp.json()
        log(f"Got {len(markets)} markets")
    except Exception as e:
        log(f"REST ERROR: {e}")
        sys.exit(1)

    token_ids = []
    for m in markets:
        raw = m.get("clobTokenIds")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                raw = [raw]
        if isinstance(raw, list) and len(raw) >= 2 and raw[0] and raw[1]:
            token_ids += [str(raw[0]), str(raw[1])]
            log(f"  [{m.get('id','')}] {m.get('question','')[:70]}")
            log(f"    YES token: {raw[0]}")
            log(f"    NO  token: {raw[1]}")

    log(f"\nTotal tokens to subscribe: {len(token_ids)}")
    if not token_ids:
        log("ERROR: No valid token IDs found. Exiting.")
        sys.exit(1)

    # ── 2. Connect and subscribe ───────────────────────────────────────────────
    log(f"\n--- Step 2: Connecting to WS: {WS_URL} ---")

    # NOTE: include "id" field — required by Polymarket's WS API
    subscribe_msg = json.dumps({
        "auth":       {},
        "id":         "diag-1",
        "type":       "Market",
        "markets":    [],
        "assets_ids": token_ids,
    })
    log(f"Subscription payload: {subscribe_msg[:300]}")

    try:
        async with websockets.connect(
            WS_URL,
            ping_interval=20,
            ping_timeout=10,
            open_timeout=15,
        ) as ws:
            log("Connected!")
            await ws.send(subscribe_msg)
            log("Subscription sent. Waiting for messages (30s timeout)...")

            msg_count = 0
            event_types_seen = {}
            start = time.monotonic()

            try:
                async with asyncio.timeout(30):
                    async for raw in ws:
                        elapsed = time.monotonic() - start
                        msg_count += 1

                        # Always log raw
                        log(f"\n--- MSG #{msg_count} (+{elapsed:.1f}s) ---")
                        log(f"RAW: {raw[:500]}")

                        # Parse and inspect
                        try:
                            parsed = json.loads(raw)
                            if not isinstance(parsed, list):
                                parsed = [parsed]
                            for item in parsed:
                                etype = item.get("event_type") or item.get("type", "<none>")
                                event_types_seen[etype] = event_types_seen.get(etype, 0) + 1
                                asset = item.get("asset_id") or item.get("token_id") or item.get("market", "<no asset>")
                                price_fields = {
                                    k: item[k] for k in
                                    ["price", "best_ask", "best_bid", "asks", "bids"]
                                    if k in item
                                }
                                log(f"  event_type={etype!r}  asset={str(asset)[:30]}  price_fields={price_fields}")
                        except Exception as parse_err:
                            log(f"  PARSE ERROR: {parse_err}")

                        if msg_count >= 20:
                            log("\nCaptured 20 messages, stopping.")
                            break

            except asyncio.TimeoutError:
                log(f"\nTimeout after {msg_count} messages.")

    except Exception as e:
        log(f"WS ERROR: {type(e).__name__}: {e}")
        sys.exit(1)

    # ── 3. Summary ────────────────────────────────────────────────────────────
    log("\n=== Summary ===")
    log(f"Total messages received: {msg_count}")
    log(f"Event types seen:")
    for etype, count in sorted(event_types_seen.items(), key=lambda x: -x[1]):
        log(f"  {etype!r}: {count}x")
    log(f"\nFull log saved to: {LOG_PATH}")


if __name__ == "__main__":
    asyncio.run(run())
