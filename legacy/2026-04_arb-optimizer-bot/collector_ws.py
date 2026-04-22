#!/usr/bin/env python3
"""
Polymarket WebSocket Collector — v2
====================================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez
STATUS: Month 2 of 6 — Data Layer (upgraded from REST polling to WebSocket)

WHY THIS EXISTS:
  collector.py polls REST every 5 seconds — too slow for arb detection.
  This file uses Polymarket's real-time WebSocket feed so price updates
  arrive the instant they happen (<100ms vs 5000ms).

WHAT THIS DOES:
  1. Fetches active markets via REST (once on startup)
  2. Subscribes to live order book updates via WebSocket
  3. Maintains an in-memory price cache updated in real time
  4. Writes snapshots to SQLite every 5 seconds
  5. Highlights single-market arb opportunities (YES + NO < 0.97)

HANDOFF NOTES FOR JARVIS / NEXT CLAUDE SESSION:
  - This completes ~70% of Month 2. Remaining Month 2 work:
      * Add Alchemy Polygon node integration (fetch historical OrderFilled events)
      * Add Redis for sub-millisecond order book state (optional, do in Month 5)
  - Month 3 next: dependency_detector.py
      * Embed market questions with sentence-transformers
      * Find candidate pairs (cosine similarity > 0.7)
      * Send pairs to Claude API (Haiku) to classify logical dependencies
      * Output: constraints.json — impossible outcome combinations per pair
  - All code lives in ~/Documents/polymarket-bot/
  - DB: snapshots.db (REST snapshots) + ws_snapshots.db (this file)
  - See HANDOFF.md for full build plan and current status

HOW TO RUN:
  pip3 install websockets requests rich
  python3 ~/Documents/polymarket-bot/collector_ws.py

HOW TO STOP:
  Ctrl+C — it saves cleanly on exit
"""

import asyncio
import json
import os
import signal
import sqlite3
from db_utils import safe_connect
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import requests
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

try:
    import websockets
except ImportError:
    print("Run: pip3 install websockets")
    raise

# ── Config ────────────────────────────────────────────────────────────────────
GAMMA_URL          = "https://gamma-api.polymarket.com/markets"
WS_URL             = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
MARKET_LIMIT       = 200
ARB_THRESHOLD      = 0.97
BOT_DIR            = Path.home() / "Documents" / "polymarket-bot"
DATA_DIR           = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser()
DB_PATH            = DATA_DIR / "ws_snapshots.db"
RAW_LOG_PATH       = DATA_DIR / "ws_raw.log"
SNAPSHOT_INTERVAL  = 5   # seconds between DB writes
DEBUG_LOG_MSGS     = 20  # log first N raw WS messages to ws_raw.log for debugging
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

console = Console()

# ── In-memory price cache ─────────────────────────────────────────────────────
# Structure: { token_id: {"price": float, "side": "YES"|"NO", "question": str, "market_id": str} }
price_cache: Dict[str, dict] = {}
# token_id → "YES" or "NO"
token_role: Dict[str, str]   = {}
# token_id → question text
token_question: Dict[str, str] = {}
# market_id → (yes_token_id, no_token_id)
market_tokens: Dict[str, tuple] = {}
# debug: count raw messages logged
_debug_logged = 0


# ── Database ──────────────────────────────────────────────────────────────────
def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ws_snapshots (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_at TEXT    NOT NULL,
            market_id   TEXT    NOT NULL,
            question    TEXT    NOT NULL,
            yes_price   REAL,
            no_price    REAL,
            total       REAL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ws_time ON ws_snapshots(captured_at)"
    )
    conn.commit()


def save_snapshot(conn: sqlite3.Connection) -> int:
    """Write current cache state to DB. Returns number of rows written."""
    captured_at = datetime.now(timezone.utc).isoformat()
    rows = []
    for mid, (yes_tok, no_tok) in market_tokens.items():
        yes_entry = price_cache.get(yes_tok)
        no_entry  = price_cache.get(no_tok)
        yes_price = yes_entry["price"] if yes_entry else None
        no_price  = no_entry["price"]  if no_entry  else None
        total     = (yes_price + no_price) if (yes_price and no_price) else None
        # FIX: pull question from token_question dict directly, not from price_cache
        # price_cache may be empty if no WS message has arrived yet for this token
        question  = token_question.get(yes_tok) or token_question.get(no_tok, "")
        rows.append((captured_at, mid, question, yes_price, no_price, total))

    if rows:
        conn.executemany(
            "INSERT INTO ws_snapshots (captured_at,market_id,question,yes_price,no_price,total) "
            "VALUES (?,?,?,?,?,?)", rows
        )
        conn.commit()
    return len(rows)


# ── Market bootstrap ──────────────────────────────────────────────────────────
def fetch_markets() -> list:
    """Fetch active markets via REST on startup."""
    session = requests.Session()
    session.headers.update(HEADERS)
    resp = session.get(GAMMA_URL, params={"active": "true", "limit": str(MARKET_LIMIT)}, timeout=20)
    resp.raise_for_status()
    return resp.json()


def parse_token_ids(market: dict):
    raw = market.get("clobTokenIds")
    if isinstance(raw, str):
        try: raw = json.loads(raw)
        except: raw = [raw]
    if not isinstance(raw, list) or len(raw) < 2:
        return None, None
    return str(raw[0]) if raw[0] else None, str(raw[1]) if raw[1] else None


def bootstrap_markets():
    """Load markets, populate token maps."""
    console.print("[dim]Fetching active markets...[/dim]")
    markets = fetch_markets()
    for m in markets:
        yes_tok, no_tok = parse_token_ids(m)
        if not yes_tok or not no_tok:
            continue
        mid      = str(m.get("id", ""))
        question = str(m.get("question", ""))
        market_tokens[mid]       = (yes_tok, no_tok)
        token_role[yes_tok]      = "YES"
        token_role[no_tok]       = "NO"
        token_question[yes_tok]  = question
        token_question[no_tok]   = question
    console.print(f"[green]Loaded {len(market_tokens)} markets[/green]")
    return list(token_role.keys())


# ── Rich display ──────────────────────────────────────────────────────────────
def build_table(arb_count: int, total_markets: int, last_saved: str) -> Table:
    table = Table(
        title=f"[bold]Polymarket Live Feed[/bold] — {datetime.now(timezone.utc).strftime('%H:%M:%S')} UTC",
        caption=f"WebSocket | {total_markets} markets | {arb_count} arb signals | last save: {last_saved}",
        caption_justify="left"
    )
    table.add_column("Market", style="cyan", overflow="fold", min_width=40)
    table.add_column("YES",    justify="right", min_width=6)
    table.add_column("NO",     justify="right", min_width=6)
    table.add_column("SUM",    justify="right", min_width=6)
    table.add_column("EDGE",   justify="right", min_width=6)

    rows_data = []
    for mid, (yes_tok, no_tok) in market_tokens.items():
        yes_e = price_cache.get(yes_tok)
        no_e  = price_cache.get(no_tok)
        if not yes_e and not no_e:
            continue
        question  = token_question.get(yes_tok, token_question.get(no_tok, ""))
        yes_price = yes_e["price"] if yes_e else None
        no_price  = no_e["price"]  if no_e  else None
        total     = (yes_price + no_price) if (yes_price and no_price) else None
        edge      = (1.0 - total) if total else None
        rows_data.append((question, yes_price, no_price, total, edge))

    # Sort by edge descending (biggest arb first)
    rows_data.sort(key=lambda x: x[4] if x[4] else -999, reverse=True)

    for question, yes_p, no_p, total, edge in rows_data:
        is_arb = total is not None and total < ARB_THRESHOLD
        style  = "bold red" if is_arb else ""
        q_str  = question[:52] + ("…" if len(question) > 52 else "")
        table.add_row(
            Text(q_str, style=style),
            Text(f"{yes_p:.3f}" if yes_p else "-", style=style),
            Text(f"{no_p:.3f}"  if no_p  else "-", style=style),
            Text(f"{total:.3f}" if total  else "-", style=style),
            Text(f"+{edge:.3f}" if (edge and is_arb) else "", style="bold green" if is_arb else ""),
        )

    return table


# ── WebSocket listener ────────────────────────────────────────────────────────
async def listen(token_ids: list, stop_event: asyncio.Event):
    """Subscribe to Polymarket WS and update price_cache on every message."""
    # FIX: Polymarket WS uses "assets_ids" not "market_ids" for token-level subscriptions
    # FIX: "id" field is required — without it Polymarket silently ignores the subscription
    subscribe_msg = json.dumps({
        "auth":       {},
        "id":         "collector-1",
        "type":       "Market",
        "markets":    [],
        "assets_ids": token_ids[:400],  # 200 markets × 2 tokens each
    })

    while not stop_event.is_set():
        try:
            async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=10, max_size=16*1024*1024) as ws:
                await ws.send(subscribe_msg)
                console.print("[dim]WebSocket connected[/dim]")
                async for raw in ws:
                    if stop_event.is_set():
                        break
                    try:
                        # Debug: log first N raw messages so we can see the real format
                        global _debug_logged
                        if _debug_logged < DEBUG_LOG_MSGS:
                            with open(RAW_LOG_PATH, "a") as f:
                                f.write(raw + "\n")
                            _debug_logged += 1

                        msgs = json.loads(raw)
                        if not isinstance(msgs, list):
                            msgs = [msgs]
                        for msg in msgs:
                            _handle_message(msg)
                    except Exception as e:
                        # Log parse errors to raw log instead of silently dropping
                        with open(RAW_LOG_PATH, "a") as f:
                            f.write(f"PARSE_ERROR: {e} | raw={raw[:200]}\n")
        except Exception as exc:
            if not stop_event.is_set():
                console.print(f"[yellow]WS disconnected ({exc}), reconnecting in 3s...[/yellow]")
                await asyncio.sleep(3)


def _handle_message(msg: dict):
    """
    Parse a WS message and update price_cache.

    REAL PAYLOAD SHAPES (confirmed from ws_raw.log / ws_diagnose.log):

    price_change:
      {
        "event_type": "price_change",
        "market": "<market_hash>",          ← NOT the token id
        "price_changes": [                  ← list of per-token updates
          {"asset_id": "...", "price": "0.57", "best_bid": "0.56", "best_ask": "0.58"},
          ...
        ]
      }
      BUG FIXED: old code read top-level asset_id (missing) and fell through.
      Must iterate price_changes[] and handle each entry individually.

    book:
      {
        "event_type": "book",
        "asset_id": "...",
        "asks": [{"price": "0.999", "size": "..."}, ..., {"price": "0.05", "size": "..."}],
        "bids": [...]
      }
      BUG FIXED: asks list is sorted DESCENDING — asks[0] ≈ 0.999 (worst).
      Best ask (cheapest to buy) = asks[-1]. Same logic for bids.
    """
    event_type = msg.get("event_type") or msg.get("type", "")

    # ── price_change: iterate the nested price_changes list ───────────────────
    if event_type in ("price_change", "price_changed"):
        for entry in msg.get("price_changes", []):
            token_id = entry.get("asset_id") or entry.get("token_id", "")
            if token_id not in token_role:
                continue
            # Prefer best_ask (what you pay to buy YES/NO); fall back to price
            raw = entry.get("best_ask") or entry.get("price") or entry.get("best_bid")
            try:
                price = float(raw) if raw is not None else None
            except (TypeError, ValueError):
                price = None
            if price and 0 < price <= 1:
                price_cache[token_id] = {
                    "price":    price,
                    "side":     token_role[token_id],
                    "question": token_question.get(token_id, ""),
                }
        return

    # ── last_trade_price / tick_size_change: top-level asset_id ──────────────
    if event_type in ("last_trade_price", "tick_size_change", "tick_size_changed"):
        token_id = msg.get("asset_id") or msg.get("token_id", "")
        if token_id not in token_role:
            return
        raw = msg.get("price") or msg.get("best_ask") or msg.get("best_bid")
        try:
            price = float(raw) if raw is not None else None
        except (TypeError, ValueError):
            price = None
        if price and 0 < price <= 1:
            price_cache[token_id] = {
                "price":    price,
                "side":     token_role[token_id],
                "question": token_question.get(token_id, ""),
            }
        return

    # ── book: full order book snapshot ────────────────────────────────────────
    if event_type == "book":
        token_id = msg.get("asset_id") or msg.get("token_id", "")
        if token_id not in token_role:
            return
        price = None
        asks = msg.get("asks", [])
        if asks:
            try:
                # asks are sorted DESCENDING — best (cheapest) ask is the LAST entry
                price = float(asks[-1].get("price", 0)) or None
            except (TypeError, ValueError):
                pass
        if not price:
            # Fallback: top-level price field
            try:
                price = float(msg.get("price", 0)) or None
            except (TypeError, ValueError):
                pass
        if price and 0 < price <= 1:
            price_cache[token_id] = {
                "price":    price,
                "side":     token_role[token_id],
                "question": token_question.get(token_id, ""),
            }


# ── Main loop ─────────────────────────────────────────────────────────────────
async def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn       = safe_connect(DB_PATH)
    init_db(conn)
    token_ids  = bootstrap_markets()
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    # Start WS listener in background
    ws_task = asyncio.create_task(listen(token_ids, stop_event))

    last_saved = "never"
    next_save  = time.monotonic() + SNAPSHOT_INTERVAL

    with Live(console=console, refresh_per_second=2, screen=False) as live:
        try:
            while not stop_event.is_set():
                now = time.monotonic()

                # Periodic DB snapshot
                if now >= next_save:
                    save_snapshot(conn)
                    last_saved = datetime.now(timezone.utc).strftime("%H:%M:%S")
                    next_save  = now + SNAPSHOT_INTERVAL

                arb_count = sum(
                    1 for mid, (yt, nt) in market_tokens.items()
                    if (ye := price_cache.get(yt)) and (ne := price_cache.get(nt))
                    and (ye["price"] + ne["price"]) < ARB_THRESHOLD
                )
                live.update(build_table(arb_count, len(market_tokens), last_saved))
                await asyncio.sleep(0.5)

        finally:
            stop_event.set()
            ws_task.cancel()
            save_snapshot(conn)
            conn.close()
            console.print("\n[green]Saved final snapshot. Goodbye.[/green]")


if __name__ == "__main__":
    asyncio.run(main())
