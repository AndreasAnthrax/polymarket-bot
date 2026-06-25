"""
db_utils.py — safe SQLite connection for the polymarket-bot price store
=======================================================================
BUILT BY: Claude (Anthropic) — April 2026
REVISED:  2026-06-12 — switched from MEMORY/synchronous=OFF to WAL/NORMAL.

WHY THE REVISION:
  The original mode (journal_mode=MEMORY + synchronous=OFF) was chosen on the
  assumption that the DB lived on a FUSE/Cowork workspace mount where fsync()
  fails. That is no longer true: the DB now lives at
  ~/Library/Application Support/polymarket-bot/ on a LOCAL, journaled APFS
  volume (verified `apfs, local, journaled`).

  On a local disk, MEMORY journal + synchronous=OFF is the WORST choice: if the
  collector is killed mid-write (launchd stop, crash, sleep), there is no on-disk
  journal to roll back, so the B-tree is left torn → "database disk image is
  malformed". This corrupted the DB repeatedly (Apr 23, Apr 25, May 2, Jun 12).

  WAL + synchronous=NORMAL is crash-safe on local storage and also lets the
  optimizer/prune read while the collector writes. On power loss it may drop the
  last uncommitted transaction (a few price rows) but never corrupts the file.

USAGE (unchanged):
  from db_utils import safe_connect
  conn = safe_connect(DB_PATH)
"""
import sqlite3
from pathlib import Path


def safe_connect(db_path) -> sqlite3.Connection:
    """
    Open a crash-safe SQLite connection for the local price store.
    WAL journal + synchronous=NORMAL: durable enough for analytics, resilient to
    mid-write kills, and concurrent-read friendly.
    """
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")     # crash-safe, allows concurrent reads
    conn.execute("PRAGMA synchronous=NORMAL")   # safe with WAL; no corruption on kill
    conn.execute("PRAGMA busy_timeout=5000")    # wait out a busy writer instead of erroring
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn
