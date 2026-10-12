#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Cross-sectional probe of the NO-carry hold-to-resolution lane (AKCodez playbook): scan ACTIVE Polymarket binary markets for long-tail names where NO is expensive (>= --min-no), and for each compute carry-if-win (1-p)/p, days-to-resolution (capital lockup), and BEST-CASE annualized return assuming you always win. The decisive question it answers WITHOUT needing resolution data: even if every NO paid off, is the annualized carry even worth the lockup? If not, tail risk only makes it worse — lane dead.
# @jarvis-why: A true NO-carry backtest needs (entry_price, realized_outcome) pairs, but Polymarket's public API purges price-history for RESOLVED tokens (verified 2026-05-31: prices-history works 12/12 on active, empty on resolved). The entry price and the outcome live in disjoint sets. So a clean historical backtest is blocked via public endpoints (would need the on-chain subgraph). This scan instead bounds the lane from the best case using only live data.
# @jarvis-warning: PAPER / SCREEN. Does NOT prove edge. The carry EDGE depends entirely on favorite-longshot bias (true NO-resolution rate > price p), which this CANNOT measure here (see data blocker above). It only computes the BEST-CASE (always-win) annualized carry and the breakeven miscalibration. A 'win' resolves NO and pays (1-p); a 'loss' resolves YES and is -100% of that position. Real EV = P(NO)*(1-p) - P(YES)*p, minus fees/spread. NO orders.
# @jarvis-verify: python3 ~/code/polymarket-bot/no_carry_scan.py --min-no 0.90

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
GAMMA = "https://gamma-api.polymarket.com/markets"
GAMMA_TIMEOUT = float(os.environ.get("POLYMARKET_GAMMA_TIMEOUT", "8"))


def get(url, params=None, t=GAMMA_TIMEOUT):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def parse_iso(s):
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(s)
    except Exception:
        return None


def fetch_active(min_liq=1000.0, max_rows=3000, extra=None):
    """Active markets, most liquid first, down to `min_liq`.

    2026-10-12 PAGINATION FIX (the 08-21 fix in no_carry_backfill missed this function). This asked
    for limit=500 and advanced `off += 500`, but gamma caps a page at 100 rows — so it read rows
    0-99, 500-599, … and returned 500 of ~2,000+ markets: every caller (no_carry_logger,
    calibration_logger, observer_scribe, strategy v2, paper_lab) saw ~1/5 of the universe.
    Offset paging can't simply be repaired either: gamma 422s past offset ~2,100, which in
    liquidity order is ~$47k — above the $10k floor NO-carry trades at. So page by KEYSET on
    liquidity: each request asks for rows at or below the last liquidity seen.
    """
    PAGE = 100
    out, seen = [], set()
    cursor, off = None, 0
    while len(out) < max_rows:
        params = {"active": "true", "closed": "false", "limit": str(PAGE), "offset": str(off),
                  "order": "liquidity", "ascending": "false", "liquidity_num_min": str(min_liq),
                  **(extra or {})}
        if cursor is not None:
            params["liquidity_num_max"] = repr(cursor)
        try:
            ms = get(GAMMA, params)
        except Exception as exc:
            print(f"  fetch_active stopped after {len(out)} rows: {type(exc).__name__}: {exc}", file=sys.stderr)
            break
        if not ms:
            break
        fresh = [m for m in ms if m.get("id") not in seen]
        for m in fresh:
            seen.add(m.get("id"))
        out += fresh
        last = float(ms[-1].get("liquidityNum") or 0.0)
        if len(ms) < PAGE:
            break
        if cursor is not None and last >= cursor:
            off += PAGE        # a full page of ties at one liquidity value — step past them
        else:
            cursor, off = last, 0
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="NO-carry lane cross-sectional probe (best-case bound)")
    ap.add_argument("--min-no", type=float, default=0.90, help="min NO price to count as long-tail (default 0.90)")
    ap.add_argument("--max-no", type=float, default=0.999, help="cap NO price (0.999+ = no carry left / untradeable)")
    ap.add_argument("--cross-c", type=float, default=1.0, help="cents crossed to buy NO (taker half-spread)")
    ap.add_argument("--min-liq", type=float, default=500.0, help="min liquidity to count as tradeable")
    ap.add_argument("--hurdle", type=float, default=15.0, help="annualized %% hurdle to call the best case 'attractive'")
    args = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    print("Scanning active markets (gamma)…", file=sys.stderr)
    ms = fetch_active()
    print(f"  {len(ms)} active markets fetched", file=sys.stderr)

    rows = []
    for m in ms:
        try:
            outs = [o.lower() for o in json.loads(m.get("outcomes"))]
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if outs != ["yes", "no"] or len(prices) != 2:
            continue
        no_p = prices[1]
        if not (args.min_no <= no_p <= args.max_no):
            continue
        liq = m.get("liquidityNum") or m.get("liquidity") or 0
        try:
            liq = float(liq)
        except Exception:
            liq = 0.0
        if liq < args.min_liq:
            continue
        end = parse_iso(m.get("endDate"))
        if not end:
            continue
        days = (end - now).total_seconds() / 86400.0
        if days <= 0:
            continue
        entry = min(no_p + args.cross_c / 100.0, 0.999)   # taker pays the cross
        carry = (1.0 - entry) / entry                     # return if it resolves NO (win)
        ann = (1.0 + carry) ** (365.0 / days) - 1.0       # BEST CASE: always win, annualized
        rows.append({"q": m.get("question", "")[:50], "no_p": no_p, "entry": entry, "carry": carry,
                     "days": days, "ann": ann, "liq": liq})

    print(f"\nNO-carry lane probe — ACTIVE long-tail (NO {args.min_no:.2f}–{args.max_no:.3f}), liq>=${args.min_liq:.0f}, +{args.cross_c}c cross")
    print(f"  ⚠ BEST-CASE BOUND ONLY: assumes every position WINS (resolves NO). Real EV needs the")
    print(f"     true NO-resolution rate, which the public API can't give for resolved markets.\n")
    if not rows:
        print("  no tradeable long-tail markets found in this band.")
        return 0

    rows.sort(key=lambda r: r["ann"], reverse=True)
    print(f"  {'NO':>5} {'entry':>6} {'carry%':>7} {'days':>6} {'best-ann%':>9}  market")
    print("  " + "-" * 78)
    for r in rows[:20]:
        print(f"  {r['no_p']*100:>4.1f}c {r['entry']*100:>5.1f}c {r['carry']*100:>6.2f}% {r['days']:>6.0f} "
              f"{r['ann']*100:>8.1f}%  {r['q']!r}")

    carries = [r["carry"] for r in rows]
    anns = [r["ann"] for r in rows]
    med_days = statistics.median(r["days"] for r in rows)
    print("  " + "-" * 78)
    print(f"  N long-tail markets:            {len(rows)}")
    print(f"  median carry-if-win:            {statistics.median(carries)*100:.2f}%  (you risk -100% to make this)")
    print(f"  median capital lockup:          {med_days:.0f} days")
    print(f"  median BEST-CASE annualized:    {statistics.median(anns)*100:.1f}%   (if you NEVER lose)")
    frac_clear = sum(1 for a in anns if a >= args.hurdle / 100.0) / len(anns)
    print(f"  fraction clearing {args.hurdle:.0f}% hurdle:    {frac_clear*100:.0f}%   (best case, pre-tail-loss)")

    # One tail loss wipes out ~ (loss / carry) wins. Show the break-even resolution rate per position.
    med_carry = statistics.median(carries)
    wins_per_loss = (1.0 / med_carry) if med_carry > 0 else float("inf")
    print(f"\n  Tail math: at the median carry, ONE loss (-100%) erases ~{wins_per_loss:.0f} wins.")
    print(f"  Break-even NO-resolution rate ≈ entry price itself (calibrated market = zero edge).")
    print(f"  So the lane only pays if favorite-longshot bias makes the TRUE NO-rate exceed the price")
    print(f"  by more than fees — UNMEASURABLE here without (entry,outcome) pairs from the subgraph.")

    verdict = ("BEST-CASE ANNUALIZED IS ATTRACTIVE — worth building the subgraph backtest to test the real edge"
               if statistics.median(anns) >= args.hurdle / 100.0 else
               f"BEST-CASE ANNUALIZED BELOW {args.hurdle:.0f}% HURDLE — even if you NEVER lose, the lockup makes this weak; tail risk only worsens it")
    print(f"\n  → {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
