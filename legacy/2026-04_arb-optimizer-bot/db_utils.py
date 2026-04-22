"""
db_utils.py — safe SQLite connection for mounted/FUSE filesystems
=================================================================
BUILT BY: Claude (Anthropic) — April 2026

WHY THIS EXISTS:
  The polymarket-bot folder is a FUSE-mounted filesystem (Cowork workspace mount).
  SQLite's default WAL/delete journal mode issues fsync() calls that fail on FUSE
  with "database disk image is malformed" or "disk I/O error".

  Fix: switch to MEMORY journal mode + synchronous=OFF immediately after connect.
  This keeps all journal operations in RAM — safe for a read-heavy analytics DB
  where losing the last few rows on a crash is acceptable.

USAGE (in every script that opens the DB):
  from db_utils import safe_connect
  conn = safe_connect(DB_PATH)
  # use conn exactly like sqlite3.connect() — no other changes needed
"""
import sqlite3
from pathlib import Path


def safe_connect(db_path) -> sqlite3.Connection:
    """
    Open a SQLite connection safe for FUSE/network mounts.
    Sets MEMORY journal mode and disables fsync to prevent disk I/O errors.
    """
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=MEMORY")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn
