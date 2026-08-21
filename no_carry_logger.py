#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Forward logger for the NO-carry lane. The public API can't give (entry_price, outcome) pairs for resolved markets (history is purged), so we BUILD that dataset going forward: snapshot today's long-tail NO prices as open paper positions, then resolve them as the markets close, and report realized carry + a calibration table (NO-price bucket → realized NO-resolution rate). The calibration table IS the favorite-longshot-bias measurement that decides whether NO-carry has any edge.
# @jarvis-why: no_carry_scan.py bounded the lane from the best case (≈20% annualized IF you never lose) but the real edge — does the TRUE NO-rate exceed the price? — needs (entry,outcome) data we don't have. This accrues it ourselves, paper-only. Mirrors market-observer's FORECAST-SCRIBE pattern (record→resolve→calibration, Brier+Wilson); a logged NO price is just a probability forecast that the market resolves NO.
# @jarvis-warning: PAPER / LOG ONLY. No wallet, no orders. Records the MARKET's NO price (its implied prob), not a trade. Resolution read from gamma outcomePrices. Calibration needs many RESOLVED entries to mean anything (most long-tail markets resolve months out) — until then `report` says pending. A position "wins" (resolves NO) → +carry; "loses" (resolves YES) → -100% of stake.
# @jarvis-verify: python3 ~/code/polymarket-bot/no_carry_logger.py snapshot && python3 ~/code/polymarket-bot/no_carry_logger.py report

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import no_carry_scan as S          # reuse fetch_active(), parse_iso(), GAMMA, get()
from crypto_taker_sim import wilson_lower   # reuse the Wilson lower bound

BOT_DIR = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT_DIR / "no_carry_ledger.jsonl"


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
    new = 0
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
        no_p = prices[1]
        if not (a.min_no <= no_p <= a.max_no):
            continue
        liq = m.get("liquidityNum") or m.get("liquidity") or 0
        try:
            liq = float(liq)
        except Exception:
            liq = 0.0
        if liq < a.min_liq:
            continue
        end = S.parse_iso(m.get("endDate"))
        if not end or (end - now).total_seconds() <= 0:
            continue
        entry = min(no_p + a.cross_c / 100.0, 0.999)
        rows.append({
            "slug": slug, "question": (m.get("question") or "")[:120],
            "no_price": round(no_p, 4), "entry": round(entry, 4),
            "carry": round((1 - entry) / entry, 4),
            "snapshot_date": stamp, "end_date": m.get("endDate"),
            "days_at_entry": round((end - now).total_seconds() / 86400, 1),
            "liquidity": round(liq, 0), "status": "open", "outcome": None,
            "resolved_date": None, "realized_return": None,
        })
        seen.add(slug); new += 1
    write_ledger(rows)
    print(json.dumps({"snapshot": stamp, "new_logged": new,
                      "total_open": sum(1 for r in rows if r["status"] == "open"),
                      "ledger": str(LEDGER)}, indent=2))


def cmd_resolve(a):
    rows = read_ledger()
    opens = [r for r in rows if r["status"] == "open"]
    resolved = 0
    for r in opens:
        try:
            # gamma /markets?slug= EXCLUDES closed markets unless closed=true (verified 2026-07-04);
            # resolve only acts on closed markets, so ask for exactly those.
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
        no_won = prices[1] == 1.0
        r["outcome"] = "no" if no_won else "yes"
        r["status"] = "resolved"
        r["resolved_date"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        r["realized_return"] = r["carry"] if no_won else -1.0
        resolved += 1
    write_ledger(rows)
    print(json.dumps({"newly_resolved": resolved,
                      "still_open": sum(1 for r in rows if r["status"] == "open")}, indent=2))


def cmd_report(a):
    rows = read_ledger()
    res = [r for r in rows if r["status"] == "resolved" and r["outcome"]]
    opn = [r for r in rows if r["status"] == "open"]
    print("NO-carry forward logger — report\n")
    print(f"  logged total: {len(rows)}  |  open (pending resolution): {len(opn)}  |  resolved: {len(res)}")
    if opn:
        soonest = min((S.parse_iso(r['end_date']) for r in opn if r.get('end_date')), default=None)
        if soonest:
            print(f"  soonest pending resolution: {soonest.date()}")
    if not res:
        print("\n  No resolved positions yet — calibration pending. Re-run `resolve` after markets close.")
        return

    wins = sum(1 for r in res if r["outcome"] == "no")
    mean_ret = sum(r["realized_return"] for r in res) / len(res)
    worst = min(r["realized_return"] for r in res)
    print(f"\n  RESOLVED P&L (equal-weight paper basket, ${a.stake:.0f}/position):")
    print(f"    win rate (resolved NO):  {wins/len(res)*100:.1f}%  ({wins}/{len(res)})")
    print(f"    mean realized return:    {mean_ret*100:+.2f}%   (carry on wins, -100% on losses)")
    print(f"    worst single position:   {worst*100:+.0f}%")
    print(f"    basket P&L on ${a.stake*len(res):.0f} deployed: ${mean_ret*a.stake*len(res):+.2f}")

    # Calibration = the favorite-longshot-bias readout: per NO-price bucket, did markets resolve NO
    # MORE often than their price implied? Edge exists iff realized NO-rate > implied price (+fees).
    print(f"\n  CALIBRATION (the edge test — realized NO-rate vs price implied):")
    print(f"    {'NO band':>11} {'n':>4} {'implied':>8} {'realized':>9} {'Wilson95↓':>10}  read")
    bands = [(0.80, 0.88), (0.88, 0.92), (0.92, 0.96), (0.96, 1.001)]
    for lo, hi in bands:
        b = [r for r in res if lo <= r["no_price"] < hi]
        if not b:
            continue
        n = len(b); k = sum(1 for r in b if r["outcome"] == "no")
        implied = sum(r["no_price"] for r in b) / n
        realized = k / n
        wl = wilson_lower(realized, n)
        read = "edge" if wl > implied else ("noisy+" if realized > implied else "no edge")
        print(f"    {lo:.2f}-{hi:.2f} {n:>4} {implied*100:>7.1f}% {realized*100:>8.1f}% {wl*100:>9.1f}%  {read}")
    # Liquidity split (2026-07-15): every loss so far sits below $10k liquidity — thin books are
    # where stale NO prices hide real risk. Show the filtered view alongside, never instead.
    hi_liq = [r for r in res if (r.get("liquidity") or 0) >= a.liq_floor]
    if hi_liq:
        n = len(hi_liq); k = sum(1 for r in hi_liq if r["outcome"] == "no")
        implied = sum(r["no_price"] for r in hi_liq) / n
        wl = wilson_lower(k / n, n)
        ret = sum(r["realized_return"] for r in hi_liq) / n
        print(f"\n  LIQUIDITY SPLIT (>= ${a.liq_floor:,.0f}): n={n}  NO-rate {k/n*100:.1f}%  "
              f"Wilson95↓ {wl*100:.1f}%  implied {implied*100:.1f}%  mean {ret*100:+.2f}%"
              f"  → {'edge' if wl > implied else 'noisy+' if k/n > implied else 'no edge'}")
        losers = [r for r in res if r["outcome"] != "no"]
        below = sum(1 for r in losers if (r.get("liquidity") or 0) < a.liq_floor)
        print(f"    losses below the floor: {below}/{len(losers)}")

    print(f"\n  Read: 'edge' = even the Wilson-95 lower bound of realized NO-rate beats the price paid.")
    print(f"        Need many resolved positions per band before trusting any row.")


def main() -> int:
    ap = argparse.ArgumentParser(description="NO-carry forward logger (paper). snapshot → resolve → report")
    sub = ap.add_subparsers(required=True)

    s = sub.add_parser("snapshot", help="log today's long-tail NO markets as open paper positions")
    s.add_argument("--min-no", type=float, default=0.85)
    s.add_argument("--max-no", type=float, default=0.97)
    s.add_argument("--min-liq", type=float, default=500.0)
    s.add_argument("--cross-c", type=float, default=1.0)
    s.set_defaults(fn=cmd_snapshot)

    rv = sub.add_parser("resolve", help="check open positions against gamma; record outcomes of closed ones")
    rv.set_defaults(fn=cmd_resolve)

    rp = sub.add_parser("report", help="realized carry P&L + calibration table")
    rp.add_argument("--stake", type=float, default=100.0)
    rp.add_argument("--liq-floor", type=float, default=10000.0)
    rp.set_defaults(fn=cmd_report)

    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
