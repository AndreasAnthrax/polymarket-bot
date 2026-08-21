#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: SELECTIVE-BETTING analysis of the forecasting lanes. Compares every forecast source
#   (observer, weather, polyllm, qwen, ensemble) against the crowd on resolved markets, segmented by
#   category / odds bucket / resolution horizon / liquidity, to find WHERE a source actually beats the
#   crowd and where it loses badly — then derives, per source, the |forecast−market| divergence threshold
#   that maximizes the edge of a SMALLER, higher-confidence pick set (fewer bets, better Brier), instead
#   of optimizing overall accuracy.
# @jarvis-why: observer beats the crowd overall (Brier 0.278 vs 0.312) but the trials gate says NO_EDGE;
#   polyllm (0.416 vs 0.227) and weather (0.112 vs 0.074) lose. Overall accuracy hides WHERE the edge is.
#   A real desk bets selectively — only the slices/divergences where a source has a proven advantage.
# @jarvis-warning: PAPER / READ-ONLY. Reads brier_ledger.jsonl; enriches via gamma (read-only, cached by
#   harvest_quality). Reuses scoreboard._brier + trials deflated Wilson. Never mutates the ledger.
# @jarvis-verify: python3 ~/code/polymarket-bot/forecast_selective.py

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import scoreboard as SB          # reuse SB._brier(rows, prob_key)
import harvest_quality as HQ

try:
    import trials
except Exception:
    trials = None

BOT = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT / "brier_ledger.jsonl"
MIN_SLICE_N = 8                   # don't grade a slice with fewer resolved markets than this


def _ts(s):
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def _tainted(r):
    """Timestamp-integrity guard (2026-07-04): exclude 'forecasts' logged after market end or hours
    after the crowd snapshot they're graded against (lookahead — inflated the observer slices)."""
    if r.get("quarantined"):
        return "quarantined"
    ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
    if ft and et and ft > et:
        return "post_resolution"
    if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
        return "stale_crowd_gap"
    return None


def load_resolved() -> list[dict]:
    rows = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("outcome") in (0, 1)
            and r.get("forecast_prob") is not None and r.get("forecast_source")]
    taint = sum(1 for r in rows if _tainted(r))
    if taint:
        print(f"_(timestamp-integrity guard: {taint} lookahead row(s) excluded)_\n")
    return [r for r in rows if not _tainted(r)]


def enrich(rows) -> list[dict]:
    slugs = sorted({r.get("slug") for r in rows if r.get("slug")})
    cache = HQ.fetch_market_meta(slugs=slugs)
    out = []
    for r in rows:
        m = cache.get(f"slug:{r.get('slug')}", {})
        r = dict(r)
        r["category"] = HQ.category_of(r.get("question"), m.get("category"))
        r["odds_bucket"] = HQ.odds_bucket(r.get("market_prob"))
        h = HQ.horizon_days(r.get("captured_at"), r.get("end_date") or m.get("end_date"))
        r["horizon_band"] = HQ.horizon_band(h)
        r["liquidity_band"] = HQ.liquidity_band(m.get("liquidity"))
        out.append(r)
    return out


def _paired(rows) -> tuple[int, int]:
    """(forecast-closer count, decided n) — forecast beats crowd on a market iff its squared error is lower."""
    wins = n = 0
    for r in rows:
        fp, mp, o = r.get("forecast_prob"), r.get("market_prob"), r.get("outcome")
        if fp is None or mp is None or o not in (0, 1):
            continue
        n += 1
        if (fp - o) ** 2 < (mp - o) ** 2:
            wins += 1
    return wins, n


def source_overall(rows) -> list[dict]:
    out = []
    for src in sorted({r["forecast_source"] for r in rows}):
        s = [r for r in rows if r["forecast_source"] == src]
        fb, n = SB._brier(s, "forecast_prob")
        cb, _ = SB._brier(s, "market_prob")
        wins, nb = _paired(s)
        if not n:
            continue
        dlo = 0.0
        if trials and nb:
            try:
                N = trials.family_N("brier_selective", f"src={src}")
                dlo = trials.wilson_lower_deflated(wins / nb, nb, N)
            except Exception:
                dlo = 0.0
        beats = cb is not None and fb < cb
        out.append({"source": src, "n": n, "forecast_brier": fb, "crowd_brier": cb,
                    "paired_win": wins / nb if nb else 0.0, "deflated_lo": dlo,
                    "beats": beats, "edge": beats and dlo > 0.55})
    return sorted(out, key=lambda r: (r["forecast_brier"] - (r["crowd_brier"] or 0)))


def segmented(rows, dim) -> list[dict]:
    out = []
    by = defaultdict(list)
    for r in rows:
        by[(r["forecast_source"], r.get(dim, "n/a"))].append(r)
    for (src, seg), s in by.items():
        fb, n = SB._brier(s, "forecast_prob")
        cb, _ = SB._brier(s, "market_prob")
        if not n or n < MIN_SLICE_N:
            continue
        out.append({"source": src, "seg": seg, "n": n, "forecast_brier": fb, "crowd_brier": cb,
                    "delta": (fb - cb) if cb is not None else None})
    return sorted(out, key=lambda r: (r["source"], r["delta"] if r["delta"] is not None else 0))


def selective(rows, src) -> dict:
    """For one source, find the |forecast−market| divergence threshold that maximizes the source's edge
    (crowd_brier − forecast_brier) on the high-confidence subset while keeping n meaningful."""
    s = [r for r in rows if r["forecast_source"] == src]
    best = {"threshold": 0.0, "n": len(s), "forecast_brier": None, "crowd_brier": None, "edge": None}
    for thr in [round(x * 0.05, 2) for x in range(0, 11)]:  # 0.00 .. 0.50
        sub = [r for r in s if abs((r.get("forecast_prob") or 0) - (r.get("market_prob") or 0)) >= thr]
        if len(sub) < MIN_SLICE_N:
            break
        fb, n = SB._brier(sub, "forecast_prob")
        cb, _ = SB._brier(sub, "market_prob")
        if fb is None or cb is None:
            continue
        edge = cb - fb  # positive = forecast beats crowd on this confident subset
        if best["edge"] is None or edge > best["edge"]:
            best = {"threshold": thr, "n": n, "forecast_brier": fb, "crowd_brier": cb, "edge": edge}
    return best


def format_report(rows) -> str:
    L = ["## Forecasting lanes — selective-betting analysis",
         "_Paper / read-only. Brier = mean squared error (lower better). 'beats' = forecast Brier < crowd Brier._\n"]
    overall = source_overall(rows)
    L.append("### Per-source overall (resolved + forecasted)")
    L.append("| source | n | forecast Brier | crowd Brier | paired-win | deflated↓ | verdict |")
    L.append("|---|---|---|---|---|---|---|")
    for o in overall:
        v = "🟢 EDGE" if o["edge"] else ("🟢 beats (not sig.)" if o["beats"] else "🔴 behind")
        cb = f"{o['crowd_brier']:.3f}" if o["crowd_brier"] is not None else "—"
        L.append(f"| {o['source']} | {o['n']} | {o['forecast_brier']:.3f} | {cb} | "
                 f"{o['paired_win']*100:.0f}% | {o['deflated_lo']*100:.0f}% | {v} |")
    for dim in ("category", "odds_bucket", "horizon_band", "liquidity_band"):
        seg = segmented(rows, dim)
        if not seg:
            continue
        L.append(f"\n### By {dim.replace('_',' ')} (slices with n≥{MIN_SLICE_N})")
        L.append("| source | slice | n | forecast Brier | crowd Brier | Δ (− = beats) |")
        L.append("|---|---|---|---|---|---|")
        for r in seg:
            d = f"{r['delta']:+.3f}" if r["delta"] is not None else "—"
            cb = f"{r['crowd_brier']:.3f}" if r["crowd_brier"] is not None else "—"
            L.append(f"| {r['source']} | {r['seg']} | {r['n']} | {r['forecast_brier']:.3f} | {cb} | {d} |")
    L.append("\n### Selective threshold per source (fewer, higher-confidence picks)")
    L.append("_Bet only when |forecast − market| ≥ threshold. edge = crowd Brier − forecast Brier on the subset (+ = good)._")
    L.append("| source | best threshold | subset n | forecast Brier | crowd Brier | edge |")
    L.append("|---|---|---|---|---|---|")
    for src in sorted({r["forecast_source"] for r in rows}):
        b = selective(rows, src)
        if b["edge"] is None:
            continue
        L.append(f"| {src} | ≥{b['threshold']:.2f} | {b['n']} | {b['forecast_brier']:.3f} | "
                 f"{b['crowd_brier']:.3f} | {b['edge']:+.3f} |")
    return "\n".join(L)


def main() -> int:
    rows = enrich(load_resolved())
    if not rows:
        print("no resolved+forecasted rows in brier_ledger.jsonl", file=sys.stderr); return 1
    print(format_report(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
