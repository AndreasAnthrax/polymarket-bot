"""Watch curated whale wallets on Polymarket and log every new trade.

Phase-2 scaffold — DATA COLLECTION ONLY. This does not generate trade
signals, does not size positions, and does not place orders. It exists
so we can spend a few hours/days observing what coinman2 (and any future
additions to whale_wallets.WHALE_SEED) actually do, before deciding
whether mirroring would be profitable for our latency profile.

Data source
-----------
Polymarket's public data API exposes per-user activity. The endpoint
shape (verified May 2026 by querying coinman2's profile in a browser
and inspecting network requests) is roughly:

    GET https://data-api.polymarket.com/trades?user={address}&limit=500

Response is a JSON array of trade objects; the most useful fields are
``transactionHash``, ``timestamp``, ``slug``, ``eventSlug``, ``side``,
``price``, ``size``, ``outcome``. Defensive code: any of those may be
missing or named differently in a future release. We keep the raw JSON
in the persisted record so re-extraction is possible.

If the endpoint shape DOES change, run ``python whale_watcher.py --probe``
to print one raw response per wallet without writing anything.

Polling cadence
---------------
30 seconds is conservative — coinman2 trades short-duration markets, so
trades cluster around 5m / 15m boundaries. A 30s poll catches each new
trade within ~30s of the on-chain event, which is fine for data-collection
but would be too slow for actual mirroring (those signals would already
have been arbed by faster watchers). Tightening to 5s is safe; below that
is API-rate-limit territory.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Optional

import httpx
from dotenv import load_dotenv
from rich.console import Console

from whale_log import WhaleTrade, known_tx_hashes_for, write
from whale_wallets import WHALE_SEED, Wallet

load_dotenv()

DATA_API = os.getenv("POLYMARKET_DATA_API", "https://data-api.polymarket.com")
POLL_S = float(os.getenv("WHALE_POLL_S", "30"))
TRADES_LIMIT = int(os.getenv("WHALE_TRADES_LIMIT", "100"))

console = Console()


# ---------------------------------------------------------------------------
# Wire-format normalisation
# ---------------------------------------------------------------------------


def _coerce_trade(wallet: Wallet, raw: dict) -> Optional[WhaleTrade]:
    """Map a raw API trade record to a WhaleTrade.

    The Polymarket data API has shifted field names a few times. Rather
    than crash on schema drift, this function quietly returns None for
    records we can't make sense of and lets the watcher keep running.
    """
    tx_hash = raw.get("transactionHash") or raw.get("tx_hash") or raw.get("hash")
    if not tx_hash:
        return None

    # Timestamp may be unix-seconds or unix-ms depending on the version.
    ts = raw.get("timestamp") or raw.get("ts") or raw.get("blockTime")
    try:
        ts_unix: float
        if ts is None:
            ts_unix = time.time()
        else:
            ts_unix = float(ts)
            if ts_unix > 1e12:  # looks like ms
                ts_unix /= 1000.0
    except (TypeError, ValueError):
        ts_unix = time.time()
    ts_iso = datetime.fromtimestamp(ts_unix, tz=timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )

    market_slug = raw.get("slug") or raw.get("marketSlug") or raw.get("market_slug") or ""
    event_slug = raw.get("eventSlug") or raw.get("event_slug") or ""
    outcome = str(raw.get("outcome") or raw.get("outcomeName") or "")
    side = str(raw.get("side") or raw.get("type") or "").upper()
    try:
        price = float(raw.get("price", 0) or 0)
    except (TypeError, ValueError):
        price = 0.0
    try:
        size = float(raw.get("size") or raw.get("usdcSize") or raw.get("amount") or 0)
    except (TypeError, ValueError):
        size = 0.0

    return WhaleTrade(
        ts_iso=ts_iso,
        ts_unix=ts_unix,
        wallet_handle=wallet.handle,
        wallet_address=wallet.address,
        tx_hash=str(tx_hash),
        market_slug=str(market_slug),
        event_slug=str(event_slug),
        outcome=outcome,
        side=side,
        price=price,
        size=size,
        raw=json.dumps(raw, separators=(",", ":")),
    )


# ---------------------------------------------------------------------------
# Watcher loop
# ---------------------------------------------------------------------------


class WhaleWatcher:
    def __init__(self, wallets: list[Wallet], probe: bool = False):
        self.wallets = wallets
        self.probe = probe
        # Pre-seed dedupe sets from disk so we don't re-emit on restart.
        self.seen: dict[str, set] = {
            w.address: known_tx_hashes_for(w.address) for w in wallets
        }

    async def _poll_one(self, client: httpx.AsyncClient, w: Wallet) -> int:
        """Returns count of new trades written for this wallet."""
        try:
            r = await client.get(
                f"{DATA_API}/trades",
                params={"user": w.address, "limit": TRADES_LIMIT},
                timeout=10.0,
            )
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            console.print(f"[yellow]{w.handle}:[/yellow] poll failed: {e}")
            return 0

        if self.probe:
            console.print(f"[cyan]{w.handle} raw response (first record):[/cyan]")
            console.print(data[0] if isinstance(data, list) and data else data)
            return 0

        if not isinstance(data, list):
            console.print(f"[yellow]{w.handle}:[/yellow] unexpected response shape; expected list")
            return 0

        new_count = 0
        for raw in data:
            if not isinstance(raw, dict):
                continue
            trade = _coerce_trade(w, raw)
            if trade is None:
                continue
            if trade.tx_hash in self.seen[w.address]:
                continue
            wrote = write(trade)
            if wrote:
                self.seen[w.address].add(trade.tx_hash)
                new_count += 1
                console.print(
                    f"[green]TRADE[/green] {w.handle}  "
                    f"{trade.market_slug}  {trade.side} {trade.outcome}  "
                    f"@ {trade.price:.3f}  size={trade.size:.2f}"
                )
        return new_count

    async def run_once(self) -> dict:
        """One poll across all wallets. Returns {handle: new_count}."""
        async with httpx.AsyncClient() as client:
            results = await asyncio.gather(
                *(self._poll_one(client, w) for w in self.wallets), return_exceptions=True
            )
        out = {}
        for w, r in zip(self.wallets, results):
            out[w.handle] = r if isinstance(r, int) else 0
        return out

    async def run_forever(self) -> None:
        console.print(
            f"[cyan]watching[/cyan] {len(self.wallets)} wallet(s), "
            f"poll every {POLL_S:.0f}s"
        )
        # On startup print a summary of how many trades are already on disk.
        for w in self.wallets:
            n = len(self.seen[w.address])
            console.print(f"  [bold]{w.handle}[/bold] ({w.address[:6]}…{w.address[-4:]}) — {n} prior trades")
        while True:
            t0 = time.time()
            counts = await self.run_once()
            new_total = sum(counts.values())
            elapsed = time.time() - t0
            if new_total:
                console.print(f"  +{new_total} new trades this poll ({elapsed:.1f}s)")
            await asyncio.sleep(max(0.0, POLL_S - elapsed))


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Polymarket whale-trade watcher (data-collection only)")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Print one raw response per wallet and exit. Use to verify API shape.",
    )
    parser.add_argument("--once", action="store_true", help="Single poll and exit.")
    args = parser.parse_args(argv)

    if not WHALE_SEED:
        console.print("[red]WHALE_SEED is empty — add at least one wallet to whale_wallets.py[/red]")
        return 1

    watcher = WhaleWatcher(WHALE_SEED, probe=args.probe)
    if args.probe or args.once:
        await watcher.run_once()
        return 0
    try:
        await watcher.run_forever()
    except KeyboardInterrupt:
        console.print("\n[cyan]stopped[/cyan]")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
