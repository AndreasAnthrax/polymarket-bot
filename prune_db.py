#!/usr/bin/env python3
"""
prune_db.py — keep ws_snapshots.db small and fast
==================================================
BUILT BY: Claude (Anthropic) — May 2026 (during the "fix it once and for all" pass)
OWNER:    Andy Dominguez

WHY THIS EXISTS:
  collector_ws.py writes a snapshot row every 5 seconds for ~100 markets.
  Per 5-minute scan that's ~6,000 rows. Per day at 1 scan = 6,000 rows.
  If the collector ever stays up between scans, the table balloons fast.
  optimizer.py's previous query (full table scan + Python dedupe) blew the
  60-second budget once the table got large. The new query is much faster,
  but keeping the table small is a belt to that suspenders.

WHAT THIS DOES:
  1. Deletes rows older than KEEP_HOURS (default 24h).
  2. Ensures the composite (market_id, captured_at) index exists.
  3. On Sundays only, runs VACUUM to reclaim disk space.

WHEN THIS RUNS:
  Step [0/5] of scan.sh — fires once a day at 8:00 AM before the collector.

HOW TO RUN MANUALLY:
  python3.11 ~/code/polymarket-bot/prune_db.py
  POLYMARKET_KEEP_HOURS=72 python3.11 ~/code/polymarket-bot/prune_db.py
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from pathlib import Path

from db_utils import safe_connect

DATA_DIR    = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser()
DB_PATH     = DATA_DIR / "ws_snapshots.db"
KEEP_HOURS  = int(os.environ.get("POLYMARKET_KEEP_HOURS", "24"))


def main() -> int:
    if not DB_PATH.exists():
        print(f"[prune_db] no DB at {DB_PATH}; nothing to do.")
        return 0

    size_before = DB_PATH.stat().st_size

    conn = safe_connect(DB_PATH)
    conn.execute("PRAGMA busy_timeout = 5000;")

    # Make sure the optimizer's fast-path index exists.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ws_market_time "
        "ON ws_snapshots(market_id, captured_at);"
    )
    conn.commit()

    before_rows = conn.execute("SELECT COUNT(*) FROM ws_snapshots").fetchone()[0]

    t0 = time.monotonic()
    conn.execute(
        "DELETE FROM ws_snapshots WHERE captured_at < datetime('now', ?)",
        (f"-{KEEP_HOURS} hours",),
    )
    conn.commit()
    after_rows = conn.execute("SELECT COUNT(*) FROM ws_snapshots").fetchone()[0]
    deleted    = before_rows - after_rows

    # Weekly VACUUM — only on Sundays — because VACUUM is expensive.
    vacuumed = False
    if dt.datetime.now().weekday() == 6:  # Mon=0 ... Sun=6
        try:
            # VACUUM cannot run inside a transaction; isolation level must be ""
            conn.isolation_level = None
            conn.execute("VACUUM")
            vacuumed = True
        except Exception as exc:
            print(f"[prune_db] VACUUM failed (non-fatal): {exc}")

    conn.close()

    elapsed   = time.monotonic() - t0
    size_after = DB_PATH.stat().st_size
    freed_mb  = max(0, (size_before - size_after)) / (1024 * 1024)

    print(
        f"[prune_db] deleted {deleted} rows (kept last {KEEP_HOURS}h) "
        f"in {elapsed:.1f}s — {after_rows} rows remain"
        + (f", VACUUMed (freed {freed_mb:.1f} MB)" if vacuumed else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
