#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: One-glance "are we winning?" scorecard for the Polymarket desk. Aggregates the
#   paper book (paper_state.json), the forecast Brier vs the crowd (brier_ledger.jsonl), and every
#   lane's latest EDGE/NO_EDGE verdict (trials.db), into scoreboard.txt (Discord) + scoreboard.jsonl
#   (history). The daily arbiter: if nothing shows a real edge, it says so plainly.
# @jarvis-warning: READ-ONLY. Reads paper_state.json, brier_ledger.jsonl, trials.db (read-only conn).
#   Writes only its own scoreboard.{txt,jsonl}. No trades, never mutates bot state. Brier is computed
#   from resolved rows only; "edge" here is descriptive, gated for real by trials.py elsewhere.
# @jarvis-verify: python3 ~/code/polymarket-bot/scoreboard.py && cat ~/code/polymarket-bot/scoreboard.txt
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
from pathlib import Path

BOT = Path(os.environ.get("POLYMARKET_BOT_DIR", Path.home() / "code" / "polymarket-bot"))
LEDGER = BOT / "brier_ledger.jsonl"
STATE = BOT / "paper_state.json"
TRIALS_DB = BOT / "trials.db"
OUT_TXT = BOT / "scoreboard.txt"
OUT_JSONL = BOT / "scoreboard.jsonl"
TODAY = dt.date.today().isoformat()


def _load_json(p: Path):
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def paper_line(state: dict) -> tuple[str, dict]:
    if not state:
        return "💰 **Paper book:** no state file", {}
    sb = state.get("starting_bankroll") or 0
    bk = state.get("bankroll") or 0
    pnl = state.get("cumulative_pnl") or 0
    pct = (bk / sb - 1) * 100 if sb else 0
    w, l = state.get("wins", 0), state.get("losses", 0)
    end = state.get("end_date")
    closed = ""
    try:
        if end and dt.date.fromisoformat(end) < dt.date.today():
            closed = " · window CLOSED"
        elif state.get("frozen"):
            closed = " · FROZEN"
    except Exception:
        pass
    win_rate = f"{w}/{w + l}" if (w + l) else "0/0"
    line = (f"💰 **Paper book:** ${bk:,.2f}  (P&L ${pnl:+,.2f}, {pct:+.2f}%)  ·  "
            f"settled {win_rate} wins  ·  {state.get('start_date')}→{end}{closed}")
    return line, {"bankroll": bk, "cum_pnl": pnl, "pct": round(pct, 2), "wins": w, "losses": l}


def _brier(rows, prob_key):
    pts = [(r.get(prob_key), r.get("outcome")) for r in rows
           if r.get(prob_key) is not None and r.get("outcome") in (0, 1)]
    if not pts:
        return None, 0
    s = sum((p - o) ** 2 for p, o in pts)
    return s / len(pts), len(pts)


def _ts(s):
    try:
        return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def _tainted(r):
    """Timestamp-integrity guard (2026-07-04): 'forecasts' logged after market end (post_resolution)
    or hours after the crowd price they're compared to (stale_crowd_gap) are lookahead, not skill.
    They inflated the observer verdict; clean-only rows flipped it to 'crowd wins'."""
    if r.get("quarantined"):
        return "quarantined"
    ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
    if ft and et and ft > et:
        return "post_resolution"
    if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
        return "stale_crowd_gap"
    return None


def forecast_lines(ledger_rows) -> tuple[list[str], dict]:
    if not ledger_rows:
        return ["🔮 **Forecasts:** no ledger yet"], {}
    resolved = [r for r in ledger_rows if r.get("outcome") in (0, 1)]
    crowd_b, crowd_n = _brier(resolved, "market_prob")
    lines = [f"🔮 **Forecasts:** {len(ledger_rows)} logged, {len(resolved)} resolved"
             + (f"  ·  crowd Brier **{crowd_b:.3f}** (n={crowd_n})" if crowd_b is not None else "")]
    meta = {"logged": len(ledger_rows), "resolved": len(resolved),
            "crowd_brier": round(crowd_b, 4) if crowd_b is not None else None, "sources": {}}
    # per-source: compare forecast Brier vs crowd Brier on the SAME resolved rows the source covers.
    # Timestamp-tainted rows are excluded (counted below) — see _tainted().
    n_taint = sum(1 for r in resolved if r.get("forecast_prob") is not None and _tainted(r))
    if n_taint:
        lines.append(f"   ⚠ {n_taint} timestamp-tainted forecast row(s) excluded (lookahead guard 2026-07-04)")
    sources = sorted({r.get("forecast_source") for r in resolved if r.get("forecast_source")})
    for src in sources:
        srows = [r for r in resolved if r.get("forecast_source") == src and r.get("forecast_prob") is not None
                 and not _tainted(r)]
        fb, n = _brier(srows, "forecast_prob")
        cb, _ = _brier(srows, "market_prob")
        if fb is None or n == 0:
            continue
        verdict = "🟢 beating crowd" if (cb is not None and fb < cb) else "🔴 behind crowd"
        tail = f" vs crowd {cb:.3f}" if cb is not None else ""
        lines.append(f"   • {src}: Brier {fb:.3f}{tail} (n={n}) — {verdict}")
        meta["sources"][src] = {"brier": round(fb, 4), "crowd": round(cb, 4) if cb is not None else None, "n": n}
    if not sources:
        lines.append("   • no source forecasts resolved yet — crowd baseline only")
    return lines, meta


def lane_verdicts() -> tuple[list[str], dict]:
    if not TRIALS_DB.exists():
        return ["🧪 **Lane verdicts:** no trials.db yet"], {}
    try:
        con = sqlite3.connect(f"file:{TRIALS_DB}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT lane, test_id, verdict, n, stat, ts FROM trials t "
            "WHERE ts=(SELECT MAX(ts) FROM trials WHERE lane=t.lane AND test_id=t.test_id) "
            "GROUP BY lane, test_id ORDER BY lane"
        ).fetchall()
        con.close()
    except Exception as e:
        return [f"🧪 **Lane verdicts:** (trials read error: {e})"], {}
    if not rows:
        return ["🧪 **Lane verdicts:** none recorded"], {}
    # collapse to one verdict per lane (worst/most-recent), prefer an EDGE flag if any
    by_lane: dict[str, str] = {}
    for lane, test_id, verdict, n, stat, ts in rows:
        v = (verdict or "?").upper()
        cur = by_lane.get(lane)
        if cur is None or v == "EDGE":
            by_lane[lane] = v
    icon = {"EDGE": "🟡", "NO_EDGE": "🟢", "DEAD": "⚫", "MARGINAL": "🟠"}
    lines = ["🧪 **Lane verdicts** (trials-graded):"]
    for lane in sorted(by_lane):
        v = by_lane[lane]
        lines.append(f"   {icon.get(v, '•')} {lane}: {v}")
    return lines, by_lane


def main() -> int:
    state = _load_json(STATE)
    ledger = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()] if LEDGER.exists() else []

    pline, pmeta = paper_line(state)
    flines, fmeta = forecast_lines(ledger)
    vlines, vmeta = lane_verdicts()

    # Honesty: a real edge requires a trials.py EDGE verdict, NOT just a raw Brier beat. A
    # descriptive lead on small n that the deflated gate hasn't passed is NOT an edge to act on.
    proven_edge = any(v == "EDGE" for v in vmeta.values())
    leads = [src for src, s in fmeta.get("sources", {}).items()
             if s.get("crowd") is not None and s["brier"] < s["crowd"]]
    edge = proven_edge
    if proven_edge:
        bottom = "🟡 a lane passed the trials gate — investigate (still paper)"
    elif leads:
        bottom = (f"🟢 nothing PROVEN yet — {', '.join(leads)} lead(s) the crowd descriptively, "
                  f"but the trials/Brier gate hasn't passed (small n)")
    else:
        bottom = "🟢 nothing beats the baseline yet — observe-only, no edge to act on"

    out = [f"🏆 **Polymarket Scoreboard — {TODAY}**",
           "_Are we winning? Paper only — no live trades._", "",
           pline, ""] + flines + [""] + vlines + ["", f"**Bottom line:** {bottom}."]
    OUT_TXT.write_text("\n".join(out) + "\n")

    row = {"date": TODAY, **pmeta, "forecasts": fmeta, "lanes": vmeta, "edge_flag": edge}
    with OUT_JSONL.open("a") as f:
        f.write(json.dumps(row) + "\n")

    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
