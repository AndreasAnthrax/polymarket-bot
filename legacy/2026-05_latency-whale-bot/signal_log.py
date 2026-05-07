"""Persistent signal log for the latency bot.

Every fired signal is appended to:
  - signals.csv  — easy spreadsheet review
  - signals.db   — SQLite, for queryable backtesting later

Schema is identical between the two so we can pivot from one to the
other freely. The CSV writer is append-only; the SQLite writer creates
the table on first use and uses WAL mode so the live monitor can read
while the loop writes.
"""
from __future__ import annotations

import csv
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

DB_PATH = Path(os.getenv("SIGNAL_DB", "signals.db"))
CSV_PATH = Path(os.getenv("SIGNAL_CSV", "signals.csv"))

_FIELDS = [
    "ts_iso",
    "ts_unix",
    "slug",
    "asset",
    "interval",
    "open_ts",
    "polymarket_yes_mid",
    "reference_price",       # candle_open: Chainlink price at market.open_ts
    "current_price",         # latest Chainlink price observed via RTDS
    "pct_change",
    "secs_left",
    "fair_prob_yes",
    "edge_pp",
    "side",
    "feed_msg_age_ms",       # staleness of the latest RTDS message (any source)
    "reference_quality",     # "dump" | "bootstrap" | "capture" | "fallback"
    "first_in_window",       # 1 if this is the first signal for (slug, edge_sign) in the
                             # final-MAX_SECS window; 0 if a continuation. Use this to filter
                             # signals.csv down to "trade opportunities" without losing the
                             # full per-tick time series.
]


@dataclass
class Signal:
    ts_iso: str
    ts_unix: float
    slug: str
    asset: str
    interval: str
    open_ts: Optional[int]
    polymarket_yes_mid: float
    reference_price: float        # Chainlink price treated as candle open
    current_price: float          # latest Chainlink price
    pct_change: float
    secs_left: float
    fair_prob_yes: float
    edge_pp: float                # signed: positive => YES underpriced
    side: str                     # "BUY YES" / "BUY NO"
    feed_msg_age_ms: float
    reference_quality: str = "capture"
    first_in_window: int = 0      # 1 = first observation, 0 = continuation


_SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    ts_iso TEXT NOT NULL,
    ts_unix REAL NOT NULL,
    slug TEXT NOT NULL,
    asset TEXT NOT NULL,
    interval TEXT NOT NULL,
    open_ts INTEGER,
    polymarket_yes_mid REAL NOT NULL,
    reference_price REAL NOT NULL,
    current_price REAL NOT NULL,
    pct_change REAL NOT NULL,
    secs_left REAL NOT NULL,
    fair_prob_yes REAL NOT NULL,
    edge_pp REAL NOT NULL,
    side TEXT NOT NULL,
    feed_msg_age_ms REAL NOT NULL,
    reference_quality TEXT NOT NULL DEFAULT 'capture',
    first_in_window INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_signals_slug_ts ON signals(slug, ts_unix);
CREATE INDEX IF NOT EXISTS idx_signals_ts ON signals(ts_unix);
CREATE INDEX IF NOT EXISTS idx_signals_first ON signals(first_in_window, ts_unix);
"""


@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _ensure_csv_header():
    if CSV_PATH.exists() and CSV_PATH.stat().st_size > 0:
        return
    with CSV_PATH.open("w", newline="") as f:
        csv.DictWriter(f, fieldnames=_FIELDS).writeheader()


def write(sig: Signal) -> None:
    """Persist a signal to both CSV and SQLite. Called on every fire."""
    row = asdict(sig)

    _ensure_csv_header()
    with CSV_PATH.open("a", newline="") as f:
        csv.DictWriter(f, fieldnames=_FIELDS).writerow(row)

    with _db() as conn:
        conn.execute(
            f"INSERT INTO signals ({','.join(_FIELDS)}) VALUES "
            f"({','.join('?' * len(_FIELDS))})",
            tuple(row[k] for k in _FIELDS),
        )


def count_today() -> int:
    """How many signals fired today (UTC midnight). Used by monitor headers."""
    if not DB_PATH.exists():
        return 0
    import time
    midnight = int(time.time() // 86400) * 86400
    with _db() as conn:
        (n,) = conn.execute(
            "SELECT COUNT(*) FROM signals WHERE ts_unix >= ?", (midnight,)
        ).fetchone()
    return int(n)


if __name__ == "__main__":
    # Smoke-test: write one row, then read it back.
    import datetime, time
    s = Signal(
        ts_iso=datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
        ts_unix=time.time(),
        slug="btc-updown-5m-1777885200",
        asset="btcusdt",
        interval="5m",
        open_ts=1777885200,
        polymarket_yes_mid=0.62,
        reference_price=68500.0,
        current_price=68590.0,
        pct_change=0.131,
        secs_left=15.0,
        fair_prob_yes=0.97,
        edge_pp=35.0,
        side="BUY YES",
        feed_msg_age_ms=42.0,
        reference_quality="dump",
        first_in_window=1,
    )
    write(s)
    print(f"wrote 1 signal. today total: {count_today()}")
