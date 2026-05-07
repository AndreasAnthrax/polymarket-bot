"""Parse Polymarket short-duration up/down market slugs.

The live slug pattern (verified May 2026) is:
    {asset}-updown-{interval}-{open_ts}
e.g. ``btc-updown-5m-1768715100``, ``eth-updown-15m-1768188600``,
     ``btc-updown-1h-1773561600``.

There is also an older "hourly" variant: ``bitcoin-up-or-down-{date}-{hour}am-et``.
We treat that family as 1h interval but with no parsable open_ts — caller has
to fall back to ``endDate - 3600s`` to recover the open time.

The dataclass returned is the contract the rest of the codebase relies on,
so every field is non-optional except ``open_ts``, which is None for the
legacy hourly slugs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Modern compact form: btc-updown-5m-1768715100, sol-updown-15m-..., etc.
# Live universe per Gamma snapshot 2026-05-07: btc, eth, sol, bnb, doge, xrp, hype.
_MODERN_RE = re.compile(
    r"^(?P<asset>btc|eth|sol|bnb|doge|xrp|hype)-updown-(?P<interval>5m|15m|1h)-(?P<ts>\d{9,11})$"
)

# Legacy hourly form: bitcoin-up-or-down-april-27-2026-8pm-et (BTC/ETH only).
_LEGACY_HOURLY_RE = re.compile(
    r"^(?P<asset>bitcoin|ethereum|btc|eth)-up-or-down-.*-\d{4}-\d{1,2}(am|pm)-et$"
)

# Legacy daily: bitcoin-up-or-down-on-may-4-2026
_LEGACY_DAILY_RE = re.compile(
    r"^(?P<asset>bitcoin|ethereum|btc|eth)-up-or-down-on-"
)


# Map slug-asset → Binance pair symbol used by binance_feed.py.
# NOTE: HYPE (Hyperliquid) trades primarily on its own DEX, not Binance — there is
# no liquid HYPEUSDT on Binance as of May 2026. Markets for HYPE will currently
# get parsed but the candle store will return None for them; the signal loop
# already handles missing-candle as "skip this tick", so it fails soft.
_ASSET_TO_BINANCE = {
    "btc": "btcusdt",
    "bitcoin": "btcusdt",
    "eth": "ethusdt",
    "ethereum": "ethusdt",
    "sol": "solusdt",
    "bnb": "bnbusdt",
    "doge": "dogeusdt",
    "xrp": "xrpusdt",
    "hype": "hypeusdt",  # likely unavailable on Binance — see note above
}


@dataclass(frozen=True)
class SlugInfo:
    asset: str          # binance symbol form: "btcusdt" / "ethusdt"
    interval: str       # "5m" / "15m" / "1h" — matches Binance kline interval names
    open_ts: Optional[int]  # unix seconds; None for legacy slugs lacking an embedded ts


def parse(slug: str) -> Optional[SlugInfo]:
    """Return SlugInfo if the slug is a recognized BTC/ETH up-down market, else None."""
    if not slug:
        return None
    s = slug.lower().strip()

    m = _MODERN_RE.match(s)
    if m:
        asset = _ASSET_TO_BINANCE[m.group("asset")]
        return SlugInfo(asset=asset, interval=m.group("interval"), open_ts=int(m.group("ts")))

    # Legacy hourly — interval=1h, open_ts unknown (caller derives from endDate)
    m = _LEGACY_HOURLY_RE.match(s)
    if m:
        asset = _ASSET_TO_BINANCE[m.group("asset")]
        return SlugInfo(asset=asset, interval="1h", open_ts=None)

    # Legacy daily — treat as 1h for simplicity (or skip; we return None to be safe)
    if _LEGACY_DAILY_RE.match(s):
        return None  # daily candles aren't a latency-arb target; let caller skip

    return None


def interval_seconds(interval: str) -> int:
    return {"5m": 300, "15m": 900, "1h": 3600}[interval]


# Quick self-test if run directly.
if __name__ == "__main__":
    samples = [
        ("btc-updown-5m-1777885200", True),
        ("btc-updown-15m-1768715100", True),
        ("eth-updown-15m-1768188600", True),
        ("btc-updown-1h-1773561600", True),
        ("sol-updown-5m-1778000000", True),
        ("doge-updown-15m-1778000000", True),
        ("xrp-updown-5m-1778000000", True),
        ("hype-updown-5m-1778000000", True),
        ("bitcoin-up-or-down-april-27-2026-8pm-et", True),
        ("bitcoin-up-or-down-on-may-4-2026", False),  # daily, intentionally skipped
        ("trump-vs-biden-2024", False),
        ("", False),
    ]
    for slug, should_match in samples:
        result = parse(slug)
        ok = (result is not None) == should_match
        print(f"  {'OK' if ok else 'FAIL'}: {slug!r} -> {result}")
