"""Persistent log of whale trades observed.

v0 is data-collection only — no trade execution, no signals. We just
want to see what these wallets actually do over a few hours/days
before deciding whether to mirror them.

Two destinations:
  - ``whale_trades.csv``  — easy spreadsheet review
  - ``whale_trades.db``   — SQLite for queryable history. WAL mode so
                             a live monitor can read while the watcher
                             writes.

Dedupe key is ``tx_hash`` — Polymarket trades produce one transaction
hash per fill, idempotent on retry.
"""
from __future__ import annotations

import csv
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

DB_PATH = Path(os.getenv("WHALE_DB", "whale_trades.db"))
CSV_PATH = Path(os.getenv("WHALE_CSV", "whale_trades.csv"))

_FIELDS = [
    "ts_iso",
    "ts_unix",
    "wallet_handle",
    "wallet_address",
    "tx_hash",
    "market_slug",
    "event_slug",
    "outcome",            # human-readable: "Yes" / "No" / "Up" / "Down" etc.
    "side",               # "BUY" / "SELL"
    "price",              # decimal price 0..1
    "size",               # USDC notional or shares — depends on api shape; raw passthrough
    "raw",                # JSON blob of the full trade record for any future extraction
]


@dataclass
class WhaleTrade:
    ts_iso: str
    ts_unix: float
    wallet_handle: str
    wallet_address: str
    tx_hash: str
    market_slug: str
    event_slug: str
    outcome: str
    side: str
    price: float
    size: float
    raw: str


_SCHEMA = """
CREATE TABLE IF NOT EXISTS whale_trades (
    ts_iso TEXT NOT NULL,
    ts_unix REAL NOT NULL,
    wallet_handle TEXT NOT NULL,
    wallet_address TEXT NOT NULL,
    tx_hash TEXT NOT NULL,
    market_slug TEXT NOT NULL,
    event_slug TEXT,
    outcome TEXT,
    side TEXT,
    price REAL,
    size REAL,
    raw TEXT,
    PRIMARY KEY (tx_hash)
);
CREATE INDEX IF NOT EXISTS idx_whale_wallet_ts ON whale_trades(wallet_address, ts_unix);
CREATE INDEX IF NOT EXISTS idx_whale_market ON whale_trades(market_slug);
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


def write(trade: WhaleTrade) -> bool:
    """Persist a trade. Returns True if it was new, False if dedupe rejected.

    We rely on the SQLite primary key on tx_hash to enforce dedupe,
    which is more reliable than maintaining an in-memory set across
    process restarts.
    """
    row = asdict(trade)
    _ensure_csv_header()
    with _db() as conn:
        try:
            conn.execute(
                f"INSERT INTO whale_trades ({','.join(_FIELDS)}) VALUES "
                f"({','.join('?' * len(_FIELDS))})",
                tuple(row[k] for k in _FIELDS),
            )
        except sqlite3.IntegrityError:
            return False  # tx_hash already seen
    # Append to CSV only after the SQLite insert succeeded (so CSV stays in sync).
    with CSV_PATH.open("a", newline="") as f:
        csv.DictWriter(f, fieldnames=_FIELDS).writerow(row)
    return True


def known_tx_hashes_for(wallet_address: str) -> set:
    """Used by the watcher on startup to seed the dedupe set without re-emitting."""
    if not DB_PATH.exists():
        return set()
    with _db() as conn:
        rows = conn.execute(
            "SELECT tx_hash FROM whale_trades WHERE wallet_address = ?",
            (wallet_address.lower(),),
        ).fetchall()
    return {r[0] for r in rows}


def count_per_wallet() -> dict:
    if not DB_PATH.exists():
        return {}
    with _db() as conn:
        rows = conn.execute(
            "SELECT wallet_handle, COUNT(*) FROM whale_trades GROUP BY wallet_handle"
        ).fetchall()
    return {handle: int(n) for handle, n in rows}


if __name__ == "__main__":
    print("counts per wallet:", count_per_wallet())
