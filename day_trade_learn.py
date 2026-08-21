#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily "what did we learn" rollup for the day-trading lab. Reads
#   day_trade_daily.jsonl + day_trade_ledger.jsonl and reports the session against recent
#   ones, the stop:target mix, and the cost-drag invariant per book.
# @jarvis-warning: DESCRIPTIVE ONLY. Nothing here declares an edge — trials.py is the only
#   thing allowed to do that. Slices over a few hundred trades are noise-mining by
#   construction, so per-symbol/per-hour cuts are shown with an explicit n and never ranked
#   into a recommendation.
# @jarvis-verify: python3 ~/code/polymarket-bot/day_trade_learn.py && cat ~/code/polymarket-bot/day_learn_brief.txt

from __future__ import annotations

import datetime as dt
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from paper_lab import atomic_write, fnum, read_json, read_jsonl

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
DAILY = BOT / "day_trade_daily.jsonl"
LEDGER = BOT / "day_trade_ledger.jsonl"
SUMMARY = BOT / "day_trade_summary.json"
CONFIG = BOT / "day_trade_config.json"
OUT = BOT / "day_learn_brief.txt"

# A stop must be wide relative to round-trip cost or the cost IS the trade. Derived, not
# fitted: costs/1R = 2*bps / stop_width_pct, with position size cancelling out.
TARGET_DRAG = 0.10


def structural_findings(cfg: dict[str, Any], books: list[dict[str, Any]]) -> list[str]:
    """Invariants that hold regardless of sample size — the only things here safe to act on."""
    bps = fnum((cfg.get("costs") or {}).get("slippage_bps"), 2.0)
    rt = 2 * bps / 10000.0
    floor = fnum((cfg.get("risk") or {}).get("min_stop_pct"), 0.0)
    out = [
        f"cost model: {bps:.1f} bps/side → {rt*100:.3f}% round-trip",
        f"cost drag on 1R = round-trip / stop-width — independent of position size",
        f"stop floor configured at {floor*100:.2f}% of price "
        f"(→ {rt/floor*100:.0f}% drag)" if floor > 0 else "no stop floor configured",
    ]
    for b in books:
        m = b.get("metrics") or {}
        d, w = m.get("cost_drag"), m.get("stop_width_pct")
        if d is None:
            continue
        verdict = "ok" if d <= TARGET_DRAG * 1.5 else "TOO TIGHT"
        out.append(f"  {b['label']:<26} stop {w*100:.3f}% → {d*100:.0f}% of 1R  [{verdict}]")
    return out


def main() -> int:
    cfg = read_json(CONFIG, {}) or {}
    summary = read_json(SUMMARY, {}) or {}
    books = summary.get("books") or []
    sessions = sorted(read_jsonl(DAILY), key=lambda r: str(r.get("session")))
    trades = read_jsonl(LEDGER)

    L: list[str] = []
    today = sessions[-1] if sessions else None
    head = today.get("session") if today else "n/a"
    L.append(f"📈 DAY-TRADE LEARNING — session {head}")
    L.append("")

    if today:
        net, n = fnum(today.get("realized_pnl"), 0.0), int(today.get("trades") or 0)
        wins = int(today.get("wins") or 0)
        L.append(f"── SESSION ──")
        L.append(f"   net ${net:+,.2f} on {n} trades "
                 f"({wins}/{n} wins)  gross ${fnum(today.get('gross_pnl'),0.0):+,.2f} "
                 f"− costs ${fnum(today.get('costs'),0.0):,.2f}")
        if today.get("by_exit"):
            ex = today["by_exit"]
            st, tg = ex.get("stop", 0), ex.get("target", 0)
            ratio = f"{st/tg:.2f}:1" if tg else "∞"
            L.append(f"   exits: {dict(sorted(ex.items()))}  stop:target = {ratio}")
        for bid, b in sorted((today.get("by_book") or {}).items()):
            L.append(f"     {bid:<18} n={b['n']:<3} net=${b['net']:+7.2f} "
                     f"(gross ${b['gross']:+.2f} − costs ${b['costs']:.2f})")
        L.append("")

    if len(sessions) > 1:
        L.append(f"── LAST {min(len(sessions), 10)} SESSIONS ──")
        for s in sessions[-10:]:
            L.append(f"   {s.get('session')}  {int(s.get('trades') or 0):>4} trades  "
                     f"${fnum(s.get('realized_pnl'),0.0):+8.2f}")
        cum = sum(fnum(s.get("realized_pnl"), 0.0) for s in sessions)
        losing = sum(1 for s in sessions if fnum(s.get("realized_pnl"), 0.0) < 0)
        L.append(f"   cumulative ${cum:+,.2f} over {len(sessions)} sessions "
                 f"({losing} losing)")
        L.append("")

    L.append("── STRUCTURAL (holds regardless of sample size) ──")
    for line in structural_findings(cfg, books):
        L.append(f"   {line}")
    L.append("")

    if trades:
        ex = Counter(t.get("exit_reason") for t in trades)
        by_sym: dict[str, list[float]] = defaultdict(list)
        for t in trades:
            by_sym[t.get("symbol", "?")].append(fnum(t.get("realized_pnl"), 0.0))
        L.append(f"── ALL-TIME DESCRIPTIVE (n={len(trades)}; slices are NOT evidence) ──")
        L.append(f"   exits: {dict(ex.most_common())}")
        worst = sorted(by_sym.items(), key=lambda kv: sum(kv[1]))[:3]
        L.append("   weakest symbols: " + ", ".join(
            f"{s} ${sum(v):+.2f}/n={len(v)}" for s, v in worst))
        L.append("   (per-symbol and per-hour cuts are shown for orientation only — at this")
        L.append("    n they are noise, and ranking them is the multiple-comparisons trap)")
        L.append("")

    blocked = [b["label"] for b in books if b.get("cost_blocked")]
    L.append(f"[DAYLEARN] session={head} sessions={len(sessions)} trades={len(trades)} "
             f"session_pnl={fnum((today or {}).get('realized_pnl'), 0.0):+.2f} "
             f"cost_blocked={len(blocked)}")

    text = "\n".join(L)
    atomic_write(OUT, text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
