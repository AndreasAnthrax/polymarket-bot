#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Surface the biggest LIVE forecast-vs-market divergences among still-open
#   forecasts in brier_ledger.jsonl — but ONLY for forecast sources the Brier hasn't proven WORSE
#   than the crowd (a source demonstrably behind the crowd gets suppressed, not amplified). QUIET
#   unless something qualifies. This is the "act" surface of the directional lane: a watch signal,
#   never a trade. The real proof stays brier_loop.py `score` (trials-deflated).
# @jarvis-warning: READ-ONLY. Reads brier_ledger.jsonl + live gamma prices. Writes only
#   forecast_divergence.txt. No trades. A divergence is a HYPOTHESIS to watch, not an edge — the
#   forecaster could simply be wrong (esp. on breaking-news markets). Labelled accordingly.
# @jarvis-verify: python3 ~/code/polymarket-bot/forecast_divergence.py && cat ~/code/polymarket-bot/forecast_divergence.txt
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import brier_loop as B   # reuse get(), GAMMA, parse_json_field

BOT = Path(os.environ.get("POLYMARKET_BOT_DIR", Path.home() / "code" / "polymarket-bot"))
LEDGER = Path(B.LEDGER)
OUT = BOT / "forecast_divergence.txt"

DIV_THRESHOLD = 0.12    # |forecast - live market| to flag
MIN_N_TO_JUDGE = 12     # below this a source is "unproven" (allowed, but labelled)
MAX_AGE_DAYS = 21       # only consider forecasts logged in this window
MAX_FETCH = 40          # cap live gamma lookups


def _rows():
    if not LEDGER.exists():
        return []
    return [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]


def source_status(rows) -> dict:
    """Per source: 'qualified'/'unproven'/'suppressed' from resolved-row Brier vs the crowd."""
    resolved = [r for r in rows if r.get("outcome") in (0, 1) and r.get("forecast_prob") is not None]
    out = {}
    by_src = {}
    for r in resolved:
        by_src.setdefault(r.get("forecast_source") or "?", []).append(r)
    for src, g in by_src.items():
        n = len(g)
        bf = sum((r["forecast_prob"] - r["outcome"]) ** 2 for r in g) / n
        bc = sum((r["market_prob"] - r["outcome"]) ** 2 for r in g) / n
        if n < MIN_N_TO_JUDGE:
            out[src] = ("unproven", n, bf, bc)
        elif bf <= bc:
            out[src] = ("qualified", n, bf, bc)
        else:
            out[src] = ("suppressed", n, bf, bc)
    return out


def main() -> int:
    rows = _rows()
    if not rows:
        OUT.write_text("🔮 Forecast divergence: no ledger yet.\n")
        print("no ledger"); return 0

    status = source_status(rows)
    now = dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(days=MAX_AGE_DAYS)

    # open forecasts (unresolved) from non-suppressed sources, most recent first
    cands = []
    for r in rows:
        if r.get("outcome") is not None or r.get("forecast_prob") is None:
            continue
        src = r.get("forecast_source") or "?"
        st = status.get(src, ("unproven", 0, None, None))[0]
        if st == "suppressed":
            continue
        try:
            when = dt.datetime.fromisoformat((r.get("forecasted_at") or r.get("captured_at") or "").replace("Z", "+00:00"))
            if when < cutoff:
                continue
        except Exception:
            pass
        cands.append(r)
    cands = cands[-MAX_FETCH:]

    flagged = []
    for r in cands:
        try:
            g = B.get(B.GAMMA, {"slug": r["slug"]})
        except Exception:
            continue
        m = g[0] if isinstance(g, list) and g else None
        if not m or m.get("closed"):
            continue
        op = B.parse_json_field(m.get("outcomePrices")) or []
        try:
            live = float(op[0]) if op else None
        except Exception:
            live = None
        if live is None:
            continue
        fp = r["forecast_prob"]
        div = fp - live
        if abs(div) >= DIV_THRESHOLD:
            flagged.append({"q": m.get("question") or r.get("question") or r["slug"],
                            "live": live, "fp": fp, "div": div,
                            "src": r.get("forecast_source") or "?",
                            "status": status.get(r.get("forecast_source") or "?", ("unproven",))[0],
                            "end": (m.get("endDate") or "")[:10]})

    flagged.sort(key=lambda x: -abs(x["div"]))

    today = now.date().isoformat()
    if not flagged:
        out = [f"🔮 **Forecast divergence — {today}**",
               "_QUIET: no live forecast-vs-market gaps ≥"
               f"{int(DIV_THRESHOLD*100)}pt from non-suppressed sources._"]
        # show what was suppressed for transparency
        sup = [s for s, v in status.items() if v[0] == "suppressed"]
        if sup:
            out.append("_(suppressed — proven behind the crowd: " + ", ".join(sup) + ")_")
        OUT.write_text("\n".join(out) + "\n")
        print("\n".join(out))
        return 0

    out = [f"🔮 **Forecast divergence — {today}**  ({len(flagged)} flagged)",
           "_Watch signals, NOT trades. The forecaster may simply be wrong; proof is brier_loop score._", ""]
    for x in flagged[:12]:
        tag = "🟢 not-yet-disproven" if x["status"] == "qualified" else "⚪ unproven source"
        out.append(f"**{x['q'][:66]}**")
        out.append(f"   market {x['live']*100:.0f}% vs forecast {x['fp']*100:.0f}%  (Δ{x['div']*100:+.0f}pt, "
                   f"{x['src']}, {tag}, ends {x['end']})")
    OUT.write_text("\n".join(out) + "\n")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
