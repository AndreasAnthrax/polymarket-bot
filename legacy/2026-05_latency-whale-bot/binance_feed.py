"""Binance kline websocket client + multi-interval candle store.

Polymarket short-duration BTC/ETH up-or-down markets resolve on the
Binance 1-candle close vs open for the candle that begins at the market's
open time. So this module subscribes to whatever kline intervals the
signal loop needs (5m, 15m, 1h) and keeps the latest candle per
(symbol, interval) reachable in O(1).

Two surfaces:
  - candles(intervals)  — async generator, yields every Candle update.
                           Used by the __main__ demo and by simple loops.
  - CandleStore         — background-task wrapper that maintains a
                           {(symbol, interval): Candle} dict, plus a
                           timestamp of the last received message. The
                           latency loop calls .get_for_market() to look
                           up the candle that matches a given market's
                           expected open time.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from typing import AsyncIterator, Iterable, Optional

import websockets
from dotenv import load_dotenv
from rich.console import Console

load_dotenv()

BINANCE_WS = os.getenv("BINANCE_WS", "wss://stream.binance.com:9443/ws")
SYMBOLS = [
    s.strip().lower()
    for s in os.getenv("SYMBOLS", "btcusdt,ethusdt").split(",")
    if s.strip()
]

console = Console()


@dataclass
class Candle:
    symbol: str          # "btcusdt"
    interval: str        # "5m" / "15m" / "1h"
    open_time_ms: int    # candle window start (ms since epoch)
    close_time_ms: int   # candle window end (ms since epoch, exclusive-ish)
    open: float
    close: float
    high: float
    low: float
    is_closed: bool
    received_ms: float   # when this client received the message

    @property
    def open_time_s(self) -> int:
        return self.open_time_ms // 1000

    @property
    def pct_change(self) -> float:
        if self.open == 0:
            return 0.0
        return (self.close - self.open) / self.open * 100.0


def _stream_url(intervals: Iterable[str]) -> str:
    streams = [f"{s}@kline_{i}" for s in SYMBOLS for i in intervals]
    if not streams:
        raise ValueError("No streams configured (check SYMBOLS env var)")
    if len(streams) == 1:
        return f"{BINANCE_WS}/{streams[0]}"
    return f"wss://stream.binance.com:9443/stream?streams={'/'.join(streams)}"


def _parse_kline(raw: str) -> Optional[Candle]:
    msg = json.loads(raw)
    payload = msg.get("data", msg)
    k = payload.get("k")
    if not k:
        return None
    return Candle(
        symbol=k["s"].lower(),
        interval=k["i"],
        open_time_ms=int(k["t"]),
        close_time_ms=int(k["T"]),
        open=float(k["o"]),
        close=float(k["c"]),
        high=float(k["h"]),
        low=float(k["l"]),
        is_closed=bool(k["x"]),
        received_ms=time.time() * 1000.0,
    )


async def candles(intervals: list[str]) -> AsyncIterator[Candle]:
    """Async generator: yields every Candle update for the given intervals."""
    url = _stream_url(intervals)
    async for ws in websockets.connect(url, ping_interval=20):
        try:
            async for raw in ws:
                c = _parse_kline(raw)
                if c is not None:
                    yield c
        except websockets.ConnectionClosed:
            console.print("[yellow]Binance ws dropped — reconnecting[/yellow]")
            continue


# ---------------------------------------------------------------------------
# CandleStore — background task wrapper for the signal loop
# ---------------------------------------------------------------------------


class CandleStore:
    """Maintains the latest Candle per (symbol, interval) in the background.

    Usage:
        store = CandleStore(["5m", "15m", "1h"])
        await store.start()                 # begins the background task
        c = store.get_for_market("btcusdt", "5m", expected_open_ts=1777885200)
        await store.stop()
    """

    def __init__(self, intervals: list[str]):
        self.intervals = intervals
        self._latest: dict[tuple[str, str], Candle] = {}
        self._last_msg_ms: float = 0.0
        self._task: Optional[asyncio.Task] = None
        self._stop_evt = asyncio.Event()

    async def start(self) -> None:
        if self._task is not None:
            return
        self._stop_evt.clear()
        self._task = asyncio.create_task(self._run(), name="candle-store")
        # Wait briefly for the first message so callers don't immediately see empty state.
        for _ in range(50):  # up to 5s
            if self._latest:
                return
            await asyncio.sleep(0.1)

    async def stop(self) -> None:
        self._stop_evt.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    async def _run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                async for c in candles(self.intervals):
                    self._latest[(c.symbol, c.interval)] = c
                    self._last_msg_ms = c.received_ms
                    if self._stop_evt.is_set():
                        return
            except Exception as e:  # noqa: BLE001 — keep alive across all errors
                console.print(f"[red]CandleStore error:[/red] {e}; retrying in 2s")
                await asyncio.sleep(2.0)

    # --- lookups ------------------------------------------------------------

    def get(self, symbol: str, interval: str) -> Optional[Candle]:
        return self._latest.get((symbol, interval))

    def get_for_market(
        self, symbol: str, interval: str, expected_open_ts: Optional[int]
    ) -> Optional[Candle]:
        """Return the candle whose open_time matches the market's open_ts.

        If expected_open_ts is None (legacy slug without embedded ts) we
        fall back to the latest candle for that (symbol, interval) — the
        caller takes responsibility for verifying it's the right window.
        """
        c = self._latest.get((symbol, interval))
        if c is None:
            return None
        if expected_open_ts is None:
            return c
        if c.open_time_s == expected_open_ts:
            return c
        return None

    @property
    def last_msg_age_ms(self) -> float:
        if self._last_msg_ms == 0:
            return float("inf")
        return time.time() * 1000.0 - self._last_msg_ms


# ---------------------------------------------------------------------------
# CLI demo
# ---------------------------------------------------------------------------


async def _demo():
    async for c in candles(["1m"]):
        marker = "CLOSED" if c.is_closed else "live"
        console.print(
            f"[{marker}] {c.symbol} {c.interval} "
            f"o={c.open:.2f} c={c.close:.2f} {c.pct_change:+.3f}%"
        )


if __name__ == "__main__":
    try:
        asyncio.run(_demo())
    except KeyboardInterrupt:
        pass
