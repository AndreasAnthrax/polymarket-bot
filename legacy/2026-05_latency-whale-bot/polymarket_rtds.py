"""Polymarket Real-Time Data Socket (RTDS) — Chainlink + Binance crypto prices.

Endpoint:  wss://ws-live-data.polymarket.com
Topics:
  - ``crypto_prices``           — Binance-sourced.  symbol like ``btcusdt``
  - ``crypto_prices_chainlink`` — Chainlink-sourced (THE resolution oracle).
                                  symbol like ``btc/usd``
Subscribe:
  {"action":"subscribe","subscriptions":[{"topic":<topic>,"type":"update"}]}
  No filters; the bot tags messages by their payload symbol. Tested
  empirically — sending a `filters` field returns
  ``{"message":"Invalid request body"}`` despite what the README implies.
Update frame (verified May 2026):
  {"topic","type":"update","payload":{"symbol","timestamp","value",
  "full_accuracy_value"},"timestamp","connection_id"}

Why this exists in our codebase:
  Polymarket short-duration up/down markets resolve on the Chainlink Data
  Stream price for the relevant symbol. RTDS exposes that exact feed for
  free, so we don't need to subscribe to Chainlink Data Streams directly
  (which is partnership-tier only). Binance is also exposed on RTDS as a
  separate topic — useful as a secondary reference and for measuring the
  Binance→Chainlink lag.

Available assets (verified by enumerating the no-filter stream):
  Chainlink: btc, eth, sol, bnb, doge, xrp, hype  (all 7)
  Binance:   btc, eth, sol, bnb, doge, xrp        (no hype — Binance
             doesn't carry a HYPE/USDT pair)
HYPE markets are still trackable: their resolution source is Chainlink
anyway. The bot uses Chainlink for price-of-truth and Binance only as a
secondary diagnostic.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from typing import Optional

import websockets
from dotenv import load_dotenv
from rich.console import Console

load_dotenv()

RTDS_WS = os.getenv("RTDS_WS", "wss://ws-live-data.polymarket.com")
PING_INTERVAL_S = float(os.getenv("RTDS_PING_S", "5"))

# Canonical short asset codes used internally as the join key.
SUPPORTED_ASSETS = ("btc", "eth", "sol", "bnb", "doge", "xrp", "hype")

# Slug-asset (binance pair form, from slug_parser) → canonical short code.
# Every entry is a real RTDS-Chainlink symbol — there are no "unhedgeable"
# rows now that we know HYPE/USD is on the Chainlink topic.
SLUG_ASSET_TO_RTDS = {
    "btcusdt": "btc",
    "ethusdt": "eth",
    "xrpusdt": "xrp",
    "solusdt": "sol",
    "dogeusdt": "doge",
    "bnbusdt": "bnb",
    "hypeusdt": "hype",
}

# Per-source wire format. Used to normalise inbound payloads to a canonical
# asset code, and to decide which source can serve which asset.
_BINANCE_ASSETS = {"btc", "eth", "sol", "bnb", "doge", "xrp"}  # no hype
_CHAINLINK_ASSETS = set(SUPPORTED_ASSETS)


def _binance_symbol_to_asset(sym: str) -> Optional[str]:
    """`btcusdt` → `btc`. None if not a known asset."""
    s = sym.lower()
    if s.endswith("usdt"):
        a = s[:-4]
        if a in _BINANCE_ASSETS:
            return a
    return None


def _chainlink_symbol_to_asset(sym: str) -> Optional[str]:
    """`btc/usd` → `btc`. None if not a known asset."""
    s = sym.lower()
    if "/" in s:
        a = s.split("/", 1)[0]
        if a in _CHAINLINK_ASSETS:
            return a
    return None


def _asset_to_wire(source: str, asset: str) -> Optional[str]:
    """Inverse of *_symbol_to_asset — used to build per-symbol filters."""
    if source == "binance":
        return f"{asset}usdt" if asset in _BINANCE_ASSETS else None
    if source == "chainlink":
        return f"{asset}/usd" if asset in _CHAINLINK_ASSETS else None
    return None

console = Console()


@dataclass
class Price:
    source: str       # "chainlink" / "binance"
    asset: str        # canonical short code: "btc"/"eth"/"sol"/"bnb"/"doge"/"xrp"/"hype"
    ts_ms: int        # the timestamp the producer assigned
    value: float
    received_ms: float       # when this client got the message
    provenance: str = "live"  # "live" | "dump" | "bootstrap" — how the buffer entry got here.
                              # "live"     = continuous WS update (the default; written by _ingest)
                              # "dump"     = on-subscribe initial dump from RTDS itself (currently
                              #              unused since no-filter mode delivers no dump, but
                              #              reserved for the day filter mode is fixed)
                              # "bootstrap"= REST-injected by bootstrap.py at startup, sourced from
                              #              Binance kline open as a Chainlink proxy


class RTDSClient:
    """Subscribe to RTDS, maintain (source, symbol) → latest Price.

    Usage:
        client = RTDSClient(assets=["btc", "eth"])
        await client.start()
        p = client.latest("chainlink", "btc")
        await client.stop()
    """

    def __init__(self, assets: Optional[list[str]] = None, sources: Optional[list[str]] = None):
        self.assets: list[str] = [
            a for a in (assets or list(SUPPORTED_ASSETS)) if a in SUPPORTED_ASSETS
        ]
        self.sources: list[str] = list(sources or ["chainlink", "binance"])
        self._latest: dict[tuple[str, str], Price] = {}
        # ts-keyed history populated from the initial dump on subscribe;
        # capped at MAX_HISTORY entries per (source, symbol) to bound memory.
        self._history: dict[tuple[str, str], list[Price]] = {}
        self._max_history = 1024
        self._last_msg_ms: float = 0.0
        self._task: Optional[asyncio.Task] = None
        self._stop_evt = asyncio.Event()

    # --- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if self._task is not None:
            return
        if not self.assets:
            console.print("[yellow]RTDSClient: no supported assets requested — nothing to do[/yellow]")
            return
        self._stop_evt.clear()
        self._task = asyncio.create_task(self._run(), name="rtds-client")
        # wait briefly for first message so callers don't immediately see empty state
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

    # --- accessors ----------------------------------------------------------

    def latest(self, source: str, asset: str) -> Optional[Price]:
        return self._latest.get((source, asset))

    @property
    def last_msg_age_ms(self) -> float:
        if self._last_msg_ms == 0:
            return float("inf")
        return time.time() * 1000.0 - self._last_msg_ms

    def historical_at(
        self, source: str, asset: str, unix_ts: int, max_gap_s: int = 5
    ) -> Optional[Price]:
        """Best-effort lookup of the price closest to a given unix second.

        Returns the entry whose ts_ms is nearest to ``unix_ts*1000``, provided
        the gap is ≤ ``max_gap_s`` seconds. Default 5s is tight because RTDS
        delivers ~1 Hz so an exact-second match is the common case; widen if
        you observe the buffer is sparse for the asset/source you're querying.

        Used by the signal loop to recover a market's candle_open price both
        from the on-subscribe initial dump (~57s deep) and from the
        continuously-growing live history (bounded by ``max_history``).
        """
        target_ms = unix_ts * 1000
        bucket = self._history.get((source, asset))
        if not bucket:
            return None
        best: Optional[Price] = None
        best_gap = max_gap_s * 1000 + 1
        for p in bucket:
            gap = abs(p.ts_ms - target_ms)
            if gap < best_gap:
                best = p
                best_gap = gap
        return best

    # --- internals ----------------------------------------------------------

    def _build_subscriptions(self) -> dict:
        # No filters. Verified empirically (May 2026):
        #   filters: <object>            → "Invalid request body"
        #   filters: <stringified JSON>  → ack frame only, no data flow
        #                                  (was working earlier; likely a server-
        #                                  side change or undocumented rate limit)
        #   no filters                   → all symbols on the topic stream
        # No-filter mode does NOT deliver an on-subscribe historical dump,
        # so the rolling buffer is built purely from live updates after start.
        # In practice this means the bot needs to run for ≥1 market interval
        # before reference-price recovery becomes reliable for markets that
        # opened before bot startup.
        topic_for = {
            "binance": "crypto_prices",
            "chainlink": "crypto_prices_chainlink",
        }
        subs = []
        for source in self.sources:
            topic = topic_for.get(source)
            if topic:
                subs.append({"topic": topic, "type": "update"})
        return {"action": "subscribe", "subscriptions": subs}

    @staticmethod
    def _topic_to_source(topic: str) -> Optional[str]:
        if topic == "crypto_prices":
            return "binance"
        if topic == "crypto_prices_chainlink":
            return "chainlink"
        return None

    def inject_price(self, p: Price) -> None:
        """Public injection — used by bootstrap.py to seed the history buffer
        with REST-fetched candle-open prices BEFORE the WS connection starts.

        Bypasses the ``self.assets`` filter so callers can inject for any
        asset they choose. Updates ``_latest`` only if no live entry yet
        exists for that (source, asset) — bootstrap should never clobber
        a live observation.
        """
        key = (p.source, p.asset)
        bucket = self._history.setdefault(key, [])
        bucket.append(p)
        if len(bucket) > self._max_history:
            del bucket[: len(bucket) - self._max_history]
        if key not in self._latest:
            self._latest[key] = p

    def _ingest(self, source: str, asset: str, ts_ms: int, value: float) -> None:
        if asset not in self.assets:
            return
        now_ms = time.time() * 1000.0
        p = Price(
            source=source,
            asset=asset,
            ts_ms=int(ts_ms),
            value=float(value),
            received_ms=now_ms,
        )
        self._latest[(source, asset)] = p
        self._last_msg_ms = now_ms
        bucket = self._history.setdefault((source, asset), [])
        bucket.append(p)
        if len(bucket) > self._max_history:
            del bucket[: len(bucket) - self._max_history]

    @staticmethod
    def _payload_symbol_to_asset(source: str, symbol: str) -> Optional[str]:
        if source == "binance":
            return _binance_symbol_to_asset(symbol)
        if source == "chainlink":
            return _chainlink_symbol_to_asset(symbol)
        return None

    def _handle_message(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return
        topic = msg.get("topic")
        msg_type = msg.get("type")
        payload = msg.get("payload")
        source = self._topic_to_source(topic) if isinstance(topic, str) else None
        if source is None or payload is None:
            return

        if msg_type == "update" and isinstance(payload, dict):
            sym = payload.get("symbol")
            ts_ms = payload.get("timestamp")
            value = payload.get("value")
            if not (sym and ts_ms is not None and value is not None):
                return
            asset = self._payload_symbol_to_asset(source, str(sym))
            if asset is None:
                return
            self._ingest(source, asset, ts_ms, value)
            return

        # Initial dump on subscribe: payload looks like {symbol, data: [{timestamp,value}, ...]}
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            sym = payload.get("symbol")
            if not sym:
                return
            asset = self._payload_symbol_to_asset(source, str(sym))
            if asset is None:
                return
            for item in payload["data"]:
                if not isinstance(item, dict):
                    continue
                ts_ms = item.get("timestamp")
                value = item.get("value")
                if ts_ms is None or value is None:
                    continue
                self._ingest(source, asset, ts_ms, value)

    async def _run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                async with websockets.connect(RTDS_WS, ping_interval=20) as ws:
                    await ws.send(json.dumps(self._build_subscriptions()))
                    pinger = asyncio.create_task(self._ping_loop(ws), name="rtds-ping")
                    try:
                        async for raw in ws:
                            if isinstance(raw, bytes):
                                raw = raw.decode("utf-8", errors="replace")
                            self._handle_message(raw)
                            if self._stop_evt.is_set():
                                return
                    finally:
                        pinger.cancel()
                        try:
                            await pinger
                        except (asyncio.CancelledError, Exception):
                            pass
            except (websockets.ConnectionClosed, ConnectionError, OSError) as e:
                console.print(f"[yellow]RTDS dropped:[/yellow] {e}; reconnecting in 2s")
                await asyncio.sleep(2.0)
            except Exception as e:  # noqa: BLE001 — survive everything
                console.print(f"[red]RTDS error:[/red] {e}; reconnecting in 5s")
                await asyncio.sleep(5.0)

    async def _ping_loop(self, ws) -> None:
        while not self._stop_evt.is_set():
            await asyncio.sleep(PING_INTERVAL_S)
            try:
                await ws.send(json.dumps({"action": "PING"}))
            except Exception:
                return


# ---------------------------------------------------------------------------
# CLI demo: connect and print prices for ~30 seconds
# ---------------------------------------------------------------------------


async def _demo() -> None:
    client = RTDSClient()
    await client.start()
    if not client.assets:
        return
    console.print(f"[cyan]subscribed:[/cyan] sources={client.sources} assets={client.assets}")
    deadline = time.time() + 20
    while time.time() < deadline:
        await asyncio.sleep(2.0)
        for source in client.sources:
            for asset in client.assets:
                p = client.latest(source, asset)
                if p is None:
                    continue
                console.print(
                    f"  {source:>9}/{asset:<4}: {p.value:.4f} "
                    f"(ts_ms={p.ts_ms}, age={int((time.time()*1000) - p.received_ms)}ms)"
                )
        console.print("  ---")
    await client.stop()


if __name__ == "__main__":
    try:
        asyncio.run(_demo())
    except KeyboardInterrupt:
        pass
