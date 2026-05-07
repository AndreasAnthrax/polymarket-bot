"""REST bootstrap for the RTDS history buffer.

Why this exists
---------------
The RTDS no-filter subscribe mode (the only mode that currently works
on the live server — see polymarket_rtds.py) does NOT deliver an
initial dump on connection. Combined with RTDS's ~57s of dump depth
even when filter mode worked, this means at startup almost every
currently-tracked market has no recoverable Chainlink price for its
candle_open. The bot is then bottlenecked at ~2 dump-quality refs
per 7 minutes.

This module fixes that. For each tracked market, we fetch the
matching-interval Binance kline at exactly ``market.open_ts`` (5m
markets get a Binance 5m candle, 15m get 15m, etc.) and inject the
candle's open price into the RTDS history buffer as a
``bootstrap`` quality reference.

Why Binance is OK as a proxy here
---------------------------------
We observed Chainlink lags Binance by ~500ms-1s on the same asset
(see HANDOFF.md). That's not zero drift, but for a price taken at a
specific candle boundary on each side, the offset is small relative
to typical 5m/15m/1h moves. Empirically, Binance and Chainlink track
within ~0.5% on short windows. Bootstrap-quality refs are tagged
distinctly so we can compare hit rate against true ``dump`` quality
later and downgrade the tier if drift turns out to matter.

HYPE markets are skipped: Binance has no HYPE/USDT pair (HYPE trades
on Hyperliquid's own DEX). Those markets remain bootstrap-less.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Optional

import httpx
from dotenv import load_dotenv
from rich.console import Console

from polymarket_rtds import Price, RTDSClient

load_dotenv()

BINANCE_REST = os.getenv("BINANCE_REST", "https://api.binance.us")
# Why .us not .com: api.binance.com returns HTTP 451 from US residential IPs
# (geo-blocked under Binance's terms). api.binance.us serves the identical
# /api/v3/klines schema for the 6 pairs we need (BTCUSDT/ETHUSDT/SOLUSDT/
# BNBUSDT/DOGEUSDT/XRPUSDT) and price agreement with binance.com is within
# a few basis points on these high-cap pairs. Override via env if you have
# a route to .com.

# Map canonical short asset codes (as used by RTDSClient) to Binance trading pairs.
# HYPE intentionally absent — no Binance pair exists.
_ASSET_TO_BINANCE_PAIR = {
    "btc": "BTCUSDT",
    "eth": "ETHUSDT",
    "sol": "SOLUSDT",
    "bnb": "BNBUSDT",
    "doge": "DOGEUSDT",
    "xrp": "XRPUSDT",
}

# Polymarket interval string → Binance kline interval string.
# These happen to match exactly today; broken out so a future Polymarket
# interval (e.g. 30m) can map to the right Binance one.
_INTERVAL_TO_BINANCE = {
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
}

console = Console()


async def _fetch_one_open(
    client: httpx.AsyncClient,
    asset: str,
    interval: str,
    open_ts: int,
) -> Optional[Price]:
    """Fetch the open price of the Binance kline that begins at open_ts.

    Returns a Price object suitable for injection, or None if we cannot
    establish a confident reference (asset not supported, interval not
    supported, no kline returned, or the returned kline's open_time
    doesn't exactly match open_ts*1000).
    """
    pair = _ASSET_TO_BINANCE_PAIR.get(asset)
    if pair is None:
        return None
    binance_interval = _INTERVAL_TO_BINANCE.get(interval)
    if binance_interval is None:
        return None

    params = {
        "symbol": pair,
        "interval": binance_interval,
        "startTime": open_ts * 1000,
        "limit": 1,
    }
    try:
        r = await client.get(f"{BINANCE_REST}/api/v3/klines", params=params, timeout=5.0)
        r.raise_for_status()
        klines = r.json()
    except (httpx.HTTPError, ValueError):
        return None

    if not klines:
        return None
    k = klines[0]
    # Binance kline format: [open_time, open, high, low, close, volume, close_time, ...]
    try:
        open_time_ms = int(k[0])
        open_price = float(k[1])
    except (IndexError, TypeError, ValueError):
        return None

    # Sanity: only accept if Binance's window aligns with ours. Off-by-one
    # would silently use the wrong candle, which is exactly the kind of
    # error we built bootstrap to prevent.
    if open_time_ms != open_ts * 1000:
        return None

    return Price(
        source="chainlink",   # injected under chainlink because that's what the eval loop reads
        asset=asset,
        ts_ms=open_time_ms,
        value=open_price,
        received_ms=time.time() * 1000.0,
        provenance="bootstrap",  # ReferenceCache reads this to tag signals with quality='bootstrap'
    )


async def bootstrap_history(rtds: RTDSClient, markets) -> dict:
    """For each market, fetch the open price and inject into rtds._history.

    Future-dated markets (open_ts > now) are skipped — Binance has no kline
    for a window that hasn't begun. Those markets will accumulate references
    naturally from the live RTDS stream as they open.

    Returns: {requested, succeeded, skipped_hype, skipped_future, skipped_other, errors}.
    """
    summary = {
        "requested": 0, "succeeded": 0,
        "skipped_hype": 0, "skipped_future": 0, "skipped_other": 0,
        "errors": 0,
    }

    # Group requests so we don't do N concurrent HTTP calls — Binance happily
    # handles ~10/s but a discovery batch can be 100+ markets. Use a semaphore.
    sem = asyncio.Semaphore(10)
    now = time.time()

    async with httpx.AsyncClient() as client:
        async def _one(m):
            if m.open_ts is None:
                summary["skipped_other"] += 1
                return None
            asset = m.rtds_symbol
            if asset is None:
                summary["skipped_other"] += 1
                return None
            if asset == "hype":
                summary["skipped_hype"] += 1
                return None
            if m.open_ts > now:
                # Future window — kline doesn't exist yet. Live stream will
                # populate the buffer at second open_ts in real time.
                summary["skipped_future"] += 1
                return None
            summary["requested"] += 1
            async with sem:
                p = await _fetch_one_open(client, asset, m.interval, m.open_ts)
            if p is None:
                summary["errors"] += 1
                return None
            return p

        results = await asyncio.gather(*[_one(m) for m in markets], return_exceptions=True)

    for r in results:
        if isinstance(r, Price):
            rtds.inject_price(r)
            summary["succeeded"] += 1

    return summary


async def _demo() -> None:
    """Stand-alone smoke test: discover markets, bootstrap, print summary."""
    from discover_markets import discover

    markets = discover()
    console.print(f"[cyan]discovered[/cyan] {len(markets)} markets")
    if not markets:
        return

    rtds = RTDSClient(assets=[], sources=[])  # don't subscribe, just hold the buffer
    summary = await bootstrap_history(rtds, markets)
    console.print(f"[green]bootstrap summary:[/green] {summary}")

    # Verify the buffer got populated.
    populated = sum(len(v) for v in rtds._history.values())
    console.print(f"  buffer entries injected: {populated}")
    if markets:
        sample = markets[0]
        if sample.rtds_symbol and sample.open_ts:
            p = rtds.historical_at("chainlink", sample.rtds_symbol, sample.open_ts, max_gap_s=5)
            if p:
                console.print(f"  sample lookup ok: {sample.slug} -> {p.value:.4f} @ ts_ms={p.ts_ms}")


if __name__ == "__main__":
    try:
        asyncio.run(_demo())
    except KeyboardInterrupt:
        pass
