#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Multiple-testing discipline for the bot's EDGE/NO_EDGE verdicts (pattern ported from zostaff/ai-quant-researcher's deflated-Sharpe gate). A tamper-evident, append-only, hash-chained SQLite log of every verdict-test the bot runs, plus a Bonferroni-deflated Wilson lower bound. Across many lanes × markets × thresholds × daily re-runs, the chance of a FALSE "EDGE" rises; this raises the significance bar by the number of DISTINCT hypotheses tested so an EDGE call survives multiplicity.
# @jarvis-why: The bot already kills false positives ad-hoc (phantom-profit guards, Cepeda real-path kill, Wilson lower bounds). But each verdict was a single-test bound that ignored how many tests had been run. ai-quant-researcher's core lesson: "pick the best of 1,000 random strategies → Sharpe ~1.5 on no-edge data" — the deflated test penalizes that to insignificance. This is the principled version of the lesson the bot keeps relearning.
# @jarvis-warning: PAPER / statistics only. N = count of DISTINCT (lane, test_id) families, NOT raw run count — re-running the same hypothesis daily does NOT inflate N (it's repeated measurement of one hypothesis, not a new test). Append-only: no delete/reset API by design (p-hacking guard). Chain is verifiable via verify_chain(). DB on the FUSE bot dir → uses db_utils.safe_connect.
# @jarvis-verify: python3 ~/code/polymarket-bot/trials.py        (summary + chain check)

from __future__ import annotations

import datetime as dt
import hashlib
import math
import sys
from pathlib import Path
from statistics import NormalDist

from db_utils import safe_connect

DB = Path.home() / "code" / "polymarket-bot" / "trials.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS trials(
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts      TEXT NOT NULL,
  lane    TEXT NOT NULL,
  test_id TEXT NOT NULL,
  n       INTEGER,
  stat    REAL,
  verdict TEXT,
  note    TEXT,
  prev_hash TEXT,
  row_hash  TEXT NOT NULL
);
"""

_SEP = "\x1f"  # unit separator — safe vs '|' which appears inside test_id


def _conn():
    c = safe_connect(DB)
    c.execute(SCHEMA)
    return c


def _row_hash(prev, ts, lane, test_id, n, stat, verdict, note) -> str:
    h = hashlib.sha256()
    h.update((prev or "").encode())
    h.update(f"{ts}{_SEP}{lane}{_SEP}{test_id}{_SEP}{n}{_SEP}{stat}{_SEP}{verdict}{_SEP}{note}".encode())
    return h.hexdigest()


# ---------------------------------------------------------------- counting

def distinct_count(conn=None) -> int:
    """Number of DISTINCT (lane, test_id) hypothesis families recorded — the FWER multiplicity N."""
    c = conn or _conn()
    try:
        return c.execute("SELECT COUNT(DISTINCT lane || char(31) || test_id) FROM trials").fetchone()[0]
    finally:
        if conn is None:
            c.close()


def family_N(lane, test_id) -> int:
    """Distinct-family count INCLUDING this (lane,test_id), whether or not it's been seen before.
    Use this BEFORE recording, to compute the deflated bar for the verdict you're about to emit."""
    c = _conn()
    try:
        d = distinct_count(c)
        seen = c.execute("SELECT 1 FROM trials WHERE lane=? AND test_id=? LIMIT 1", (lane, test_id)).fetchone()
        return d + (0 if seen else 1)
    finally:
        c.close()


def runs_of(lane, test_id) -> int:
    """How many times this exact hypothesis has been re-run (p-hacking signal)."""
    c = _conn()
    try:
        return c.execute("SELECT COUNT(*) FROM trials WHERE lane=? AND test_id=?", (lane, test_id)).fetchone()[0]
    finally:
        c.close()


# ---------------------------------------------------------------- recording

def record(lane, test_id, n=None, stat=None, verdict=None, note="") -> dict:
    """Append one trial (tamper-evident, hash-chained). Returns {distinct, runs, total}."""
    ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    c = _conn()
    try:
        prev = c.execute("SELECT row_hash FROM trials ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = prev[0] if prev else ""
        rh = _row_hash(prev_hash, ts, lane, test_id, n, stat, verdict, note)
        c.execute(
            "INSERT INTO trials(ts,lane,test_id,n,stat,verdict,note,prev_hash,row_hash) VALUES(?,?,?,?,?,?,?,?,?)",
            (ts, lane, test_id, n, stat, verdict, note, prev_hash, rh))
        c.commit()
        return {"distinct": distinct_count(c),
                "runs": c.execute("SELECT COUNT(*) FROM trials WHERE lane=? AND test_id=?", (lane, test_id)).fetchone()[0],
                "total": c.execute("SELECT COUNT(*) FROM trials").fetchone()[0]}
    finally:
        c.close()


# ---------------------------------------------------------------- deflated significance

def deflated_z(N, alpha=0.05) -> float:
    """One-sided z for a Bonferroni family-wise error rate `alpha` spread across N distinct hypotheses.
    N=1 → z≈1.645 (plain one-sided 95%). Grows slowly: N=10→2.58, N=40→3.02, N=200→3.48."""
    N = max(1, int(N))
    a = min(max(alpha / N, 1e-12), 0.5)
    return NormalDist().inv_cdf(1 - a)


def wilson_lower(phat, n, z=1.645) -> float:
    """One-sided lower bound of the Wilson score interval (same formula as crypto_taker_sim.wilson_lower)."""
    if n <= 0:
        return 0.0
    denom = 1.0 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = (z / denom) * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))
    return max(0.0, center - margin)


def wilson_lower_deflated(phat, n, N, alpha=0.05) -> float:
    """Wilson lower bound computed at the multiplicity-corrected confidence for N distinct hypotheses."""
    return wilson_lower(phat, n, z=deflated_z(N, alpha))


# ---------------------------------------------------------------- integrity

def verify_chain() -> tuple[bool, int | None]:
    """Recompute the hash chain. Returns (ok, first_bad_id)."""
    c = _conn()
    try:
        prev = ""
        for row in c.execute("SELECT id,ts,lane,test_id,n,stat,verdict,note,prev_hash,row_hash FROM trials ORDER BY id"):
            id_, ts, lane, test_id, n, stat, verdict, note, prev_hash, row_hash = row
            if prev_hash != prev or row_hash != _row_hash(prev, ts, lane, test_id, n, stat, verdict, note):
                return False, id_
            prev = row_hash
        return True, None
    finally:
        c.close()


def _main() -> int:
    if "--verify" in sys.argv or True:
        ok, bad = verify_chain()
    c = _conn()
    try:
        total = c.execute("SELECT COUNT(*) FROM trials").fetchone()[0]
        distinct = distinct_count(c)
        print(f"trials.db — {DB}")
        print(f"  total runs recorded: {total}   distinct hypotheses (N): {distinct}")
        print(f"  hash chain: {'OK (untampered)' if ok else f'TAMPERED at id {bad}'}")
        print(f"  current deflated bar: one-sided z = {deflated_z(distinct):.3f}  (vs plain 1.645)")
        if total:
            print(f"\n  recent trials:")
            print(f"    {'ts':>20} {'lane':>12} {'verdict':>8} {'n':>5}  test_id")
            for row in c.execute("SELECT ts,lane,verdict,n,test_id FROM trials ORDER BY id DESC LIMIT 12"):
                ts, lane, verdict, n, test_id = row
                print(f"    {ts:>20} {lane:>12} {str(verdict):>8} {str(n):>5}  {test_id[:60]}")
            print(f"\n  distinct families:")
            for row in c.execute("SELECT lane,test_id,COUNT(*) runs,MAX(ts) last FROM trials GROUP BY lane,test_id ORDER BY last DESC"):
                lane, test_id, runs, last = row
                print(f"    {lane:>12} ×{runs:<3} last {last[:10]}  {test_id[:64]}")
    finally:
        c.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
