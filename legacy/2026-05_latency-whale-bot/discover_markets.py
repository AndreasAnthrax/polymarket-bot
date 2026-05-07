"""Discover active short-duration BTC/ETH up-or-down markets on Polymarket.

Queries the public Gamma API and filters via slug_parser, which knows
the actual modern slug pattern (`btc-updown-5m-{ts}` / etc) plus the
legacy hourly form. No auth required.

Run directly to see what's live: ``python discover_markets.py``
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta as _timedelta, timezone
from typing import Optional

import httpx
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from polymarket_rtds import SLUG_ASSET_TO_RTDS
from slug_parser import SlugInfo, interval_seconds, parse

load_dotenv()

GAMMA = os.getenv("POLYMARKET_GAMMA", "https://gamma-api.polymarket.com")
MAX_MINUTES = int(os.getenv("MAX_MARKET_MINUTES", "60"))

console = Console()


@dataclass
class TrackedMarket:
    """Everything the signal loop needs about an open market."""
    slug: str
    asset: str            # internal/Binance symbol form: btcusdt / ethusdt / ...
    interval: str         # 5m / 15m / 1h
    open_ts: Optional[int]
    end_ts: float         # unix seconds
    yes_token_id: str
    rtds_symbol: Optional[str]  # canonical short asset code: "btc"/"eth"/.../"hype".
                                # As of v2.1 every supported asset has a Chainlink RTDS feed,
                                # so this is in practice always set — kept Optional for forward-compat
                                # if Polymarket adds a market in an asset RTDS doesn't yet cover.
    raw: dict             # full Gamma payload for debugging

    @property
    def secs_left(self) -> float:
        import time
        return self.end_ts - time.time()

    @property
    def is_rtds_trackable(self) -> bool:
        """True if RTDS publishes a Chainlink price for this market's asset."""
        return self.rtds_symbol is not None


# Backwards-compat shim: older callers used `looks_like_updown(slug) -> bool`.
def looks_like_updown(slug: str) -> bool:
    return parse(slug) is not None


def _parse_tokens(market: dict) -> list:
    """Gamma sometimes returns clobTokenIds as a JSON-encoded string."""
    tokens = market.get("clobTokenIds") or market.get("tokens") or []
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except json.JSONDecodeError:
            return []
    return list(tokens) if tokens else []


def _parse_outcomes(market: dict) -> list:
    outcomes = market.get("outcomes")
    if isinstance(outcomes, str):
        try:
            outcomes = json.loads(outcomes)
        except json.JSONDecodeError:
            return []
    return list(outcomes) if outcomes else []


def yes_token_id(market: dict) -> Optional[str]:
    """Find the YES leg token id, returning a string or None.

    Polymarket usually orders [YES, NO] but we don't rely on that —
    we match by name when outcomes are labeled, and only fall back to
    "first token" if labels are missing entirely.
    """
    tokens = _parse_tokens(market)
    if not tokens:
        return None
    outcomes = _parse_outcomes(market)
    if outcomes and len(outcomes) == len(tokens):
        for tid, name in zip(tokens, outcomes):
            if str(name).strip().lower() == "yes":
                return str(tid) if not isinstance(tid, dict) else str(tid.get("token_id", ""))
    first = tokens[0]
    return first if isinstance(first, str) else str(first.get("token_id", ""))


def _derive_open_ts(info: SlugInfo, end_dt: datetime) -> Optional[int]:
    """If the slug embeds open_ts, use it. Otherwise derive from endDate − interval."""
    if info.open_ts is not None:
        return info.open_ts
    return int(end_dt.timestamp()) - interval_seconds(info.interval)


def fetch_active_markets() -> list[dict]:
    """Fetch live short-duration markets from Gamma in the close-window.

    Verified empirically (May 2026): Gamma honours `end_date_min`/`end_date_max`
    (snake_case) as ISO-8601 query params and returns markets whose endDate
    falls in that window. Without these, the default sort orderings either
    surface only stale zombies (endDate asc) or only newly-created tomorrow's
    batch (startDate desc, 500-row limit fills before reaching near-close).
    """
    now = datetime.now(timezone.utc)
    end_min = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_max = (now + _timedelta(minutes=MAX_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {
        "active": "true",
        "closed": "false",
        "limit": 500,
        "end_date_min": end_min,
        "end_date_max": end_max,
    }
    with httpx.Client(timeout=15.0) as client:
        r = client.get(f"{GAMMA}/markets", params=params)
        r.raise_for_status()
        return r.json()


def discover() -> list[TrackedMarket]:
    """Public discovery entrypoint used by the signal loop."""
    markets = fetch_active_markets()
    now = datetime.now(timezone.utc)
    out: list[TrackedMarket] = []
    for m in markets:
        slug = m.get("slug") or ""
        info = parse(slug)
        if info is None:
            continue
        end_iso = m.get("endDate")
        if not end_iso:
            continue
        try:
            end_dt = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
        except ValueError:
            continue
        secs = (end_dt - now).total_seconds()
        if secs <= 0 or secs > MAX_MINUTES * 60:
            continue
        tid = yes_token_id(m)
        if not tid:
            continue
        open_ts = _derive_open_ts(info, end_dt)
        out.append(TrackedMarket(
            slug=slug,
            asset=info.asset,
            interval=info.interval,
            open_ts=open_ts,
            end_ts=end_dt.timestamp(),
            yes_token_id=str(tid),
            rtds_symbol=SLUG_ASSET_TO_RTDS.get(info.asset),
            raw=m,
        ))
    out.sort(key=lambda t: t.secs_left)
    return out


def main() -> int:
    try:
        rows = discover()
    except httpx.HTTPError as e:
        console.print(f"[red]Gamma API request failed:[/red] {e}")
        return 1

    if not rows:
        console.print(
            "[yellow]No matching markets found.[/yellow]\n"
            "Possible causes:\n"
            "  - All near-term markets just resolved (try again in a minute)\n"
            "  - Slug pattern changed — inspect:\n"
            f"      curl '{GAMMA}/markets?active=true&closed=false&limit=10' | jq '.[].slug'\n"
            "  - MAX_MARKET_MINUTES is too tight (env)\n"
        )
        return 0

    table = Table(title=f"Active up-or-down markets (<= {MAX_MINUTES}m to close)")
    table.add_column("slug", overflow="fold")
    table.add_column("asset")
    table.add_column("int")
    table.add_column("RTDS")
    table.add_column("ends (UTC)")
    table.add_column("sec left", justify="right")
    for r in rows[:30]:
        end_str = datetime.fromtimestamp(r.end_ts, tz=timezone.utc).strftime("%H:%M:%S")
        rtds_cell = r.rtds_symbol if r.rtds_symbol else "[red]none[/red]"
        table.add_row(r.slug, r.asset, r.interval, rtds_cell, end_str, f"{int(r.secs_left)}")
    console.print(table)
    n_rtds = sum(1 for r in rows if r.is_rtds_trackable)
    n_unhedgeable = len(rows) - n_rtds
    summary = f"  total: {len(rows)} markets — [bold]{n_rtds}[/bold] RTDS-trackable"
    if n_unhedgeable:
        summary += f", [yellow]{n_unhedgeable} unhedgeable[/yellow] (asset has no Chainlink RTDS feed)"
    console.print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
