#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Read-only Kalshi market feed (public, no auth) for cross-venue comparison vs
#   Polymarket. Lists markets, fetches one market's YES/NO prices, and exposes a keyword search so
#   xvenue_map.yaml pairs can be hand-curated. Base: api.elections.kalshi.com/trade-api/v2.
# @jarvis-warning: READ-ONLY market data only. No auth, no orders, no account endpoints. Kalshi
#   prices are in CENTS (0-100) — callers normalize to a 0-1 probability. Stdlib urllib only.
# @jarvis-verify: python3 ~/code/polymarket-bot/kalshi_feed.py search "world cup" --limit 5
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request

BASE = "https://api.elections.kalshi.com/trade-api/v2"
UA = {"User-Agent": "polymarket-observer/1.0 (read-only x-venue compare)", "Accept": "application/json"}


def _get(path: str, params: dict | None = None, timeout: int = 15):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def list_markets(status: str = "open", limit: int = 100, cursor: str | None = None) -> dict:
    """One page of markets. Returns {'markets': [...], 'cursor': '...'}."""
    return _get("/markets", {"status": status, "limit": limit, "cursor": cursor})


def get_market(ticker: str) -> dict | None:
    try:
        return (_get(f"/markets/{ticker}") or {}).get("market")
    except Exception:
        return None


def yes_prob(market: dict) -> float | None:
    """Normalize a Kalshi market's YES price to [0,1]. Prefers the bid/ask mid, falls back to last."""
    if not market:
        return None
    yb, ya, last = market.get("yes_bid"), market.get("yes_ask"), market.get("last_price")
    vals = [v for v in (yb, ya) if isinstance(v, (int, float)) and v > 0]
    cents = (sum(vals) / len(vals)) if vals else (last if isinstance(last, (int, float)) else None)
    return None if cents is None else round(cents / 100.0, 4)


def search_events(keyword: str, status: str = "open", pages: int = 12, limit: int = 200) -> list[dict]:
    """Keyword-match EVENT titles (Kalshi's discovery unit; /markets has no category/free-text).
    Returns events with their nested markets, so a caller can pick the YES market ticker."""
    kw = keyword.lower()
    hits, cursor = [], None
    for _ in range(pages):
        page = _get("/events", {"status": status, "limit": limit, "cursor": cursor,
                                "with_nested_markets": "true"})
        for e in page.get("events", []):
            blob = (e.get("title", "") + " " + e.get("sub_title", "") + " " + e.get("event_ticker", "")).lower()
            if kw in blob:
                hits.append(e)
        cursor = page.get("cursor")
        if not cursor:
            break
    return hits


def _main(argv) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Read-only Kalshi feed for x-venue compare")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search"); s.add_argument("keyword"); s.add_argument("--limit", type=int, default=10)
    g = sub.add_parser("market"); g.add_argument("ticker")
    sub.add_parser("ping")
    a = ap.parse_args(argv)
    if a.cmd == "ping":
        page = list_markets(limit=3)
        print(f"kalshi OK — {len(page.get('markets', []))} markets returned, sample tickers:",
              [m.get("ticker") for m in page.get("markets", [])[:3]])
        return 0
    if a.cmd == "search":
        evs = search_events(a.keyword)
        print(f"{len(evs)} events match {a.keyword!r}:")
        for e in evs[:a.limit]:
            print(f"▸ {e.get('title','')[:60]}  [{e.get('event_ticker')}]")
            for m in (e.get("markets") or [])[:6]:
                print(f"    {m.get('ticker'):<40} yes≈{yes_prob(m)}  {m.get('yes_sub_title') or m.get('subtitle') or ''}"[:90])
        return 0
    if a.cmd == "market":
        m = get_market(a.ticker)
        print(json.dumps({"ticker": a.ticker, "yes_prob": yes_prob(m),
                          "title": (m or {}).get("title"), "status": (m or {}).get("status")}, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
