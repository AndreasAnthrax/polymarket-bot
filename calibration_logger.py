#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: UNBIASED market-calibration logger — the forward instrument that tests whether the
#   crowd is miscalibrated anywhere specific (band × category). Daily `snapshot` logs a MECHANICAL,
#   band-stratified sample of active binary markets (live price, liquidity, category, horizon) with
#   no agent in the loop; `resolve` grades them at close (gamma closed=true); `report` prints
#   realized-vs-implied per band × category with Wilson bounds. Generalizes no_carry_logger.py from
#   one band (NO 0.85-0.97) to the whole price axis.
# @jarvis-why: pattern_report.py found agent-picked non-sports markets realizing YES ~+10pt above
#   implied (each band 0.00→0.50 Wilson-significant, n=322) — but that sample is selection-biased
#   (forecast lanes chose those markets) and the tilt faded in July. Only a mechanical sample can
#   tell market miscalibration from picker artifact. Prices are captured LIVE at write time, so the
#   lookahead/stale-capture failure class (the 2026-07-04 contamination) is structurally absent.
# @jarvis-warning: PAPER / LOG ONLY. No wallet, no orders, records the market's own price. A band
#   verdict needs MANY resolved rows (long-dated markets take months) — `report` shows Wilson bounds,
#   never declares an edge; that stays trials.py's job. Snapshot dedupes by slug (one row per market
#   forever) so re-runs are idempotent.
# @jarvis-verify: python3 ~/code/polymarket-bot/calibration_logger.py snapshot --dry-run && python3 ~/code/polymarket-bot/calibration_logger.py report

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import no_carry_scan as S            # reuse fetch_active(), parse_iso(), GAMMA, get()
import harvest_quality as HQ         # category_of()

BOT_DIR = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT_DIR / "calibration_ledger.jsonl"

BANDS = [(0.02, 0.15), (0.15, 0.30), (0.30, 0.50), (0.50, 0.70), (0.70, 0.85), (0.85, 0.98)]


def wilson(w, n, z=1.96):
    import math
    if n == 0:
        return (0.0, 1.0)
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - m, c + m)


def read_ledger():
    if not LEDGER.exists():
        return []
    return [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]


def write_ledger(rows):
    LEDGER.write_text("".join(json.dumps(r) + "\n" for r in rows))


def cmd_snapshot(a):
    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y-%m-%d")
    rows = read_ledger()
    seen = {r["slug"] for r in rows}
    ms = S.fetch_active()
    # binary yes/no only, liquidity floor, future end date
    cands = []
    for m in ms:
        slug = m.get("slug")
        if not slug or slug in seen:
            continue
        try:
            outs = [o.lower() for o in json.loads(m.get("outcomes"))]
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if outs != ["yes", "no"] or len(prices) != 2:
            continue
        yes_p = prices[0]
        try:
            liq = float(m.get("liquidityNum") or m.get("liquidity") or 0)
        except Exception:
            liq = 0.0
        if liq < a.min_liq:
            continue
        end = S.parse_iso(m.get("endDate"))
        if not end or (end - now).total_seconds() <= 0:
            continue
        cands.append((yes_p, liq, end, m))

    new_rows = []
    for lo, hi in BANDS:
        band = [c for c in cands if lo <= c[0] < hi]
        band.sort(key=lambda c: -c[1])                    # most liquid first (tradeable-first sample)
        for yes_p, liq, end, m in band[: a.per_band]:
            q = (m.get("question") or "")[:120]
            new_rows.append({
                "slug": m.get("slug"), "question": q,
                "yes_price": round(yes_p, 4), "band": f"{lo:.2f}-{hi:.2f}",
                "category": HQ.category_of(q, m.get("category")),
                "liquidity": round(liq, 0), "volume": m.get("volumeNum") or m.get("volume"),
                "snapshot_date": stamp, "captured_at": now.isoformat(timespec="seconds"),
                "end_date": m.get("endDate"),
                "days_to_end": round((end - now).total_seconds() / 86400, 1),
                "status": "open", "outcome": None, "resolved_date": None,
            })
    if a.dry_run:
        print(json.dumps({"dry_run": True, "would_log": len(new_rows),
                          "by_band": {b: sum(1 for r in new_rows if r["band"] == b)
                                      for b in sorted({r["band"] for r in new_rows})}}, indent=2))
        return
    rows += new_rows
    write_ledger(rows)
    print(json.dumps({"snapshot": stamp, "new_logged": len(new_rows),
                      "total_open": sum(1 for r in rows if r["status"] == "open"),
                      "ledger": str(LEDGER)}, indent=2))


def cmd_resolve(a):
    now = dt.datetime.now(dt.timezone.utc)
    rows = read_ledger()
    resolved = checked = 0
    for r in rows:
        if r["status"] != "open":
            continue
        # only poll markets whose end date has passed — early resolutions get caught on a later
        # pass (calibration doesn't care WHEN we grade, only that prices were captured live).
        # Keeps the daily pass bounded as the ledger grows (one HTTP call per overdue row).
        if not a.all:
            end = S.parse_iso(r.get("end_date"))
            if end and (end - now).total_seconds() > 0:
                continue
        if a.limit and checked >= a.limit:
            break
        checked += 1
        try:
            # gamma /markets?slug= EXCLUDES closed markets unless closed=true (verified 2026-07-04)
            g = S.get(S.GAMMA, {"slug": r["slug"], "closed": "true"})
            m = g[0] if isinstance(g, list) and g else None
        except Exception:
            m = None
        if not m or not m.get("closed"):
            continue
        try:
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if set(prices) != {0.0, 1.0}:        # ambiguous / not cleanly resolved
            continue
        r["outcome"] = 1 if prices[0] == 1.0 else 0
        r["status"] = "resolved"
        r["resolved_date"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        resolved += 1
    write_ledger(rows)
    print(json.dumps({"checked": checked, "newly_resolved": resolved,
                      "still_open": sum(1 for r in rows if r["status"] == "open")}, indent=2))


def cmd_report(a):
    rows = read_ledger()
    res = [r for r in rows if r["status"] == "resolved" and r.get("outcome") in (0, 1)]
    opn = [r for r in rows if r["status"] == "open"]
    print("Market calibration logger — report (mechanical sample, live-captured prices)\n")
    print(f"  logged: {len(rows)}  |  open: {len(opn)}  |  resolved: {len(res)}")
    if not res:
        print("\n  Nothing resolved yet — run `resolve` after markets close. A band verdict needs many rows.")
        return
    print(f"\n  {'category':>10} {'band':>10} {'n':>4} {'implied':>8} {'realized':>9} {'W95':>15}  read")
    cats = ["ALL"] + sorted({r["category"] for r in res})
    for c in cats:
        sub = [r for r in res if c == "ALL" or r["category"] == c]
        if len(sub) < (1 if c == "ALL" else a.min_n):
            continue
        for lo, hi in BANDS:
            b = [r for r in sub if f"{lo:.2f}-{hi:.2f}" == r["band"]]
            n = len(b)
            if n < a.min_n:
                continue
            imp = sum(r["yes_price"] for r in b) / n
            w = sum(r["outcome"] for r in b)
            wl, wh = wilson(w, n)
            read = "YES-underpriced?" if wl > imp else ("YES-overpriced?" if wh < imp else "")
            print(f"  {c:>10} {f'{lo:.2f}-{hi:.2f}':>10} {n:>4} {imp:>8.3f} {w/n:>9.3f} [{wl:.3f},{wh:.3f}]  {read}")
    print("\n  Read: flags are descriptive; an edge is declared only by a trials.py-gated forward test.")


def main() -> int:
    ap = argparse.ArgumentParser(description="Unbiased market calibration logger. snapshot → resolve → report")
    sub = ap.add_subparsers(required=True)

    s = sub.add_parser("snapshot", help="log a band-stratified mechanical sample of active binary markets")
    s.add_argument("--per-band", type=int, default=25, help="markets per price band per day (default 25)")
    s.add_argument("--min-liq", type=float, default=10000.0, help="min liquidity (default 10k — where NO-carry losses vanish)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_snapshot)

    rv = sub.add_parser("resolve", help="grade overdue open rows against gamma (closed=true)")
    rv.add_argument("--all", action="store_true", help="also poll rows whose end date hasn't passed (catches early resolutions)")
    rv.add_argument("--limit", type=int, default=400, help="max rows to poll per run (0 = no cap)")
    rv.set_defaults(fn=cmd_resolve)

    rp = sub.add_parser("report", help="calibration by band × category with Wilson bounds")
    rp.add_argument("--min-n", type=int, default=15)
    rp.set_defaults(fn=cmd_report)

    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
