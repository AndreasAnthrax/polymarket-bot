#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Equity/ETF bar feed for the day-trading paper lab. Keyless Yahoo v8 chart reads
#   (the same endpoint world_intel_scan.py:25 already uses), normalised into session-aware OHLCV
#   bars plus the indicator math the books need (ATR, VWAP, z-score, opening range).
# @jarvis-warning: READ-ONLY. Public chart reads only, cached to market_cache/. No orders, no
#   broker, no wallet, no API key.
# @jarvis-verify: python3 ~/code/polymarket-bot/market_data.py SPY

from __future__ import annotations

import contextlib
import datetime as dt
import json
import math
import os
import socket
import tempfile
import time
import urllib.parse
import urllib.request
import zoneinfo
from pathlib import Path
from typing import Any

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
CACHE_DIR = BOT / "market_cache"

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
YCHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

ET = zoneinfo.ZoneInfo("America/New_York")

# Regular session. The 15:55 bar is the last 5m bar that opens before the bell, so it is
# where intraday books are forced flat; 16:00 sometimes appears as a stub bar and is not
# tradeable.
SESSION_OPEN = dt.time(9, 30)
SESSION_LAST_ENTRY = dt.time(15, 30)   # no new intraday entries after this
SESSION_FLAT = dt.time(15, 55)         # force-flat bar

# Cache TTLs. A post-close run wants today's finished bars, not a 30-second-old copy, but
# re-running the engine while iterating should not re-hammer Yahoo either.
TTL_SECONDS = {"1m": 300, "5m": 600, "15m": 900, "1d": 3600}


class MarketDataError(RuntimeError):
    """Raised when a symbol cannot be fetched or returns an unusable series."""


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextlib.contextmanager
def ipv4_only():
    """Force IPv4 name resolution for the duration of a fetch.

    Yahoo publishes AAAA records for query1.finance.yahoo.com, but this host's IPv6 path
    to them blackholes: measured 2026-08-18, the same request is 0.13s over IPv4 and
    ~60s over IPv6 before falling back. Python's urllib has no happy-eyeballs, so it eats
    the full stall on every call, while curl (which does) looks instant — which is why
    this is invisible until you time the Python side.

    Scoped and reversible rather than a global patch. Set POLY_ALLOW_IPV6=1 to opt out
    once the route is healthy again. Single-threaded CLI use only.
    """
    if os.environ.get("POLY_ALLOW_IPV6") == "1":
        yield
        return
    original = socket.getaddrinfo

    def ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        return original(host, port, socket.AF_INET, type, proto, flags)

    socket.getaddrinfo = ipv4_getaddrinfo
    try:
        yield
    finally:
        socket.getaddrinfo = original


def get_json(url: str, timeout: int = 20) -> Any:
    """Same contract as world_intel_scan.get_json — stdlib, no retry, raises on failure."""
    req = urllib.request.Request(url, headers=UA)
    with ipv4_only(), urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _cache_path(symbol: str, rng: str, interval: str) -> Path:
    safe = urllib.parse.quote(symbol, safe="")
    return CACHE_DIR / f"{safe}_{rng}_{interval}.json"


def _cache_read(path: Path, ttl: int) -> Any | None:
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return None
    if age > ttl:
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def fetch_bars(symbol: str, rng: str = "60d", interval: str = "5m",
               use_cache: bool = True) -> list[dict[str, Any]]:
    """Return OHLCV bars for `symbol`, oldest first.

    Each bar: {"t": epoch_int, "dt": aware ET datetime, "date": "YYYY-MM-DD",
               "time": "HH:MM", "o","h","l","c": float, "v": int}

    Bars with a null close are dropped — Yahoo emits them for halts and for the padding
    around a short session, and carrying them forward would invent prices.
    """
    path = _cache_path(symbol, rng, interval)
    ttl = TTL_SECONDS.get(interval, 600)
    raw = _cache_read(path, ttl) if use_cache else None

    if raw is None:
        url = (YCHART.format(symbol=urllib.parse.quote(symbol, safe=""))
               + f"?range={rng}&interval={interval}")
        try:
            raw = get_json(url)
        except Exception as e:
            raise MarketDataError(f"{symbol}: fetch failed: {e}") from e
        if use_cache:
            try:
                _atomic_write(path, json.dumps(raw))
            except Exception:
                pass  # a cache write failure must never break a run

    try:
        result = raw["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        err = ((raw or {}).get("chart") or {}).get("error") or "no chart result"
        raise MarketDataError(f"{symbol}: {err}")

    stamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    opens, highs = quote.get("open") or [], quote.get("high") or []
    lows, closes = quote.get("low") or [], quote.get("close") or []
    vols = quote.get("volume") or []

    bars: list[dict[str, Any]] = []
    for i, ts in enumerate(stamps):
        c = closes[i] if i < len(closes) else None
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        low = lows[i] if i < len(lows) else None
        if c is None or o is None or h is None or low is None:
            continue
        when = dt.datetime.fromtimestamp(ts, ET)
        bars.append({
            "t": int(ts),
            "dt": when,
            "date": when.date().isoformat(),
            "time": when.strftime("%H:%M"),
            "o": float(o), "h": float(h), "l": float(low), "c": float(c),
            "v": int(vols[i] or 0) if i < len(vols) else 0,
        })
    if not bars:
        raise MarketDataError(f"{symbol}: no usable bars for range={rng} interval={interval}")
    return bars


def sessions(bars: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group intraday bars by ET session date, preserving order."""
    out: dict[str, list[dict[str, Any]]] = {}
    for b in bars:
        out.setdefault(b["date"], []).append(b)
    return out


def regular_session(day_bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop pre/post-market bars — books trade the regular session only."""
    return [b for b in day_bars
            if SESSION_OPEN <= b["dt"].time() <= SESSION_FLAT]


# --------------------------------------------------------------------------- indicators
# All of these are causal: they look only at bars[:i+1]. That property is what lets the
# engine replay a finished session after the close and still call it forward paper
# trading rather than a backtest.

def true_range(bar: dict[str, Any], prev_close: float | None) -> float:
    if prev_close is None:
        return bar["h"] - bar["l"]
    return max(bar["h"] - bar["l"],
               abs(bar["h"] - prev_close),
               abs(bar["l"] - prev_close))


def atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    """Simple (not Wilder) ATR over the last `period` bars. None if too few bars."""
    if len(bars) < period + 1:
        return None
    trs = [true_range(bars[i], bars[i - 1]["c"]) for i in range(len(bars) - period, len(bars))]
    return sum(trs) / len(trs) if trs else None


def vwap(bars: list[dict[str, Any]]) -> float | None:
    """Session VWAP over the bars supplied. Falls back to mean typical price if volume
    is entirely absent (some ETF feeds report 0 volume on the first bar)."""
    num = den = 0.0
    for b in bars:
        typical = (b["h"] + b["l"] + b["c"]) / 3.0
        v = float(b["v"])
        num += typical * v
        den += v
    if den > 0:
        return num / den
    if not bars:
        return None
    return sum((b["h"] + b["l"] + b["c"]) / 3.0 for b in bars) / len(bars)


def stdev(values: list[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def zscore(value: float, values: list[float]) -> float | None:
    sd = stdev(values)
    if sd is None or sd <= 0:
        return None
    mean = sum(values) / len(values)
    return (value - mean) / sd


def opening_range(day_bars: list[dict[str, Any]], minutes: int = 30) -> tuple[float, float] | None:
    """High/low of the first `minutes` of the regular session."""
    reg = regular_session(day_bars)
    if not reg:
        return None
    cutoff = (dt.datetime.combine(reg[0]["dt"].date(), SESSION_OPEN, tzinfo=ET)
              + dt.timedelta(minutes=minutes)).time()
    window = [b for b in reg if b["dt"].time() < cutoff]
    if not window:
        return None
    return max(b["h"] for b in window), min(b["l"] for b in window)


def _main() -> int:
    import sys
    symbol = sys.argv[1] if len(sys.argv) > 1 else "SPY"
    bars = fetch_bars(symbol, rng="5d", interval="5m")
    by_day = sessions(bars)
    print(f"{symbol}: {len(bars)} bars across {len(by_day)} sessions")
    for day, day_bars in list(by_day.items())[-3:]:
        reg = regular_session(day_bars)
        if not reg:
            continue
        orb = opening_range(day_bars)
        print(f"  {day}: {len(reg):>3} regular bars  "
              f"open={reg[0]['o']:.2f} close={reg[-1]['c']:.2f}  "
              f"vwap={vwap(reg):.2f}  atr14={atr(reg) or float('nan'):.3f}  "
              f"orb={'%.2f/%.2f' % orb if orb else 'n/a'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
