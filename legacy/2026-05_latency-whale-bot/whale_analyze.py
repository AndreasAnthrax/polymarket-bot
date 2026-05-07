"""Analyse a whale_trades.db dump.

Run after whale_watcher.py has accumulated a few hours / overnight of data.

Headline question this script answers:
  Does coinman2 (or any other watched wallet) BUY BOTH SIDES of the same
  market within a tight time window? If yes, the trader is doing
  spread-capture / cross-market arbitrage, NOT directional betting,
  and naive copy-trading will systematically lose money.

All output is to stdout; no writes back to the DB.

Usage:
  python whale_analyze.py                         # summary across all wallets
  python whale_analyze.py --wallet coinman2       # filter to one handle
  python whale_analyze.py --bucket-s 60           # group same-minute trades (default 60)
  python whale_analyze.py --top 30                # top-N markets to print
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DB_PATH = Path(os.getenv("WHALE_DB", "whale_trades.db"))


def _connect(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(
            f"  ✗ {path} does not exist. Run `python whale_watcher.py` for a few hours first."
        )
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _fmt_ts(ts_unix: float) -> str:
    return datetime.fromtimestamp(ts_unix, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(f"  {title}")
    print("=" * 72)


def coverage(conn: sqlite3.Connection, wallet: Optional[str]) -> None:
    section("Coverage")
    where = "WHERE wallet_handle = ?" if wallet else ""
    args = (wallet,) if wallet else ()
    total = conn.execute(f"SELECT COUNT(*) FROM whale_trades {where}", args).fetchone()[0]
    print(f"  total trades:       {total}")
    if total == 0:
        return
    rng = conn.execute(
        f"SELECT MIN(ts_unix), MAX(ts_unix) FROM whale_trades {where}", args
    ).fetchone()
    span_h = (rng[1] - rng[0]) / 3600.0
    print(f"  earliest:           {_fmt_ts(rng[0])}")
    print(f"  latest:             {_fmt_ts(rng[1])}")
    print(f"  span:               {span_h:.2f}h ({total / max(span_h, 0.01):.1f} trades/h)")
    by_wallet = conn.execute(
        f"SELECT wallet_handle, COUNT(*) FROM whale_trades {where} GROUP BY wallet_handle"
    ).fetchall()
    if len(by_wallet) > 1 or not wallet:
        print("  by wallet:")
        for w, n in by_wallet:
            print(f"    {w:>16}  {n}")


def both_sides(conn: sqlite3.Connection, wallet: Optional[str], bucket_s: int) -> None:
    section(f"Both-sides ratio — same (market, time-bucket={bucket_s}s) with opposite outcomes")
    where = "WHERE wallet_handle = ?" if wallet else ""
    args = (wallet,) if wallet else ()

    # Bucket by integer-divide of ts_unix.
    rows = conn.execute(
        f"""
        SELECT
            CAST(ts_unix / ? AS INTEGER) AS bucket,
            market_slug,
            outcome,
            COUNT(*) AS n
        FROM whale_trades
        {where}
        GROUP BY bucket, market_slug, outcome
        """,
        (bucket_s,) + args,
    ).fetchall()

    # Group by (bucket, market_slug) → set of outcomes seen
    grouped: dict[tuple, set] = defaultdict(set)
    grouped_count: dict[tuple, int] = defaultdict(int)
    for r in rows:
        key = (r["bucket"], r["market_slug"])
        grouped[key].add((r["outcome"] or "").strip().lower())
        grouped_count[key] += r["n"]

    total_buckets = len(grouped)
    if total_buckets == 0:
        print("  (no data)")
        return

    both_sides_buckets = sum(1 for o in grouped.values() if len(o) >= 2)
    both_sides_trades = sum(c for k, c in grouped_count.items() if len(grouped[k]) >= 2)
    total_trades = sum(grouped_count.values())

    print(f"  total (market, bucket) groups:       {total_buckets}")
    print(f"  groups with both sides traded:       {both_sides_buckets}  ({100 * both_sides_buckets / total_buckets:.1f}%)")
    print(f"  trades inside both-sides groups:     {both_sides_trades}  ({100 * both_sides_trades / max(total_trades,1):.1f}%)")
    print()
    print("  Interpretation:")
    print("    >50% of trades inside both-sides groups -> wallet is spread/arb capturer,")
    print("                                             copy-trade is structurally losing.")
    print("    <10%                                    -> wallet is directional, copy-trade is plausible.")
    print("    middle range                            -> mixed strategy, manual review needed.")

    # Show a few representative both-sides buckets so we can eyeball them.
    sample_keys = [k for k, o in grouped.items() if len(o) >= 2][:5]
    if sample_keys:
        print("\n  Sample both-sides groups (up to 5):")
        for bucket, slug in sample_keys:
            sample = conn.execute(
                f"""
                SELECT ts_iso, side, outcome, price, size
                FROM whale_trades
                WHERE CAST(ts_unix / ? AS INTEGER) = ? AND market_slug = ?
                {('AND wallet_handle = ?' if wallet else '')}
                ORDER BY ts_unix
                """,
                (bucket_s, bucket, slug) + args,
            ).fetchall()
            print(f"    {slug}")
            for s in sample:
                print(f"      {s['ts_iso']}  {s['side']:>4} {s['outcome']:<6} @ {s['price']:.3f}  size={s['size']}")


def market_clustering(conn: sqlite3.Connection, wallet: Optional[str], top_n: int) -> None:
    section(f"Top-{top_n} markets by trade count")
    where = "WHERE wallet_handle = ?" if wallet else ""
    args = (wallet,) if wallet else ()
    rows = conn.execute(
        f"""
        SELECT market_slug, COUNT(*) AS n
        FROM whale_trades
        {where}
        GROUP BY market_slug
        ORDER BY n DESC
        LIMIT ?
        """,
        args + (top_n,),
    ).fetchall()
    if not rows:
        print("  (no data)")
        return
    width = max(len(r["market_slug"]) for r in rows)
    for r in rows:
        print(f"  {r['market_slug']:<{width}}  {r['n']:>5}")


def outcome_split(conn: sqlite3.Connection, wallet: Optional[str], top_n: int) -> None:
    section("Outcome distribution per high-volume market (Yes vs No)")
    where_w = "WHERE wallet_handle = ?" if wallet else ""
    args_w = (wallet,) if wallet else ()

    top_markets = conn.execute(
        f"""
        SELECT market_slug
        FROM whale_trades
        {where_w}
        GROUP BY market_slug
        ORDER BY COUNT(*) DESC
        LIMIT ?
        """,
        args_w + (top_n,),
    ).fetchall()

    if not top_markets:
        print("  (no data)")
        return

    for r in top_markets:
        slug = r["market_slug"]
        rows = conn.execute(
            f"""
            SELECT outcome, COUNT(*) AS n, AVG(price) AS avg_p
            FROM whale_trades
            {where_w} {'AND' if wallet else 'WHERE'} market_slug = ?
            GROUP BY outcome
            ORDER BY n DESC
            """,
            args_w + (slug,),
        ).fetchall()
        outcomes = ", ".join(f"{r['outcome']}:{r['n']}@{r['avg_p']:.3f}" for r in rows)
        print(f"  {slug}")
        print(f"    {outcomes}")


def clip_sizes(conn: sqlite3.Connection, wallet: Optional[str]) -> None:
    section("Clip size distribution")
    where = "WHERE wallet_handle = ?" if wallet else ""
    args = (wallet,) if wallet else ()
    sizes = [
        r["size"]
        for r in conn.execute(
            f"SELECT size FROM whale_trades {where} AND size > 0" if wallet else "SELECT size FROM whale_trades WHERE size > 0",
            args,
        ).fetchall()
    ]
    if not sizes:
        print("  (no data)")
        return
    sizes.sort()
    n = len(sizes)
    p10 = sizes[int(n * 0.1)]
    p50 = sizes[int(n * 0.5)]
    p90 = sizes[int(n * 0.9)]
    print(f"  n={n}  p10={p10:.2f}  p50={p50:.2f}  p90={p90:.2f}  max={sizes[-1]:.2f}")
    print(f"  mean={statistics.mean(sizes):.2f}  total={sum(sizes):.2f}")


def inter_trade_gaps(conn: sqlite3.Connection, wallet: Optional[str]) -> None:
    section("Inter-trade time gaps (per wallet)")
    where = "WHERE wallet_handle = ?" if wallet else ""
    args = (wallet,) if wallet else ()
    by_wallet: dict[str, list[float]] = defaultdict(list)
    rows = conn.execute(
        f"SELECT wallet_handle, ts_unix FROM whale_trades {where} ORDER BY wallet_handle, ts_unix",
        args,
    ).fetchall()
    last_ts: dict[str, float] = {}
    for r in rows:
        h = r["wallet_handle"]
        if h in last_ts:
            by_wallet[h].append(r["ts_unix"] - last_ts[h])
        last_ts[h] = r["ts_unix"]

    for h, gaps in by_wallet.items():
        if not gaps:
            continue
        gaps.sort()
        n = len(gaps)
        p10 = gaps[int(n * 0.1)]
        p50 = gaps[int(n * 0.5)]
        p90 = gaps[int(n * 0.9)]
        bursty = sum(1 for g in gaps if g < 1.0) / n * 100.0
        print(f"  {h}:  n={n}  p10={p10:.1f}s  p50={p50:.1f}s  p90={p90:.1f}s  <1s gap: {bursty:.1f}%")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wallet", default=None, help="Filter to a single wallet handle.")
    parser.add_argument("--bucket-s", type=int, default=60, help="Time-bucket size for same-minute grouping.")
    parser.add_argument("--top", type=int, default=20, help="Top-N markets to display.")
    args = parser.parse_args()

    conn = _connect(DB_PATH)
    coverage(conn, args.wallet)
    both_sides(conn, args.wallet, args.bucket_s)
    market_clustering(conn, args.wallet, args.top)
    outcome_split(conn, args.wallet, min(args.top, 10))
    clip_sizes(conn, args.wallet)
    inter_trade_gaps(conn, args.wallet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
