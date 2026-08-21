#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Backtest the paper_strategy_v2 entry-rule grid on RESOLVED brier_ledger forecasts.
#   For each candidate rule set, simulate betting the OBSERVER side at the crowd price (+slippage),
#   settle at the recorded outcome, and report n / win rate / Wilson95 / markout per $ / max drawdown /
#   Brier vs crowd — plus the SAME stats for the complement set (what the rule REJECTED), so "avoiding
#   a trade was correct" is measured, not asserted. Grid is fixed and small; multiplicity is reported.
# @jarvis-why: forecast_selective.py finds WHERE a source beats the crowd on Brier; this converts the
#   surviving slices into money terms (a Brier edge can still lose after spread+slippage) and picks the
#   v2 gate honestly. Re-run as brier_ledger grows to confirm the rule out-of-sample.
# @jarvis-warning: PAPER / READ-ONLY / IN-SAMPLE. Reads brier_ledger.jsonl + gamma meta cache; never
#   mutates anything. Every number here is in-sample rule selection — the deflated Wilson bound and the
#   forward paper_strategy_v2 ledger are what decide EDGE, not this table.
# @jarvis-verify: python3 ~/code/polymarket-bot/strategy_v2_backtest.py

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import harvest_quality as HQ
from crypto_taker_sim import wilson_lower

try:
    import trials
except Exception:
    trials = None

BOT = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT / "brier_ledger.jsonl"
SLIP_C = 1.0          # cents crossed on entry (mirror smart_money_sim)
STAKE = 25.0          # $ per position (equal-weight)
SOURCE = "observer"   # the only source with a live Brier lead


def _ts(s):
    try:
        return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def tainted(r) -> str | None:
    """Timestamp-integrity check (2026-07-04): forecasts logged after the market ended, or hours
    after the crowd price they're graded against, are lookahead — a backtest 'entry' at that crowd
    price is fantasy. Both classes inflated the original 2026-07-04 grid (12 post-res + 81 stale-gap
    observer rows; clean-only rows flip the overall verdict to 'crowd wins')."""
    if r.get("quarantined"):
        return "quarantined"
    ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
    if ft and et and ft > et:
        return "post_resolution"
    if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
        return "stale_crowd_gap"
    return None


def load() -> list[dict]:
    rows = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("forecast_source") == SOURCE
            and r.get("outcome") in (0, 1)
            and r.get("forecast_prob") is not None and r.get("market_prob") is not None]
    taint = {}
    kept = []
    for r in rows:
        t = tainted(r)
        if t:
            taint[t] = taint.get(t, 0) + 1
        else:
            kept.append(r)
    if taint:
        print("  ⚠ excluded (timestamp integrity): " + ", ".join(f"{k}={v}" for k, v in sorted(taint.items()))
              + f"  → clean n={len(kept)}")
    rows = kept
    slugs = sorted({r.get("slug") for r in rows if r.get("slug")})
    cache = HQ.fetch_market_meta(slugs=slugs)
    out = []
    for r in rows:
        m = cache.get(f"slug:{r.get('slug')}", {})
        r = dict(r)
        r["category"] = HQ.category_of(r.get("question"), m.get("category"))
        h = HQ.horizon_days(r.get("captured_at"), r.get("end_date") or m.get("end_date"))
        r["horizon_days"] = h
        r["div"] = r["forecast_prob"] - r["market_prob"]
        out.append(r)
    return out


def settle(r) -> dict | None:
    """Simulate one paper bet on the OBSERVER side at crowd price + slippage. None = unfillable."""
    side_yes = r["div"] > 0
    entry = (r["market_prob"] if side_yes else 1 - r["market_prob"]) + SLIP_C / 100.0
    if not (0.03 <= entry <= 0.97):          # dead-leg guard, same as live module
        return None
    won = (r["outcome"] == 1) == side_yes
    ret = (1.0 / entry - 1.0) if won else -1.0
    return {"side": "YES" if side_yes else "NO", "entry": entry, "won": won, "ret": ret,
            "end": r.get("end_date") or "", "slug": r.get("slug")}


def stats(bets) -> dict:
    if not bets:
        return {"n": 0}
    n = len(bets)
    wins = sum(1 for b in bets if b["won"])
    mean = sum(b["ret"] for b in bets) / n
    # equity curve in resolution order → max drawdown
    eq, peak, dd = 0.0, 0.0, 0.0
    for b in sorted(bets, key=lambda b: b["end"]):
        eq += b["ret"] * STAKE
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"n": n, "win": wins / n, "wilson": wilson_lower(wins / n, n),
            "markout": mean, "pnl": mean * STAKE * n, "maxdd": dd}


def brier_pair(rows) -> tuple[float, float]:
    fb = sum((r["forecast_prob"] - r["outcome"]) ** 2 for r in rows) / len(rows)
    cb = sum((r["market_prob"] - r["outcome"]) ** 2 for r in rows) / len(rows)
    return fb, cb


RULES = [
    ("A0 all observer",              lambda r: True),
    ("A1 |div|>=0.15",               lambda r: abs(r["div"]) >= 0.15),
    ("A2 |div|>=0.30",               lambda r: abs(r["div"]) >= 0.30),
    ("A3 |div|>=0.45",               lambda r: abs(r["div"]) >= 0.45),
    ("B2 A2 + mkt 10-90%",           lambda r: abs(r["div"]) >= 0.30 and 0.10 <= r["market_prob"] <= 0.90),
    ("C2 B2 + horizon<=7d",          lambda r: abs(r["div"]) >= 0.30 and 0.10 <= r["market_prob"] <= 0.90
                                               and r["horizon_days"] is not None and r["horizon_days"] <= 7),
    ("C3 =C2 but |div|>=0.45",       lambda r: abs(r["div"]) >= 0.45 and 0.10 <= r["market_prob"] <= 0.90
                                               and r["horizon_days"] is not None and r["horizon_days"] <= 7),
    ("D2 C2 + sports only",          lambda r: abs(r["div"]) >= 0.30 and 0.10 <= r["market_prob"] <= 0.90
                                               and r["horizon_days"] is not None and r["horizon_days"] <= 7
                                               and r["category"] == "sports"),
    ("E2 C2 + not crypto (v2 gate)", lambda r: abs(r["div"]) >= 0.30 and 0.10 <= r["market_prob"] <= 0.90
                                               and r["horizon_days"] is not None and r["horizon_days"] <= 7
                                               and r["category"] != "crypto"),
]


def fmt(name, st, fb=None, cb=None):
    if st["n"] == 0:
        return f"  {name:<32} n=0"
    line = (f"  {name:<32} n={st['n']:<4} win {st['win']*100:5.1f}%  W95↓ {st['wilson']*100:5.1f}%  "
            f"markout {st['markout']*100:+6.1f}%/$  P&L(${STAKE:.0f}ea) ${st['pnl']:+8.2f}  maxDD ${st['maxdd']:.0f}")
    if fb is not None:
        line += f"  Brier {fb:.3f} vs crowd {cb:.3f}"
    return line


def main() -> int:
    rows = load()
    print(f"strategy_v2 rule-grid backtest — {dt.date.today()}  (source={SOURCE}, resolved n={len(rows)}, "
          f"entry=crowd price +{SLIP_C:.0f}c, ${STAKE:.0f}/position)")
    print("  *** IN-SAMPLE rule selection on paper data. Multiplicity: full grid reported, nothing hidden. ***\n")

    for name, gate in RULES:
        acc = [r for r in rows if gate(r)]
        rej = [r for r in rows if not gate(r)]
        bets = [b for b in (settle(r) for r in acc) if b]
        st = stats(bets)
        if acc:
            fb, cb = brier_pair(acc)
            print(fmt(name, st, fb, cb))
        else:
            print(fmt(name, st))
        if rej:
            rej_bets = [b for b in (settle(r) for r in rej) if b]
            rst = stats(rej_bets)
            if rst["n"]:
                print(f"  {'   └ rejected complement':<32} n={rst['n']:<4} win {rst['win']*100:5.1f}%  "
                      f"markout {rst['markout']*100:+6.1f}%/$  P&L ${rst['pnl']:+8.2f}")
        print()

    # direction asymmetry on the primary gate (E2)
    gate = RULES[-1][1]
    bets = [b for b in (settle(r) for r in rows if gate(r)) if b]
    for side in ("YES", "NO"):
        st = stats([b for b in bets if b["side"] == side])
        print(fmt(f"E2 {side}-side only", st))

    # OBSERVER reliability table (forecast_prob bucket -> realized YES rate)
    print("\n  OBSERVER calibration (all resolved rows):")
    print(f"    {'forecast band':>13} {'n':>4} {'mean fcst':>9} {'realized':>9} {'Wilson95↓':>10}")
    for lo in range(0, 100, 20):
        b = [r for r in rows if lo / 100 <= r["forecast_prob"] < (lo + 20) / 100 or (lo == 80 and r["forecast_prob"] == 1.0)]
        if not b:
            continue
        k = sum(r["outcome"] for r in b)
        mean_f = sum(r["forecast_prob"] for r in b) / len(b)
        print(f"    {lo:>3}-{lo+20:>3}%     {len(b):>4} {mean_f*100:>8.1f}% {k/len(b)*100:>8.1f}% "
              f"{wilson_lower(k/len(b), len(b))*100:>9.1f}%")

    # deflated read on the chosen gate
    if trials is not None:
        st = stats(bets)
        if st["n"]:
            N = max(trials.family_N("strategy_v2", "e2_gate") or 1, len(RULES))
            wl = trials.wilson_lower_deflated(st["win"], st["n"], N)
            print(f"\n  E2 deflated read: win {st['win']*100:.1f}% (n={st['n']}), "
                  f"Bonferroni-deflated Wilson↓ for N={N} rule variants = {wl*100:.1f}%")
            print("  (forward paper ledger — not this backtest — is what flips the verdict)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
