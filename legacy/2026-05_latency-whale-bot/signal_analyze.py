"""Analyse a signals.db dump.

Run after latency_signal.py has logged at least an hour of data.

Headline questions this script answers:
  1. What's the dump-vs-bootstrap quality split? (Tells us how much of the
     dataset is anchored on a true Chainlink reference vs a Binance proxy.)
  2. Where do bootstrap-quality and dump-quality refs DISAGREE for the
     same market? If edge_pp diverges by >1pp at the same (slug, bucket),
     the binance.us proxy is too lossy and bootstrap should be retired.
  3. Are σ defaults manufacturing edges? Bimodal fair_prob (0% or 100%
     with little in between) means the model is overconfident and σ
     needs raising.
  4. What's the edge_pp distribution per quality tier? P50 / P90 tell us
     whether the typical signal is small (model bias likely) or large
     (real edge candidate).

Usage:
  python signal_analyze.py
  python signal_analyze.py --first-only        # restrict to first_in_window=1
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(os.getenv("SIGNAL_DB", "signals.db"))


def _connect(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(f"  ✗ {path} does not exist. Run latency_signal.py first.")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _fmt_ts(ts_unix: float) -> str:
    return datetime.fromtimestamp(ts_unix, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _percentiles(xs: list[float], pcts: list[float]) -> dict:
    if not xs:
        return {p: float("nan") for p in pcts}
    s = sorted(xs)
    n = len(s)
    return {p: s[min(n - 1, int(n * p / 100))] for p in pcts}


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(f"  {title}")
    print("=" * 72)


def coverage(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("Coverage")
    n = conn.execute(f"SELECT COUNT(*) FROM signals {where}", args).fetchone()[0]
    print(f"  total rows:        {n}")
    if n == 0:
        return
    rng = conn.execute(f"SELECT MIN(ts_unix), MAX(ts_unix) FROM signals {where}", args).fetchone()
    span_h = (rng[1] - rng[0]) / 3600.0
    print(f"  earliest:          {_fmt_ts(rng[0])}")
    print(f"  latest:            {_fmt_ts(rng[1])}")
    print(f"  span:              {span_h:.2f}h ({n / max(span_h, 0.01):.1f} rows/h)")


def quality_split(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("Reference-quality split (the headline)")
    rows = conn.execute(
        f"""SELECT reference_quality, COUNT(*) AS n
            FROM signals {where} GROUP BY reference_quality ORDER BY n DESC""",
        args,
    ).fetchall()
    if not rows:
        print("  (no data)")
        return
    total = sum(r["n"] for r in rows)
    for r in rows:
        pct = 100 * r["n"] / total
        print(f"  {r['reference_quality']:>10}: {r['n']:>6}  ({pct:>5.1f}%)")
    qs = {r["reference_quality"] for r in rows}
    if "dump" in qs and "bootstrap" in qs:
        print("\n  Both quality tiers present — see 'Bootstrap vs Dump cross-check' below.")
    elif "bootstrap" in qs and "dump" not in qs:
        print("\n  Only bootstrap-quality refs so far. Run longer for dump refs to accumulate")
        print("  from the live RTDS rolling buffer (~17min @1Hz before live ticks supplant bootstrap).")


def asset_interval_split(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("By asset / interval")
    rows = conn.execute(
        f"""SELECT asset, interval, COUNT(*) AS n
            FROM signals {where} GROUP BY asset, interval ORDER BY n DESC""",
        args,
    ).fetchall()
    if not rows:
        return
    for r in rows:
        print(f"  {r['asset']:<10} {r['interval']:>3}  n={r['n']}")


def first_vs_continuation(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("first_in_window vs continuation")
    rows = conn.execute(
        f"""SELECT first_in_window, COUNT(*) AS n
            FROM signals {where} GROUP BY first_in_window""",
        args,
    ).fetchall()
    if not rows:
        return
    counts = {r["first_in_window"]: r["n"] for r in rows}
    firsts = counts.get(1, 0)
    cont = counts.get(0, 0)
    total = firsts + cont
    if total == 0:
        return
    print(f"  first_in_window=1  (trade opportunities): {firsts}  ({100*firsts/total:.1f}%)")
    print(f"  first_in_window=0  (continuations):       {cont}  ({100*cont/total:.1f}%)")
    if firsts:
        print(f"  ~average continuations per opportunity: {cont/firsts:.1f}")


def edge_distribution(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("edge_pp distribution per quality tier (signed; |edge_pp| ≥ THRESHOLD)")
    qs = conn.execute(
        f"SELECT DISTINCT reference_quality FROM signals {where}", args
    ).fetchall()
    for q in qs:
        quality = q["reference_quality"]
        edges = [
            r["edge_pp"]
            for r in conn.execute(
                f"SELECT edge_pp FROM signals {where} {'AND' if where else 'WHERE'} reference_quality = ?",
                args + (quality,),
            ).fetchall()
        ]
        if not edges:
            continue
        pcts = _percentiles([abs(e) for e in edges], [10, 50, 90, 99])
        n_pos = sum(1 for e in edges if e > 0)
        n_neg = len(edges) - n_pos
        print(
            f"  {quality:>10}  n={len(edges):>5}  "
            f"|edge| p10={pcts[10]:.2f}pp  p50={pcts[50]:.2f}pp  "
            f"p90={pcts[90]:.2f}pp  p99={pcts[99]:.2f}pp"
        )
        print(f"            BUY YES (edge>0): {n_pos}  BUY NO (edge<0): {n_neg}")


def fair_prob_bimodality(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("fair_prob_yes distribution — model overconfidence check")
    rows = conn.execute(
        f"SELECT fair_prob_yes FROM signals {where}", args
    ).fetchall()
    if not rows:
        return
    bins = [0, 0.05, 0.20, 0.40, 0.60, 0.80, 0.95, 1.0001]
    labels = ["[0, .05)", "[.05, .20)", "[.20, .40)", "[.40, .60)", "[.60, .80)", "[.80, .95)", "[.95, 1]"]
    counts = [0] * (len(bins) - 1)
    for r in rows:
        v = r["fair_prob_yes"]
        for i in range(len(bins) - 1):
            if bins[i] <= v < bins[i + 1]:
                counts[i] += 1
                break
    total = sum(counts)
    print("  fair_prob bin              count    pct")
    for label, n in zip(labels, counts):
        bar = "#" * int(50 * n / max(total, 1))
        print(f"  {label:<22}  {n:>6}  {100*n/max(total,1):>5.1f}%  {bar}")
    extreme = counts[0] + counts[-1]
    print(
        f"\n  in extreme bins ([0,.05)+[.95,1]): {extreme} ({100*extreme/max(total,1):.1f}%)"
    )
    print("  >70% in extremes => σ defaults are too low (model overconfident); raise σ_ANNUAL_*.")
    print("  <30% extreme => σ defaults are reasonable.")


def bootstrap_vs_dump_crosscheck(conn: sqlite3.Connection, where: str, args: tuple) -> None:
    section("Bootstrap vs Dump cross-check — same (slug, time-bucket=10s)")
    rows = conn.execute(
        f"""
        SELECT slug,
               CAST(ts_unix / 10 AS INTEGER) AS bucket,
               reference_quality,
               AVG(edge_pp) AS avg_edge,
               COUNT(*) AS n
        FROM signals
        {where}
        GROUP BY slug, bucket, reference_quality
        """,
        args,
    ).fetchall()
    by_key: dict[tuple, dict] = defaultdict(dict)
    for r in rows:
        by_key[(r["slug"], r["bucket"])][r["reference_quality"]] = r["avg_edge"]

    pairs = [
        (slug, bucket, qmap["dump"], qmap["bootstrap"])
        for (slug, bucket), qmap in by_key.items()
        if "dump" in qmap and "bootstrap" in qmap
    ]
    if not pairs:
        print("  No (slug, bucket) had both dump AND bootstrap quality fires.")
        print("  Run longer (>17min) until live ticks supplant bootstrap as the historical_at match.")
        return
    drifts = [abs(d - b) for _, _, d, b in pairs]
    pcts = _percentiles(drifts, [50, 90, 99])
    print(f"  matched buckets: {len(pairs)}")
    print(f"  |dump.edge - bootstrap.edge|  p50={pcts[50]:.2f}pp  p90={pcts[90]:.2f}pp  p99={pcts[99]:.2f}pp")
    print()
    print("  Interpretation:")
    print("    p50 < 0.5pp  -> binance.us is a faithful Chainlink proxy; bootstrap is fine.")
    print("    p50 < 1.0pp  -> proxy has minor drift; tag bootstrap signals as lower-confidence.")
    print("    p50 ≥ 1.0pp  -> proxy too lossy; retire bootstrap, fall back to long-warmup mode.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--first-only",
        action="store_true",
        help="Restrict analysis to first_in_window=1 signals (trade opportunities).",
    )
    args = parser.parse_args()

    where = "WHERE first_in_window = 1" if args.first_only else ""
    where_args: tuple = ()

    conn = _connect(DB_PATH)
    coverage(conn, where, where_args)
    quality_split(conn, where, where_args)
    asset_interval_split(conn, where, where_args)
    if not args.first_only:
        first_vs_continuation(conn, where, where_args)
    edge_distribution(conn, where, where_args)
    fair_prob_bimodality(conn, where, where_args)
    bootstrap_vs_dump_crosscheck(conn, where, where_args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
